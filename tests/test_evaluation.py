"""Ranking evaluation metrics, raw snapshot storage, and zero-cost replay tests."""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.api import app
from app.config import Settings
from app.evaluation.metrics import evaluate_ranking
from app.pipeline import run_pipeline
from app.trust.quality import verify_integrity


class TestEvaluationAndReplay(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="edxso_eval_test_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ir_metrics(self):
        m = evaluate_ranking([95, 90, 85, 80, 75, 50, 40, 10, 5, 1], [2, 2, 2, 2, 2, 1, 1, 0, 0, 0])
        self.assertEqual(m["ndcg_5"], 1.0)
        self.assertEqual(m["ndcg_10"], 1.0)
        self.assertEqual(m["p_at_5"], 1.0)
        self.assertEqual(m["mrr"], 1.0)
        self.assertEqual(m["map"], 1.0)
        self.assertGreater(m["spearman"], 0.9)

        bad = evaluate_ranking([95, 90, 85, 80, 75, 50, 40, 10, 5, 1], [0, 0, 0, 0, 0, 1, 1, 2, 2, 2])
        self.assertEqual(bad["p_at_5"], 0.0)
        self.assertLess(bad["spearman"], -0.7)

    def test_snapshot_and_zero_cost_replay(self):
        s = Settings(apify_token="", gemini_api_key="", output_dir=self.tmp)
        r1 = run_pipeline("K12 B2B Sales", mode="test", n_posts=5, settings=s)
        d1 = self.tmp / r1.run_id
        self.assertTrue((d1 / "raw_snapshot.json").exists())
        self.assertEqual(verify_integrity(d1)["status"], "intact")

        r2 = run_pipeline(
            "K12 B2B Sales", mode="replay", source_run_id=r1.run_id,
            weights=(0.0, 0.2, 0.8), settings=s,
        )
        d2 = self.tmp / r2.run_id
        self.assertTrue(r2.is_test_data)
        self.assertTrue(r2.data_source.startswith("replay:"))
        self.assertEqual(r2.trust["replayed_from"], r1.run_id)
        self.assertEqual(r2.trust["usage"]["apify_actor_runs"], 0)
        self.assertEqual(r2.methods["weights"], {"llm": 0.0, "embeddings": 0.2, "rules": 0.8})
        self.assertEqual(verify_integrity(d2)["status"], "intact")
        m2 = json.loads((d2 / "audit_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m2["replayed_from"], r1.run_id)

    def test_evaluation_and_replay_endpoints(self):
        client = TestClient(app)
        res = client.get("/api/evaluation/latest")
        self.assertEqual(res.status_code, 200)
        bad = client.post(
            "/api/runs/replay",
            json={"source_run_id": "20261213-204447-ce0fb6", "w_llm": 0, "w_embed": 0, "w_rules": 0},
        )
        self.assertEqual(bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
