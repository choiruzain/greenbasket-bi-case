"""Run the whole pipeline: generate (if needed) -> load sources -> build warehouse -> check."""
from __future__ import annotations

import subprocess
import sys

import build_warehouse
import check_warehouse
import load_sources
from common import ROOT, SOURCES


def main() -> None:
    if not (SOURCES / "pos" / "transactions.csv").exists():
        print("Generating source data (about 1 to 3 minutes)")
        subprocess.run([sys.executable, "generate.py", "--out", str(SOURCES)], cwd=ROOT / "generator", check=True)
    load_sources.main()
    build_warehouse.main()
    check_warehouse.main()


if __name__ == "__main__":
    main()
