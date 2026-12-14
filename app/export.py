"""Export results to JSON + CSV with post-to-commenter traceability."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Dict

from .models import RunResult


def export_run(r: RunResult, out_dir: Path) -> Dict[str, str]:
    d = Path(out_dir) / r.run_id
    d.mkdir(parents=True, exist_ok=True)
    label = "SYNTHETIC TEST DATA" if r.is_test_data else "REAL DATA via " + r.data_source

    (d / "results.json").write_text(
        json.dumps({"data_label": label, **r.model_dump()}, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    with open(d / "posts.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["data_label", "post_id", "post_url", "author_name", "author_profile_url", "posted_at", "snippet", "comments_extracted"])
        for p in r.posts:
            n = sum(1 for c in r.commenters if p.post_id in c.commented_on_post_ids)
            w.writerow([label, p.post_id, p.url, p.author_name, p.author_profile_url, p.posted_at, p.snippet, n])

    with open(d / "commenters_ranked.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow([
            "data_label", "rank", "relevance_score", "name", "profile_url", "headline", "current_role",
            "organisation", "location", "persona", "indicators", "explanation", "llm_score",
            "embedding_score", "rule_score", "commented_on_post_ids", "commented_on_post_urls",
            "needs_review", "review_reasons", "guardrail_flags", "dropped_ungrounded_claims",
        ])
        for c in r.commenters:
            w.writerow([
                label, c.rank, c.relevance_score, c.name, c.profile_url, c.headline, c.current_role,
                c.organisation, c.location, c.persona, "; ".join(c.indicators), c.explanation,
                "" if c.llm_score is None else round(c.llm_score * 100), round(c.embedding_score * 100),
                round(c.rule_score * 100), " | ".join(c.commented_on_post_ids), " | ".join(c.commented_on_post_urls),
                c.needs_review, "; ".join(c.review_reasons), "; ".join(c.flags), "; ".join(c.dropped_claims),
            ])

    # one row per (post, commenter) edge - explicit traceability table
    with open(d / "post_commenter_map.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["post_id", "post_url", "commenter_name", "commenter_profile_url", "rank", "relevance_score"])
        for c in r.commenters:
            for pid, purl in zip(c.commented_on_post_ids, c.commented_on_post_urls):
                w.writerow([pid, purl, c.name, c.profile_url, c.rank, c.relevance_score])

    return {
        "dir": str(d),
        "json": str(d / "results.json"),
        "posts_csv": str(d / "posts.csv"),
        "commenters_csv": str(d / "commenters_ranked.csv"),
        "map_csv": str(d / "post_commenter_map.csv"),
    }
