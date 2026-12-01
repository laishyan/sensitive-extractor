"""Agreement statistics and gold-standard exact-span evaluation."""

from __future__ import annotations

from collections import Counter, defaultdict

from .comparison import canonical_label


def entity_key(entity: dict) -> tuple:
    return (
        entity.get("start"),
        entity.get("end"),
        canonical_label(entity["label"]),
        entity["text"],
    )


def scores(tp: int, fp: int, fn: int) -> dict:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
    }


def evaluate(predictions: list[dict], gold: list[dict]) -> dict:
    predicted = Counter(entity_key(entity) for entity in predictions)
    expected = Counter(entity_key(entity) for entity in gold)
    tp = sum((predicted & expected).values())
    return scores(tp, sum(predicted.values()) - tp, sum(expected.values()) - tp)


def human_errors(results: list[dict], reviews: list[dict]) -> list[dict]:
    by_id = {
        result["document_id"]: result
        for result in results
        if result["status"] == "completed"
    }
    errors = []
    for review in reviews:
        if not review.get("complete") or review["document_id"] not in by_id:
            continue
        expected = Counter(entity_key(entity) for entity in review["gold_entities"])
        for model, field in (("ner", "ner"), ("gpt", "llm")):
            predicted = Counter(
                entity_key(entity) for entity in by_id[review["document_id"]][field]
            )
            for kind, entries in (
                ("false_positive", predicted - expected),
                ("false_negative", expected - predicted),
            ):
                for start, end, label, text in entries.elements():
                    errors.append(
                        {
                            "document_id": review["document_id"],
                            "model": model,
                            "error_kind": kind,
                            "start": start,
                            "end": end,
                            "label": label,
                            "text": text,
                            "reviewed_by": review["reviewed_by"],
                            "notes": review.get("notes", ""),
                        }
                    )
    return errors


def summarize(documents: list[dict], results: list[dict], reviews: list[dict]) -> dict:
    doc_by_id = {doc["id"]: doc for doc in documents}
    paired = [
        result
        for result in results
        if result["status"] == "completed" and result["llm"] is not None
    ]
    result_by_id = {result["document_id"]: result for result in paired}
    differences = Counter()
    by_type = defaultdict(lambda: {"ner": 0, "gpt": 0, "matches": 0})
    groups = {
        field: defaultdict(
            lambda: {"texts": 0, "full_matches": 0, "matches": 0, "rows": 0}
        )
        for field in ("topic", "length_bucket", "complexity")
    }
    matched = total_rows = full_matches = 0
    for result in paired:
        comparison = result["comparison"]
        matched += comparison["matched"]
        total_rows += len(comparison["rows"])
        full_matches += comparison["differences"] == 0
        for entity in result["ner"]:
            by_type[canonical_label(entity["label"])]["ner"] += 1
        for entity in result["llm"]:
            by_type[canonical_label(entity["label"])]["gpt"] += 1
        for row in comparison["rows"]:
            differences[row["kind"]] += 1
            if row["kind"] == "match":
                by_type[canonical_label(row["ner"]["label"])]["matches"] += 1
        doc = doc_by_id[result["document_id"]]
        for field, buckets in groups.items():
            bucket = buckets[doc[field]]
            bucket["texts"] += 1
            bucket["full_matches"] += comparison["differences"] == 0
            bucket["matches"] += comparison["matched"]
            bucket["rows"] += len(comparison["rows"])
    valid_reviews = [
        review
        for review in reviews
        if review.get("complete") and review["document_id"] in result_by_id
    ]
    accuracy = {}
    accuracy_by_type = {}
    for model, field in (("ner", "ner"), ("gpt", "llm")):
        total = Counter()
        label_totals = defaultdict(Counter)
        for review in valid_reviews:
            predicted = result_by_id[review["document_id"]][field]
            gold = review["gold_entities"]
            measurement = evaluate(predicted, gold)
            total.update({name: measurement[name] for name in ("tp", "fp", "fn")})
            labels = {canonical_label(entity["label"]) for entity in predicted + gold}
            for label in labels:
                measurement = evaluate(
                    [
                        entity
                        for entity in predicted
                        if canonical_label(entity["label"]) == label
                    ],
                    [
                        entity
                        for entity in gold
                        if canonical_label(entity["label"]) == label
                    ],
                )
                label_totals[label].update(
                    {name: measurement[name] for name in ("tp", "fp", "fn")}
                )
        accuracy[model] = (
            scores(total["tp"], total["fp"], total["fn"]) if valid_reviews else None
        )
        accuracy_by_type[model] = {
            label: scores(counts["tp"], counts["fp"], counts["fn"])
            for label, counts in sorted(label_totals.items())
        }
    reviewed_matching = sum(
        result_by_id[review["document_id"]]["comparison"]["differences"] == 0
        for review in valid_reviews
    )
    reviewed_with_matches = sum(
        result_by_id[review["document_id"]]["comparison"]["matched"] > 0
        for review in valid_reviews
    )
    usage = Counter()
    for result in paired:
        for name in ("input_tokens", "output_tokens", "total_tokens"):
            usage[name] += result.get("usage", {}).get(name, 0)
    return {
        "total_documents": len(documents),
        "paired_completed": len(paired),
        "statuses": dict(Counter(result["status"] for result in results)),
        "ner_entities": sum(len(result["ner"]) for result in paired),
        "gpt_entities": sum(len(result["llm"]) for result in paired),
        "matched_entities": matched,
        "comparison_rows": total_rows,
        "entity_agreement_percent": round(100 * matched / total_rows, 2)
        if total_rows
        else None,
        "full_match_texts": full_matches,
        "full_match_percent": round(100 * full_matches / len(paired), 2)
        if paired
        else None,
        "difference_types": dict(differences),
        "by_entity_type": dict(sorted(by_type.items())),
        "by_text_group": {
            field: dict(sorted(buckets.items())) for field, buckets in groups.items()
        },
        "corpus_topics": dict(Counter(doc["topic"] for doc in documents)),
        "corpus_sources": dict(Counter(doc["source"]["kind"] for doc in documents)),
        "reviewed_texts": len(valid_reviews),
        "reviewed_matching_texts": reviewed_matching,
        "reviewed_texts_with_entity_matches": reviewed_with_matches,
        "reviewed_disagreement_texts": len(valid_reviews) - reviewed_matching,
        "human_review_complete": len(valid_reviews) >= 30
        and reviewed_with_matches > 0
        and len(valid_reviews) > reviewed_matching,
        "accuracy": accuracy,
        "accuracy_by_entity_type": accuracy_by_type,
        "accuracy_policy": "Micro exact-offset, canonical-label and source-text matching against completed human gold annotations. Unaligned predictions are false positives. Undefined metrics are null.",
        "agreement_policy": "Exact matches divided by matched/paired/unmatched comparison rows, over successful paired runs only. Both-empty texts are full text agreements; their entity agreement is undefined.",
        "usage": dict(usage),
    }
