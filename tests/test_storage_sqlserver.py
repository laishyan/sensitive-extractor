"""SQL Server DB-API behavior and migration timestamp preservation."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sensitive_extractor.storage import RunStore


@pytest.fixture
def sqlserver(monkeypatch):
    cursor = MagicMock()
    connection = MagicMock()
    connection.cursor.return_value = cursor
    connect = MagicMock(return_value=connection)
    monkeypatch.setitem(sys.modules, "pyodbc", SimpleNamespace(connect=connect))
    monkeypatch.setenv("SQLSERVER_CONNECTION_STRING", "SERVER=test;DATABASE=NERLab")
    store = RunStore("mssql://")
    connection.reset_mock()
    cursor.reset_mock()
    return store, connection, cursor, connect


def stored_run():
    return {
        "id": "saved-run",
        "created_at": "2026-11-24T19:10:00+00:00",
        "status": "completed",
        "input_text": "Անուշը 'quoted'",
        "ner": [],
        "comparison": {"differences": 0},
        "model": "test-model",
    }


def test_sqlserver_binds_unicode_and_does_not_replace_existing_runs(sqlserver):
    store, connection, cursor, connect = sqlserver
    run = stored_run()
    cursor.fetchone.return_value = (run["id"],)
    assert store.create(run)
    query, parameters = cursor.execute.call_args.args
    assert parameters[3] == "Անուշը 'quoted'"
    assert json.loads(parameters[4]) == run
    assert query.count("?") == len(parameters)
    assert run["input_text"] not in query
    assert parameters[-1] == run["id"]
    connect.assert_called_with("SERVER=test;DATABASE=NERLab", timeout=10)
    connection.commit.assert_called_once()
    connection.close.assert_called_once()
    cursor.fetchone.return_value = None
    assert not store.create(run)


def test_sqlserver_reads_payloads_and_recent_history(sqlserver):
    store, _, cursor, _ = sqlserver
    run = stored_run()
    serialized = json.dumps(run, ensure_ascii=False)
    cursor.fetchone.return_value = (serialized,)
    assert store.get(run["id"]) == run
    cursor.fetchall.return_value = [(serialized,)]
    assert store.recent()[0]["preview"] == run["input_text"]
    assert "TOP (50)" in cursor.execute.call_args.args[0]


def test_sqlserver_rolls_back_failed_writes(sqlserver):
    store, connection, cursor, _ = sqlserver
    cursor.execute.side_effect = RuntimeError("write failed")
    with pytest.raises(RuntimeError, match="write failed"):
        store.update(stored_run())
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    connection.close.assert_called_once()


def test_migrated_run_keeps_its_original_timestamp(tmp_path):
    store = RunStore("sqlite:///" + str(tmp_path / "runs.db"))
    run = stored_run()
    created_at = run["created_at"]
    assert store.create(run)
    assert store.get(run["id"])["created_at"] == created_at
