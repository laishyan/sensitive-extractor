"""Versioned benchmark records using the application's configured SQL backend."""

from __future__ import annotations

import json

from .storage import RunStore

SQLSERVER_BENCHMARK_TABLE = """IF OBJECT_ID(N'dbo.benchmark_records', N'U') IS NULL
CREATE TABLE dbo.benchmark_records (
    id VARCHAR(160) PRIMARY KEY, kind VARCHAR(30) NOT NULL,
    payload NVARCHAR(MAX) NOT NULL CHECK (ISJSON(payload)=1),
    revision INT NOT NULL DEFAULT 0)"""


class RevisionConflict(ValueError):
    pass


class BenchmarkStore:
    def __init__(self, store: RunStore):
        self.store = store
        with store.connection() as connection:
            cursor = connection.cursor()
            if store.kind == "sqlserver":
                cursor.execute(SQLSERVER_BENCHMARK_TABLE)
            else:
                cursor.execute("""CREATE TABLE IF NOT EXISTS benchmark_records (
                    id VARCHAR(160) PRIMARY KEY, kind VARCHAR(30) NOT NULL,
                    payload LONGTEXT NOT NULL, revision INT NOT NULL DEFAULT 0)""")

    def get(self, record_id: str) -> dict | None:
        with self.store.connection() as connection:
            cursor = connection.cursor()
            self.store.execute(
                cursor,
                "SELECT payload, revision FROM benchmark_records WHERE id = ?",
                (record_id,),
            )
            row = cursor.fetchone()
        if row is None:
            return None
        result = json.loads(row[0])
        result["revision"] = row[1]
        return result

    def all(self, kind: str) -> list[dict]:
        with self.store.connection() as connection:
            cursor = connection.cursor()
            self.store.execute(
                cursor,
                "SELECT payload, revision FROM benchmark_records WHERE kind = ? ORDER BY id",
                (kind,),
            )
            rows = cursor.fetchall()
        records = []
        for payload, revision in rows:
            record = json.loads(payload)
            record["revision"] = revision
            records.append(record)
        return records

    def create(self, record_id: str, kind: str, record: dict) -> bool:
        payload = json.dumps(
            {key: value for key, value in record.items() if key != "revision"},
            ensure_ascii=False,
            sort_keys=True,
        )
        with self.store.connection() as connection:
            cursor = connection.cursor()
            parameters = (record_id, kind, payload)
            if self.store.kind == "sqlserver":
                self.store.execute(
                    cursor,
                    """INSERT INTO dbo.benchmark_records (id, kind, payload)
                    OUTPUT INSERTED.id SELECT ?, ?, ? WHERE NOT EXISTS (
                    SELECT 1 FROM dbo.benchmark_records WITH (UPDLOCK,HOLDLOCK) WHERE id=?)""",
                    parameters + (record_id,),
                )
                return cursor.fetchone() is not None
            verb = "INSERT IGNORE" if self.store.kind == "mysql" else "INSERT OR IGNORE"
            self.store.execute(
                cursor,
                f"{verb} INTO benchmark_records (id,kind,payload) VALUES (?,?,?)",
                parameters,
            )
            return cursor.rowcount == 1

    def replace(self, record_id: str, record: dict, revision: int) -> None:
        payload = json.dumps(
            {key: value for key, value in record.items() if key != "revision"},
            ensure_ascii=False,
            sort_keys=True,
        )
        with self.store.connection() as connection:
            cursor = connection.cursor()
            output = (
                "OUTPUT INSERTED.revision" if self.store.kind == "sqlserver" else ""
            )
            self.store.execute(
                cursor,
                f"UPDATE benchmark_records SET payload=?,revision=revision+1 {output} WHERE id=? AND revision=?",
                (payload, record_id, revision),
            )
            changed = cursor.fetchone() is not None if output else cursor.rowcount == 1
            if not changed:
                raise RevisionConflict(
                    "This record changed in another session. Reload it before saving."
                )

    def documents(self, experiment: dict | None = None) -> list[dict]:
        records = self.all("document")
        if experiment is not None:
            positions = {
                doc_id: index for index, doc_id in enumerate(experiment["document_ids"])
            }
            records = [record for record in records if record["id"] in positions]
            records.sort(key=lambda record: positions[record["id"]])
        return records

    def results(self, experiment_id: str) -> list[dict]:
        return [
            record
            for record in self.all("result")
            if record["experiment_id"] == experiment_id
        ]

    def reviews(self, experiment_id: str) -> list[dict]:
        return [
            record
            for record in self.all("review")
            if record["experiment_id"] == experiment_id
        ]
