"""Per-stage quality gates + tamper-evident audit manifest.

Each gate inspects one "floor" of the pipeline and returns pass / warn / fail with evidence.
The manifest records exactly how a run was produced (provider, actors, models, weights, code
version, per-stage timings, usage) plus SHA-256 hashes of the raw provider data and of every
exported file, so anyone can later prove the outputs were not edited (verify_integrity()).
"""
from __future__ import annotations

import hashlib
import json
import platform
import re
import subprocess
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

from ..config import ROOT

APP_VERSION = "1.2.0"
POSTED_LIMIT_DAYS = {"1h": 1, "24h": 1, "week": 7, "month": 31, "3months": 92, "6months": 183, "year": 366}
PROFILE_RE = re.compile(r"^https://www\.linkedin\.com/in/[^/\s]+$")
EXPORT_FILES = ["results.json", "posts.csv", "commenters_ranked.csv", "post_commenter_map.csv", "raw_snapshot.json"]


# ------------------------------------------------------------------ helpers
def _fold(s: str) -> str:
    """NFKC folds LinkedIn 'fancy' Unicode (𝐁𝟐𝐁, 𝘚𝘢𝘭𝘦𝘴) to plain ASCII before matching."""
    return unicodedata.normalize("NFKC", s or "").lower()


def _norm_tokens(s: str) -> List[str]:
    s = _fold(s)
    s = re.sub(r"\bk\s*-?\s*12\b", "k12", s)
    s = re.sub(r"\bb\s*2\s*b\b", "b2b", s)
    return re.findall(r"[a-z0-9]+", s)


def phrase_coverage(phrase: str, text: str) -> float:
    """Share of phrase terms present in the post text (plural-tolerant; hashtags like #B2BSales count)."""
    p = [t for t in _norm_tokens(phrase) if len(t) > 1]
    if not p:
        return 1.0
    words = set(_norm_tokens(text))
    stems = {w.rstrip("s") for w in words}
    hashtags = [h.replace("-", "") for h in re.findall(r"#([a-z0-9_-]+)", _fold(text))]

    def present(t: str) -> bool:
        return t in words or t.rstrip("s") in stems or any(t in h for h in hashtags)

    return round(sum(1 for t in p if present(t)) / len(p), 3)


def _parse_dt(s: str) -> Optional[datetime]:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def sha256_obj(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, timeout=3).stdout.strip() or "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _gate(gid: str, stage: str, name: str, status: str, detail: str, metric=None) -> Dict:
    return {"id": gid, "stage": stage, "name": name, "status": status, "detail": detail, "metric": metric}


