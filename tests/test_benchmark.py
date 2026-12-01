"""Benchmark resumability, provenance, gold metrics and export regressions."""

from __future__ import annotations

import csv
import hashlib
import json
from types import SimpleNamespace

import pytest

from sensitive_extractor.benchmark import ENTITY_FIELDS, PINNED_MODEL, Benchmark
from sensitive_extractor.benchmark_metrics import evaluate, summarize
from sensitive_extractor.benchmark_report import export_experiment, write_csv
from sensitive_extractor.benchmark_review import review_queue, save_review
from sensitive_extractor.benchmark_store import BenchmarkStore, RevisionConflict
from sensitive_extractor.dataset import document, prepare_dataset
from sensitive_extractor.extractor import SensitiveExtractor
from sensitive_extractor.llm import ProviderError
from sensitive_extractor.nlp import build_pipeline
from sensitive_extractor.storage import RunStore


class Provider:
    configured = True
    model = PINNED_MODEL
    instructions = "Frozen unit-test extraction instructions."
    phrases = {}

    def __init__(self):
        self.calls = 0

    def extract(self, text):
        self.calls += 1
        return {
            "entities": [
                {
                    "start": 0,
                    "end": len(text),
                    "text": text,
                    "label": "EMAIL",
                    "source": "openai",
                }
            ],
            "model": self.model,
            "usage": {"input_tokens": 2, "output_tokens": 1, "total_tokens": 3},
        }


@pytest.fixture
def setup_benchmark(tmp_path):
    store = BenchmarkStore(RunStore("sqlite:///" + str(tmp_path / "benchmark.db")))
    documents = [
        document(text, {"kind": "synthetic", "title": "Unit test"}, "contacts")
        for text in ("a@example.com", "b@example.com")
    ]
    for doc in documents:
        store.create("document:" + doc["id"], "document", doc)
    provider = Provider()
    benchmark = Benchmark(
        store, SensitiveExtractor(nlp=None), provider, {"stanza_version": "test"}
    )
    experiment = benchmark.create(documents)
    return store, documents, provider, benchmark, experiment


def test_run_is_resumable_and_answers_share_schema(setup_benchmark):
    store, documents, provider, benchmark, experiment = setup_benchmark
    assert benchmark.run(experiment["id"], workers=2)["status"] == "completed"
    assert provider.calls == 2
    benchmark.run(experiment["id"])
    assert provider.calls == 2
    for result in store.results(experiment["id"]):
        assert result["comparison"]["differences"] == 0
        assert set(result["ner"][0]) == set(result["llm"][0]) == set(ENTITY_FIELDS)
    provider.instructions = "Changed prompt"
    with pytest.raises(ValueError, match="prompt changed"):
        benchmark.run(experiment["id"])
    assert store.documents(experiment)[0]["id"] == documents[0]["id"]


def test_resume_recovers_partially_initialized_results(setup_benchmark, monkeypatch):
    store, documents, provider, benchmark, _ = setup_benchmark
    experiment_id = "00000000-0000-0000-0000-000000000001"
    original_create = store.create

    def interrupt(record_id, kind, record):
        if kind == "result":
            raise RuntimeError("simulated initialization interruption")
        return original_create(record_id, kind, record)

    with monkeypatch.context() as patch:
        patch.setattr(store, "create", interrupt)
        with pytest.raises(RuntimeError):
            benchmark.create(documents, experiment_id)
    assert benchmark.run(experiment_id)["status"] == "completed"
    assert provider.calls == 2


def test_missing_corpus_releases_the_experiment_lease(setup_benchmark, monkeypatch):
    store, _, _, benchmark, experiment = setup_benchmark
    monkeypatch.setattr(store, "documents", lambda experiment: [])
    with pytest.raises(ValueError, match="missing"):
        benchmark.run(experiment["id"])
    saved = store.get("experiment:" + experiment["id"])
    assert saved["status"] == "incomplete"
    assert saved["lease_until"] == 0


def test_fatal_provider_error_stops_remaining_api_calls(setup_benchmark, monkeypatch):
    store, _, provider, benchmark, experiment = setup_benchmark

    def fail(text):
        provider.calls += 1
        raise ProviderError("Invalid test key", fatal=True)

    monkeypatch.setattr(provider, "extract", fail)
    assert benchmark.run(experiment["id"], workers=1)["status"] == "incomplete"
    assert provider.calls == 1
    assert sorted(result["status"] for result in store.results(experiment["id"])) == [
        "failed",
        "queued",
    ]


def test_gold_metrics_are_independent_of_model_agreement():
    gold = [{"start": 0, "end": 4, "text": "Արամ", "label": "PERSON"}]
    wrong = [{"start": 0, "end": 4, "text": "Արամ", "label": "ORGANIZATION"}]
    score = evaluate(wrong, gold)
    assert score == {"tp": 0, "fp": 1, "fn": 1, "precision": 0, "recall": 0, "f1": 0}
    assert evaluate([], [])["f1"] is None
    assert (
        evaluate(
            gold
            + [{"start": None, "end": None, "text": "invented", "label": "PERSON"}],
            gold,
        )["precision"]
        == 0.5
    )


