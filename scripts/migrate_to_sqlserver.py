"""Copy the local SQLite history to SQL Server without replacing existing runs."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sensitive_extractor.benchmark_sql import (  # noqa: E402
    SQLSERVER_CORPUS_VIEW,
    SQLSERVER_RESULTS_VIEW,
)  # noqa: E402
from sensitive_extractor.benchmark_store import BenchmarkStore  # noqa: E402
from sensitive_extractor.storage import RunStore  # noqa: E402


def migrate() -> int:
    source = ROOT / "data" / "comparisons.sqlite3"
    if not source.is_file():
        return 0
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as connection:
        rows = connection.execute("SELECT payload FROM comparison_runs").fetchall()
    target = RunStore("mssql://")
    copied = sum(target.create(json.loads(row[0])) for row in rows)
    source_benchmark = BenchmarkStore(RunStore("sqlite:///" + str(source)))
    target_benchmark = BenchmarkStore(target)
    migrated = 0
    for kind in (
        "document",
        "experiment",
        "result",
        "review_queue",
        "review",
        "review_history",
    ):
        with source_benchmark.store.connection() as connection:
            cursor = connection.cursor()
            source_benchmark.store.execute(
                cursor, "SELECT id,payload FROM benchmark_records WHERE kind=?", (kind,)
            )
            records = cursor.fetchall()
        for record_id, payload in records:
            if target_benchmark.create(record_id, kind, json.loads(payload)):
                migrated += 1
    print(f"Copied {migrated} benchmark corpus/result/review records to SQL Server.")
    with target.connection() as connection:
        cursor = connection.cursor()
        cursor.execute(SQLSERVER_CORPUS_VIEW)
        cursor.execute(SQLSERVER_RESULTS_VIEW)
    print(f"Copied {copied} saved runs to SQL Server.")
    return copied


if __name__ == "__main__":
    migrate()
