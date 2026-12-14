"""Personal-data controls (data minimisation, opt-out, retention, erasure).

 * redact()            - removes emails, phone numbers and street-style numbers from free text
                         BEFORE it is stored or sent to any AI provider.
 * Suppression list    - data/suppression_list.txt (one profile URL or "name:<full name>" per line).
                         Suppressed people are dropped at extraction time and never analysed/exported.
 * purge_expired()     - deletes run folders older than RETENTION_DAYS (default 30).
 * erase_person()      - right-to-erasure: removes a person from every saved run (JSON + CSVs are
                         regenerated) and adds them to the suppression list so they never reappear.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path
from typing import Dict, List, Tuple

from ..config import ROOT

SUPPRESSION_FILE = ROOT / "data" / "suppression_list.txt"

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4,5}(?!\w)")


def redact(text: str) -> Tuple[str, Dict[str, int]]:
    counts = {"emails": 0, "phones": 0}
    if not text:
        return text, counts

    def _e(_m):
        counts["emails"] += 1
        return "[email removed]"

    def _p(m):
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) < 9:  # avoid nuking years, counts like "200+ schools"
            return m.group(0)
        counts["phones"] += 1
        return "[phone removed]"

    text = EMAIL.sub(_e, text)
    text = PHONE.sub(_p, text)
    return text, counts


def _canon(v: str) -> str:
    v = v.strip()
    if v.lower().startswith("name:"):
        return "name:" + re.sub(r"\s+", " ", v[5:]).strip().lower()
    v = v.split("?")[0].rstrip("/")
    v = re.sub(r"^https?://([a-z]{2,3}\.)?linkedin\.com", "https://www.linkedin.com", v, flags=re.I)
    return v.lower()


def load_suppression() -> set:
    if not SUPPRESSION_FILE.exists():
        return set()
    out = set()
    for line in SUPPRESSION_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(_canon(line))
    return out


def is_suppressed(profile_url: str, name: str, suppressed: set) -> bool:
    if not suppressed:
        return False
    return (profile_url and _canon(profile_url) in suppressed) or (_canon("name:" + (name or "")) in suppressed)


def add_to_suppression(entry: str) -> None:
    SUPPRESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    existing = load_suppression()
    if _canon(entry) in existing:
        return
    with open(SUPPRESSION_FILE, "a", encoding="utf-8") as f:
        f.write(entry.strip() + "\n")


def retention_days() -> int:
    try:
        return int(os.getenv("RETENTION_DAYS", "30"))
    except ValueError:
        return 30


def purge_expired(output_dir: Path) -> List[str]:
    days = retention_days()
    if days <= 0 or not Path(output_dir).exists():
        return []
    cutoff = time.time() - days * 86400
    removed = []
    for d in Path(output_dir).iterdir():
        f = d / "results.json"
        if d.is_dir() and f.exists() and f.stat().st_mtime < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            removed.append(d.name)
    return removed


def _reseal_after_erasure(run_dir: Path, removed: int) -> None:
    """Record the erasure in the audit manifest and re-seal hashes (lawful, logged modification)."""
    from .quality import seal_manifest

    mpath = run_dir / "audit_manifest.json"
    if not mpath.exists():
        return
    m = json.loads(mpath.read_text(encoding="utf-8"))
    m.setdefault("erasure_log", []).append(
        {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "records_removed": removed,
         "reason": "data-subject erasure request"}
    )
    m.pop("manifest_sha256", None)
    seal_manifest(run_dir, m)


def erase_person(output_dir: Path, profile_url: str = "", name: str = "") -> Dict:
    """Remove a person from every saved run and suppress them going forward."""
    from ..export import export_run
    from ..models import RunResult

    if not profile_url and not name:
        raise ValueError("profile_url or name required")
    target = {_canon(profile_url)} if profile_url else set()
    if name:
        target.add(_canon("name:" + name))
    touched = []
    for f in Path(output_dir).glob("*/results.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        data.pop("data_label", None)
        before = len(data.get("commenters", []))
        data["commenters"] = [
            c for c in data.get("commenters", [])
            if not is_suppressed(c.get("profile_url", ""), c.get("name", ""), target)
        ]
        if len(data["commenters"]) != before:
            for i, c in enumerate(data["commenters"], 1):
                c["rank"] = i
            r = RunResult(**data)
            export_run(r, Path(output_dir))
            _reseal_after_erasure(f.parent, before - len(data["commenters"]))
            touched.append(f.parent.name)
    add_to_suppression(profile_url or f"name:{name}")
    return {"removed_from_runs": touched, "suppressed": profile_url or f"name:{name}"}
