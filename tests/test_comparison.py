"""Comparison correctness, source alignment and durable retry behavior."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

from sensitive_extractor.comparison import compare_entities
from sensitive_extractor.experiment import Experiment
from sensitive_extractor.extractor import SensitiveExtractor
from sensitive_extractor.llm import OpenAIExtractor, ProviderError, resolve_entities
from sensitive_extractor.storage import RunStore


def entity(start=0, end=5, label="PERSON", text="Անուշ"):
    return {"start": start, "end": end, "text": text, "label": label}


@pytest.mark.parametrize(
    ("other", "kind"),
    [
        (entity(), "match"),
        (entity(label="ORGANIZATION"), "label"),
        (entity(end=6), "boundary"),
        (entity(end=6, label="ORGANIZATION"), "boundary_and_label"),
    ],
)
def test_comparison_difference_types(other, kind):
    result = compare_entities([entity()], [other])
    assert result["rows"][0]["kind"] == kind
    assert result["differences"] == (kind != "match")


def test_aliases_and_missing_entities_are_occurrence_specific():
    result = compare_entities(
        [entity(label="ORG"), entity(10, 15)],
        [entity(label="ORGANIZATION"), entity(20, 25)],
    )
    assert [row["kind"] for row in result["rows"]] == ["match", "ner_only", "llm_only"]
    assert result["agreement_percent"] == 33.3
    assert (
        compare_entities([entity(label="MONEY")], [entity(label="FINANCIAL_AMOUNT")])[
            "matched"
        ]
        == 1
    )
    assert compare_entities([], [])["agreement_percent"] is None


def test_exact_match_reserved_before_boundary_pairing():
    result = compare_entities(
        [entity(0, 3), entity(4, 7)], [entity(2, 6), entity(0, 3)]
    )
    assert [row["kind"] for row in result["rows"]] == ["match", "boundary"]


def test_unicode_repeated_occurrences_and_invalid_provider_text():
    text = "🙂 Անուշ և Անուշ"
    items = [
        {"text": "Անուշ", "label": "PERSON", "occurrence": index} for index in (0, 1)
    ]
    resolved = resolve_entities(text, items, ["PERSON"])
    assert [item["start"] for item in resolved] == [2, 10]
    assert all(text[item["start"] : item["end"]] == item["text"] for item in resolved)
    with pytest.raises(ProviderError):
        resolve_entities(
            text, [{"text": "Missing", "label": "PERSON", "occurrence": 0}], ["PERSON"]
        )
    with pytest.raises(ProviderError):
        resolve_entities(text, items + items, ["PERSON"])


@pytest.mark.parametrize(
    "value, occurrence", [("Missing", 0), ("Անուշ", 1), ("Անուշ", 99), ("Անուշ", -1)]
)
def test_unaligned_openai_entries_remain_visible(value, occurrence):
    text = "Անուշ test@example.com"
    items = [
        {"text": value, "label": "PERSON", "occurrence": occurrence},
        {"text": "test@example.com", "label": "EMAIL", "occurrence": 0},
    ]
    resolved = resolve_entities(text, items, ["PERSON", "EMAIL"], strict=False)
    assert resolved[0]["text"] == "test@example.com"
    assert text[resolved[0]["start"] : resolved[0]["end"]] == resolved[0]["text"]
    assert resolved[1]["text"] == value
    assert resolved[1]["start"] is None
    assert resolved[1]["alignment_error"]
    comparison = compare_entities([resolved[0]], resolved)
    assert comparison["matched"] == 1
    assert comparison["differences"] == 1
    assert comparison["rows"][1]["kind"] == "llm_unaligned"
    assert comparison["agreement_percent"] == 50


class FakeProvider:
    model = "test-model"
    configured = True

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def extract(self, text):
        self.calls += 1
        if self.fail:
            raise ProviderError("Provider unavailable.")
        return {"entities": [], "model": self.model, "usage": {"input_tokens": 1}}


def test_sqlite_persists_complete_run_and_retries_do_not_call_provider(tmp_path):
    url = "sqlite:///" + str(tmp_path / "runs.db")
    store = RunStore(url)
    provider = FakeProvider()
    experiment = Experiment(SensitiveExtractor(nlp=None), store, provider)
    run_id = str(uuid4())
    result = experiment.run("Անուշը", run_id, True)
    assert result["status"] == "completed"
    assert result["comparison"]["differences"] > 0
    assert experiment.run("Անուշը", run_id, True) == result
    assert provider.calls == 1
    assert RunStore(url).get(run_id) == result
    assert store.recent()[0]["preview"] == "Անուշը"
    with pytest.raises(ValueError):
        experiment.run("Different input", run_id, True)


def test_provider_failure_retains_local_results(tmp_path):
    store = RunStore("sqlite:///" + str(tmp_path / "runs.db"))
    experiment = Experiment(
        SensitiveExtractor(nlp=None), store, FakeProvider(fail=True)
    )
    result = experiment.run("test@example.com", str(uuid4()), True)
    assert result["status"] == "failed"
    assert result["ner"][0]["label"] == "EMAIL"
    assert result["llm"] is None
    assert result["comparison"] is None
    assert store.get(result["id"])["error"] == "Provider unavailable."


def test_run_with_unaligned_openai_entry_is_completed_and_saved(tmp_path, monkeypatch):
    store = RunStore("sqlite:///" + str(tmp_path / "runs.db"))
    provider = FakeProvider()
    items = [{"text": "Invented name", "label": "PERSON", "occurrence": 0}]
    monkeypatch.setattr(
        provider,
        "extract",
        lambda text: {
            "entities": resolve_entities(text, items, ["PERSON"], strict=False),
            "model": provider.model,
        },
    )
    experiment = Experiment(SensitiveExtractor(nlp=None), store, provider)
    run = experiment.run("test@example.com", str(uuid4()), True)
    assert run["status"] == "completed"
    assert run["error"] is None
    assert run["llm"][0]["alignment_error"]
    assert run["comparison"]["differences"] == 2
    assert store.get(run["id"])["llm"][0]["start"] is None


def test_concurrent_same_id_is_saved_once(tmp_path):
    store = RunStore("sqlite:///" + str(tmp_path / "runs.db"))
    provider = FakeProvider()
    experiment = Experiment(SensitiveExtractor(nlp=None), store, provider)
    run_id = str(uuid4())
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(
            pool.map(
                lambda _: experiment.run("test@example.com", run_id, True), range(4)
            )
        )
    assert provider.calls == 1
    assert store.get(run_id)["status"] == "completed"


def test_openai_request_contract_and_source_validation(monkeypatch):
    openai = pytest.importorskip("openai")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    client = MagicMock()
    client.__enter__.return_value = client
    client.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=json.dumps(
            {"entities": [{"text": "Անուշ", "label": "PERSON", "occurrence": 0}]}
        ),
        model="test-model",
        id="test-response",
        usage=None,
    )
    constructor = MagicMock(return_value=client)
    monkeypatch.setattr(openai, "OpenAI", constructor)
    result = OpenAIExtractor({}, model="test-model").extract("Անուշ")
    assert result["entities"][0]["start"] == 0
    request = client.responses.create.call_args.kwargs
    assert request["store"] is False
    assert request["text"]["format"]["strict"] is True
    assert request["input"] == "Անուշ"
    client.responses.create.return_value.output_text = json.dumps(
        {
            "entities": [
                {"text": "Missing", "label": "PERSON", "occurrence": 0},
                {"text": "Անուշ", "label": "PERSON", "occurrence": 0},
            ]
        }
    )
    partial = OpenAIExtractor({}).extract("Անուշ")
    assert partial["entities"][0]["start"] == 0
    assert partial["entities"][1]["alignment_error"]
    client.responses.create.return_value.status = "incomplete"
    with pytest.raises(ProviderError):
        OpenAIExtractor({}).extract("Անուշ")
