"""Manual / user-exported data provider.

Accepts either:
  * JSON: {"posts": [...Post fields...], "comments": [...Comment fields...]}
  * CSV : one row per comment with columns
          post_url, commenter_name, commenter_profile_url
          [, commenter_headline, comment_text, commented_at, post_author, post_author_url, post_date, post_snippet]
"""
from __future__ import annotations

import csv
import io
import json
from typing import List, Tuple

from ..models import Comment, Post
from .base import DataProvider, ProviderError, normalise_profile_url, post_id_from_url, snippet


class ManualProvider(DataProvider):
    name = "manual_upload"

    def __init__(self, content: bytes | str, filename: str = "upload.json"):
        self.content = content.decode("utf-8-sig") if isinstance(content, bytes) else content
        self.filename = filename.lower()

    def fetch(self, phrase: str = "", n_posts: int = 5) -> Tuple[List[Post], List[Comment]]:
        if self.filename.endswith(".csv"):
            return self._from_csv()
        return self._from_json()

    def _from_json(self):
        try:
            data = json.loads(self.content)
        except json.JSONDecodeError as e:
            raise ProviderError(f"Invalid JSON: {e}") from e
        posts = []
        for p in data.get("posts", []):
            p.setdefault("post_id", post_id_from_url(p.get("url", "")))
            p.setdefault("source", "manual_upload")
            posts.append(Post(**p))
        comments = []
        for c in data.get("comments", []):
            c.setdefault("post_id", post_id_from_url(c.get("post_url", "")))
            c["commenter_profile_url"] = normalise_profile_url(c.get("commenter_profile_url", ""))
            comments.append(Comment(**c))
        if not posts and comments:
            posts = self._posts_from_comments(comments, {})
        return posts, comments

    def _from_csv(self):
        reader = csv.DictReader(io.StringIO(self.content))
        need = {"post_url", "commenter_name"}
        if not reader.fieldnames or not need.issubset({f.strip() for f in reader.fieldnames}):
            raise ProviderError(f"CSV must contain columns: {sorted(need)}")
        comments, meta = [], {}
        for row in reader:
            row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("post_url") or not row.get("commenter_name"):
                continue
            pid = post_id_from_url(row["post_url"])
            meta.setdefault(pid, row)
            comments.append(
                Comment(
                    post_id=pid,
                    post_url=row["post_url"],
                    commenter_name=row["commenter_name"],
                    commenter_profile_url=normalise_profile_url(row.get("commenter_profile_url", "")),
                    commenter_headline=row.get("commenter_headline", ""),
                    comment_text=row.get("comment_text", ""),
                    commented_at=row.get("commented_at", ""),
                )
            )
        return self._posts_from_comments(comments, meta), comments

    @staticmethod
    def _posts_from_comments(comments, meta) -> List[Post]:
        posts, seen = [], set()
        for c in comments:
            if c.post_id in seen:
                continue
            seen.add(c.post_id)
            m = meta.get(c.post_id, {})
            posts.append(
                Post(
                    post_id=c.post_id,
                    url=c.post_url,
                    author_name=m.get("post_author", ""),
                    author_profile_url=normalise_profile_url(m.get("post_author_url", "")),
                    posted_at=m.get("post_date", ""),
                    snippet=snippet(m.get("post_snippet", "")),
                    comments_count=sum(1 for x in comments if x.post_id == c.post_id),
                    source="manual_upload",
                )
            )
        return posts
