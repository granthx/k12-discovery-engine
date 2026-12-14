"""Run the 30-profile ranking quality benchmark & ablation study from CLI."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.evaluation.benchmark import run_benchmark, to_markdown
from app.trust.security import install_log_masking


def main() -> int:
    install_log_masking()
    sys.stdout.reconfigure(encoding="utf-8")
    rep = run_benchmark(save=True)
    print(to_markdown(rep))
    print("\nSaved -> outputs/benchmark_report.md & outputs/benchmark_report.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
