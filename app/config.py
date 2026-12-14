"""Central configuration loaded from environment / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    apify_token: str = field(default_factory=lambda: os.getenv("APIFY_TOKEN", "").strip())
    apify_post_search_actor: str = field(
        default_factory=lambda: os.getenv("APIFY_POST_SEARCH_ACTOR", "harvestapi~linkedin-post-search")
    )
    apify_comments_actor: str = field(
        default_factory=lambda: os.getenv("APIFY_COMMENTS_ACTOR", "harvestapi~linkedin-post-comments")
    )
    apify_max_comments: int = field(default_factory=lambda: int(_f("APIFY_MAX_COMMENTS_PER_POST", 200)))
    apify_posted_limit: str = field(default_factory=lambda: os.getenv("APIFY_POSTED_LIMIT", "month"))
    # minimum share of phrase terms a post must contain to count as a strong match during selection
    phrase_min_coverage: float = field(default_factory=lambda: _f("PHRASE_MIN_COVERAGE", 0.67))

    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    gemini_embed_model: str = field(
        default_factory=lambda: os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
    )

    w_llm: float = field(default_factory=lambda: _f("W_LLM", 0.5))
    w_embed: float = field(default_factory=lambda: _f("W_EMBED", 0.3))
    w_rules: float = field(default_factory=lambda: _f("W_RULES", 0.2))

    output_dir: Path = field(default_factory=lambda: ROOT / os.getenv("OUTPUT_DIR", "outputs"))

    @property
    def has_apify(self) -> bool:
        return bool(self.apify_token)

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)


def get_settings() -> Settings:
    return Settings()
