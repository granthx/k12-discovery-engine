"""Apify provider - licensed third-party data access.

Stage 2 (Post Discovery):    actor `harvestapi~linkedin-post-search`   (phrase -> recent posts, sorted by date)
Stage 3 (Commenter Extract): actor `harvestapi~linkedin-post-comments` (post URL -> comments)

We call the official Apify REST API (`run-sync-get-dataset-items`). We never log in to
LinkedIn, never handle LinkedIn cookies, and never bypass CAPTCHA / rate limits ourselves;
access, compliance and rate-limiting are the provider's responsibility under its terms.
Actor IDs are configurable via .env so another compliant actor/provider can be swapped in.
"""
from __future__ import annotations

import logging
from typing import Callable, List, Optional, Tuple

import httpx

from ..config import Settings
from ..models import Comment, Post
from ..trust.quality import phrase_coverage
from .base import DataProvider, ProviderError, dig, normalise_profile_url, post_id_from_url, snippet, to_iso

log = logging.getLogger(__name__)
API = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"


def select_posts(posts: List[Post], n: int, min_coverage: float = 0.67) -> List[Post]:
    """Pick n posts from the over-fetched pool, in priority tiers:

      1. strong phrase match (coverage >= min_coverage) AND has comments
      2. strong phrase match, no comments reported
      3. weaker match with comments (ordered by coverage)
      4. anything else
    Within a tier, most recent first. Final list is returned newest-first.
    """
    def tier(p: Post) -> int:
        strong = (p.phrase_coverage or 0) >= min_coverage
        has_c = (p.comments_count or 0) > 0
        return 0 if strong and has_c else 1 if strong else 2 if has_c else 3

    # two stable sorts: newest first, then by tier (weaker tiers ordered by coverage)
    by_date = sorted(posts, key=lambda p: p.posted_at or "", reverse=True)
    ranked = sorted(by_date, key=lambda p: (tier(p), -(p.phrase_coverage or 0) if tier(p) >= 2 else 0))
    chosen = ranked[:n]
    chosen.sort(key=lambda p: p.posted_at or "", reverse=True)
    return chosen


