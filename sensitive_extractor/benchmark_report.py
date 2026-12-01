"""Export model answers, review materials and a printable analytical report."""

from __future__ import annotations

import base64
import csv
import html
import io
import json
import shutil
import tempfile
import threading
from pathlib import Path

from .benchmark import load_experiment, now
from .benchmark_metrics import human_errors, summarize
from .benchmark_review import review_queue
from .benchmark_store import BenchmarkStore

EXPORT_LOCK = threading.Lock()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, values: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(value, ensure_ascii=False) + "\n" for value in values),
        encoding="utf-8",
    )


def csv_value(value):
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(
            {key: csv_value(row.get(key)) for key in columns} for row in rows
        )


def table(headers: list[str], rows: list[list]) -> str:
    cells = "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return (
        "<table><thead><tr>"
        + "".join(f"<th>{html.escape(header)}</th>" for header in headers)
        + "</tr></thead><tbody>"
        + cells
        + "</tbody></table>"
    )


def chart_image(
    title: str, names: list[str], first: list[int], second: list[int] | None = None
) -> str:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(10, max(3, len(names) * 0.32)))
    positions = list(range(len(names)))
    if second is None:
        axis.barh(positions, first, color="#3156d3")
    else:
        axis.barh(
            [value - 0.18 for value in positions],
            first,
            height=0.35,
            label="NER",
            color="#3156d3",
        )
        axis.barh(
            [value + 0.18 for value in positions],
            second,
            height=0.35,
            label="GPT",
            color="#168865",
        )
        axis.legend()
    axis.set_yticks(positions, labels=names)
    axis.invert_yaxis()
    axis.set_xlabel("Count")
    axis.set_title(title)
    figure.tight_layout()
    stream = io.BytesIO()
    figure.savefig(stream, format="png", dpi=130)
    plt.close(figure)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f'<img alt="{html.escape(title)}" src="data:image/png;base64,{encoded}">'


def percent(value) -> str:
    return "Pending / undefined" if value is None else f"{value:.2f}%"


