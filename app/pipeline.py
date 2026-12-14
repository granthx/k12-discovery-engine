"""Orchestrates the six stages: Phrase Input -> Post Discovery -> Commenter Extraction
-> AI Analysis -> Ranking -> Results (+ export), with the trust layer wrapped around every stage:

  budget     : cost caps enforced on every paid call
  privacy    : PII redaction + suppression list applied right after extraction
  guardrails : prompt-injection screening, grounding check, consistency review (in ranker)
  quality    : 17 quality gates evaluated over all stages
  audit      : manifest with hashes of raw data + exported files (tamper-evident)
"""
from __future__ import annotations

import logging
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Callable, List, Optional

from dataclasses import replace

from .analysis.ranker import analyse_and_rank
from .config import Settings, get_settings
from .export import export_run
from .models import Comment, Commenter, RunResult
from .providers import ApifyProvider, DataProvider, ManualProvider, ProviderError, TestDatasetProvider
from .trust import budget as budget_mod
from .trust import privacy
from .trust.quality import build_manifest, phrase_coverage, run_gates, seal_manifest
from .trust.snapshot import ReplayProvider, save_snapshot

log = logging.getLogger(__name__)

STAGES = ["Phrase Input", "Post Discovery", "Commenter Extraction", "AI Analysis", "Ranking", "Results"]
ProgressFn = Callable[[int, str], None]  # (stage index, message)


class _Timer:
    def __init__(self):
        self.t0 = time.perf_counter()
        self.marks: dict = {}
        self.current: Optional[str] = None
        self.start = self.t0

    def mark(self, stage: str):
        now = time.perf_counter()
        if self.current and self.current != stage:
            self.marks[self.current] = round(self.marks.get(self.current, 0) + now - self.start, 3)
            self.start = now
        elif not self.current:
            self.start = now
        self.current = stage

    def done(self) -> dict:
        self.mark("__end__")
        self.marks.pop("__end__", None)
        self.marks["total"] = round(time.perf_counter() - self.t0, 3)
        return self.marks


def dedupe_commenters(comments: List[Comment], exclude_urls: set[str] | None = None) -> List[Commenter]:
    """Merge comments by canonical profile URL, keeping post-to-commenter traceability."""
    exclude_urls = exclude_urls or set()
    people: "OrderedDict[str, Commenter]" = OrderedDict()
    for c in comments:
        key = c.commenter_profile_url or f"name:{c.commenter_name.lower()}"
        if key in exclude_urls:
            continue
        p = people.get(key)
        if p is None:
            p = people[key] = Commenter(name=c.commenter_name, profile_url=c.commenter_profile_url, headline=c.commenter_headline)
        if c.post_id not in p.commented_on_post_ids:
            p.commented_on_post_ids.append(c.post_id)
            p.commented_on_post_urls.append(c.post_url)
        if c.comment_text:
            p.comments.append(c.comment_text)
        if not p.headline and c.commenter_headline:
            p.headline = c.commenter_headline
    return list(people.values())


