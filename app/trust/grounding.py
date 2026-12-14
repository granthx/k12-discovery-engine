"""Hallucination guard: every factual claim the LLM returns must be supported by source text.

Source = commenter headline + their comment text (the only evidence we send the model).
  * current_role / organisation / location: >= 60% of significant tokens must appear in source,
    otherwise the claim is dropped and the deterministic headline parse is kept.
  * indicators: kept only if at least one significant token (or its stem) appears in source,
    or it is a recognised synonym of something in source (e.g. "ex-principal" -> "former principal").
Every dropped claim is recorded so the UI / audit can show it.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Tuple

STOP = {
    "the", "and", "for", "with", "of", "at", "in", "on", "a", "an", "to", "or", "by", "from", "as",
    "is", "who", "works", "working", "worked", "role", "person", "professional", "experience", "signal",
    "background", "based", "likely", "possibly", "multiple", "school", "schools", "education", "k12", "k-12",
}
SYNONYMS = {
    "former": {"ex", "former", "previously", "retired", "past"},
    "principal": {"principal", "headmaster", "headmistress", "head"},
    "owner": {"owner", "founder", "proprietor", "promoter"},
    "trustee": {"trustee", "trust", "board", "chairman", "chairperson", "chair"},
    "consultant": {"consultant", "consulting", "advisor", "adviser", "advisory"},
    "entrepreneur": {"entrepreneur", "edupreneur", "founder", "cofounder"},
    "network": {"network", "chain", "group", "campuses", "schools"},
    "partnerships": {"partnership", "partnerships", "alliances"},
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9+ ]", " ", s)


def _tokens(s: str) -> List[str]:
    return [t for t in _norm(s).split() if len(t) >= 3 and t not in STOP]


def _stem(t: str) -> str:
    for suf in ("ships", "ship", "ing", "ers", "er", "es", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            return t[: -len(suf)]
    return t


def _supported(tok: str, src_tokens: set, src_stems: set) -> bool:
    if tok in src_tokens or _stem(tok) in src_stems:
        return True
    for group in SYNONYMS.values():
        if tok in group and group & src_tokens:
            return True
    return False


def coverage(claim: str, source: str) -> float:
    toks = _tokens(claim)
    if not toks:
        return 1.0
    src = set(_norm(source).split())
    stems = {_stem(t) for t in src}
    return sum(_supported(t, src, stems) for t in toks) / len(toks)


def check_claims(llm_row: Dict, source: str, field_threshold: float = 0.6) -> Tuple[Dict, List[str]]:
    """Return (cleaned row, list of dropped-claim notes)."""
    row = dict(llm_row)
    dropped: List[str] = []
    for k in ("current_role", "organisation", "location"):
        v = (row.get(k) or "").strip()
        if v and coverage(v, source) < field_threshold:
            dropped.append(f"{k}: “{v}” not found in source")
            row[k] = ""
    kept = []
    for ind in row.get("indicators") or []:
        if not ind:
            continue
        if coverage(ind, source) > 0:
            kept.append(ind)
        else:
            dropped.append(f"indicator: “{ind}” not supported by source")
    row["indicators"] = kept
    return row, dropped
