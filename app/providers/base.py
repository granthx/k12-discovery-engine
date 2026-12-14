from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, List, Tuple

from ..models import Comment, Post


class ProviderError(RuntimeError):
    pass


class DataProvider(ABC):
    name: str = "base"
    is_test_data: bool = False

    @abstractmethod
    def fetch(self, phrase: str, n_posts: int = 5) -> Tuple[List[Post], List[Comment]]:
        ...


# ---------------- helpers shared by providers ----------------

_ACTIVITY_RE = re.compile(r"(?:activity|ugcPost|share)[:\-](\d{10,})")


def post_id_from_url(url: str) -> str:
    m = _ACTIVITY_RE.search(url or "")
    if m:
        return m.group(1)
    return hashlib.sha1((url or "").encode()).hexdigest()[:16]


def normalise_profile_url(url: str) -> str:
    """Canonical form used for de-duplication: https://www.linkedin.com/in/<slug>"""
    if not url:
        return ""
    u = url.strip().split("?")[0].rstrip("/")
    u = re.sub(r"^https?://([a-z]{2,3}\.)?linkedin\.com", "https://www.linkedin.com", u, flags=re.I)
    return u


def snippet(text: str, n: int = 280) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def to_iso(value: Any) -> str:
    """Accept epoch ms/s, ISO strings, or dicts like {'timestamp':..,'date':..}."""
    if value is None or value == "":
        return ""
    if isinstance(value, dict):
        for k in ("date", "timestamp", "iso", "postedAt"):
            if value.get(k):
                return to_iso(value[k])
        return ""
    if isinstance(value, (int, float)):
        ts = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    s = str(value)
    if s.isdigit():
        return to_iso(int(s))
    return s


def dig(obj: Any, *paths: str, default: Any = "") -> Any:
    """Return the first non-empty value among dotted paths, e.g. dig(d, 'author.name', 'authorName')."""
    for p in paths:
        cur = obj
        ok = True
        for part in p.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                ok = False
                break
        if ok and cur not in (None, "", [], {}):
            return cur
    return default
