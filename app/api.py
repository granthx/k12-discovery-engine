"""FastAPI backend + static frontend.

Run:  uvicorn app.api:app --reload   ->  http://127.0.0.1:8000

Security layers (app/trust/security.py): security headers, per-IP rate limits, optional access
token, strict input validation, upload size/type checks, secret masking in logs & errors,
concurrency caps, path-traversal-safe run IDs.
"""
from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Dict, List, Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .analysis.gemini import GeminiError
from .analysis.screenshot import extract_from_screenshots
from .config import ROOT, get_settings
from .evaluation.benchmark import run_benchmark
from .pipeline import STAGES, run_pipeline
from .trust import budget as budget_mod
from .trust import privacy
from .trust.budget import BudgetExceeded
from .trust.quality import verify_integrity
from .trust.security import (
    MAX_IMAGES,
    AccessTokenMiddleware,
    RateLimitMiddleware,
    SecretMaskingFilter,
    SecurityHeadersMiddleware,
    clean_phrase,
    install_log_masking,
    validate_post_urls,
    validate_upload,
)
from .verify import read_manual_csv, rows_to_csv, to_markdown, verify

install_log_masking()
app = FastAPI(title="EDXSO School Influencer Discovery", version="1.2")
# Starlette runs the last-added middleware first: headers -> rate limit -> access token -> app
app.add_middleware(AccessTokenMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

JOBS: Dict[str, dict] = {}
JOBS_LOCK = threading.Lock()
MAX_JOBS_IN_MEMORY = 50
MAX_CONCURRENT_RUNS = 3
MAX_MANUAL_ROWS = 2000
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")

DOWNLOAD_FILES = {
    "json": "results.json",
    "commenters": "commenters_ranked.csv",
    "posts": "posts.csv",
    "map": "post_commenter_map.csv",
    "snapshot": "raw_snapshot.json",
    "audit": "audit_manifest.json",
    "verification_md": "verification_report.md",
    "verification_json": "verification_report.json",
}


@app.on_event("startup")
def _startup_purge() -> None:
    privacy.purge_expired(get_settings().output_dir)


def _safe_error(e: Exception) -> str:
    """User-facing error text with any secrets masked."""
    return SecretMaskingFilter.mask(str(e))[:500]


# ------------------------------------------------------------------ request models (validated)
class RunRequest(BaseModel):
    phrase: str = Field("K12 B2B Sales", max_length=200)
    mode: Literal["auto", "apify", "urls", "test"] = "auto"
    n_posts: int = Field(5, ge=1, le=10)
    post_urls: Optional[List[str]] = Field(None, max_length=10)
    exclude_authors: bool = True


class ManualRowsRunRequest(BaseModel):
    phrase: str = Field("K12 B2B Sales", max_length=200)
    rows: List[Dict[str, str]] = Field(..., max_length=MAX_MANUAL_ROWS)


class VerifyRequest(BaseModel):
    run_id: str = Field(..., max_length=64)
    rows: List[Dict[str, str]] = Field(..., max_length=MAX_MANUAL_ROWS)


class ErasureRequest(BaseModel):
    profile_url: str = Field("", max_length=300)
    name: str = Field("", max_length=200)


class ReplayRequest(BaseModel):
    source_run_id: str = Field(..., max_length=64)
    w_llm: float = Field(0.5, ge=0.0, le=1.0)
    w_embed: float = Field(0.3, ge=0.0, le=1.0)
    w_rules: float = Field(0.2, ge=0.0, le=1.0)
    exclude_authors: bool = True


# ------------------------------------------------------------------ helpers
def _run_dir(run_id: str) -> Path:
    if not _RUN_ID_RE.match(run_id or ""):  # blocks path traversal (../, /, \)
        raise HTTPException(400, "invalid run_id")
    d = get_settings().output_dir / run_id
    if not (d / "results.json").exists():
        raise HTTPException(404, f"run {run_id} not found")
    return d


def _load_run(run_id: str) -> dict:
    return json.loads((_run_dir(run_id) / "results.json").read_text(encoding="utf-8"))


def _save_verification(run_id: str, rep: dict) -> str:
    md = to_markdown(rep)
    d = _run_dir(run_id)
    (d / "verification_report.md").write_text(md, encoding="utf-8")
    (d / "verification_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    return md


def _new_job() -> str:
    with JOBS_LOCK:
        running = sum(1 for j in JOBS.values() if j["status"] == "running")
        if running >= MAX_CONCURRENT_RUNS:
            raise HTTPException(429, f"{running} runs already in progress - try again shortly.")
        if len(JOBS) >= MAX_JOBS_IN_MEMORY:  # evict oldest finished jobs (memory DoS guard)
            for k in [k for k, j in JOBS.items() if j["status"] != "running"][: len(JOBS) - MAX_JOBS_IN_MEMORY + 1]:
                JOBS.pop(k, None)
        jid = uuid.uuid4().hex[:10]
        JOBS[jid] = {"id": jid, "status": "running", "stage": 0, "stages": STAGES, "log": [], "result": None, "error": None}
        return jid


def _start(job_id: str, **kwargs) -> None:
    job = JOBS[job_id]

    def prog(i: int, msg: str) -> None:
        job["stage"] = i
        job["log"].append({"stage": STAGES[i], "message": SecretMaskingFilter.mask(msg)})

    def work() -> None:
        try:
            r = run_pipeline(progress=prog, **kwargs)
            job["result"] = r.model_dump()
            job["status"] = "done"
            job["stage"] = len(STAGES) - 1
        except BudgetExceeded as e:
            job["status"] = "error"
            job["error"] = "Cost guardrail stopped the run: " + _safe_error(e)
        except Exception as e:  # noqa: BLE001
            job["status"] = "error"
            job["error"] = _safe_error(e)

    threading.Thread(target=work, daemon=True).start()


# ------------------------------------------------------------------ config
@app.get("/api/config")
def config():
    import os

    s = get_settings()
    return {
        "apify": s.has_apify,
        "gemini": s.has_gemini,
        "auth_required": bool(os.getenv("APP_ACCESS_TOKEN", "").strip()),
        "default_mode": "apify" if s.has_apify else "test",
        "stages": STAGES,
        "modes": {
            "apify": "Phrase search via Apify (licensed provider)",
            "urls": "User-supplied post URLs (comments via Apify)",
            "upload": "Upload exported JSON/CSV",
            "test": "Labelled synthetic test dataset",
        },
        "retention_days": privacy.retention_days(),
    }


# ------------------------------------------------------------------ runs
@app.post("/api/runs")
def create_run(req: RunRequest):
    phrase = clean_phrase(req.phrase)
    urls = validate_post_urls(req.post_urls or []) if req.mode == "urls" else None
    if req.mode == "urls" and not urls:
        raise HTTPException(422, "Provide at least one LinkedIn post URL.")
    jid = _new_job()
    _start(jid, phrase=phrase, mode=req.mode, n_posts=req.n_posts, post_urls=urls, exclude_authors=req.exclude_authors)
    return {"job_id": jid}


@app.post("/api/runs/upload")
async def create_run_upload(phrase: str = Form("K12 B2B Sales"), file: UploadFile = File(...)):
    phrase = clean_phrase(phrase)
    content, _ = validate_upload(await file.read(), file.filename or "", "data")
    jid = _new_job()
    _start(jid, phrase=phrase, mode="upload", upload=(content, file.filename or "upload.json"))
    return {"job_id": jid}


@app.post("/api/runs/manual-rows")
def create_run_manual_rows(req: ManualRowsRunRequest):
    if not req.rows:
        raise HTTPException(400, "Add at least one commenter row first.")
    phrase = clean_phrase(req.phrase)
    csv_bytes = rows_to_csv(req.rows).encode("utf-8")
    jid = _new_job()
    _start(jid, phrase=phrase, mode="upload", upload=(csv_bytes, "manual_collected.csv"))
    return {"job_id": jid}


@app.post("/api/runs/replay")
def create_replay_run(req: ReplayRequest):
    _run_dir(req.source_run_id)  # validates run_id and checks existence
    if req.w_llm + req.w_embed + req.w_rules <= 0:
        raise HTTPException(422, "At least one ranking weight must be > 0.")
    src = _load_run(req.source_run_id)
    jid = _new_job()
    _start(
        jid,
        phrase=src.get("phrase") or "K12 B2B Sales",
        mode="replay",
        source_run_id=req.source_run_id,
        weights=(req.w_llm, req.w_embed, req.w_rules),
        exclude_authors=req.exclude_authors,
    )
    return {"job_id": jid}


@app.get("/api/runs/{job_id}")
def get_run(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "job not found")
    return JOBS[job_id]


@app.get("/api/runs/{job_id}/download/{kind}")
def download_job(job_id: str, kind: str):
    job = JOBS.get(job_id)
    if not job or not job.get("result"):
        raise HTTPException(404, "no result")
    return download_run(job["result"]["run_id"], kind)


# ------------------------------------------------------------------ history / audit
@app.get("/api/history")
def list_history():
    out_dir = get_settings().output_dir
    if not out_dir.exists():
        return []
    items = []
    for f in sorted(out_dir.glob("*/results.json"), reverse=True):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        items.append({
            "run_id": d.get("run_id", f.parent.name),
            "phrase": d.get("phrase", ""),
            "mode": d.get("mode", ""),
            "data_source": d.get("data_source", ""),
            "is_test_data": bool(d.get("is_test_data")),
            "created_at": d.get("created_at", ""),
            "posts_count": len(d.get("posts", [])),
            "commenters_count": len(d.get("commenters", [])),
            "quality": (d.get("trust") or {}).get("quality", {}).get("overall"),
            "has_verification": (f.parent / "verification_report.json").exists(),
        })
    return items[:30]


@app.get("/api/history/{run_id}")
def get_history_run(run_id: str):
    d = _run_dir(run_id)
    result = json.loads((d / "results.json").read_text(encoding="utf-8"))
    ver_path = d / "verification_report.json"
    verification = json.loads(ver_path.read_text(encoding="utf-8")) if ver_path.exists() else None
    return {"result": result, "verification": verification, "integrity": verify_integrity(d)}


@app.get("/api/history/{run_id}/integrity")
def run_integrity(run_id: str):
    """Recompute SHA-256 of every exported file and compare with the sealed audit manifest."""
    return verify_integrity(_run_dir(run_id))


@app.get("/api/history/{run_id}/download/{kind}")
def download_run(run_id: str, kind: str):
    if kind not in DOWNLOAD_FILES:
        raise HTTPException(400, "kind must be one of " + ", ".join(DOWNLOAD_FILES))
    path = _run_dir(run_id) / DOWNLOAD_FILES[kind]
    if not path.exists():
        raise HTTPException(404, f"{DOWNLOAD_FILES[kind]} not found for run {run_id}")
    return FileResponse(path, filename=f"{run_id}_{DOWNLOAD_FILES[kind]}")


# ------------------------------------------------------------------ privacy
@app.get("/api/privacy/policy")
def privacy_policy():
    return {
        "retention_days": privacy.retention_days(),
        "suppression_list_size": len(privacy.load_suppression()),
        "fields_stored": ["name", "public profile URL", "headline", "comment text (PII-redacted)", "posts commented on"],
        "not_stored": ["emails", "phone numbers", "private profile data", "LinkedIn credentials/cookies"],
        "erasure": "DELETE /api/privacy/person with profile_url or name - removes from all runs and suppresses future collection",
    }


@app.delete("/api/privacy/person")
def erase_person(req: ErasureRequest):
    if not req.profile_url.strip() and not req.name.strip():
        raise HTTPException(422, "profile_url or name required")
    try:
        return privacy.erase_person(get_settings().output_dir, req.profile_url.strip(), req.name.strip())
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.post("/api/privacy/purge")
def purge_now():
    return {"purged_runs": privacy.purge_expired(get_settings().output_dir), "retention_days": privacy.retention_days()}


# ------------------------------------------------------------------ manual verification
@app.get("/api/manual-template")
def manual_template():
    path = ROOT / "data" / "manual_template.csv"
    if not path.exists():
        raise HTTPException(404, "template not found")
    return FileResponse(path, filename="manual_template.csv", media_type="text/csv")


@app.post("/api/manual/extract-screenshot")
async def manual_extract_screenshot(
    post_url: str = Form(...),
    files: List[UploadFile] = File(...),
):
    if not post_url.strip():
        raise HTTPException(400, "post_url is required")
    post_url = validate_post_urls([post_url])[0]
    if len(files) > MAX_IMAGES:
        raise HTTPException(413, f"At most {MAX_IMAGES} screenshots per request.")
    images = []
    for f in files:
        raw = await f.read()
        if raw:
            raw, mime = validate_upload(raw, f.filename or "", "image")
            images.append((mime, raw))
    if not images:
        raise HTTPException(400, "Upload at least one screenshot image.")
    budget_mod.start_budget()
    try:
        rows = extract_from_screenshots(images, post_url, get_settings())
    except (GeminiError, BudgetExceeded) as e:
        raise HTTPException(502, _safe_error(e)) from e
    for r in rows:  # same PII redaction as the main pipeline
        r["comment_text"], _ = privacy.redact(r.get("comment_text", ""))
    return {"rows": rows, "csv": rows_to_csv(rows)}


@app.post("/api/verify")
def verify_rows(req: VerifyRequest):
    if not req.rows:
        raise HTTPException(400, "Add at least one manually collected commenter row first.")
    run = _load_run(req.run_id)
    rep = verify(req.rows, run)
    md = _save_verification(req.run_id, rep)
    return {"report": rep, "markdown": md}


@app.post("/api/verify/csv")
async def verify_csv(run_id: str = Form(...), file: UploadFile = File(...)):
    raw, _ = validate_upload(await file.read(), file.filename or "manual.csv", "data")
    rows = read_manual_csv(raw.decode("utf-8-sig"))[:MAX_MANUAL_ROWS]
    if not rows:
        raise HTTPException(400, "CSV had no valid rows (needs post_url and commenter_name columns).")
    run = _load_run(run_id)
    rep = verify(rows, run)
    md = _save_verification(run_id, rep)
    return {"report": rep, "markdown": md, "rows": rows}


# ------------------------------------------------------------------ evaluation & ablation
@app.get("/api/evaluation/latest")
def evaluation_latest():
    p = get_settings().output_dir / "benchmark_report.json"
    if not p.exists():
        return {"exists": False}
    return {"exists": True, "report": json.loads(p.read_text(encoding="utf-8"))}


@app.post("/api/evaluation/run")
def evaluation_run():
    try:
        rep = run_benchmark(get_settings(), save=True)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, _safe_error(e)) from e
    return {"exists": True, "report": rep}


@app.get("/api/evaluation/download/{kind}")
def evaluation_download(kind: str):
    files = {"md": "benchmark_report.md", "json": "benchmark_report.json"}
    if kind not in files:
        raise HTTPException(400, "kind must be md or json")
    p = get_settings().output_dir / files[kind]
    if not p.exists():
        raise HTTPException(404, "benchmark report not generated yet")
    return FileResponse(p, filename=files[kind])


FRONTEND = ROOT / "frontend"
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
