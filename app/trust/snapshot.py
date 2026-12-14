"""Raw provider snapshot storage & zero-cost deterministic replay.

Every run stores `raw_snapshot.json` (the posts & comments as received from the provider,
before privacy/AI transformations). Replay mode reloads a snapshot and re-runs stages 3-6
(e.g. with updated prompts, new guardrails, or different ranking weights) at zero Apify cost.

Also supports legacy runs that predate `raw_snapshot.json` by reconstructing comments from
`results.json` so earlier real Apify runs can be replayed cleanly.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..models import Comment, Post
from ..providers.base import DataProvider, ProviderError


def save_snapshot(
    run_dir: Path,
    *,
    run_id: str,
    phrase: str,
    mode: str,
    data_source: str,
    is_test_data: bool,
    raw_posts: List[dict],
    raw_comments: List[dict],
    replayed_from: Optional[str] = None,
) -> Path:
    payload = {
        "schema_version": 1,
        "run_id": run_id,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "phrase": phrase,
        "original_mode": mode,
        "data_source": data_source,
        "is_test_data": is_test_data,
        "replayed_from": replayed_from,
        "posts": raw_posts,
        "comments": raw_comments,
    }
    path = Path(run_dir) / "raw_snapshot.json"
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def load_snapshot(output_dir: Path, source_run_id: str) -> Tuple[List[Post], List[Comment], Dict]:
    run_dir = Path(output_dir) / source_run_id
    snap_path = run_dir / "raw_snapshot.json"
    res_path = run_dir / "results.json"

    if snap_path.exists():
        data = json.loads(snap_path.read_text(encoding="utf-8"))
        posts = [Post(**p) for p in data.get("posts", [])]
        comments = [Comment(**c) for c in data.get("comments", [])]
        meta = {
            "phrase": data.get("phrase", ""),
            "data_source": data.get("data_source", "unknown"),
            "is_test_data": bool(data.get("is_test_data", False)),
            "snapshot_type": "raw_snapshot.json",
        }
        return posts, comments, meta

    if res_path.exists():
        # Fallback for legacy runs created before raw_snapshot.json existed
        data = json.loads(res_path.read_text(encoding="utf-8"))
        posts = [Post(**p) for p in data.get("posts", [])]
        comments: List[Comment] = []
        for c in data.get("commenters", []):
            pids = c.get("commented_on_post_ids") or []
            purls = c.get("commented_on_post_urls") or []
            ctexts = c.get("comments") or []
            for idx, pid in enumerate(pids):
                purl = purls[idx] if idx < len(purls) else ""
                ctext = ctexts[idx] if idx < len(ctexts) else (ctexts[0] if ctexts else "")
                comments.append(
                    Comment(
                        post_id=pid,
                        post_url=purl,
                        commenter_name=c.get("name", ""),
                        commenter_profile_url=c.get("profile_url", ""),
                        commenter_headline=c.get("headline", ""),
                        comment_text=ctext,
                    )
                )
        meta = {
            "phrase": data.get("phrase", ""),
            "data_source": data.get("data_source", "unknown"),
            "is_test_data": bool(data.get("is_test_data", False)),
            "snapshot_type": "reconstructed_from_results.json",
        }
        return posts, comments, meta

    raise ProviderError(f"Saved run '{source_run_id}' not found for replay.")


class ReplayProvider(DataProvider):
    """Loads posts & comments from an earlier saved run with zero external provider calls."""

    def __init__(self, output_dir: Path, source_run_id: str):
        self.output_dir = Path(output_dir)
        self.source_run_id = source_run_id
        self.meta: Dict = {}
        self.name = f"replay:{source_run_id}"
        self.is_test_data = False

    def fetch(self, phrase: str = "", n_posts: int = 5) -> Tuple[List[Post], List[Comment]]:
        posts, comments, meta = load_snapshot(self.output_dir, self.source_run_id)
        self.meta = meta
        self.is_test_data = meta["is_test_data"]
        orig_src = meta["data_source"]
        if not orig_src.startswith("replay:"):
            self.name = f"replay:{orig_src}"
        else:
            self.name = orig_src
        return posts, comments
