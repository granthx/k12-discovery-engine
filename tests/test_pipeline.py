"""Core pipeline, post selection, deduplication, manual verification, and frontend tests."""
from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.api import app
from app.models import Comment, Post
from app.pipeline import dedupe_commenters
from app.providers.apify import select_posts
from app.trust.quality import phrase_coverage
from app.verify import verify


class TestPipelineCore(unittest.TestCase):
    def test_deduplication_and_traceability(self):
        comments = [
            Comment(post_id="p1", post_url="https://www.linkedin.com/posts/p1", commenter_name="Alice",
                    commenter_profile_url="https://www.linkedin.com/in/alice", commenter_headline="Former Principal", comment_text="Great"),
            Comment(post_id="p2", post_url="https://www.linkedin.com/posts/p2", commenter_name="Alice",
                    commenter_profile_url="https://www.linkedin.com/in/alice", commenter_headline="", comment_text="Agreed"),
        ]
        people = dedupe_commenters(comments)
        self.assertEqual(len(people), 1)
        self.assertEqual(people[0].commented_on_post_ids, ["p1", "p2"])
        self.assertEqual(people[0].headline, "Former Principal")

    def test_manual_verification_name_and_url_matching(self):
        run = {
            "run_id": "r1", "phrase": "K12 B2B Sales", "data_source": "apify",
            "posts": [{"post_id": "7536904901956784129", "url": "https://www.linkedin.com/posts/demo-activity-7536904901956784129-aa"}],
            "commenters": [
                {"name": "Fernanda Lavínia", "profile_url": "https://www.linkedin.com/in/fernanda", "commented_on_post_ids": ["7536904901956784129"]},
                {"name": "Lynne Williams, M.Ed.", "profile_url": "https://www.linkedin.com/in/lynne", "commented_on_post_ids": ["7536904901956784129"]},
            ],
        }
        manual = [
            {"post_url": "https://www.linkedin.com/posts/demo-activity-7536904901956784129-aa", "commenter_name": "Fernanda Lavinia"},
            {"post_url": "https://www.linkedin.com/posts/demo-activity-7536904901956784129-aa", "commenter_name": "Lynne Williams"},
        ]
        rep = verify(manual, run)
        self.assertEqual(rep["summary"]["matched_total"], 2)
        self.assertEqual(rep["summary"]["recall"], 1.0)
        self.assertEqual(rep["summary"]["precision"], 1.0)

    def test_phrase_matching_unicode_and_hashtags(self):
        self.assertGreaterEqual(
            phrase_coverage("K12 B2B Sales", "\U0001d401\U0001d7d0\U0001d401 \U0001d412\U0001d41a\U0001d425\U0001d41e\U0001d42c for K-12 schools"),
            1.0,
        )
        self.assertEqual(phrase_coverage("K12 B2B Sales", "Hiring now #K12 #B2BSales"), 1.0)
        self.assertLess(phrase_coverage("K12 B2B Sales", "My marketing career journey"), 0.34)

    def test_post_selection_prefers_strong_matches(self):
        def mk(i, date, cov, cc):
            return Post(post_id=str(i), url=f"https://www.linkedin.com/posts/x-activity-{i}", posted_at=date,
                        phrase_coverage=cov, comments_count=cc)

        pool = [
            mk(1, "2026-12-10", 0.33, 6),
            mk(2, "2026-12-09", 1.00, 4),
            mk(3, "2026-12-08", 0.67, 2),
            mk(4, "2026-12-07", 1.00, 0),
            mk(5, "2026-12-06", 0.33, 9),
            mk(6, "2026-12-05", 1.00, 3),
        ]
        chosen = select_posts(pool, 3)
        self.assertEqual([p.post_id for p in chosen], ["2", "3", "6"])
        chosen5 = select_posts(pool, 5)
        self.assertEqual({p.post_id for p in chosen5}, {"2", "3", "6", "4", "1"})

    def test_frontend_assets_served(self):
        client = TestClient(app)
        for path in ("/", "/styles.css", "/app.js"):
            res = client.get(path)
            self.assertEqual(res.status_code, 200, path)


if __name__ == "__main__":
    unittest.main()
