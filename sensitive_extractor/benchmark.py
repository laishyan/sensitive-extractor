"""Resumable, versioned benchmarks of a fixed database corpus."""

from __future__ import annotations

import hashlib
import importlib.metadata
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from .benchmark_store import BenchmarkStore, RevisionConflict
from .comparison import canonical_label, compare_entities
from .llm import PROMPT_VERSION, ProviderError

SCHEMA_VERSION = "benchmark-v1"
PINNED_MODEL = "gpt-4.1-mini-2025-04-14"
ENTITY_FIELDS = (
    "start",
    "end",
    "text",
    "label",
    "source",
    "confidence",
    "occurrence",
    "alignment_error",
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ner_fingerprint(model_dir: Path | None) -> dict:
    package = Path(__file__).parent
    names = (
        "extractor.py",
        "rules.py",
        "lexicon.py",
        "personal_data.py",
        "model.py",
        "nlp.py",
    )
    fingerprints = {name: file_hash(package / name) for name in names}
    models = {}
    if model_dir is not None:
        for path in sorted((model_dir / "hy").rglob("*.pt")):
            models[str(path.relative_to(model_dir))] = file_hash(path)
        index = model_dir / "resources.json"
        if index.is_file():
            models["resources.json"] = file_hash(index)
    try:
        stanza_version = importlib.metadata.version("stanza")
    except importlib.metadata.PackageNotFoundError:
        stanza_version = None
    return {
        "source_sha256": fingerprints,
        "model_sha256": models,
        "stanza_version": stanza_version,
    }


def normalize_entities(entities: list[dict]) -> list[dict]:
    normalized = []
    for entity in entities:
        item = {field: entity.get(field) for field in ENTITY_FIELDS}
        item["label"] = canonical_label(entity["label"])
        normalized.append(item)
    return normalized


def load_experiment(store: BenchmarkStore, experiment_id: str) -> dict:
    experiment = store.get("experiment:" + str(uuid.UUID(experiment_id)))
    if experiment is None:
        raise ValueError("Benchmark experiment not found.")
    return experiment


class Benchmark:
    def __init__(
        self,
        store: BenchmarkStore,
        extractor,
        provider,
        fingerprint: dict,
        extraction_lock=None,
    ):
        self.store = store
        self.extractor = extractor
        self.provider = provider
        self.fingerprint = fingerprint
        self.extraction_lock = extraction_lock or threading.Lock()
        self.stop = threading.Event()

    def create(self, documents: list[dict], experiment_id: str | None = None) -> dict:
        if not documents or len({doc["id"] for doc in documents}) != len(documents):
            raise ValueError("A benchmark needs distinct corpus documents.")
        experiment = {
            "id": str(uuid.UUID(experiment_id)) if experiment_id else str(uuid.uuid4()),
            "created_at": now(),
            "status": "pending",
            "document_ids": [doc["id"] for doc in documents],
            "schema_version": SCHEMA_VERSION,
            "prompt": self.provider.instructions,
            "prompt_sha256": hashlib.sha256(
                self.provider.instructions.encode()
            ).hexdigest(),
            "prompt_version": PROMPT_VERSION,
            "model": self.provider.model,
            "phrases": self.provider.phrases,
            "ner_fingerprint": self.fingerprint,
            "ner_mode": "stanza + rules"
            if self.extractor.nlp is not None
            else "rules only",
            "notes": "Model agreement is independent of human-adjudicated accuracy. Training overlap of source documents is unknown.",
            "entity_fields": list(ENTITY_FIELDS),
            "lease_token": None,
            "lease_until": 0,
        }
        if not self.store.create(
            "experiment:" + experiment["id"], "experiment", experiment
        ):
            return load_experiment(self.store, experiment["id"])
        self._prepare_results(experiment["id"], documents)
        return load_experiment(self.store, experiment["id"])

    def _prepare_results(self, experiment_id: str, documents: list[dict]) -> None:
        for doc in documents:
            record = {
                "experiment_id": experiment_id,
                "document_id": doc["id"],
                "status": "queued",
                "ner": None,
                "llm": None,
                "comparison": None,
                "error": None,
                "attempts": 0,
            }
            self.store.create(
                self.result_key(experiment_id, doc["id"]), "result", record
            )

    @staticmethod
    def result_key(experiment_id: str, document_id: str) -> str:
        return f"result:{experiment_id}:{document_id}"

    def _claim_experiment(self, experiment_id: str, recover: bool) -> str:
        experiment = load_experiment(self.store, experiment_id)
        if (
            experiment["prompt"] != self.provider.instructions
            or experiment["model"] != self.provider.model
        ):
            raise ValueError("The model or prompt changed. Create a new experiment.")
        if experiment["ner_fingerprint"] != self.fingerprint:
            raise ValueError(
                "The NER code or weights changed. Create a new experiment."
            )
        if experiment.get("lease_until", 0) > time.time() and not recover:
            raise ValueError(
                "This experiment is already running. Use --recover only after its previous process has stopped."
            )
        token = str(uuid.uuid4())
        experiment.update(
            status="running",
            lease_token=token,
            lease_until=time.time() + 600,
            worker_error=None,
        )
        self.store.replace(
            "experiment:" + experiment_id, experiment, experiment["revision"]
        )
        return token

    def _renew(self, experiment_id: str, token: str, status: str = "running") -> None:
        experiment = load_experiment(self.store, experiment_id)
        if experiment["lease_token"] != token:
            self.stop.set()
            raise RevisionConflict("The experiment is owned by another process.")
        experiment.update(
            status=status, lease_until=time.time() + 600 if status == "running" else 0
        )
        if status != "running":
            experiment.update(lease_token=None, finished_at=now())
        self.store.replace(
            "experiment:" + experiment_id, experiment, experiment["revision"]
        )

    def _run_document(self, experiment_id: str, doc: dict, retry_failed: bool) -> dict:
        key = self.result_key(experiment_id, doc["id"])
        result = self.store.get(key)
        if result["status"] == "completed" or self.stop.is_set():
            return result
        if result["status"] == "failed" and not retry_failed:
            return result
        revision = result["revision"]
        result.update(status="running", error=None, started_at=now())
        self.store.replace(key, result, revision)
        result = self.store.get(key)
        started = time.perf_counter()
        try:
            if hashlib.sha256(doc["text"].encode()).hexdigest() != doc["id"]:
                raise ValueError("The corpus text changed after it was registered.")
            if result["ner"] is None:
                with self.extraction_lock:
                    spans = self.extractor.extract(doc["text"])
                result["ner"] = normalize_entities([span.to_dict() for span in spans])
                result["ner_ms"] = round((time.perf_counter() - started) * 1000, 1)
                self.store.replace(key, result, result["revision"])
                result = self.store.get(key)
            for attempt in range(3):
                if self.stop.is_set():
                    result["status"] = "queued"
                    break
                result["attempts"] += 1
                result["api_started_at"] = now()
                self.store.replace(key, result, result["revision"])
                result = self.store.get(key)
                api_started = time.perf_counter()
                try:
                    answer = self.provider.extract(doc["text"])
                    if answer["model"] != self.provider.model:
                        raise ProviderError(
                            "The returned model version differs from the frozen benchmark model.",
                            fatal=True,
                        )
                    result["llm"] = normalize_entities(answer["entities"])
                    result.update(
                        model=answer["model"],
                        usage=answer.get("usage", {}),
                        response_id=answer.get("response_id"),
                    )
                    result["llm_ms"] = round(
                        (time.perf_counter() - api_started) * 1000, 1
                    )
                    result["comparison"] = compare_entities(
                        result["ner"], result["llm"]
                    )
                    result.update(status="completed", error=None)
                    break
                except ProviderError as exc:
                    result.update(status="failed", error=str(exc))
                    if exc.fatal:
                        self.stop.set()
                    if not exc.retryable or exc.fatal or attempt == 2:
                        break
                    time.sleep(2 ** (attempt + 1))
        except Exception as exc:
            result.update(
                status="failed",
                error=f"{type(exc).__name__}: local extraction or benchmark validation failed.",
            )
        result.update(
            finished_at=now(),
            elapsed_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        self.store.replace(key, result, result["revision"])
        return result

    def run(
        self,
        experiment_id: str,
        workers: int = 3,
        retry_failed: bool = False,
        recover: bool = False,
        progress=None,
    ) -> dict:
        if not self.provider.configured:
            raise ValueError("OPENAI_API_KEY is required for a paired benchmark.")
        self.stop.clear()
        token = self._claim_experiment(experiment_id, recover)
        experiment = load_experiment(self.store, experiment_id)
        documents = self.store.documents(experiment)
        finished = False
        try:
            if len(documents) != len(experiment["document_ids"]):
                raise ValueError("Some corpus documents are missing from the database.")
            self._prepare_results(experiment_id, documents)
            with ThreadPoolExecutor(max_workers=max(1, min(workers, 8))) as pool:
                futures = [
                    pool.submit(self._run_document, experiment_id, doc, retry_failed)
                    for doc in documents
                ]
                for completed, future in enumerate(as_completed(futures), 1):
                    result = future.result()
                    self._renew(experiment_id, token)
                    if progress:
                        progress(completed, len(documents), result)
            finished = True
        finally:
            counts = Counter(
                result["status"] for result in self.store.results(experiment_id)
            )
            status = (
                "completed"
                if finished and counts["completed"] == len(experiment["document_ids"])
                else "incomplete"
            )
            self._renew(experiment_id, token, status)
        return load_experiment(self.store, experiment_id)
