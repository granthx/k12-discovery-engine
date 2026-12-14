"""Compare a manually collected commenter list (ground truth) with a pipeline run.

Matching per post: canonical profile URL when both sides have one, otherwise normalised name
(accents stripped, credentials like ", M.Ed." dropped).
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
from collections import defaultdict
from typing import Dict, List

from .providers.base import normalise_profile_url, post_id_from_url

MANUAL_COLUMNS = ["post_url", "commenter_name", "commenter_profile_url", "commenter_headline", "comment_text",
                  "post_author", "post_date", "post_snippet"]


def norm_name(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    s = re.sub(r",.*$", "", s)
    return re.sub(r"[^a-z ]", "", s.lower()).strip()


def _keys(name: str, url: str) -> set:
    k = {"n:" + norm_name(name)}
    u = normalise_profile_url(url or "").lower()
    if u:
        k.add("u:" + u)
    return k


def read_manual_csv(text: str) -> List[Dict[str, str]]:
    rows = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if r.get("commenter_name") and r.get("post_url"):
            rows.append(r)
    return rows


def rows_to_csv(rows: List[Dict[str, str]]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=MANUAL_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in MANUAL_COLUMNS})
    return buf.getvalue()


def verify(manual_rows: List[Dict[str, str]], run: dict) -> dict:
    pipe = defaultdict(list)
    for c in run["commenters"]:
        for pid in c["commented_on_post_ids"]:
            pipe[pid].append((c["name"], c["profile_url"]))
    post_urls = {p["post_id"]: p["url"] for p in run["posts"]}

    manual = defaultdict(list)
    for r in manual_rows:
        manual[post_id_from_url(r["post_url"])].append((r["commenter_name"], r.get("commenter_profile_url", "")))

    posts, tm, tp, tt = [], 0, 0, 0
    for pid in [p["post_id"] for p in run["posts"]] + sorted(set(manual) - set(post_urls)):
        m = list({norm_name(n): (n, u) for n, u in manual.get(pid, [])}.values())
        p = list({norm_name(n): (n, u) for n, u in pipe.get(pid, [])}.values())
        used, missing, matched = set(), [], []
        for n, u in m:
            km = _keys(n, u)
            hit = next((i for i, (pn, pu) in enumerate(p) if i not in used and km & _keys(pn, pu)), None)
            if hit is None:
                missing.append(n)
            else:
                used.add(hit)
                matched.append(p[hit][0])
        extra = [p[i][0] for i in range(len(p)) if i not in used]
        posts.append({
            "post_id": pid,
            "post_url": post_urls.get(pid, ""),
            "in_run": pid in post_urls,
            "manual": len(m), "pipeline": len(p), "matched": len(used),
            "recall": round(len(used) / len(m), 3) if m else None,
            "precision": round(len(used) / len(p), 3) if p else None,
            "matched_names": matched, "missing_from_pipeline": missing, "extra_in_pipeline": extra,
            "checked": bool(m),
        })
        if m:  # totals only over posts the user actually checked
            tm, tp, tt = tm + len(m), tp + len(p), tt + len(used)
    summary = {
        "posts_checked": sum(1 for x in posts if x["checked"]),
        "manual_total": tm, "pipeline_total": tp, "matched_total": tt,
        "recall": round(tt / tm, 3) if tm else None,
        "precision": round(tt / tp, 3) if tp else None,
    }
    return {"run_id": run["run_id"], "phrase": run["phrase"], "data_source": run["data_source"],
            "summary": summary, "posts": posts}


def to_markdown(rep: dict) -> str:
    pct = lambda v: "–" if v is None else f"{v:.0%}"  # noqa: E731
    s = rep["summary"]
    lines = [f"# Extraction verification - run `{rep['run_id']}`", "",
             f"Phrase: **{rep['phrase']}** · source: {rep['data_source']} · posts checked manually: {s['posts_checked']}", "",
             "| Post | Manual | Pipeline | Matched | Recall | Precision |", "|---|---|---|---|---|---|"]
    for p in rep["posts"]:
        if p["checked"]:
            lines.append(f"| [{p['post_id']}]({p['post_url']}) | {p['manual']} | {p['pipeline']} | {p['matched']} | {pct(p['recall'])} | {pct(p['precision'])} |")
    lines.append(f"| **Total (checked posts)** | {s['manual_total']} | {s['pipeline_total']} | {s['matched_total']} | {pct(s['recall'])} | {pct(s['precision'])} |")
    diffs = [f"- **{p['post_id']}**: missing from pipeline {p['missing_from_pipeline'] or '-'}; extra in pipeline {p['extra_in_pipeline'] or '-'}"
             for p in rep["posts"] if p["checked"] and (p["missing_from_pipeline"] or p["extra_in_pipeline"])]
    lines += ["", "## Differences", *(diffs or ["None - pipeline matches the manual list exactly."]), "",
              "_Post authors are excluded from the pipeline list by default; comments made after the run show as missing._"]
    return "\n".join(lines)
