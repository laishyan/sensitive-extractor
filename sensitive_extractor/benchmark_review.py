"""Human-authored gold annotations, validation and review sampling."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from .benchmark import load_experiment, now
from .benchmark_store import BenchmarkStore, RevisionConflict
from .comparison import canonical_label
from .highlight import LABEL_COLORS


def review_queue(
    store: BenchmarkStore, experiment_id: str, size: int = 30
) -> list[str]:
    key = "review_queue:" + experiment_id
    saved = store.get(key)
    if (
        saved is not None
        and saved.get("method_version") == 2
        and len(saved["document_ids"]) >= size
    ):
        return saved["document_ids"]
    results = [
        result
        for result in store.results(experiment_id)
        if result["status"] == "completed"
    ]
    exact = sorted(
        result["document_id"]
        for result in results
        if result["comparison"]["differences"] == 0
    )
    matches = exact + sorted(
        result["document_id"]
        for result in results
        if result["comparison"]["matched"] > 0 and result["document_id"] not in exact
    )
    differences = sorted(
        result["document_id"]
        for result in results
        if result["comparison"]["differences"] != 0
        and result["document_id"] not in matches[: size // 2]
    )
    chosen = matches[: size // 2] + differences[: size // 2]
    chosen += [doc_id for doc_id in matches + differences if doc_id not in chosen][
        : max(0, size - len(chosen))
    ]
    payload = {
        "experiment_id": experiment_id,
        "document_ids": chosen,
        "method_version": 2,
        "method": "Prefer exact-agreement texts, then texts with matched entities, and include disagreement cases. Fill from available completed cases when a category is scarce.",
        "available_exact_agreements": len(exact),
        "available_disagreements": len(differences),
    }
    if saved is None:
        store.create(key, "review_queue", payload)
    else:
        store.replace(key, payload, saved["revision"])
    return chosen


def save_review(
    store: BenchmarkStore, experiment_id: str, document_id: str, data: dict
) -> dict:
    experiment = load_experiment(store, experiment_id)
    if document_id not in experiment["document_ids"]:
        raise ValueError("The document does not belong to this experiment.")
    doc = store.get("document:" + document_id)
    labels = {
        canonical_label(label)
        for label in set(LABEL_COLORS) | set(experiment["phrases"])
    }
    entities = data.get("gold_entities")
    if not isinstance(entities, list) or len(entities) > 500:
        raise ValueError("gold_entities must be a list of at most 500 entities.")
    validated = []
    seen = set()
    for entity in entities:
        if not isinstance(entity, dict):
            raise ValueError("Each gold entity must be an object.")
        start, end = entity.get("start"), entity.get("end")
        label = canonical_label(str(entity.get("label", "")))
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(doc["text"])
        ):
            raise ValueError(
                "Gold offsets must be valid Python/Unicode character positions in the original text."
            )
        if label not in labels or entity.get("text") != doc["text"][start:end]:
            raise ValueError(
                "Gold text must match its source offsets and use a supported entity label."
            )
        if (start, end, label) in seen:
            raise ValueError("A gold entity was entered more than once.")
        seen.add((start, end, label))
        validated.append(
            {"start": start, "end": end, "text": entity["text"], "label": label}
        )
    complete = data.get("complete", False)
    reviewer = data.get("reviewed_by", "")
    notes = data.get("notes", "")
    if (
        type(complete) is not bool
        or not isinstance(reviewer, str)
        or not isinstance(notes, str)
    ):
        raise ValueError("Review completion, reviewer and notes have invalid types.")
    if len(reviewer) > 200 or len(notes) > 10000 or complete and not reviewer.strip():
        raise ValueError(
            "Completed reviews require a reviewer name. Keep names below 200 and notes below 10,000 characters."
        )
    key = f"review:{experiment_id}:{document_id}"
    previous = store.get(key)
    record = {
        "experiment_id": experiment_id,
        "document_id": document_id,
        "gold_entities": sorted(
            validated,
            key=lambda entity: (entity["start"], entity["end"], entity["label"]),
        ),
        "complete": complete,
        "reviewed_by": reviewer.strip(),
        "notes": notes,
        "updated_at": now(),
        "origin": "human_review",
    }
    if previous is None:
        if data.get("revision") is not None or not store.create(key, "review", record):
            raise RevisionConflict(
                "Another session saved this review. Reload it before saving."
            )
    else:
        if data.get("revision") != previous["revision"]:
            raise RevisionConflict(
                "Another session saved this review. Reload it before saving."
            )
        store.create(
            f"review_history:{experiment_id}:{document_id}:{previous['revision']}",
            "review_history",
            previous,
        )
        store.replace(key, record, previous["revision"])
    return store.get(key)


def import_reviews(store: BenchmarkStore, experiment_id: str, path: Path) -> int:
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        for row in rows:
            row["gold_entities"] = json.loads(row["gold_entities"])
            row["complete"] = str(row.get("complete", "")).lower() in (
                "true",
                "1",
                "yes",
            )
            row["revision"] = int(row["revision"]) if row.get("revision") else None
    else:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(rows, list):
        raise ValueError("The review file must contain a list of review objects.")
    completed = 0
    for row in rows:
        if row.get("complete"):
            save_review(store, experiment_id, row["document_id"], row)
            completed += 1
    return completed
