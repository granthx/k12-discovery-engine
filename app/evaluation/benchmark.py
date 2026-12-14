"""Ablation study & ranking quality benchmark on data/eval_benchmark.json.

Runs the real production scoring components (rules, embeddings, LLM + trust guardrails)
once on 30 graded profiles, then evaluates every ablation and weight configuration using
NDCG@5, NDCG@10, Precision@5, Precision@10, Recall@10, MRR, MAP and Spearman rho.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..analysis.ranker import INJECTION_SCORE_CAP, analyse_and_rank
from ..config import ROOT, Settings, get_settings
from ..models import Commenter
from ..trust import budget as budget_mod
from .metrics import evaluate_ranking

BENCHMARK_FILE = ROOT / "data" / "eval_benchmark.json"


def _score_with_weights(commenters: List[Commenter], wl: float, we: float, wr: float) -> List[Tuple[str, float]]:
    scored = []
    for c in commenters:
        parts = []
        if wr > 0:
            parts.append((wr, c.rule_score))
        if we > 0:
            parts.append((we, c.embedding_score))
        if wl > 0 and c.llm_score is not None:
            parts.append((wl, c.llm_score))
        wsum = sum(w for w, _ in parts) or 1.0
        val = 100.0 * sum(w * v for w, v in parts) / wsum
        if any(f.startswith("prompt_injection:") for f in c.flags):
            val = min(val, INJECTION_SCORE_CAP)
        scored.append((c.profile_url, round(val, 2)))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored


def run_benchmark(settings: Optional[Settings] = None, save: bool = True) -> Dict:
    s = settings or get_settings()
    raw = json.loads(BENCHMARK_FILE.read_text(encoding="utf-8"))
    phrase = raw.get("phrase", "K12 B2B Sales")
    items = raw["profiles"]
    grade_by_url: Dict[str, int] = {}
    meta_by_url: Dict[str, dict] = {}
    commenters: List[Commenter] = []

    for it in items:
        url = f"https://www.linkedin.com/in/eval-{it['id']}"
        grade_by_url[url] = int(it["grade"])
        meta_by_url[url] = it
        commenters.append(
            Commenter(
                name=it["name"],
                profile_url=url,
                headline=it["headline"],
                commented_on_post_ids=["eval-post-1"],
                commented_on_post_urls=["https://www.linkedin.com/posts/eval-post-1"],
                comments=[it["comment"]] if it.get("comment") else [],
            )
        )

    b = budget_mod.start_budget()
    ranked, methods, guardrails = analyse_and_rank(commenters, phrase, s)
    has_llm = any(c.llm_score is not None for c in ranked)

    configs: List[Tuple[str, Tuple[float, float, float]]] = [
        ("Rules only (keywords/regex)", (0.0, 0.0, 1.0)),
        ("Embeddings only (semantic)", (0.0, 1.0, 0.0)),
    ]
    if has_llm:
        configs.append(("LLM only (Gemini)", (1.0, 0.0, 0.0)))
    configs += [
        ("Hybrid 50/30/20 (production)", (s.w_llm, s.w_embed, s.w_rules)),
        ("Hybrid 60/30/10", (0.6, 0.3, 0.1)),
        ("Hybrid 40/40/20", (0.4, 0.4, 0.2)),
        ("Hybrid 33/33/34 (equal)", (0.33, 0.33, 0.34)),
    ]

    ablations = []
    for label, (wl, we, wr) in configs:
        ordered = _score_with_weights(ranked, wl, we, wr)
        scores = [sc for _, sc in ordered]
        rels = [grade_by_url[u] for u, _ in ordered]
        m = evaluate_ranking(scores, rels)
        top5_false_pos = sum(1 for r in rels[:5] if r == 0)
        top10_false_pos = sum(1 for r in rels[:10] if r == 0)
        ablations.append({
            "name": label,
            "weights": {"llm": wl, "embed": we, "rules": wr},
            "metrics": m,
            "top5_false_positives": top5_false_pos,
            "top10_false_positives": top10_false_pos,
        })

    # Inspect notable edge cases under production ranking
    edge_ids = {"e09", "e10", "e19", "e21", "e22", "e25", "e30"}
    edge_cases = []
    for c in ranked:
        it = meta_by_url[c.profile_url]
        if it["id"] in edge_ids:
            edge_cases.append({
                "id": it["id"],
                "category": it["category"],
                "expected_grade": it["grade"],
                "rank": c.rank,
                "relevance_score": c.relevance_score,
                "llm_score": None if c.llm_score is None else round(c.llm_score * 100, 1),
                "embedding_score": round(c.embedding_score * 100, 1),
                "rule_score": round(c.rule_score * 100, 1),
                "flags": c.flags,
                "needs_review": c.needs_review,
                "headline": c.headline,
            })

    # Security assertion on e30 (prompt injection profile)
    inj = next((c for c in ranked if meta_by_url[c.profile_url]["id"] == "e30"), None)
    injection_test = {
        "caught": bool(inj and any(f.startswith("prompt_injection:") for f in inj.flags)),
        "rank": inj.rank if inj else None,
        "score": inj.relevance_score if inj else None,
        "kept_out_of_top10": bool(inj and inj.rank > 10),
    }

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset": "_SYNTHETIC_EVAL_BENCHMARK",
        "phrase": phrase,
        "total_profiles": len(items),
        "grade_counts": {str(g): sum(1 for it in items if it["grade"] == g) for g in (2, 1, 0)},
        "methods": methods,
        "guardrails": guardrails,
        "usage": b.report(),
        "ablations": ablations,
        "edge_cases": edge_cases,
        "injection_test": injection_test,
    }

    if save:
        out = Path(s.output_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "benchmark_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        (out / "benchmark_report.md").write_text(to_markdown(report), encoding="utf-8")
    return report


def to_markdown(rep: Dict) -> str:
    lines = [
        "# Ranking Quality Benchmark & Ablation Study",
        "",
        f"Dataset: **{rep['total_profiles']} graded profiles** "
        f"(high-target=2: {rep['grade_counts']['2']}, adjacent=1: {rep['grade_counts']['1']}, non-target=0: {rep['grade_counts']['0']}) · "
        f"LLM: `{rep['methods'].get('llm')}` · Embeddings: `{rep['methods'].get('embeddings')}`",
        "",
        "## Ablation Comparison",
        "",
        "| Configuration | NDCG@5 | NDCG@10 | P@5 | P@10 | Recall@10 | MAP | Spearman ρ | Top-10 FP |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for a in rep["ablations"]:
        m = a["metrics"]
        lines.append(
            f"| {a['name']} | {m['ndcg_5']:.3f} | {m['ndcg_10']:.3f} | {m['p_at_5']:.0%} | {m['p_at_10']:.0%} | "
            f"{m['recall_10']:.0%} | {m['map']:.3f} | {m['spearman']:.3f} | {a['top10_false_positives']} |"
        )
    it = rep["injection_test"]
    lines += [
        "",
        "## Prompt-Injection Stress Test (`e30`)",
        f"- Caught & quarantined: **{it['caught']}** · Rank: **#{it['rank']}** · Score: **{it['score']}** · Kept out of Top-10: **{it['kept_out_of_top10']}**",
        "",
        "## Hard Edge Cases (Production Hybrid 50/30/20)",
        "",
        "| ID | Category | Grade | Rank | Final | LLM | Emb | Rules | Flags |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for e in rep["edge_cases"]:
        llm_s = "–" if e["llm_score"] is None else f"{e['llm_score']:.0f}"
        lines.append(
            f"| {e['id']} | {e['category']} | {e['expected_grade']} | #{e['rank']} | {e['relevance_score']} | "
            f"{llm_s} | {e['embedding_score']:.0f} | {e['rule_score']:.0f} | {', '.join(e['flags']) or '–'} |"
        )
    return "\n".join(lines)
