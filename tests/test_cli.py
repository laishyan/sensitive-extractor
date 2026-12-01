"""Smoke tests for the extractor's command-line entry point."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest


def _extract_json(text: str, *options: str) -> dict:
    result = subprocess.run(
        [sys.executable, "-m", "sensitive_extractor", "--text", text, "--json", *options],
        capture_output=True,
        encoding="utf-8",
        timeout=180,
    )
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert output["text"] == text
    for entity in output["entities"]:
        assert text[entity["start"] : entity["end"]] == entity["text"]
    return output


def test_cli_extracts_armenian_text_without_model():
    text = "Փոխանցեցի 100000 դրամ։ Էլ․ փոստ՝ test@example.com։"
    output = _extract_json(text, "--no-ner")
    entities = {(entity["text"], entity["label"]) for entity in output["entities"]}
    assert ("100000", "FINANCIAL_AMOUNT") in entities
    assert ("test@example.com", "EMAIL") in entities


@pytest.mark.skipif(
    os.environ.get("SENSITIVE_EXTRACTOR_TEST_STANZA") != "1",
    reason="enable the Armenian Stanza test with python scripts/check.py --with-model",
)
def test_cli_uses_armenian_stanza_model():
    output = _extract_json("Երևանը Հայաստանի մայրաքաղաքն է։")
    assert any(entity["source"] == "ner" for entity in output["entities"])
