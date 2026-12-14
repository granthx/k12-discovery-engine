"""IR ranking metrics (no external dependencies beyond stdlib + numpy)."""
from __future__ import annotations

import math
from typing import Dict, List


def dcg_at_k(rels: List[int], k: int) -> float:
    return sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(rels[:k]))


def ndcg_at_k(rels: List[int], k: int) -> float:
    ideal = dcg_at_k(sorted(rels, reverse=True), k)
    return round(dcg_at_k(rels, k) / ideal, 4) if ideal > 0 else 0.0


def precision_at_k(rels: List[int], k: int, positive_min: int = 2) -> float:
    top = rels[:k]
    if not top:
        return 0.0
    return round(sum(1 for r in top if r >= positive_min) / len(top), 4)


def recall_at_k(rels: List[int], k: int, positive_min: int = 2) -> float:
    total_pos = sum(1 for r in rels if r >= positive_min)
    if not total_pos:
        return 0.0
    return round(sum(1 for r in rels[:k] if r >= positive_min) / total_pos, 4)


def mrr(rels: List[int], positive_min: int = 2) -> float:
    for i, r in enumerate(rels, 1):
        if r >= positive_min:
            return round(1.0 / i, 4)
    return 0.0


def average_precision(rels: List[int], positive_min: int = 2) -> float:
    hits, acc = 0, 0.0
    for i, r in enumerate(rels, 1):
        if r >= positive_min:
            hits += 1
            acc += hits / i
    return round(acc / hits, 4) if hits else 0.0


def _avg_ranks(vals: List[float]) -> List[float]:
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(vals):
        j = i
        while j + 1 < len(vals) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for t in range(i, j + 1):
            ranks[order[t]] = avg
        i = j + 1
    return ranks


def spearman(scores: List[float], rels: List[int]) -> float:
    n = len(scores)
    if n < 2:
        return 0.0
    rx, ry = _avg_ranks(scores), _avg_ranks([float(r) for r in rels])
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return round(num / den, 4) if den > 0 else 0.0


def evaluate_ranking(ordered_scores: List[float], ordered_rels: List[int]) -> Dict[str, float]:
    """ordered_scores & ordered_rels must already be sorted descending by predicted score."""
    return {
        "ndcg_5": ndcg_at_k(ordered_rels, 5),
        "ndcg_10": ndcg_at_k(ordered_rels, 10),
        "p_at_5": precision_at_k(ordered_rels, 5, positive_min=2),
        "p_at_10": precision_at_k(ordered_rels, 10, positive_min=2),
        "p_at_10_lenient": precision_at_k(ordered_rels, 10, positive_min=1),
        "recall_10": recall_at_k(ordered_rels, 10, positive_min=2),
        "mrr": mrr(ordered_rels, positive_min=2),
        "map": average_precision(ordered_rels, positive_min=2),
        "spearman": spearman(ordered_scores, ordered_rels),
    }