def run_pipeline(
    phrase: str,
    mode: str = "auto",  # auto | apify | urls | upload | test | replay
    n_posts: int = 5,
    post_urls: Optional[List[str]] = None,
    upload: Optional[tuple[bytes, str]] = None,
    exclude_authors: bool = True,
    settings: Optional[Settings] = None,
    progress: Optional[ProgressFn] = None,
    source_run_id: Optional[str] = None,
    weights: Optional[tuple[float, float, float]] = None,
) -> RunResult:
    s = settings or get_settings()
    if weights is not None:
        s = replace(s, w_llm=float(weights[0]), w_embed=float(weights[1]), w_rules=float(weights[2]))
    timer = _Timer()
    user_prog = progress or (lambda i, m: log.info("[%s] %s", STAGES[i], m))

    def prog(i: int, msg: str) -> None:
        timer.mark(STAGES[i])
        user_prog(i, msg)

    warnings: List[str] = []
    budget = budget_mod.start_budget()
    purged = privacy.purge_expired(s.output_dir)

    # Stage 1 - phrase input
    phrase = " ".join((phrase or "").split())[:200] or "K12 B2B Sales"
    prog(0, f"Phrase: “{phrase}”")

    # Stage 2/3 - discovery + extraction via an authorised provider
    if mode == "auto":
        mode = "apify" if s.has_apify else "test"
        if mode == "test":
            warnings.append("APIFY_TOKEN not configured - using the labelled SYNTHETIC test dataset.")

    provider: DataProvider
    if mode == "apify":
        provider = ApifyProvider(s, progress=lambda m: prog(1, m))
        posts = provider.search_posts(phrase, n_posts)
        if not posts:
            raise ProviderError(f"No posts found for “{phrase}”.")
        prog(1, f"Found {len(posts)} posts")
        prog(2, "Extracting commenters…")
        comments = []
        for p in posts:
            prog(2, f"Comments for {p.url}")
            comments.extend(provider.fetch_comments(p))
    elif mode == "urls":
        provider = ApifyProvider(s, progress=lambda m: prog(2, m))
        if not post_urls:
            raise ProviderError("Supplied-URL mode needs at least one post URL.")
        prog(1, f"Using {len(post_urls)} user-supplied post URLs")
        posts, comments = provider.from_urls(post_urls[:n_posts])
    elif mode == "upload":
        if not upload:
            raise ProviderError("Upload mode needs a JSON/CSV file.")
        provider = ManualProvider(upload[0], upload[1])
        posts, comments = provider.fetch(phrase, n_posts)
        prog(1, f"Loaded {len(posts)} posts from {upload[1]}")
    elif mode == "test":
        provider = TestDatasetProvider()
        posts, comments = provider.fetch(phrase, n_posts)
        prog(1, f"Loaded {len(posts)} posts from SYNTHETIC test dataset")
    elif mode == "replay":
        if not source_run_id:
            raise ProviderError("Replay mode requires source_run_id.")
        provider = ReplayProvider(s.output_dir, source_run_id)
        posts, comments = provider.fetch(phrase, n_posts)
        if not phrase or phrase == "K12 B2B Sales":
            phrase = provider.meta.get("phrase") or phrase
        n_posts = len(posts)
        prog(1, f"Replayed {len(posts)} posts from saved run {source_run_id} ({provider.meta.get('snapshot_type')}, $0 Apify spend)")
    else:
        raise ProviderError(f"Unknown mode {mode}")

    # raw fingerprints (before any transformation) for the audit manifest
    raw_posts = [p.model_dump() for p in posts]
    raw_comments = [c.model_dump() for c in comments]

    for p in posts:  # phrase relevance for sources where the provider did not compute it
        if p.phrase_coverage is None and p.snippet:
            p.phrase_coverage = phrase_coverage(phrase, p.snippet)

    if len(posts) < n_posts:
        warnings.append(f"Only {len(posts)} posts were available (requested {n_posts}).")

    # ---- privacy layer: PII redaction + suppression list ----
    pii = {"emails": 0, "phones": 0}
    for c in comments:
        for field in ("comment_text", "commenter_headline"):
            red, cnt = privacy.redact(getattr(c, field))
            setattr(c, field, red)
            pii["emails"] += cnt["emails"]
            pii["phones"] += cnt["phones"]
    for p in posts:
        p.snippet, cnt = privacy.redact(p.snippet)
        pii["emails"] += cnt["emails"]
        pii["phones"] += cnt["phones"]
    suppressed_set = privacy.load_suppression()
    before = len(comments)
    comments = [c for c in comments if not privacy.is_suppressed(c.commenter_profile_url, c.commenter_name, suppressed_set)]
    suppressed_n = before - len(comments)

    exclude = {p.author_profile_url for p in posts if p.author_profile_url} if exclude_authors else set()
    commenters = dedupe_commenters(comments, exclude)
    for p in posts:  # completeness check
        got = sum(1 for c in comments if c.post_id == p.post_id)
        if p.comments_count and got < p.comments_count:
            warnings.append(f"Post {p.post_id}: provider returned {got} of {p.comments_count} reported comments.")
    prog(2, f"{len(comments)} comments → {len(commenters)} unique commenters"
            + (f" ({suppressed_n} suppressed by opt-out list)" if suppressed_n else ""))

    # Stage 4/5 - AI analysis + ranking (guardrails inside)
    prog(3, f"Analysing {len(commenters)} commenters (injection screen → rules + embeddings + LLM → grounding check)…")
    commenters, methods, guardrails = analyse_and_rank(commenters, phrase, s)
    prog(4, f"Ranked by relevance score · {guardrails['needs_review']} flagged for human review")

    result = RunResult(
        run_id=datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6],
        phrase=phrase,
        mode=mode,
        data_source=provider.name,
        is_test_data=provider.is_test_data,
        created_at=datetime.now(timezone.utc).isoformat(),
        posts=posts,
        commenters=commenters,
        total_comments=len(comments),
        methods=methods,
        warnings=warnings,
    )

    # Stage 6 - quality gates, export, audit seal
    prog(5, "Running quality gates…")
    usage = budget.report()
    gates = run_gates(
        phrase=phrase, mode=mode, n_posts=n_posts, posts=posts, comments=comments, commenters=commenters,
        methods=methods, guardrails=guardrails, usage=usage, posted_limit=s.apify_posted_limit,
        is_test_data=provider.is_test_data,
    )
    timings = timer.done()
    result.trust = {
        "quality": gates,
        "guardrails": guardrails,
        "privacy": {
            "pii_redacted": pii,
            "suppressed_commenters": suppressed_n,
            "suppression_list_size": len(suppressed_set),
            "post_authors_excluded": len(exclude),
            "retention_days": privacy.retention_days(),
            "expired_runs_purged": purged,
            "fields_stored": ["name", "public profile URL", "headline", "comment text (PII-redacted)", "posts commented on"],
        },
        "usage": usage,
        "stage_timings_sec": timings,
    }
    manifest = build_manifest(
        result=result, settings=s, stage_timings=timings, raw_posts=raw_posts, raw_comments=raw_comments,
        replayed_from=source_run_id if mode == "replay" else None,
    )
    paths = export_run(result, s.output_dir)
    from pathlib import Path

    run_dir = Path(paths["dir"])
    save_snapshot(
        run_dir,
        run_id=result.run_id,
        phrase=result.phrase,
        mode=result.mode,
        data_source=result.data_source,
        is_test_data=result.is_test_data,
        raw_posts=raw_posts,
        raw_comments=raw_comments,
        replayed_from=source_run_id if mode == "replay" else None,
    )
    sealed = seal_manifest(run_dir, manifest)
    result.trust["integrity"] = {"manifest_sha256": sealed["manifest_sha256"], "files_sha256": sealed["files_sha256"]}
    if mode == "replay":
        result.trust["replayed_from"] = source_run_id
    prog(5, f"Quality: {gates['overall'].upper()} ({gates['counts']}) · exported, snapshotted & sealed → {paths['dir']}")
    return result
