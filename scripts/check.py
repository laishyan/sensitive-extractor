"""Run the same checks used by CI."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--with-model",
        action="store_true",
        help="also test with the installed Armenian Stanza models",
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]

    lint = subprocess.run([sys.executable, "-m", "ruff", "check", "."], cwd=root)
    if lint.returncode:
        return lint.returncode

    env = os.environ.copy()
    env["SENSITIVE_EXTRACTOR_TEST_STANZA"] = "1" if args.with_model else "0"
    return subprocess.call([sys.executable, "-m", "pytest", "-q", "-rs"], cwd=root, env=env)


if __name__ == "__main__":
    raise SystemExit(main())
