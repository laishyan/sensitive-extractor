"""Durable comparison records in SQLite, MySQL or SQL Server."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

LOCAL_SQLSERVER_CONNECTION = (
    "DRIVER={ODBC Driver 18 for SQL Server};SERVER=.\\SQLEXPRESS;"
    "DATABASE=NERLab;Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes"
)

SQLSERVER_TABLE = """IF OBJECT_ID(N'dbo.comparison_runs', N'U') IS NULL
CREATE TABLE dbo.comparison_runs (
    id VARCHAR(36) NOT NULL PRIMARY KEY,
    created_at VARCHAR(40) NOT NULL,
    status VARCHAR(20) NOT NULL,
    input_text NVARCHAR(MAX) NOT NULL,
    payload NVARCHAR(MAX) NOT NULL CHECK (ISJSON(payload) = 1)
)"""

SQLSERVER_VIEW = """CREATE OR ALTER VIEW dbo.comparison_results AS
SELECT id, created_at, status, input_text,
    JSON_QUERY(payload, '$.ner') AS ner_answer,
    JSON_QUERY(payload, '$.llm') AS openai_answer,
    JSON_QUERY(payload, '$.comparison.rows') AS differences,
    TRY_CAST(JSON_VALUE(payload, '$.comparison.differences') AS INT) AS difference_count,
    JSON_VALUE(payload, '$.model') AS model
FROM dbo.comparison_runs"""


class RunStore:
    def __init__(self, database_url: str | None = None):
        self.url = database_url or os.environ.get(
            "DATABASE_URL", "sqlite:///data/comparisons.sqlite3"
        )
        self.kind = "sqlite"
        if self.url.startswith("mysql://"):
            self.kind = "mysql"
        elif self.url == "mssql://":
            self.kind = "sqlserver"
            self.connection_string = os.environ.get(
                "SQLSERVER_CONNECTION_STRING", LOCAL_SQLSERVER_CONNECTION
            )
        if self.kind == "sqlite":
            if not self.url.startswith("sqlite:///"):
                raise ValueError(
                    "DATABASE_URL must start with sqlite:/// or mysql://, or equal mssql://"
                )
            self.path = Path(self.url[len("sqlite:///") :]).resolve()
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            cursor = connection.cursor()
            if self.kind == "sqlserver":
                cursor.execute(SQLSERVER_TABLE)
                cursor.execute(SQLSERVER_VIEW)
            else:
                cursor.execute("""CREATE TABLE IF NOT EXISTS comparison_runs (
                id VARCHAR(36) PRIMARY KEY,
                created_at VARCHAR(40) NOT NULL,
                status VARCHAR(20) NOT NULL,
                input_text TEXT NOT NULL,
                payload LONGTEXT NOT NULL
            )""")

    @contextmanager
    def connection(self):
        if self.kind == "sqlserver":
            import pyodbc

            connection = pyodbc.connect(self.connection_string, timeout=10)
        elif self.kind == "mysql":
            import pymysql

            url = urlsplit(self.url)
            connection = pymysql.connect(
                host=url.hostname or "127.0.0.1",
                port=url.port or 3306,
                user=unquote(url.username or ""),
                password=unquote(url.password or ""),
                database=unquote(url.path.lstrip("/")),
                charset="utf8mb4",
                connect_timeout=10,
            )
        else:
            connection = sqlite3.connect(self.path, timeout=30)
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def execute(self, cursor, sql: str, parameters: tuple = ()):
        cursor.execute(
            sql.replace("?", "%s") if self.kind == "mysql" else sql, parameters
        )

    def create(self, run: dict) -> bool:
        run.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        with self.connection() as connection:
            cursor = connection.cursor()
            parameters = (
                run["id"],
                run["created_at"],
                run["status"],
                run["input_text"],
                json.dumps(run, ensure_ascii=False),
            )
            if self.kind == "sqlserver":
                self.execute(
                    cursor,
                    """INSERT INTO dbo.comparison_runs
                    (id, created_at, status, input_text, payload)
                    OUTPUT INSERTED.id
                    SELECT ?, ?, ?, ?, ? WHERE NOT EXISTS (
                        SELECT 1 FROM dbo.comparison_runs WITH (UPDLOCK, HOLDLOCK)
                        WHERE id = ?
                    )""",
                    parameters + (run["id"],),
                )
                return cursor.fetchone() is not None
            verb = "INSERT IGNORE" if self.kind == "mysql" else "INSERT OR IGNORE"
            self.execute(
                cursor,
                f"{verb} INTO comparison_runs (id, created_at, status, input_text, payload) VALUES (?, ?, ?, ?, ?)",
                parameters,
            )
            return cursor.rowcount == 1

    def update(self, run: dict) -> None:
        with self.connection() as connection:
            self.execute(
                connection.cursor(),
                "UPDATE comparison_runs SET status = ?, payload = ? WHERE id = ?",
                (run["status"], json.dumps(run, ensure_ascii=False), run["id"]),
            )

    def get(self, run_id: str) -> dict | None:
        with self.connection() as connection:
            cursor = connection.cursor()
            self.execute(
                cursor, "SELECT payload FROM comparison_runs WHERE id = ?", (run_id,)
            )
            row = cursor.fetchone()
        return json.loads(row[0]) if row else None

    def recent(self) -> list[dict]:
        with self.connection() as connection:
            cursor = connection.cursor()
            query = (
                "SELECT payload FROM comparison_runs ORDER BY created_at DESC LIMIT 50"
            )
            if self.kind == "sqlserver":
                query = "SELECT TOP (50) payload FROM dbo.comparison_runs ORDER BY created_at DESC"
            cursor.execute(query)
            rows = cursor.fetchall()
        runs = [json.loads(row[0]) for row in rows]
        return [
            {
                "id": run["id"],
                "created_at": run["created_at"],
                "status": run["status"],
                "preview": run["input_text"][:120],
                "model": run.get("model"),
                "differences": (run.get("comparison") or {}).get("differences"),
            }
            for run in runs
        ]
