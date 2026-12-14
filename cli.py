"""CLI entry point.

Examples:
  python cli.py "K12 B2B Sales"                      # auto: Apify if APIFY_TOKEN set, else test dataset
  python cli.py "K12 B2B Sales" --mode apify
  python cli.py "K12 B2B Sales" --mode urls --url https://www.linkedin.com/posts/... --url ...
  python cli.py "K12 B2B Sales" --mode upload --file my_export.csv
  python cli.py "K12 B2B Sales" --mode test
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from app.pipeline import STAGES, run_pipeline
from app.providers import ProviderError
from app.trust.budget import BudgetExceeded
from app.trust.security import SecretMaskingFilter, install_log_masking


def main() -> int:
    ap = argparse.ArgumentParser(description="EDXSO LinkedIn School Influencer Discovery Tool")
    ap.add_argument("phrase", nargs="?", default="K12 B2B Sales")
    ap.add_argument("--mode", default="auto", choices=["auto", "apify", "urls", "upload", "test", "replay"])
    ap.add_argument("--posts", type=int, default=5)
    ap.add_argument("--url", action="append", default=[], help="post URL (repeatable) for --mode urls")
    ap.add_argument("--file", help="JSON/CSV export for --mode upload")
    ap.add_argument("--from-run", dest="from_run", help="saved run_id to replay (zero Apify spend) for --mode replay")
    ap.add_argument("--weights", help="optional custom weights as llm,embed,rules (e.g. 0.5,0.3,0.2)")
    ap.add_argument("--top", type=int, default=20, help="rows to print")
    ap.add_argument("--keep-authors", action="store_true", help="do not exclude post authors from commenters")
    a = ap.parse_args()

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    install_log_masking()
    sys.stdout.reconfigure(encoding="utf-8")
    upload = (Path(a.file).read_bytes(), Path(a.file).name) if a.file else None

    def prog(i: int, msg: str) -> None:
        print(f"  [{i + 1}/6 {STAGES[i]}] {msg}")

    weights = tuple(float(x) for x in a.weights.split(",")) if a.weights else None
    try:
        r = run_pipeline(
            a.phrase, a.mode, a.posts, a.url, upload, not a.keep_authors,
            progress=prog, source_run_id=a.from_run, weights=weights,
        )
    except (ProviderError, BudgetExceeded) as e:
        print(f"ERROR: {SecretMaskingFilter.mask(str(e))}")
        return 1

    tag = "  ** SYNTHETIC TEST DATA **" if r.is_test_data else ""
    print(f"\n=== {len(r.posts)} posts for “{r.phrase}” (source: {r.data_source}){tag}")
    for i, p in enumerate(r.posts, 1):
        print(f"{i}. {p.url}\n   {p.author_name} · {p.posted_at[:10]} · {p.snippet[:110]}")
    print(f"\n=== {len(r.commenters)} unique commenters ({r.total_comments} comments), ranked")
    for c in r.commenters[: a.top]:
        badges = []
        if c.flags:
            badges.append("FLAGS=" + ",".join(c.flags))
        if c.needs_review:
            badges.append("NEEDS_REVIEW")
        suffix = f"  [{' | '.join(badges)}]" if badges else ""
        print(f"#{c.rank:<3} {c.relevance_score:5.1f}  {c.name}  {c.profile_url}{suffix}")
        print(f"       {c.headline[:100]}")
        print(f"       posts: {', '.join(c.commented_on_post_ids)} | {c.explanation}")
    print("\nMethods:", r.methods)
    t = r.trust or {}
    if t.get("quality"):
        q = t["quality"]
        gr = t.get("guardrails", {})
        pr = t.get("privacy", {})
        u = t.get("usage", {})
        print(f"Trust & Quality: {q['overall'].upper()} ({q['counts']}) | "
              f"injections={gr.get('injection_flagged', 0)} | dropped_claims={gr.get('ungrounded_claims_dropped', 0)} | "
              f"needs_review={gr.get('needs_review', 0)} | pii_redacted={pr.get('pii_redacted')} | "
              f"est_cost=${u.get('estimated_cost_usd', 0)}")
    for w in r.warnings:
        print("WARNING:", w)
    print(f"Exports & audit_manifest.json in outputs/{r.run_id}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
