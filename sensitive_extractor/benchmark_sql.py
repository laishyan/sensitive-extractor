"""Create a Unicode-safe, repeatable SQL Server import of the benchmark."""

from __future__ import annotations

from pathlib import Path

from .benchmark_store import SQLSERVER_BENCHMARK_TABLE, BenchmarkStore
from .storage import SQLSERVER_TABLE, SQLSERVER_VIEW

SQLSERVER_CORPUS_VIEW = """CREATE OR ALTER VIEW dbo.benchmark_corpus AS
SELECT d.document_id, d.input_text, d.topic, d.length_bucket, d.complexity,
       JSON_VALUE(r.payload,'$.source.title') AS source_title,
       JSON_VALUE(r.payload,'$.source.url') AS source_url,
       JSON_VALUE(r.payload,'$.source.kind') AS source_kind
FROM dbo.benchmark_records r
CROSS APPLY OPENJSON(r.payload) WITH (
    document_id VARCHAR(64) '$.id', input_text NVARCHAR(MAX) '$.text',
    topic NVARCHAR(100) '$.topic', length_bucket VARCHAR(20) '$.length_bucket',
    complexity VARCHAR(20) '$.complexity') d
WHERE r.kind='document'"""

SQLSERVER_RESULTS_VIEW = """CREATE OR ALTER VIEW dbo.benchmark_results AS
SELECT JSON_VALUE(r.payload,'$.experiment_id') AS experiment_id,
       JSON_VALUE(r.payload,'$.document_id') AS document_id,
       c.input_text, c.source_url, c.topic,
       JSON_VALUE(r.payload,'$.status') AS status,
       JSON_QUERY(r.payload,'$.ner') AS ner_answer,
       JSON_QUERY(r.payload,'$.llm') AS gpt_answer,
       JSON_QUERY(r.payload,'$.comparison.rows') AS differences,
       TRY_CAST(JSON_VALUE(r.payload,'$.comparison.differences') AS INT) AS difference_count
FROM dbo.benchmark_records r
LEFT JOIN dbo.benchmark_corpus c ON c.document_id=JSON_VALUE(r.payload,'$.document_id')
WHERE r.kind='result'"""


def literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, int):
        return str(value)
    return "N'" + str(value).replace("'", "''") + "'"


def export_sqlserver(store: BenchmarkStore, path: Path) -> Path:
    parts = [
        "USE master;\nGO\nIF DB_ID(N'NERLab') IS NULL CREATE DATABASE [NERLab];\nGO\nUSE [NERLab];\nGO",
        SQLSERVER_TABLE + ";\nGO",
        SQLSERVER_VIEW + ";\nGO",
        SQLSERVER_BENCHMARK_TABLE + ";\nGO",
        SQLSERVER_CORPUS_VIEW + ";\nGO",
        SQLSERVER_RESULTS_VIEW + ";\nGO",
        "SET XACT_ABORT ON;\nBEGIN TRANSACTION;",
    ]
    with store.store.connection() as connection:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT id,created_at,status,input_text,payload FROM comparison_runs"
        )
        runs = cursor.fetchall()
        cursor.execute("SELECT id,kind,payload,revision FROM benchmark_records")
        records = cursor.fetchall()
    for table_name, columns, rows in (
        ("comparison_runs", "id,created_at,status,input_text,payload", runs),
        ("benchmark_records", "id,kind,payload,revision", records),
    ):
        for row in rows:
            parts.append(
                f"IF NOT EXISTS (SELECT 1 FROM dbo.{table_name} WITH (UPDLOCK,HOLDLOCK) WHERE id={literal(row[0])})\n"
                f"INSERT INTO dbo.{table_name} ({columns}) VALUES ({','.join(literal(value) for value in row)});"
            )
    parts.append(
        "COMMIT;\nGO\nSELECT kind, COUNT(*) AS records FROM dbo.benchmark_records GROUP BY kind;\nSELECT TOP (200) * FROM dbo.benchmark_results;"
    )
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(parts), encoding="utf-8-sig")
    return path
