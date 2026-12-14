"""Extract visible LinkedIn commenters from user-supplied screenshots using Gemini Vision.

Screenshots do not expose profile URLs, so `commenter_profile_url` is left empty (the
verification matcher falls back to normalised names, and manual upload still works).
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from ..config import Settings
from .gemini import Gemini, GeminiError

SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "commenter_name": {"type": "STRING"},
            "commenter_headline": {"type": "STRING"},
            "comment_text": {"type": "STRING"},
        },
        "required": ["commenter_name"],
    },
}

PROMPT = """You are reading screenshot(s) of a LinkedIn post's comment section supplied by the user.
Extract EVERY visible commenter (including replies) shown in the screenshot(s).

Rules:
- Return only people actually visible as commenters/repliers in the screenshot(s). Do NOT invent names or headlines.
- Do NOT include the main post author's top post card unless they also appear inside the comments section.
- For each commenter return:
  - commenter_name: full display name as shown (exclude degree badges like "1st", "2nd", "3rd+", "Author")
  - commenter_headline: the headline line shown directly under their name (empty string if not visible)
  - comment_text: the text of their comment (empty string if cut off)
- Deduplicate if the same person appears twice across overlapping screenshots.
"""


def extract_from_screenshots(
    images: List[Tuple[str, bytes]],
    post_url: str,
    settings: Settings,
) -> List[Dict[str, str]]:
    if not settings.has_gemini:
        raise GeminiError("GEMINI_API_KEY is required to extract commenters from screenshots.")
    if not images:
        return []
    gemini = Gemini(settings.gemini_api_key, settings.gemini_model, settings.gemini_embed_model)
    raw = gemini.generate_json(PROMPT, SCHEMA, temperature=0.0, images=images)
    out: List[Dict[str, str]] = []
    seen = set()
    for item in raw or []:
        name = (item.get("commenter_name") or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "post_url": post_url.strip(),
            "commenter_name": name,
            "commenter_profile_url": "",
            "commenter_headline": (item.get("commenter_headline") or "").strip(),
            "comment_text": (item.get("comment_text") or "").strip(),
        })
    return out