def render_report(
    experiment: dict,
    documents: list[dict],
    results: list[dict],
    reviews: list[dict],
    summary: dict,
) -> str:
    completed = [result for result in results if result["status"] == "completed"]
    doc_by_id = {doc["id"]: doc for doc in documents}
    overview = [
        ["Corpus texts", len(documents)],
        ["Successful paired comparisons", summary["paired_completed"]],
        ["Run states", json.dumps(summary["statuses"])],
        ["NER entities in paired runs", summary["ner_entities"]],
        ["GPT entities in paired runs", summary["gpt_entities"]],
        ["Exact matched entities", summary["matched_entities"]],
        ["Overall entity agreement", percent(summary["entity_agreement_percent"])],
        ["Texts with identical answers", summary["full_match_texts"]],
        ["Full-text agreement", percent(summary["full_match_percent"])],
        ["Completed human reviews", summary["reviewed_texts"]],
        ["Reviewed identical-answer texts", summary["reviewed_matching_texts"]],
        [
            "Reviewed texts containing matched entities",
            summary["reviewed_texts_with_entity_matches"],
        ],
        ["Reviewed disagreement texts", summary["reviewed_disagreement_texts"]],
        [
            "Human review acceptance",
            "Complete"
            if summary["human_review_complete"]
            else "Pending human adjudication",
        ],
    ]
    sections = [
        "<h2>Measured results</h2>",
        table(["Measure", "Value"], overview),
        "<p>Agreement measures consistency between two model answers. Accuracy is evaluated only against completed human annotations. Failed and queued runs are excluded from paired-comparison denominators.</p>",
        "<h2>Corpus and provenance</h2>",
        table(
            ["Source type", "Texts"],
            [[name, count] for name, count in summary["corpus_sources"].items()],
        ),
        "<p>The corpus combines contiguous excerpts from the existing ARLIS document collection with clearly marked artificial examples covering contacts, finance, health, education, employment, travel, identity, addresses, business, technology, legal and general text. Source URLs, offsets, source hashes and text hashes are exported. Training-set overlap is unknown. This is a development benchmark; generalization to other domains requires additional sourced data.</p><p>Length groups are short (up to 300 characters), medium (301–700) and long (over 700). Complexity is a proxy: simple texts have at most 300 characters and at most two Armenian sentence terminators; other texts are classified as complex.</p>",
        chart_image(
            "Corpus topics",
            list(summary["corpus_topics"]),
            list(summary["corpus_topics"].values()),
        ),
        "<h2>Entity categories</h2>",
        table(
            ["Entity type", "NER", "GPT", "Exact matches"],
            [
                [label, counts["ner"], counts["gpt"], counts["matches"]]
                for label, counts in summary["by_entity_type"].items()
            ],
        ),
    ]
    top_labels = sorted(
        summary["by_entity_type"],
        key=lambda label: (
            summary["by_entity_type"][label]["ner"]
            + summary["by_entity_type"][label]["gpt"]
        ),
        reverse=True,
    )[:15]
    if top_labels:
        sections.append(
            chart_image(
                "Entity counts by model (top categories)",
                top_labels,
                [summary["by_entity_type"][label]["ner"] for label in top_labels],
                [summary["by_entity_type"][label]["gpt"] for label in top_labels],
            )
        )
    sections.extend(
        [
            "<h2>Disagreement categories</h2>",
            table(
                ["Category", "Comparison rows"],
                [[name, count] for name, count in summary["difference_types"].items()],
            ),
        ]
    )
    categories = {
        name: count
        for name, count in summary["difference_types"].items()
        if name != "match"
    }
    if categories:
        sections.append(
            chart_image(
                "Disagreement categories", list(categories), list(categories.values())
            )
        )
    for field, buckets in summary["by_text_group"].items():
        sections.extend(
            [
                f"<h2>Analysis by {html.escape(field.replace('_', ' '))}</h2>",
                table(
                    ["Group", "Paired texts", "Full matches", "Entity agreement"],
                    [
                        [
                            name,
                            values["texts"],
                            values["full_matches"],
                            percent(
                                100 * values["matches"] / values["rows"]
                                if values["rows"]
                                else None
                            ),
                        ]
                        for name, values in buckets.items()
                    ],
                ),
            ]
        )
    sections.append("<h2>Human-adjudicated Precision, Recall and F1</h2>")
    if summary["reviewed_texts"]:
        sections.append(
            table(
                ["Model", "TP", "FP", "FN", "Precision", "Recall", "F1"],
                [
                    [
                        model.upper(),
                        metric["tp"],
                        metric["fp"],
                        metric["fn"],
                        percent(
                            100 * metric["precision"]
                            if metric["precision"] is not None
                            else None
                        ),
                        percent(
                            100 * metric["recall"]
                            if metric["recall"] is not None
                            else None
                        ),
                        percent(
                            100 * metric["f1"] if metric["f1"] is not None else None
                        ),
                    ]
                    for model, metric in summary["accuracy"].items()
                ],
            )
        )
        for model, labels in summary["accuracy_by_entity_type"].items():
            sections.append(f"<h3>{model.upper()} accuracy by entity category</h3>")
            sections.append(
                table(
                    ["Type", "TP", "FP", "FN", "Precision", "Recall", "F1"],
                    [
                        [
                            label,
                            metric["tp"],
                            metric["fp"],
                            metric["fn"],
                            percent(
                                100 * metric["precision"]
                                if metric["precision"] is not None
                                else None
                            ),
                            percent(
                                100 * metric["recall"]
                                if metric["recall"] is not None
                                else None
                            ),
                            percent(
                                100 * metric["f1"] if metric["f1"] is not None else None
                            ),
                        ]
                        for label, metric in labels.items()
                    ],
                )
            )
    else:
        sections.append(
            "<p><strong>Pending your human annotations.</strong> No Precision, Recall or F1 scores have been invented. Review at least 30 texts, covering agreement and disagreement cases, then regenerate the report.</p>"
        )
    sections.append(
        "<p>Precision = TP / (TP + FP). Recall = TP / (TP + FN). F1 = 2TP / (2TP + FP + FN). Offsets, canonical labels and source substrings must match exactly. Unaligned GPT outputs count as false positives against gold annotations. Undefined denominators are reported as undefined.</p>"
    )
    sections.append("<h2>Concrete disagreement examples requiring review</h2>")
    examples = []
    seen_kinds = set()
    for result in sorted(completed, key=lambda item: item["document_id"]):
        for row in result["comparison"]["rows"]:
            if row["kind"] == "match" or row["kind"] in seen_kinds:
                continue
            seen_kinds.add(row["kind"])
            doc = doc_by_id[result["document_id"]]
            examples.append(
                [
                    row["kind"],
                    doc["id"][:12],
                    doc["text"][:500],
                    json.dumps(row["ner"], ensure_ascii=False),
                    json.dumps(row["llm"], ensure_ascii=False),
                ]
            )
    sections.append(
        table(["Disagreement", "Text ID", "Input excerpt", "NER", "GPT"], examples)
    )
    sections.append(
        "<p>These are differences to investigate. A model is judged wrong only after comparison with your reviewed gold labels. The entity comparison CSV contains every occurrence and its exact offsets.</p>"
    )
    adjudicated = human_errors(results, reviews)
    sections.append("<h2>Confirmed model errors against human gold labels</h2>")
    sections.append(
        table(
            ["Model", "Error", "Document", "Entity", "Label", "Reviewer notes"],
            [
                [
                    item["model"],
                    item["error_kind"],
                    item["document_id"][:12],
                    item["text"],
                    item["label"],
                    item["notes"],
                ]
                for item in adjudicated[:30]
            ],
        )
        if summary["reviewed_texts"]
        else "<p>Pending human review. Confirmed errors will be exported to human_errors.csv.</p>"
    )
    failures = [
        [result["document_id"], result["status"], result.get("error")]
        for result in results
        if result["status"] != "completed"
    ]
    sections.extend(
        [
            "<h2>Failures and incomplete work</h2>",
            table(["Text ID", "State", "Error"], failures)
            if failures
            else "<p>All corpus texts have successful paired results.</p>",
        ]
    )
    sections.extend(
        [
            "<h2>Reproducibility</h2>",
            table(
                ["Setting", "Recorded value"],
                [
                    ["Experiment", experiment["id"]],
                    ["GPT snapshot", experiment["model"]],
                    ["Prompt version", experiment["prompt_version"]],
                    ["Prompt SHA-256", experiment["prompt_sha256"]],
                    ["NER mode", experiment["ner_mode"]],
                    ["Stanza version", experiment["ner_fingerprint"]["stanza_version"]],
                    ["JSON schema", experiment["schema_version"]],
                    ["Recorded successful-response token usage", summary["usage"]],
                ],
            ),
        ]
    )
    sections.append(
        "<p>The manifest contains the exact prompt, phrase configuration, text IDs and hashes of NER source files and model weights. New NER versions require a new experiment on the same corpus. Resume skips saved successful results. Transient failures have bounded retries; unresolved states remain visible. Token totals cover saved successful responses and can undercount failed or interrupted provider calls.</p>"
    )
    title = f"Armenian NER benchmark · {experiment['id'][:8]}"
    return (
        "<!doctype html><html lang='en'><meta charset='utf-8'><title>"
        + title
        + "</title><style>body{font:16px/1.6 'Segoe UI',Arial,sans-serif;color:#17243a;max-width:1250px;padding:32px;margin:auto}h1,h2{color:#2446a1}table{border-collapse:collapse;width:100%;margin:18px 0;font-size:14px}th,td{border:1px solid #cbd5e1;padding:9px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#eef2fa}img{max-width:100%;height:auto}p{max-width:1100px}@media print{body{padding:0}h2{break-after:avoid}tr,img{break-inside:avoid}}</style><h1>"
        + title
        + "</h1><p>Generated "
        + now()
        + "</p>"
        + "".join(sections)
        + "</html>"
    )


