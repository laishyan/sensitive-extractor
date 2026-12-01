"""Deterministic sourced excerpts and clearly identified synthetic test cases."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path

from .benchmark_store import BenchmarkStore

TOPICS = {
    "health": ("առողջ", "բժշկ", "հիվանդ", "դեղ"),
    "finance": ("բանկ", "ֆինանս", "հարկ", "վարկ", "արժեթղթ"),
    "education": ("կրթ", "դպրոց", "ուսում", "գիտութ"),
    "employment": ("աշխատ", "ծառայող", "կենսաթոշակ"),
    "justice": ("դատ", "քրեական", "փաստաբան", "իրավախախտ"),
    "technology": ("էլեկտրոն", "տեղեկատվ", "համացանց", "հեռահաղորդ"),
    "identity": ("անձնագր", "քաղաքացի", "բնակչ", "նույնական"),
    "business": ("առևտր", "ձեռնարկ", "ընկերութ", "գնում"),
    "public_administration": ("կառավար", "պետական", "համայնք"),
}


def document(text: str, source: dict, topic: str) -> dict:
    identity = hashlib.sha256(text.encode("utf-8")).hexdigest()
    length = len(text)
    return {
        "id": identity,
        "text": text,
        "source": source,
        "topic": topic,
        "length": length,
        "length_bucket": "short"
        if length <= 300
        else "medium"
        if length <= 700
        else "long",
        "complexity": "simple" if length <= 300 and text.count("։") <= 2 else "complex",
        "training_overlap": "unknown",
    }


def synthetic_documents() -> list[dict]:
    templates = {
        "contacts": "{name}ին կարելի է գրել {email} հասցեով կամ զանգահարել {phone} հեռախոսահամարով։",
        "finance": "{name}ը փոխանցեց {amount} դրամ։ Փաստաթղթում նշված է հաշվեհամարը՝ {account}, իսկ ՀՎՀՀ-ն՝ {tax}։",
        "health": "{name}ի բժշկական քարտում նշված է շաքարային դիաբետ ախտորոշումը։ Բժշկական գաղտնիք պարունակող տեղեկությունը ուղարկվել է {email} հասցեով։",
        "education": "Ուսանող {name}ի առաջադիմության տվյալները և գնահատականները պահվում են անհատական գործում։ Հանդիպումը կկայանա {date}՝ ժամը {time}։",
        "employment": "Աշխատակից {name}ի աշխատավարձը {amount} դրամ է։ Նրա աշխատանքային պայմանագիրը և անձնական տվյալները հասանելի են միայն ներքին օգտագործման համար։",
        "travel": "{name}ը Երևանից Գյումրի է մեկնելու {date}։ Ամրագրման հաստատումն ուղարկեք {email} հասցեով։",
        "identity": "Դիմումատու {name}ի ՀԾՀ՝ {ssn}։ Անձնագիր՝ AB{passport}։ Հետադարձ կապի հեռախոս՝ {phone}։",
        "address": "{name}ի առաքման հասցեն է՝ ք. Երևան, Աբովյան փողոց {number}, բնակարան {flat}։ Առաքիչը պետք է զանգահարի {phone} համարին։",
        "business": "«Արեգակ» ՍՊԸ-ի ներկայացուցիչ {name}ը հաստատեց {amount} դրամի վճարումը։ Սա նախնական հաշվետվություն է՝ նախատեսված միայն ներքին օգտագործման համար։",
        "technology": "Համակարգի օգտատեր {name}ի էլ. փոստը {email} է։ Մուտքի գրանցամատյանը պարունակում է նույնականացնող տվյալներ։ Կայք՝ https://example.com/test/{number}։",
        "legal": "Փաստաբան {name}ը պատրաստել է իրավաբանական եզրակացություն։ Փաստաբանական գաղտնիք պարունակող փաստաթուղթը պետք է փոխանցվի {date}՝ ժամը {time}։",
        "general": "Այսօր գրադարանում քննարկեցինք գրականության և բնության մասին գրքեր։ Զրույցը հետաքրքիր էր, իսկ հաջորդ միջոցառումը նախատեսվում է գարնանը։ Խմբի օրինակը համար {number} է։",
    }
    names = ["Անուշ", "Արամ", "Մարիամ", "Եփրեմ", "Լիլիթ"]
    records = []
    for topic, template in templates.items():
        for index, name in enumerate(names):
            values = {
                "name": name,
                "email": f"sample{index + 1}@example.com",
                "phone": f"+374 99 0000{index:02d}",
                "amount": 100000 + index * 25000,
                "account": f"9900000000000000{index:04d}",
                "tax": f"99000{index:03d}",
                "ssn": f"990000{index:04d}",
                "passport": f"9900{index:03d}",
                "date": f"{index + 1:02d}.12.2026",
                "time": f"{10 + index}:30",
                "number": index + 10,
                "flat": index + 1,
            }
            text = template.format(**values)
            if index >= 2:
                text += (
                    " Տվյալները կարող են փոխանցվել միայն սահմանված կարգով և համապատասխան իրավական հիմքի առկայության դեպքում։"
                    " Պատասխանատու աշխատակիցը պարտավոր է ստուգել փաստաթղթի ամբողջականությունը, պահպանել գաղտնիությունը և գրանցել կատարված փոփոխությունները։"
                )
            source = {
                "kind": "synthetic",
                "title": f"Synthetic {topic} case {index + 1}",
                "url": None,
                "generator": "armenian-benchmark-v1",
                "notes": "Artificial test case. Names and identifier-like values are illustrative and are not verified real records.",
            }
            records.append(document(text, source, topic))
    return records


def public_documents(root: Path, count: int) -> list[dict]:
    candidates = defaultdict(list)
    seen = set()
    for metadata_file in sorted(root.glob("arlis*/**/results.json")):
        metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
        for item in metadata:
            path = metadata_file.parent / "texts" / f"{item['id']}.txt"
            if not path.is_file() or item["id"] in seen:
                continue
            text = path.read_text(encoding="utf-8")
            if len(text.strip()) < 200:
                continue
            seen.add(item["id"])
            title = item.get("title", "").lower()
            topic = next(
                (
                    name
                    for name, words in TOPICS.items()
                    if any(word in title for word in words)
                ),
                "legal",
            )
            candidates[topic].append((item, text, path))
    for records in candidates.values():
        records.sort(
            key=lambda record: hashlib.sha256(record[0]["id"].encode()).hexdigest()
        )
    selected = []
    seen_texts = set()
    while len(selected) < count and any(candidates.values()):
        for topic in sorted(candidates):
            if not candidates[topic] or len(selected) >= count:
                continue
            item, text, path = candidates[topic].pop()
            target = (260, 580, 1250)[len(selected) % 3]
            hits = list(
                re.finditer(
                    r"անձնական|բանկ|հիվանդ|հեռախոս|աշխատ|համաձայնագիր|գաղտնի",
                    text,
                    re.IGNORECASE,
                )
            )
            anchor = hits[len(selected) % len(hits)].start() if hits else len(text) // 3
            start = max(0, anchor - target // 4)
            boundary = text.rfind("\n", 0, start)
            start = boundary + 1 if boundary >= 0 and start - boundary < 120 else start
            if start and not text[start - 1].isspace():
                while start < len(text) and not text[start].isspace():
                    start += 1
            end = min(len(text), start + target)
            while end < len(text) and not text[end].isspace():
                end += 1
            excerpt = text[start:end]
            leading = len(excerpt) - len(excerpt.lstrip())
            start += leading
            excerpt = excerpt.strip()
            if len(excerpt) < 100 or excerpt in seen_texts:
                continue
            seen_texts.add(excerpt)
            source = {
                "kind": "public_document",
                "title": item.get("title", ""),
                "url": item.get("url"),
                "act_id": item["id"],
                "local_file": str(path.relative_to(root.parent)),
                "document_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "start": start,
                "end": start + len(excerpt),
                "notes": "Contiguous excerpt from the existing ARLIS corpus; source publication date is retained in the corpus metadata.",
            }
            selected.append(document(excerpt, source, topic))
    if len(selected) != count:
        raise ValueError(
            f"Only {len(selected)} eligible public documents were available; requested {count}."
        )
    return selected


def prepare_dataset(store: BenchmarkStore, root: Path, size: int = 200) -> list[dict]:
    if size < 60:
        raise ValueError("The default stratified dataset requires at least 60 texts.")
    records = public_documents(root, size - 60) + synthetic_documents()
    if len({record["id"] for record in records}) != size:
        raise ValueError("The generated corpus contains duplicate texts.")
    for record in records:
        store.create("document:" + record["id"], "document", record)
    return records
