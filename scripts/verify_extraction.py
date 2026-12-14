"""Verify pipeline extraction against a manually collected ground-truth CSV.

  python scripts/verify_extraction.py --manual my_manual.csv --run outputs/<run_id>/results.json

Writes outputs/<run_id>/verification_report.md and verification_report.json.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.verify import read_manual_csv, to_markdown, verify  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manual", required=True)
    ap.add_argument("--run", required=True, help="outputs/<run_id>/results.json")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    run = json.loads(Path(a.run).read_text(encoding="utf-8"))
    rep = verify(read_manual_csv(Path(a.manual).read_text(encoding="utf-8-sig")), run)
    md = to_markdown(rep)
    d = Path(a.run).parent
    (d / "verification_report.md").write_text(md, encoding="utf-8")
    (d / "verification_report.json").write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    print(md)
    print(f"\nSaved → {d / 'verification_report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