class ApifyProvider(DataProvider):
    name = "apify"

    def __init__(self, settings: Settings, progress: Optional[Callable[[str], None]] = None):
        if not settings.apify_token:
            raise ProviderError("APIFY_TOKEN is not set. Add it to .env or use the test dataset / manual upload.")
        self.s = settings
        self.progress = progress or (lambda msg: None)
        self.last_raw_posts: list = []
        self.last_raw_comments: dict = {}

    # ------------------------------------------------------------------ http
    def _run_actor(self, actor: str, payload: dict, timeout: float = 300) -> list:
        from ..trust import budget

        b = budget.current()
        if b:
            b.charge_apify_run(actor)  # cost guardrail: checked before the paid call
        url = API.format(actor=actor)
        try:
            # token in Authorization header, never in the query string (keeps it out of logs)
            r = httpx.post(url, headers={"Authorization": f"Bearer {self.s.apify_token}"}, json=payload, timeout=timeout)
        except httpx.HTTPError as e:
            raise ProviderError(f"Apify request failed: {type(e).__name__}") from e
        if r.status_code >= 400:
            raise ProviderError(f"Apify actor {actor} returned {r.status_code}: {r.text[:400]}")
        data = r.json()
        if isinstance(data, dict):  # some actors wrap items
            data = data.get("items", [data])
        data = data or []
        if b:
            b.add_apify_items(len(data))
        return data

    # ------------------------------------------------------------- stage 2
    def search_posts(self, phrase: str, n_posts: int = 5) -> List[Post]:
        self.progress(f"Searching LinkedIn posts for “{phrase}” via Apify…")
        payload = {
            "searchQueries": [phrase],
            "maxPosts": max(n_posts * 4, 20),  # over-fetch a pool, then select the best-matching recent posts
            "sortBy": "date",
            "postedLimit": self.s.apify_posted_limit,
        }
        items = self._run_actor(self.s.apify_post_search_actor, payload)
        self.last_raw_posts = items
        posts: List[Post] = []
        seen = set()
        for it in items:
            url = dig(it, "linkedinUrl", "url", "postUrl", "shareUrl")
            if not url or url in seen:
                continue
            seen.add(url)
            text = dig(it, "content", "text", "commentary", "postText")
            cc = dig(it, "engagement.comments", "engagement.commentsCount", "commentsCount", "numComments", default=None)
            posts.append(
                Post(
                    post_id=str(dig(it, "id", "postId", "urn", default="")) or post_id_from_url(url),
                    url=url,
                    author_name=dig(it, "author.name", "authorName", "author.fullName"),
                    author_profile_url=normalise_profile_url(
                        dig(it, "author.linkedinUrl", "author.profileUrl", "author.url", "authorProfileUrl")
                    ),
                    author_headline=dig(it, "author.info", "author.headline", "author.position", "authorHeadline"),
                    posted_at=to_iso(dig(it, "postedAt", "postedDate", "createdAt", "timestamp", default=None)),
                    snippet=snippet(text),
                    comments_count=int(cc) if isinstance(cc, (int, float, str)) and str(cc).isdigit() else None,
                    source="apify",
                    phrase_coverage=phrase_coverage(phrase, text or ""),
                )
            )
        chosen = select_posts(posts, n_posts, self.s.phrase_min_coverage)
        strong = sum(1 for p in chosen if (p.phrase_coverage or 0) >= self.s.phrase_min_coverage)
        self.progress(f"Selected {len(chosen)} of {len(posts)} candidates · {strong} strong phrase matches")
        return chosen

    # ------------------------------------------------------------- stage 3
    def fetch_comments(self, post: Post) -> List[Comment]:
        self.progress(f"Fetching comments for post {post.post_id}…")
        payload = {
            "posts": [post.url],
            "postUrls": [post.url],  # tolerate either input field name
            "maxItems": self.s.apify_max_comments or 1000,
            "includeReplies": True,
        }
        items = self._run_actor(self.s.apify_comments_actor, payload)
        self.last_raw_comments[post.post_id] = items
        out: List[Comment] = []

        def _extract_one(it: dict) -> Optional[Comment]:
            prof = dig(it, "actor.linkedinUrl", "actor.url", "author.linkedinUrl", "author.profileUrl",
                       "author.url", "profileUrl", "commenterUrl")
            name = dig(it, "actor.name", "author.name", "authorName", "commenterName")
            if not name:
                return None
            return Comment(
                post_id=post.post_id,
                post_url=post.url,
                commenter_name=name,
                commenter_profile_url=normalise_profile_url(prof) if prof else "",
                commenter_headline=dig(it, "actor.position", "actor.headline", "author.position", "author.headline", "headline"),
                comment_text=dig(it, "commentary", "text", "comment", "content"),
                commented_at=to_iso(dig(it, "createdAt", "postedAt", "timestamp", default=None)),
            )

        for it in items:
            c = _extract_one(it)
            if c:
                out.append(c)
            # include nested replies if the actor nests them under any common key
            for rkey in ("replies", "nestedComments", "subComments"):
                for rep in it.get(rkey, []) or []:
                    if isinstance(rep, dict):
                        rc = _extract_one(rep)
                        if rc:
                            out.append(rc)
        return out

    # ------------------------------------------------------------ public
    def fetch(self, phrase: str, n_posts: int = 5) -> Tuple[List[Post], List[Comment]]:
        posts = self.search_posts(phrase, n_posts)
        if not posts:
            raise ProviderError(f"No posts found for “{phrase}”. Try a wider APIFY_POSTED_LIMIT.")
        return posts, self.comments_for(posts)

    def comments_for(self, posts: List[Post]) -> List[Comment]:
        comments: List[Comment] = []
        for p in posts:
            comments.extend(self.fetch_comments(p))
        return comments

    def from_urls(self, urls: List[str]) -> Tuple[List[Post], List[Comment]]:
        """Supplied-URL mode: the user provides post URLs; Apify fetches only the comments."""
        posts = [Post(post_id=post_id_from_url(u), url=u.strip(), source="manual_url") for u in urls if u.strip()]
        comments = self.comments_for(posts)
        # back-fill basic metadata where the comment items don't provide it
        for p in posts:
            n = sum(1 for c in comments if c.post_id == p.post_id)
            p.comments_count = n
        return posts, comments
