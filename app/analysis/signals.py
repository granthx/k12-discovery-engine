"""Explainable school-ecosystem indicators + light headline parsing.

These signals are ONE of three ranking components (weight W_RULES). They make the output
explainable ("Former principal", "Works with multiple schools"), while semantic matching is
done by embeddings and the LLM, so ranking never depends on exact keywords alone.
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

# indicator label -> (regex, weight 0-1)
INDICATORS: Dict[str, Tuple[str, float]] = {
    "Former principal / head of school": (r"\b(ex[- ]?|former\s+)(principal|head\s*(of\s*)?school|headmaster|headmistress|vice[- ]principal)\b", 1.0),
    "Principal / head of school": (r"\b(principal|head\s*of\s*school|headmaster|headmistress)\b", 0.85),
    "School owner / trustee / chair": (r"\b(trustee|owner|chair(man|person|woman)?|managing\s+trustee|correspondent|board\s+member)\b", 0.95),
    "School director / academic leadership": (r"\b(director|dean|academic\s+head|head\s*-?\s*academics|superintendent)\b", 0.8),
    "Education consultant / advisor": (r"\b(consultant|advisor|adviser|advisory|coach|mentor)\b", 0.8),
    "Education entrepreneur": (r"\b(edupreneur|edu[- ]?entrepreneur|founder|co[- ]?founder)\b", 0.7),
    "Works with multiple schools / network": (r"(\d+\+?\s*(schools|campuses|institutions))|\b(school\s+(network|group|chain)s?|chain\s+of\s+schools|across\s+schools|multiple\s+schools)\b", 1.0),
    "School partnerships / K12 sales": (r"\b(school\s+partnerships?|k-?12|edtech\s+sales|institutional\s+sales|school\s+relations)\b", 0.75),
    "Curriculum / accreditation (CBSE, IB, ICSE, Cambridge)": (r"\b(cbse|icse|ib\b|cambridge|igcse|accreditation|curriculum)\b", 0.6),
}

EDU_CONTEXT = re.compile(r"\b(school|schools|k-?12|education|educat\w+|academ\w+|edtech|learning|campus|cbse|icse|preschool)\b", re.I)
NEGATIVE = re.compile(r"\b(student|intern(ship)?s?|looking\s+for|open\s+to\s+work|fresher|aspiring)\b", re.I)
_COMPILED = {k: (re.compile(p, re.I), w) for k, (p, w) in INDICATORS.items()}


def detect_indicators(text: str) -> Tuple[List[str], float]:
    """Return (indicator labels, rule score 0-1)."""
    found = [(label, w) for label, (rx, w) in _COMPILED.items() if rx.search(text or "")]
    # Generic titles (director, founder, consultant) only count fully with education context.
    edu = bool(EDU_CONTEXT.search(text or ""))
    labels, weights = [], []
    for label, w in found:
        if not edu and label not in ("Former principal / head of school", "Works with multiple schools / network"):
            w *= 0.35
        labels.append(label)
        weights.append(w)
    if "Former principal / head of school" in labels and "Principal / head of school" in labels:
        i = labels.index("Principal / head of school")
        labels.pop(i), weights.pop(i)
    if not weights:
        score = 0.15 if edu else 0.0
    else:
        top = sorted(weights, reverse=True)
        score = min(1.0, top[0] + 0.15 * sum(top[1:3]))
    if NEGATIVE.search(text or ""):
        score *= 0.4
    return labels, round(score, 3)


_LOC_HINT = re.compile(r"\|\s*([A-Z][a-zA-Z .]+(?:,\s*[A-Z][a-zA-Z .]+)?)\s*$")


def parse_headline(headline: str) -> Dict[str, str]:
    """Best-effort split of 'Role at Org | ... | City' -> role / organisation / location."""
    h = (headline or "").strip()
    if not h:
        return {"current_role": "", "organisation": "", "location": ""}
    first = re.split(r"\s*[|•·]\s*", h)[0]
    role, org = first, ""
    m = re.split(r"\s+(?:at|@)\s+|,\s+(?=[A-Z])", first, maxsplit=1)
    if len(m) == 2:
        role, org = m[0].strip(), m[1].strip()
    loc = ""
    lm = _LOC_HINT.search(h)
    if lm and len(lm.group(1)) <= 30 and not EDU_CONTEXT.search(lm.group(1)):
        loc = lm.group(1).strip()
    return {"current_role": role.strip(" -"), "organisation": org.strip(" -"), "location": loc}
