"""Clearly labelled SYNTHETIC test dataset - for offline demos and tests only.

All people, posts and URLs in data/test_dataset.json are fictional. Profile URLs use the
`synthetic-test-` prefix and the run is flagged `is_test_data=True` in every export.
"""
from __future__ import annotations

import json
from typing import List, Tuple

from ..config import ROOT
from ..models import Comment, Post
from .base import DataProvider

DATASET = ROOT / "data" / "test_dataset.json"


class TestDatasetProvider(DataProvider):
    name = "test_dataset"
    is_test_data = True

    def fetch(self, phrase: str, n_posts: int = 5) -> Tuple[List[Post], List[Comment]]:
        data = json.loads(DATASET.read_text(encoding="utf-8"))
        posts = [Post(**p) for p in data["posts"]][:n_posts]
        ids = {p.post_id for p in posts}
        comments = [Comment(**c) for c in data["comments"] if c["post_id"] in ids]
        return posts, comments
