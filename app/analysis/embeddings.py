"""Semantic similarity of each commenter to EDXSO target personas.

Primary: Gemini embeddings (gemini-embedding-001).
Fallback (no API key / API error): local TF-IDF (word + char n-grams) vector space, labelled as such.

Score = sigmoid(k * (max_sim(positive personas) - max_sim(negative personas)))
so a profile must be closer to a target persona than to a non-target persona to score high.
"""
from __future__ import annotations

import logging
from typing import List, Tuple

import numpy as np

from .gemini import Gemini

log = logging.getLogger(__name__)

POSITIVE_PERSONAS = {
    "School / education consultant or advisor": "Education consultant or school advisor who advises school principals, owners and management on academics, quality, accreditation, admissions and growth.",
    "Former principal / school director / owner / trustee": "Former school principal or head of school, school director, school owner, chairperson or trustee of an education trust running K-12 schools.",
    "Education entrepreneur / school network professional": "Education entrepreneur or edupreneur running a school chain, preschool network, K-12 group or education company that operates multiple campuses.",
    "Works with multiple schools": "Professional who works with many schools - school partnerships manager, K12 sales or account leader, trainer or vendor serving dozens of schools across a region.",
    "Connected to school decision-makers": "Person with strong relationships with school decision-makers such as principals, trustees, school owners and academic directors; school leadership coach or mentor.",
}
NEGATIVE_PERSONAS = {
    "Unrelated industry professional": "Software engineer, finance or HR professional working in a non-education industry with no connection to schools.",
    "Student / job seeker": "College student, fresher or job seeker looking for internships or open to work.",
    "Generic marketer / freelancer": "Freelancer or digital marketer offering generic services unrelated to schools.",
    "Classroom teacher (not a decision-maker)": "Individual classroom teacher focused on teaching one subject, not involved in school management decisions.",
}


def _cos(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = a / (np.linalg.norm(a, axis=1, keepdims=True) + 1e-9)
    b = b / (np.linalg.norm(b, axis=1, keepdims=True) + 1e-9)
    return a @ b.T


class PersonaEmbedder:
    def __init__(self, gemini: Gemini | None):
        self.gemini = gemini
        self.method = ""

    def _vectors(self, texts: List[str]) -> Tuple[np.ndarray, float]:
        if self.gemini:
            try:
                v = np.array(self.gemini.embed(texts), dtype=np.float32)
                self.method = f"gemini:{self.gemini.embed_model}"
                return v, 25.0
            except Exception as e:  # noqa: BLE001
                log.warning("Gemini embeddings failed, falling back to TF-IDF: %s", e)
        from sklearn.feature_extraction.text import TfidfVectorizer
        from scipy.sparse import hstack

        w = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, stop_words="english").fit(texts)
        c = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True).fit(texts)
        m = hstack([w.transform(texts), c.transform(texts)]).toarray().astype(np.float32)
        self.method = "local:tfidf-word+char (fallback)"
        return m, 8.0

    def score(self, profiles: List[str]) -> List[Tuple[float, str]]:
        """Return (score 0-1, closest positive persona) per profile."""
        if not profiles:
            return []
        pos_l, pos_t = zip(*POSITIVE_PERSONAS.items())
        neg_t = list(NEGATIVE_PERSONAS.values())
        all_t = list(pos_t) + neg_t + profiles
        vecs, k = self._vectors(all_t)
        P, N, X = vecs[: len(pos_t)], vecs[len(pos_t) : len(pos_t) + len(neg_t)], vecs[len(pos_t) + len(neg_t) :]
        sp, sn = _cos(X, P), _cos(X, N)
        out = []
        for i in range(len(profiles)):
            margin = float(sp[i].max() - sn[i].max())
            s = 1 / (1 + np.exp(-k * margin))
            out.append((round(float(s), 3), pos_l[int(sp[i].argmax())]))
        return out
