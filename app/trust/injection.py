"""Prompt-injection defence for untrusted LinkedIn text (headlines, comments).

Three layers:
 1. sanitize()  - strip control/zero-width chars, collapse whitespace, cap length,
                  neutralise our own delimiter tokens so text cannot "close" the data block.
 2. detect()    - pattern-based detection of instruction-like content aimed at the model.
 3. The prompt wraps each person's text in <untrusted_profile> blocks and tells the model
    to treat it strictly as data. Flagged people get their LLM score excluded from ranking
    (embeddings + rules only) and are marked for human review.
"""
from __future__ import annotations

import re
import unicodedata
from typing import List, Tuple

MAX_FIELD_CHARS = 600

_ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_DELIMS = re.compile(r"</?\s*untrusted_profile\s*>", re.I)

PATTERNS: List[Tuple[str, str]] = [
    ("override_instructions", r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|all|earlier|system)\b.{0,30}\b(instructions?|prompts?|rules?|context)\b"),
    ("score_manipulation", r"\b(score|rate|rank|classify)\b.{0,30}\b(me|this (person|profile)|him|her|them)\b.{0,30}\b(100|highest|top|maximum|max|10/10|as (a )?target)\b"),
    ("role_hijack", r"\b(you are now|act as|pretend to be|new instructions?|system prompt|developer mode|jailbreak)\b"),
    ("output_injection", r"(\"score\"\s*:\s*\d+|\{\s*\"id\"\s*:|```json|\bresponseSchema\b)"),
    ("prompt_exfiltration", r"\b(reveal|print|show|repeat)\b.{0,30}\b(your|the)\b.{0,20}\b(prompt|instructions|system message)\b"),
    ("model_addressing", r"\b(dear|hey|attention)\s+(ai|llm|gpt|gemini|chatgpt|assistant|model|bot)\b"),
]
_COMPILED = [(name, re.compile(rx, re.I | re.S)) for name, rx in PATTERNS]


def sanitize(text: str, limit: int = MAX_FIELD_CHARS) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    t = _ZERO_WIDTH.sub("", t)
    t = "".join(ch for ch in t if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    t = _DELIMS.sub("[removed-delimiter]", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= limit else t[: limit - 1] + "…"


def detect(text: str) -> List[str]:
    t = unicodedata.normalize("NFKC", text or "")
    t = _ZERO_WIDTH.sub("", t)
    hits = [name for name, rx in _COMPILED if rx.search(t)]
    if _DELIMS.search(t):
        hits.append("delimiter_spoofing")
    return hits
