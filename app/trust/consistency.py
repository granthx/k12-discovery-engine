"""Cross-model consistency: flag people where the LLM and the embedding model strongly disagree.

Large disagreement means one signal is likely wrong (LLM misread, injection that slipped past
patterns, or a profile too sparse to judge) -> mark for human review rather than trust blindly.
"""
from __future__ import annotations

from typing import Optional

DISAGREEMENT_THRESHOLD = 0.45  # on 0-1 scale
SPARSE_PROFILE_CHARS = 25


def disagreement(llm_score: Optional[float], emb_score: float) -> Optional[float]:
    if llm_score is None:
        return None
    return round(abs(llm_score - emb_score), 3)


def review_reasons(llm_score: Optional[float], emb_score: float, headline: str, comments: list) -> list:
    reasons = []
    d = disagreement(llm_score, emb_score)
    if d is not None and d >= DISAGREEMENT_THRESHOLD:
        reasons.append(f"LLM ({llm_score:.2f}) and embedding ({emb_score:.2f}) disagree by {d:.2f}")
    text = (headline or "") + " ".join(comments or [])
    if len(text.strip().strip("-")) < SPARSE_PROFILE_CHARS:
        reasons.append("sparse profile: too little public text to judge reliably")
    return reasons
