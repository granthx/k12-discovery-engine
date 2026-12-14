"""Data schema shared by every stage of the pipeline."""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class Post(BaseModel):
    post_id: str
    url: str
    author_name: str = ""
    author_profile_url: str = ""
    author_headline: str = ""
    posted_at: str = ""  # ISO-8601 date/time where available
    snippet: str = ""  # first ~280 chars of the post text
    comments_count: Optional[int] = None
    source: str = ""  # apify | manual | test_dataset
    phrase_coverage: Optional[float] = None  # share of phrase terms found in the full post text


class Comment(BaseModel):
    post_id: str
    post_url: str
    commenter_name: str
    commenter_profile_url: str
    commenter_headline: str = ""
    comment_text: str = ""
    commented_at: str = ""


class Commenter(BaseModel):
    """A de-duplicated person who commented on one or more discovered posts."""

    name: str
    profile_url: str
    headline: str = ""
    current_role: str = ""
    organisation: str = ""
    location: str = ""
    commented_on_post_ids: List[str] = Field(default_factory=list)
    commented_on_post_urls: List[str] = Field(default_factory=list)
    comments: List[str] = Field(default_factory=list)

    # ---- AI analysis output ----
    persona: str = ""
    indicators: List[str] = Field(default_factory=list)
    rule_score: float = 0.0
    embedding_score: float = 0.0
    llm_score: Optional[float] = None
    relevance_score: float = 0.0  # 0-100 final
    rank: int = 0
    explanation: str = ""

    # ---- trust layer ----
    flags: List[str] = Field(default_factory=list)  # e.g. prompt_injection:override_instructions
    needs_review: bool = False
    review_reasons: List[str] = Field(default_factory=list)
    dropped_claims: List[str] = Field(default_factory=list)  # LLM claims removed by grounding check


class RunResult(BaseModel):
    run_id: str
    phrase: str
    mode: str
    data_source: str
    is_test_data: bool = False
    created_at: str
    posts: List[Post]
    commenters: List[Commenter]
    total_comments: int = 0
    methods: dict = Field(default_factory=dict)  # which AI components were active
    warnings: List[str] = Field(default_factory=list)
    trust: dict = Field(default_factory=dict)  # quality gates, guardrails, privacy, usage, integrity