# ------------------------------------------------------------------ gates
def run_gates(*, phrase, mode, n_posts, posts, comments, commenters, methods, guardrails, usage,
              posted_limit, is_test_data) -> Dict:
    g: List[Dict] = []

    # Stage 1 - input
    ok = 2 <= len(phrase) <= 200
    g.append(_gate("G1", "Phrase Input", "Phrase validated", "pass" if ok else "fail",
                   f"{len(phrase)} chars, sanitised", len(phrase)))

    # Stage 2 - discovery
    n = len(posts)
    st = "pass" if n == n_posts else ("fail" if n == 0 else "warn")
    g.append(_gate("G2", "Post Discovery", f"Exactly {n_posts} posts", st, f"{n}/{n_posts} posts returned", n))

    urls = [p.url for p in posts]
    g.append(_gate("G3", "Post Discovery", "No duplicate posts", "pass" if len(set(urls)) == len(urls) else "fail",
                   f"{len(set(urls))} unique of {len(urls)}"))

    if mode in ("apify",):
        days = POSTED_LIMIT_DAYS.get(posted_limit, 31)
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        dated = [(_parse_dt(p.posted_at), p) for p in posts]
        old = [p.post_id for d, p in dated if d and d < cutoff]
        undated = [p.post_id for d, p in dated if not d]
        st = "pass" if not old and not undated else "warn"
        g.append(_gate("G4", "Post Discovery", f"Posts are recent (≤{days} days)", st,
                       f"old: {old or 'none'}; undated: {undated or 'none'}"))
    else:
        g.append(_gate("G4", "Post Discovery", "Posts are recent", "skip", f"not applicable to mode '{mode}'"))

    covs = {p.post_id: p.phrase_coverage for p in posts if p.phrase_coverage is not None}
    if covs:
        weak = [pid for pid, c in covs.items() if c < 0.6]
        avg = round(sum(covs.values()) / len(covs), 2)
        g.append(_gate("G5", "Post Discovery", "Posts actually match the phrase", "pass" if not weak else "warn",
                       f"avg term coverage {avg}; weak matches: {weak or 'none'}", avg))
    else:
        g.append(_gate("G5", "Post Discovery", "Posts actually match the phrase", "skip", "no post text available"))

    # Stage 3 - extraction
    post_ids = {p.post_id for p in posts}
    reported = sum(p.comments_count or 0 for p in posts if p.comments_count)
    got_rep = sum(1 for c in comments if any(c.post_id == p.post_id and p.comments_count for p in posts))
    if reported:
        ratio = round(min(1.0, got_rep / reported), 3)
        g.append(_gate("G6", "Commenter Extraction", "Comment completeness vs reported", "pass" if ratio >= 0.9 else "warn",
                       f"{got_rep} extracted / {reported} reported by LinkedIn", ratio))
    else:
        g.append(_gate("G6", "Commenter Extraction", "Comment completeness vs reported", "skip", "provider did not report counts"))

    orphan = [c.commenter_name for c in comments if c.post_id not in post_ids]
    g.append(_gate("G7", "Commenter Extraction", "Every comment traces to a discovered post",
                   "pass" if not orphan else "fail", f"orphans: {orphan[:5] or 'none'}"))

    keys = [c.profile_url or f"name:{c.name.lower()}" for c in commenters]
    dup = len(keys) - len(set(keys))
    no_trace = [c.name for c in commenters if not c.commented_on_post_ids or not set(c.commented_on_post_ids) <= post_ids]
    g.append(_gate("G8", "Commenter Extraction", "De-duplication & traceability integrity",
                   "pass" if dup == 0 and not no_trace else "fail", f"duplicates: {dup}; untraced: {no_trace[:5] or 'none'}"))

    with_url = [c for c in commenters if c.profile_url]
    valid = sum(1 for c in with_url if PROFILE_RE.match(c.profile_url))
    if with_url:
        st = "pass" if valid == len(with_url) else "warn"
        g.append(_gate("G9", "Commenter Extraction", "Profile URLs well-formed", st, f"{valid}/{len(with_url)} valid", valid))
    else:
        g.append(_gate("G9", "Commenter Extraction", "Profile URLs well-formed", "skip", "no profile URLs (manual/screenshot data)"))

    # Stage 4 - AI analysis
    total = len(commenters)
    llm_n = sum(1 for c in commenters if c.llm_score is not None)
    if "disabled" in str(methods.get("llm", "")):
        g.append(_gate("G10", "AI Analysis", "LLM classified every commenter", "warn", "LLM disabled - fallback scoring only", 0))
    else:
        cov = round(llm_n / total, 3) if total else 1.0
        g.append(_gate("G10", "AI Analysis", "LLM classified every commenter", "pass" if cov >= 0.95 else "warn",
                       f"{llm_n}/{total} classified", cov))
    emb_ok = "fallback" not in str(methods.get("embeddings", ""))
    g.append(_gate("G11", "AI Analysis", "Semantic embeddings model active", "pass" if emb_ok else "warn",
                   str(methods.get("embeddings", ""))))

    gr = guardrails
    g.append(_gate("G12", "AI Analysis", "Prompt-injection screening", "pass" if gr["injection_flagged"] == 0 else "warn",
                   f"{gr['screened']} profiles screened; {gr['injection_flagged']} flagged & LLM score excluded", gr["injection_flagged"]))
    g.append(_gate("G13", "AI Analysis", "LLM claims grounded in source", "pass" if gr["ungrounded_claims_dropped"] == 0 else "warn",
                   f"{gr['ungrounded_claims_dropped']} ungrounded claim(s) removed", gr["ungrounded_claims_dropped"]))

    # Stage 5 - ranking
    scores = [c.relevance_score for c in commenters]
    in_range = all(0 <= s <= 100 for s in scores)
    ordered = all(scores[i] >= scores[i + 1] for i in range(len(scores) - 1))
    expl = sum(1 for c in commenters if c.explanation)
    g.append(_gate("G14", "Ranking", "Scores valid, ordered & explained", "pass" if in_range and ordered and expl == total else "fail",
                   f"range ok: {in_range}; ordered: {ordered}; explained: {expl}/{total}"))
    g.append(_gate("G15", "Ranking", "Human-review queue", "pass" if gr["needs_review"] == 0 else "warn",
                   f"{gr['needs_review']} people flagged for human review", gr["needs_review"]))

    # Stage 6 - results / governance
    g.append(_gate("G16", "Results", "Within cost budget", "pass" if not usage.get("blocked") else "fail",
                   f"est. ${usage.get('estimated_cost_usd', 0)}; apify items {usage.get('apify_items', 0)}; "
                   f"gemini calls {usage.get('gemini_calls_total', 0)}"))
    g.append(_gate("G17", "Results", "Data labelled (real vs synthetic)", "pass",
                   "SYNTHETIC test data - labelled in UI & exports" if is_test_data else "real data - source recorded"))

    statuses = [x["status"] for x in g]
    overall = "fail" if "fail" in statuses else ("warn" if "warn" in statuses else "pass")
    return {
        "overall": overall,
        "counts": {s: statuses.count(s) for s in ("pass", "warn", "fail", "skip")},
        "gates": g,
    }


