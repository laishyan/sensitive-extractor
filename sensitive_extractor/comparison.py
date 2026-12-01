"""Compare entity occurrences using source offsets and canonical labels."""

from __future__ import annotations

ALIASES = {"ORG": "ORGANIZATION", "MONEY": "FINANCIAL_AMOUNT"}


def canonical_label(label: str) -> str:
    return ALIASES.get(label, label)


def compare_entities(local: list[dict], llm: list[dict]) -> dict:
    candidates = []
    for left, entity in enumerate(local):
        for right, other in enumerate(llm):
            if other.get("alignment_error"):
                continue
            overlap = min(entity["end"], other["end"]) - max(
                entity["start"], other["start"]
            )
            if overlap <= 0:
                continue
            same_span = (entity["start"], entity["end"]) == (
                other["start"],
                other["end"],
            )
            same_label = canonical_label(entity["label"]) == canonical_label(
                other["label"]
            )
            candidates.append((same_span, same_label, overlap, -left, -right))

    pairs = {}
    used = set()
    # Reserve exact matches before pairing overlapping spans with different boundaries.
    for _, _, _, negative_left, negative_right in sorted(candidates, reverse=True):
        left, right = -negative_left, -negative_right
        if left not in pairs and right not in used:
            pairs[left] = right
            used.add(right)

    rows = []
    for index, entity in enumerate(local):
        if index not in pairs:
            rows.append({"kind": "ner_only", "ner": entity, "llm": None})
            continue
        other = llm[pairs[index]]
        same_span = (entity["start"], entity["end"]) == (other["start"], other["end"])
        same_label = canonical_label(entity["label"]) == canonical_label(other["label"])
        kind = "match"
        if not same_span and not same_label:
            kind = "boundary_and_label"
        elif not same_span:
            kind = "boundary"
        elif not same_label:
            kind = "label"
        rows.append({"kind": kind, "ner": entity, "llm": other})
    rows.extend(
        {
            "kind": "llm_unaligned" if entity.get("alignment_error") else "llm_only",
            "ner": None,
            "llm": entity,
        }
        for index, entity in enumerate(llm)
        if index not in used
    )
    matched = sum(row["kind"] == "match" for row in rows)
    return {
        "rows": rows,
        "matched": matched,
        "differences": len(rows) - matched,
        "agreement_percent": round(100 * matched / len(rows), 1) if rows else None,
        "policy": "Exact source offsets and labels, with ORG/ORGANIZATION and MONEY/FINANCIAL_AMOUNT aliases. Agreement is not accuracy.",
    }
