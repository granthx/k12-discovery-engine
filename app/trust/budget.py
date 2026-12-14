"""Cost guardrails: hard caps per run + usage accounting.

A RunBudget is bound to the current run (contextvar, so concurrent API runs in different
threads never share counters). Paid-API call sites call `charge()`; exceeding a cap raises
BudgetExceeded *before* the request is sent, so a run can never overspend silently.
"""
from __future__ import annotations

import contextvars
import os
from dataclasses import dataclass, field
from typing import Dict, Optional


class BudgetExceeded(RuntimeError):
    pass


def _i(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class RunBudget:
    max_apify_runs: int = field(default_factory=lambda: _i("MAX_APIFY_RUNS_PER_RUN", 12))
    max_apify_items: int = field(default_factory=lambda: _i("MAX_APIFY_ITEMS_PER_RUN", 1500))
    max_gemini_calls: int = field(default_factory=lambda: _i("MAX_GEMINI_CALLS_PER_RUN", 40))
    # rough, configurable price assumptions (USD) used only for the displayed estimate
    usd_per_1k_apify_items: float = field(default_factory=lambda: _f("EST_USD_PER_1K_APIFY_ITEMS", 2.0))
    usd_per_gemini_call: float = field(default_factory=lambda: _f("EST_USD_PER_GEMINI_CALL", 0.0005))

    apify_runs: int = 0
    apify_items: int = 0
    gemini_calls: Dict[str, int] = field(default_factory=dict)
    blocked: list = field(default_factory=list)

    # ---- checks happen BEFORE the paid request ----
    def charge_apify_run(self, actor: str) -> None:
        if self.apify_runs + 1 > self.max_apify_runs:
            msg = f"Apify run cap reached ({self.max_apify_runs}) before calling {actor}"
            self.blocked.append(msg)
            raise BudgetExceeded(msg)
        self.apify_runs += 1

    def add_apify_items(self, n: int) -> None:
        self.apify_items += n
        if self.apify_items > self.max_apify_items:
            msg = f"Apify item cap exceeded ({self.apify_items}>{self.max_apify_items})"
            self.blocked.append(msg)
            raise BudgetExceeded(msg)

    def charge_gemini(self, kind: str) -> None:
        total = sum(self.gemini_calls.values())
        if total + 1 > self.max_gemini_calls:
            msg = f"Gemini call cap reached ({self.max_gemini_calls}) for {kind}"
            self.blocked.append(msg)
            raise BudgetExceeded(msg)
        self.gemini_calls[kind] = self.gemini_calls.get(kind, 0) + 1

    def report(self) -> dict:
        g = sum(self.gemini_calls.values())
        est = self.apify_items / 1000 * self.usd_per_1k_apify_items + g * self.usd_per_gemini_call
        return {
            "apify_actor_runs": self.apify_runs,
            "apify_items": self.apify_items,
            "gemini_calls": dict(self.gemini_calls),
            "gemini_calls_total": g,
            "estimated_cost_usd": round(est, 4),
            "caps": {
                "apify_runs": self.max_apify_runs,
                "apify_items": self.max_apify_items,
                "gemini_calls": self.max_gemini_calls,
            },
            "blocked": list(self.blocked),
            "note": "Cost is an estimate from configurable unit prices (EST_USD_*), not a provider invoice.",
        }


_current: contextvars.ContextVar[Optional[RunBudget]] = contextvars.ContextVar("run_budget", default=None)


def start_budget() -> RunBudget:
    b = RunBudget()
    _current.set(b)
    return b


def current() -> Optional[RunBudget]:
    return _current.get()
