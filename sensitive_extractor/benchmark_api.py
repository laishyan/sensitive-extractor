"""Local dashboard integration for benchmark runs and human review."""

from __future__ import annotations

import mimetypes
import re
import threading
import uuid
from pathlib import Path

from .benchmark import PINNED_MODEL, Benchmark, load_experiment, ner_fingerprint
from .benchmark_metrics import summarize
from .benchmark_report import export_experiment
from .benchmark_review import review_queue, save_review
from .benchmark_store import BenchmarkStore
from .comparison import canonical_label
from .highlight import LABEL_COLORS
from .llm import OpenAIExtractor


class BenchmarkAPI:
    def __init__(self, experiment):
        self.experiment = experiment
        self.store = BenchmarkStore(experiment.store)
        self.thread = None
        self.lock = threading.Lock()
        self.active_id = None

    def get(self, path: str):
        parts = path.strip("/").split("/")
        if parts == ["api", "benchmark", "experiments"]:
            experiments = sorted(
                self.store.all("experiment"),
                key=lambda record: record["created_at"],
                reverse=True,
            )
            return {
                "experiments": [
                    {
                        key: item[key]
                        for key in ("id", "created_at", "status", "model", "ner_mode")
                    }
                    | {"documents": len(item["document_ids"])}
                    for item in experiments
                ]
            }
        if len(parts) < 3:
            raise ValueError("Invalid benchmark route.")
        experiment_id = str(uuid.UUID(parts[2]))
        experiment = load_experiment(self.store, experiment_id)
        if len(parts) == 3:
            docs = self.store.documents(experiment)
            results = self.store.results(experiment_id)
            reviews = self.store.reviews(experiment_id)
            reviewed = {
                review["document_id"] for review in reviews if review["complete"]
            }
            queue = review_queue(self.store, experiment_id)
            statuses = {result["document_id"]: result["status"] for result in results}
            return {
                "experiment": experiment,
                "summary": summarize(docs, results, reviews),
                "review_queue": queue,
                "documents": [
                    {
                        "id": doc["id"],
                        "topic": doc["topic"],
                        "length_bucket": doc["length_bucket"],
                        "status": statuses.get(doc["id"], "queued"),
                        "reviewed": doc["id"] in reviewed,
                        "in_review_queue": doc["id"] in queue,
                    }
                    for doc in docs
                ],
                "labels": sorted(
                    {
                        canonical_label(label)
                        for label in set(LABEL_COLORS) | set(experiment["phrases"])
                    }
                ),
            }
        if len(parts) == 5 and parts[3] == "document":
            doc_id = parts[4]
            if (
                not re.fullmatch("[0-9a-f]{64}", doc_id)
                or doc_id not in experiment["document_ids"]
            ):
                raise ValueError("Document not found in this benchmark.")
            return {
                "document": self.store.get("document:" + doc_id),
                "result": self.store.get(Benchmark.result_key(experiment_id, doc_id)),
                "review": self.store.get(f"review:{experiment_id}:{doc_id}"),
            }
        raise ValueError("Unknown benchmark route.")

    def post(self, path: str, data: dict) -> dict:
        if path == "/api/benchmark/review":
            review = save_review(
                self.store,
                str(uuid.UUID(data["experiment_id"])),
                data["document_id"],
                data,
            )
            return {"review": review}
        if path == "/api/benchmark/export":
            experiment_id = str(uuid.UUID(data["experiment_id"]))
            export_experiment(self.store, experiment_id)
            return {
                "report_url": f"/api/benchmark/{experiment_id}/download/report.html",
                "zip_url": f"/api/benchmark/{experiment_id}/download/benchmark.zip",
            }
        if path == "/api/benchmark/start":
            return self.start(data)
        raise ValueError("Unknown benchmark action.")

    def start(self, data: dict) -> dict:
        with self.lock:
            if self.thread is not None and self.thread.is_alive():
                return {"experiment_id": self.active_id, "status": "running"}
            if not self.experiment.provider.configured:
                raise ValueError("Configure OPENAI_API_KEY before running a benchmark.")
            if self.experiment.extractor.nlp is None:
                raise ValueError(
                    "Restart with the full Armenian NER model to run the benchmark."
                )
            experiment_id = str(uuid.UUID(data["request_id"]))
            resume_id = data.get("resume_id")
            provider = OpenAIExtractor(
                self.experiment.extractor.phrases, model=PINNED_MODEL
            )
            model_dir = Path(self.experiment.extractor.nlp.dir)
            benchmark = Benchmark(
                self.store,
                self.experiment.extractor,
                provider,
                ner_fingerprint(model_dir),
                self.experiment.lock,
            )
            if resume_id:
                experiment = load_experiment(self.store, str(uuid.UUID(resume_id)))
                provider.model = experiment["model"]
            else:
                documents = self.store.documents()
                if len(documents) < 200:
                    raise ValueError("Prepare at least 200 corpus texts first.")
                experiment = benchmark.create(documents, experiment_id)
            self.active_id = experiment["id"]

            def work():
                try:
                    benchmark.run(experiment["id"], retry_failed=bool(resume_id))
                    export_experiment(self.store, experiment["id"])
                except Exception as exc:
                    current = load_experiment(self.store, experiment["id"])
                    current.update(worker_error=str(exc))
                    self.store.replace(
                        "experiment:" + experiment["id"], current, current["revision"]
                    )

            self.thread = threading.Thread(target=work, daemon=True)
            self.thread.start()
            return {"experiment_id": self.active_id, "status": "running"}

    def download(self, path: str) -> tuple[bytes, str]:
        parts = path.strip("/").split("/")
        experiment_id = str(uuid.UUID(parts[2]))
        load_experiment(self.store, experiment_id)
        name = parts[-1]
        allowed = {
            "report.html",
            "summary.json",
            "manifest.json",
            "comparison_results.csv",
            "entity_comparisons.csv",
            "corpus.jsonl",
            "ner_results.jsonl",
            "gpt_results.jsonl",
            "review_queue.json",
            "review_queue.csv",
            "human_reviews.json",
            "benchmark.zip",
        }
        if len(parts) != 5 or parts[3] != "download" or name not in allowed:
            raise ValueError("Unknown export file.")
        root = Path("data") / "benchmarks" / experiment_id
        path = root.with_suffix(".zip") if name == "benchmark.zip" else root / name
        return path.read_bytes(), mimetypes.guess_type(name)[
            0
        ] or "application/octet-stream"