def export_experiment(
    store: BenchmarkStore, experiment_id: str, output: Path | None = None
) -> Path:
    with EXPORT_LOCK:
        experiment = load_experiment(store, experiment_id)
        documents = store.documents(experiment)
        results = store.results(experiment_id)
        reviews = store.reviews(experiment_id)
        summary = summarize(documents, results, reviews)
        output = (output or Path("data") / "benchmarks" / experiment_id).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        # Prepare complete files before replacing the existing export directory's contents.
        with tempfile.TemporaryDirectory(
            prefix="ner-export-", dir=output.parent
        ) as temporary:
            staging = Path(temporary)
            write_json(staging / "manifest.json", experiment)
            write_json(staging / "summary.json", summary)
            write_jsonl(staging / "corpus.jsonl", documents)
            by_id = {result["document_id"]: result for result in results}
            ner_answers, gpt_answers, comparisons, entity_rows = [], [], [], []
            (staging / "ner").mkdir()
            (staging / "gpt").mkdir()
            for doc in documents:
                result = by_id.get(
                    doc["id"],
                    {"status": "queued", "ner": None, "llm": None, "comparison": None},
                )
                for field, target, folder, model in (
                    ("ner", ner_answers, "ner", "stanza+rules"),
                    ("llm", gpt_answers, "gpt", experiment["model"]),
                ):
                    answer = {
                        "schema_version": experiment["schema_version"],
                        "experiment_id": experiment_id,
                        "document_id": doc["id"],
                        "text": doc["text"],
                        "source": doc["source"],
                        "model": model,
                        "status": "completed"
                        if result.get(field) is not None
                        else result["status"],
                        "entities": result.get(field),
                        "error": result.get("error")
                        if result.get(field) is None
                        else None,
                    }
                    target.append(answer)
                    write_json(staging / folder / (doc["id"] + ".json"), answer)
                comparison = result.get("comparison") or {}
                comparisons.append(
                    {
                        "document_id": doc["id"],
                        "source": doc["source"],
                        "topic": doc["topic"],
                        "length": doc["length"],
                        "length_bucket": doc["length_bucket"],
                        "complexity": doc["complexity"],
                        "input_text": doc["text"],
                        "ner_answer": result.get("ner"),
                        "gpt_answer": result.get("llm"),
                        "comparison_rows": comparison.get("rows"),
                        "status": result["status"],
                        "ner_count": len(result["ner"])
                        if result.get("ner") is not None
                        else None,
                        "gpt_count": len(result["llm"])
                        if result.get("llm") is not None
                        else None,
                        "matched": comparison.get("matched"),
                        "differences": comparison.get("differences"),
                        "agreement_percent": comparison.get("agreement_percent"),
                        "error": result.get("error"),
                    }
                )
                for row in comparison.get("rows", []):
                    ner, gpt = row["ner"] or {}, row["llm"] or {}
                    entity_rows.append(
                        {
                            "document_id": doc["id"],
                            "kind": row["kind"],
                            "ner_text": ner.get("text"),
                            "ner_label": ner.get("label"),
                            "ner_start": ner.get("start"),
                            "ner_end": ner.get("end"),
                            "gpt_text": gpt.get("text"),
                            "gpt_label": gpt.get("label"),
                            "gpt_start": gpt.get("start"),
                            "gpt_end": gpt.get("end"),
                            "alignment_error": gpt.get("alignment_error"),
                        }
                    )
            write_jsonl(staging / "ner_results.jsonl", ner_answers)
            write_jsonl(staging / "gpt_results.jsonl", gpt_answers)
            write_jsonl(staging / "comparisons.jsonl", results)
            write_csv(
                staging / "comparison_results.csv",
                comparisons,
                list(comparisons[0]) if comparisons else ["document_id"],
            )
            write_csv(
                staging / "entity_comparisons.csv",
                entity_rows,
                [
                    "document_id",
                    "kind",
                    "ner_text",
                    "ner_label",
                    "ner_start",
                    "ner_end",
                    "gpt_text",
                    "gpt_label",
                    "gpt_start",
                    "gpt_end",
                    "alignment_error",
                ],
            )
            review_ids = review_queue(store, experiment_id)
            reviewed_by_id = {review["document_id"]: review for review in reviews}
            template = []
            for doc in documents:
                if doc["id"] in review_ids:
                    reviewed = reviewed_by_id.get(doc["id"], {})
                    template.append(
                        {
                            "document_id": doc["id"],
                            "text": doc["text"],
                            "source": doc["source"],
                            "gold_entities": reviewed.get("gold_entities", []),
                            "complete": reviewed.get("complete", False),
                            "reviewed_by": reviewed.get("reviewed_by", ""),
                            "notes": reviewed.get("notes", ""),
                            "revision": reviewed.get("revision"),
                        }
                    )
            write_json(staging / "review_queue.json", template)
            write_csv(
                staging / "review_queue.csv",
                template,
                [
                    "document_id",
                    "text",
                    "source",
                    "gold_entities",
                    "complete",
                    "reviewed_by",
                    "notes",
                    "revision",
                ],
            )
            write_json(staging / "human_reviews.json", reviews)
            write_csv(
                staging / "human_errors.csv",
                human_errors(results, reviews),
                [
                    "document_id",
                    "model",
                    "error_kind",
                    "start",
                    "end",
                    "label",
                    "text",
                    "reviewed_by",
                    "notes",
                ],
            )
            (staging / "report.html").write_text(
                render_report(experiment, documents, results, reviews, summary),
                encoding="utf-8",
            )
            output.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix="ner-archive-", dir=output.parent
            ) as zipped:
                archive = Path(
                    shutil.make_archive(
                        str(Path(zipped) / "benchmark"), "zip", root_dir=staging
                    )
                )
                for path in staging.iterdir():
                    target = output / path.name
                    if path.is_dir():
                        shutil.copytree(path, target, dirs_exist_ok=True)
                    else:
                        path.replace(target)
                archive.replace(output.with_name(output.name + ".zip"))
        return output
