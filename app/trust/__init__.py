"""Trust & Safety layer.

Every module here wraps or inspects one floor of the pipeline:

  security.py   - HTTP hardening: auth, rate limits, security headers, upload validation, secret masking
  budget.py     - cost guardrails: per-run caps + usage accounting for paid APIs (Apify, Gemini)
  privacy.py    - PII redaction, suppression (opt-out) list, retention purge, right-to-erasure
  injection.py  - prompt-injection detection + safe wrapping of untrusted LinkedIn text sent to the LLM
  grounding.py  - verifies LLM claims (role/org/location/indicators) against source text; drops ungrounded ones
  consistency.py- LLM vs embedding disagreement -> human-review flag
  quality.py    - per-stage quality gates + tamper-evident audit manifest (hashes, versions, timings)
"""
