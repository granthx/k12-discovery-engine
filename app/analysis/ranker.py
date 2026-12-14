"""Stage 4 + 5: AI analysis and ranking.

final = 100 * (w_llm*LLM + w_embed*EMB + w_rules*RULES) / (sum of active weights)
        + engagement bonus (+3 per additional discovered post commented on, max +6), capped at 100.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from ..config import Settings
from ..models import Commenter
from .embeddings import PersonaEmbedder
from .gemini import Gemini
from .llm import classify
from .signals import detect_indicators, parse_headline
from ..trust.consistency import DISAGREEMENT_THRESHOLD, review_reasons
from ..trust.grounding import check_claims
from ..trust.injection import detect

INJECTION_SCORE_CAP = 30.0


def _profile_text(c: Commenter) -> str:
    comments = " / ".join(x for x in c.comments if x)[:600]
    return f"{c.headline}. Comments: {comments}".strip()


def analyse_and_rank(commenters: List[Commenter], phrase: str, s: Settings) -> Tuple[List[Commenter], Dict]:
    gemini = Gemini(s.gemini_api_key, s.gemini_model, s.gemini_embed_model) if s.has_gemini else None
    methods: Dict = {}

    # 1) explainable rule signals + headline parsing
    for c in commenters:
        labels, rs = detect_indicators(f"{c.headline} {' '.join(c.comments)}")
        c.indicators, c.rule_score = labels, rs
        parsed = parse_headline(c.headline)
        c.current_role = c.current_role or parsed["current_role"]
        c.organisation = c.organisation or parsed["organisation"]
        c.location = c.location or parsed["location"]
    methods["rules"] = "regex school-ecosystem taxonomy (explainability signal)"

    # 2) embedding similarity to target personas
    emb = PersonaEmbedder(gemini)
    for c, (score, persona) in zip(commenters, emb.score([_profile_text(c) for c in commenters])):
        c.embedding_score, c.persona = score, persona
    methods["embeddings"] = emb.method

    # 3) Guardrail: screen untrusted text for prompt injection BEFORE it reaches the LLM
    quarantined = set()
    for i, c in enumerate(commenters):
        hits = detect(f"{c.name} {c.headline} {' '.join(c.comments)}")
        if hits:
            quarantined.add(i)
            c.flags += [f"prompt_injection:{h}" for h in hits]

    # 4) LLM classification (quarantined profiles are never sent to the model)
    llm_res: Dict[int, Dict] = {}
    if gemini and commenters:
        people = [
            {"id": i, "name": c.name, "headline": c.headline, "comments": c.comments[:3]}
            for i, c in enumerate(commenters) if i not in quarantined
        ]
        llm_res = classify(gemini, phrase, people) if people else {}
        methods["llm"] = f"gemini:{s.gemini_model} ({len(llm_res)}/{len(people)} classified)"
    else:
        methods["llm"] = "disabled (no GEMINI_API_KEY)"

    # 5) combine, with grounding + consistency guardrails
    dropped_total = 0
    for i, c in enumerate(commenters):
        parts = [(s.w_embed, c.embedding_score), (s.w_rules, c.rule_score)]
        r = llm_res.get(i)
        if r:
            source = f"{c.name} {c.headline} {' '.join(c.comments)}"
            r, dropped = check_claims(r, source)
            if dropped:
                c.dropped_claims = dropped
                c.flags.append(f"ungrounded_claims_removed:{len(dropped)}")
                dropped_total += len(dropped)
            c.llm_score = r["score"] / 100
            parts.append((s.w_llm, c.llm_score))
            c.persona = r.get("persona") or c.persona
            for k in ("current_role", "organisation", "location"):
                if r.get(k):
                    setattr(c, k, r[k])
            extra = [x for x in r.get("indicators", []) if x and x.lower() not in {y.lower() for y in c.indicators}]
            c.indicators = c.indicators + extra
            c.explanation = r.get("explanation", "")
        wsum = sum(w for w, _ in parts) or 1
        base = 100 * sum(w * v for w, v in parts) / wsum
        bonus = min(6, 3 * (len(c.commented_on_post_ids) - 1))
        c.relevance_score = round(min(100.0, base + bonus), 1)

        if i in quarantined:
            # an attempt to manipulate the AI is itself a negative signal
            c.relevance_score = min(c.relevance_score, INJECTION_SCORE_CAP)
            c.review_reasons.append("text contains instructions aimed at the AI - LLM skipped, score capped")
            c.explanation = ("Possible prompt-injection text detected; scored on embeddings + rules only and "
                             f"capped at {INJECTION_SCORE_CAP}. ") + _template_explanation(c)
        c.review_reasons += review_reasons(c.llm_score, c.embedding_score, c.headline, c.comments)
        c.needs_review = bool(c.review_reasons)
        if not c.explanation:
            c.explanation = _template_explanation(c)

    commenters.sort(key=lambda c: c.relevance_score, reverse=True)
    for rank, c in enumerate(commenters, 1):
        c.rank = rank
    methods["weights"] = {"llm": s.w_llm, "embeddings": s.w_embed, "rules": s.w_rules}
    guardrails = {
        "screened": len(commenters),
        "injection_flagged": len(quarantined),
        "injection_people": [c.name for c in commenters if any(f.startswith("prompt_injection") for f in c.flags)],
        "ungrounded_claims_dropped": dropped_total,
        "needs_review": sum(1 for c in commenters if c.needs_review),
        "injection_score_cap": INJECTION_SCORE_CAP,
        "disagreement_threshold": DISAGREEMENT_THRESHOLD,
    }
    return commenters, methods, guardrails


def _template_explanation(c: Commenter) -> str:
    bits = []
    if c.indicators:
        bits.append("Signals: " + ", ".join(c.indicators[:3]).lower())
    bits.append(f"semantically closest to “{c.persona}” (semantic fit {c.embedding_score:.2f})")
    if len(c.commented_on_post_ids) > 1:
        bits.append(f"engaged on {len(c.commented_on_post_ids)} of the discovered posts")
    if c.relevance_score < 35:
        bits.append("little evidence of school-ecosystem involvement")
    return "; ".join(bits).capitalize() + "."