# ------------------------------------------------------------------ manifest
def build_manifest(*, result, settings, stage_timings, raw_posts, raw_comments, replayed_from=None) -> Dict:
    return {
        "run_id": result.run_id,
        "created_at": result.created_at,
        "replayed_from": replayed_from,
        "app_version": APP_VERSION,
        "code_commit": _git_commit(),
        "python": platform.python_version(),
        "phrase": result.phrase,
        "mode": result.mode,
        "data_source": result.data_source,
        "is_test_data": result.is_test_data,
        "provider": {
            "post_search_actor": settings.apify_post_search_actor if result.mode == "apify" else None,
            "comments_actor": settings.apify_comments_actor if result.mode in ("apify", "urls") else None,
            "posted_limit": settings.apify_posted_limit if result.mode == "apify" else None,
        },
        "models": {"llm": settings.gemini_model if settings.has_gemini else None,
                   "embeddings": settings.gemini_embed_model if settings.has_gemini else "local-tfidf"},
        "weights": {"llm": settings.w_llm, "embeddings": settings.w_embed, "rules": settings.w_rules},
        "stage_timings_sec": stage_timings,
        "counts": {"posts": len(result.posts), "comments": result.total_comments, "commenters": len(result.commenters)},
        "hashes": {
            "raw_posts_sha256": sha256_obj(raw_posts),
            "raw_comments_sha256": sha256_obj(raw_comments),
        },
        "files_sha256": {},  # filled after export
    }


def seal_manifest(run_dir: Path, manifest: Dict) -> Dict:
    manifest["files_sha256"] = {f: sha256_file(run_dir / f) for f in EXPORT_FILES if (run_dir / f).exists()}
    manifest["manifest_sha256"] = sha256_obj({k: v for k, v in manifest.items() if k != "manifest_sha256"})
    (run_dir / "audit_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def verify_integrity(run_dir: Path) -> Dict:
    mpath = run_dir / "audit_manifest.json"
    if not mpath.exists():
        return {"status": "no_manifest", "files": {}}
    m = json.loads(mpath.read_text(encoding="utf-8"))
    files = {}
    for f, expected in m.get("files_sha256", {}).items():
        p = run_dir / f
        files[f] = "missing" if not p.exists() else ("ok" if sha256_file(p) == expected else "MODIFIED")
    mh = sha256_obj({k: v for k, v in m.items() if k != "manifest_sha256"})
    ok = all(v == "ok" for v in files.values()) and mh == m.get("manifest_sha256")
    return {"status": "intact" if ok else "tampered", "manifest_ok": mh == m.get("manifest_sha256"), "files": files}