def test_review_validation_and_revision_conflict(setup_benchmark):
    store, documents, _, benchmark, experiment = setup_benchmark
    benchmark.run(experiment["id"])
    doc = documents[0]
    annotation = {
        "gold_entities": [
            {"start": 0, "end": len(doc["text"]), "text": doc["text"], "label": "EMAIL"}
        ],
        "complete": True,
        "reviewed_by": "Unit-test reviewer",
        "notes": "Test fixture only",
        "revision": None,
    }
    saved = save_review(store, experiment["id"], doc["id"], annotation)
    assert saved["complete"]
    with pytest.raises(RevisionConflict):
        save_review(store, experiment["id"], doc["id"], annotation)
    annotation["revision"] = saved["revision"]
    annotation["gold_entities"][0]["text"] = "wrong source"
    with pytest.raises(ValueError, match="Gold text"):
        save_review(store, experiment["id"], doc["id"], annotation)
    summary = summarize(
        documents, store.results(experiment["id"]), store.reviews(experiment["id"])
    )
    assert summary["accuracy"]["ner"]["f1"] == 1
    assert summary["reviewed_texts"] == 1
    assert not summary["human_review_complete"]


def test_export_contains_real_answers_and_unreviewed_templates(
    setup_benchmark, tmp_path
):
    store, docs, _, benchmark, experiment = setup_benchmark
    benchmark.run(experiment["id"])
    output = export_experiment(store, experiment["id"], tmp_path / "export")
    assert len(list((output / "ner").glob("*.json"))) == len(docs)
    assert len(list((output / "gpt").glob("*.json"))) == len(docs)
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert summary["paired_completed"] == 2
    assert summary["accuracy"]["ner"] is None
    assert summary["usage"]["total_tokens"] == 6
    assert "Pending your human annotations" in (output / "report.html").read_text(
        encoding="utf-8"
    )
    reviews = json.loads((output / "review_queue.json").read_text(encoding="utf-8"))
    assert all(
        not review["complete"] and review["gold_entities"] == [] for review in reviews
    )
    assert output.with_suffix(".zip").is_file()


def test_dataset_is_deduplicated_sourced_and_repeatable(tmp_path):
    root = tmp_path / "data"
    folder = root / "arlis" / "example"
    (folder / "texts").mkdir(parents=True)
    metadata = []
    for index in range(2):
        text = f"Փաստաթուղթ {index} անձնական տվյալների մասին։ " * 40
        (folder / "texts" / f"{index}.txt").write_text(text, encoding="utf-8")
        metadata.append(
            {
                "id": str(index),
                "title": "Իրավական փաստաթուղթ",
                "url": f"https://example.com/{index}",
            }
        )
    (folder / "results.json").write_text(json.dumps(metadata), encoding="utf-8")
    store = BenchmarkStore(RunStore("sqlite:///" + str(tmp_path / "corpus.db")))
    records = prepare_dataset(store, root, 62)
    again = prepare_dataset(store, root, 62)
    assert [doc["id"] for doc in records] == [doc["id"] for doc in again]
    assert len(store.documents()) == 62
    for doc in records[:2]:
        text = (folder / "texts" / f"{doc['source']['act_id']}.txt").read_text(
            encoding="utf-8"
        )
        assert text[doc["source"]["start"] : doc["source"]["end"]] == doc["text"]
        assert hashlib.sha256(doc["text"].encode()).hexdigest() == doc["id"]


def test_csv_formulas_are_escaped_without_modifying_json(tmp_path):
    path = tmp_path / "export.csv"
    write_csv(path, [{"text": "=HYPERLINK(test)"}], ["text"])
    with path.open(encoding="utf-8-sig", newline="") as stream:
        assert list(csv.DictReader(stream))[0]["text"] == "'=HYPERLINK(test)"


def test_offline_pipeline_disables_downloads(monkeypatch):
    import sys
    from unittest.mock import MagicMock

    pipeline = MagicMock()
    monkeypatch.setitem(sys.modules, "stanza", SimpleNamespace(Pipeline=pipeline))
    build_pipeline(model_dir="test-models", offline=True)
    assert pipeline.call_args.kwargs["download_method"] is None


def test_review_queue_with_no_identical_answers_still_includes_matched_entities(
    setup_benchmark,
):
    store, _, _, benchmark, experiment = setup_benchmark
    benchmark.run(experiment["id"])
    for record in store.results(experiment["id"]):
        record["comparison"]["differences"] = 1
        store.replace(
            Benchmark.result_key(experiment["id"], record["document_id"]),
            record,
            record["revision"],
        )
    assert len(review_queue(store, experiment["id"])) == 2


def test_dashboard_review_and_download_endpoints(
    setup_benchmark, tmp_path, monkeypatch
):
    import threading
    import urllib.error
    import urllib.request

    from sensitive_extractor.server import build_server

    store, docs, provider, benchmark, experiment = setup_benchmark
    benchmark.run(experiment["id"])
    monkeypatch.chdir(tmp_path)
    httpd = build_server(
        port=0,
        extractor=SensitiveExtractor(nlp=None),
        store=store.store,
        provider=provider,
    )
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def request(path, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            base + path, data=body, headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.read()

    try:
        assert b"Gold entities" in request("/benchmark")
        dashboard = json.loads(request("/api/benchmark/" + experiment["id"]))
        assert dashboard["summary"]["paired_completed"] == 2
        annotation = {
            "experiment_id": experiment["id"],
            "document_id": docs[0]["id"],
            "gold_entities": [],
            "complete": False,
            "reviewed_by": "",
            "notes": "Draft only",
            "revision": None,
        }
        assert not json.loads(request("/api/benchmark/review", annotation))["review"][
            "complete"
        ]
        with pytest.raises(urllib.error.HTTPError) as conflict:
            request("/api/benchmark/review", annotation)
        assert conflict.value.code == 409
        exported = json.loads(
            request("/api/benchmark/export", {"experiment_id": experiment["id"]})
        )
        assert request(exported["zip_url"]).startswith(b"PK")
        assert b"Pending your human annotations" in request(exported["report_url"])
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
