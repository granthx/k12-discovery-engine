# EDXSO · LinkedIn School Influencer Discovery Tool

[![CI](https://github.com/granthx/k12-discovery-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/granthx/k12-discovery-engine/actions/workflows/ci.yml)

**Live Demo:** https://k12-discovery-engine.onrender.com/ *(hosted on Render Free tier — first load after idle may take ~30–50s to wake up)*

Starts from a **search phrase** (demo: **"K12 B2B Sales"**), finds **5 recent LinkedIn posts** on that topic,
extracts **every commenter's profile link** (de-duplicated, with post traceability), then uses **AI (LLM +
embeddings + explainable signals)** to rank commenters by relevance to EDXSO's school-network outreach.

```
Phrase Input → Post Discovery → Commenter Extraction → AI Analysis → Ranking → Results (UI + CSV/JSON)
```

> **Data access is compliant by design.** LinkedIn has no public API for phrase-based post search or
> comment retrieval, so this tool **does not scrape LinkedIn**. It uses a **licensed third-party provider
> (Apify)**, **user-supplied post URLs**, **user-exported files**, or a **clearly labelled synthetic test
> dataset**. See [TECHNICAL_NOTE.md](TECHNICAL_NOTE.md).

---

## Quick start (local)

Requires Python 3.10+.

```powershell
python -m venv .venv
.\.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env              # macOS/Linux: cp .env.example .env
# edit .env → set APIFY_TOKEN and GEMINI_API_KEY
python scripts/make_test_dataset.py # (re)creates the synthetic test dataset
```

### Web UI
```powershell
uvicorn app.api:app --reload
# open http://127.0.0.1:8000
```

### CLI
```powershell
python cli.py "K12 B2B Sales"                       # auto: Apify if token set, else test dataset
python cli.py "K12 B2B Sales" --mode apify          # real data via licensed provider
python cli.py "K12 B2B Sales" --mode urls --url <post_url_1> --url <post_url_2> ...
python cli.py "K12 B2B Sales" --mode upload --file my_export.csv
python cli.py "K12 B2B Sales" --mode replay --from-run <run_id> --weights 0.5,0.3,0.2  # zero-cost replay
python cli.py "K12 B2B Sales" --mode test           # labelled synthetic dataset (offline)
python scripts/run_benchmark.py                     # 30-profile ranking benchmark & ablation study
```

Every run writes to `outputs/<run_id>/`:

| File | Contents |
|---|---|
| `results.json` | full run: posts, commenters, scores, explanations, methods, warnings, `data_label` |
| `posts.csv` | the 5 posts: URL, author, date, snippet, commenters extracted |
| `commenters_ranked.csv` | ranked people: name, profile URL, role/org/location, indicators, score, explanation, post IDs/URLs |
| `post_commenter_map.csv` | one row per (post, commenter) edge: explicit traceability |
| `raw_snapshot.json` | immutable raw provider posts & comments for zero-cost replay |
| `audit_manifest.json` | sealed SHA-256 hashes of raw inputs & exports, model/actor versions, stage timings |

## Keys

| Variable | Where to get it | Needed for |
|---|---|---|
| `APIFY_TOKEN` | https://console.apify.com/settings/integrations (free tier credits) | real post search + comments |
| `GEMINI_API_KEY` | https://aistudio.google.com/apikey (free) | LLM classification + embeddings |

Without `GEMINI_API_KEY` the tool still ranks, using local TF-IDF semantic similarity plus rule signals.
This is shown as `fallback` in the UI and exports.

## Data modes

| Mode | Discovery (stage 2) | Comments (stage 3) | Real data? |
|---|---|---|---|
| `apify` | Apify actor `harvestapi~linkedin-post-search`, `sortBy=date` | Apify actor `harvestapi~linkedin-post-comments` | ✅ |
| `urls` | user pastes post URLs | Apify comments actor | ✅ |
| `upload` | user-exported JSON/CSV | from file | ✅ (user-provided) |
| `test` | `data/test_dataset.json` | from file | ❌ **SYNTHETIC**, labelled in UI and exports |

Upload CSV columns: `post_url, commenter_name, commenter_profile_url` (+ optional `commenter_headline,
comment_text, commented_at, post_author, post_author_url, post_date, post_snippet`).
JSON: `{"posts": [Post...], "comments": [Comment...]}` (see schema below).

## Verifying extraction accuracy against a manual check

1. Open each of the 5 discovered post URLs on LinkedIn yourself (normal browsing, no bots or scripts) and note
   every commenter in a CSV using [data/manual_template.csv](data/manual_template.csv). Profile URL is optional;
   matching falls back to the name.
2. Run:
   ```powershell
   python scripts/verify_extraction.py --manual my_manual.csv --run outputs/<run_id>/results.json
   ```
3. You get per-post **recall / precision** and the exact missing or extra people, saved to
   `outputs/<run_id>/verification_report.md`.

The same manual CSV can also be fed through the full AI pipeline with `--mode upload --file my_manual.csv`.
Include `commenter_headline` so the AI has something to rank on.

## Schema (`app/models.py`)

- **Post**: `post_id, url, author_name, author_profile_url, author_headline, posted_at, snippet, comments_count, source`
- **Comment**: `post_id, post_url, commenter_name, commenter_profile_url, commenter_headline, comment_text, commented_at`
- **Commenter** (de-duplicated by canonical profile URL): `name, profile_url, headline, current_role, organisation,
  location, commented_on_post_ids[], commented_on_post_urls[], comments[], persona, indicators[], rule_score,
  embedding_score, llm_score, relevance_score (0–100), rank, explanation`
- **RunResult**: `run_id, phrase, mode, data_source, is_test_data, created_at, posts[], commenters[], total_comments, methods, warnings[]`

## Project layout

```
app/
  config.py            settings from .env
  models.py            data schema
  pipeline.py          6-stage orchestration + de-duplication
  export.py            JSON/CSV exports with traceability
  api.py               FastAPI backend (+ serves frontend/)
  providers/           apify.py · manual.py · test_dataset.py
  analysis/            signals.py (rules) · embeddings.py · llm.py · gemini.py · ranker.py · screenshot.py
  trust/               security.py · budget.py · privacy.py · injection.py · grounding.py · consistency.py · quality.py · snapshot.py
  evaluation/          metrics.py · benchmark.py (NDCG, P@K, MAP, Spearman & ablation study)
  verify.py            manual ground-truth extraction verifier
frontend/              technical brutalist dark UI (index.html, app.js, styles.css)
data/                  test_dataset.json · eval_benchmark.json · manual_template.csv · suppression_list.txt
scripts/               make_test_dataset.py · verify_extraction.py · run_benchmark.py
tests/                 test_pipeline.py · test_trust.py · test_evaluation.py (run in GitHub Actions CI)
Dockerfile             non-root production container image
cli.py
```

## Deploy (live URL)

**Option A — Render / Railway / Fly.io:**
- Build: `pip install -r requirements.txt`
- Start: `uvicorn app.api:app --host 0.0.0.0 --port $PORT`
- Set `APIFY_TOKEN` and `GEMINI_API_KEY` (plus optional `APP_ACCESS_TOKEN`) as environment variables.

**Option B — Docker (one command):**
```powershell
docker build -t edxso-discovery .
docker run --rm -p 8000:8000 --env-file .env edxso-discovery
```

## Tests & CI

```powershell
python -m unittest discover -s tests -v
```
GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs the full test suite and a synthetic end-to-end CLI smoke test on every push and pull request.

## Responsible data handling & Trust layer (`app/trust/`)

- **PII minimisation & redaction:** stores only name, public profile URL, headline, PII-redacted comment text,
  and posts commented on. Emails and phone numbers are stripped before storage or sending to Gemini.
- **Opt-out, retention & erasure:** runs older than `RETENTION_DAYS` (default 30) are purged automatically;
  `DELETE /api/privacy/person` removes a person from every saved run, re-seals the audit manifest, and adds
  them to `data/suppression_list.txt`.
- **AI guardrails & quality gates:** third-party text is screened for prompt injection and wrapped in
  `<untrusted_profile>` blocks; LLM claims are grounded against source text; large LLM/embedding disagreements
  are queued for human review; 17 quality gates (`G1`–`G17`) and a SHA-256 `audit_manifest.json` run on every job.
- **Security & cost caps:** API keys sent via headers only (masked in logs), security headers + rate limits +
  optional `APP_ACCESS_TOKEN`, upload magic-byte checks, and per-run Apify/Gemini cost caps.
- Verify all trust controls locally with `python -m unittest discover -s tests -v`.
