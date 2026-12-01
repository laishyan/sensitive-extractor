"""Start the local comparison website from Windows or a terminal."""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    sys.path.insert(0, str(root))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlserver", action="store_true")
    args = parser.parse_args()
    if args.sqlserver:
        os.environ["DATABASE_URL"] = "mssql://"
        from migrate_to_sqlserver import migrate

        migrate()
        print("Database connected: SQL Server / NERLab", flush=True)
    if not os.environ.get("OPENAI_API_KEY"):
        key = getpass.getpass("OpenAI API key (Enter to use local NER only): ").strip()
        if key:
            os.environ["OPENAI_API_KEY"] = key

    print(
        "Loading the Armenian model. The browser will open when it is ready.",
        flush=True,
    )
    print(
        "Keep this window open while using NER Lab. Press Ctrl+C to stop.", flush=True
    )
    from sensitive_extractor.cli import main as run

    raise SystemExit(run(["--serve", "--open-browser"]))


if __name__ == "__main__":
    main()
