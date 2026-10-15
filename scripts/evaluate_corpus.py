"""Ամփոփում է detector-ի արդյունքները ARLIS-ի փաստաթղթերի պանակի վրա։

    python scripts/evaluate_corpus.py --dir data/arlis/անձնական_տվյալներ/texts
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensitive_extractor import SensitiveExtractor  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True, help="texts պանակ")
    parser.add_argument(
        "--ner",
        action="store_true",
        help="միացնել stanza NER-ը (ավելի դանդաղ)",
    )
    args = parser.parse_args(argv)

    nlp = None
    if args.ner:
        from sensitive_extractor.nlp import build_pipeline

        nlp = build_pipeline(lang="hy")

    extractor = SensitiveExtractor(nlp=nlp)
    label_counts: Counter = Counter()
    label_docs: Counter = Counter()
    files = sorted(Path(args.dir).glob("*.txt"))

    for path in files:
        text = path.read_text(encoding="utf-8")
        spans = extractor.extract(text)
        for span in spans:
            label_counts[span.label] += 1
        for label in {span.label for span in spans}:
            label_docs[label] += 1

    print(f"Փաստաթղթեր՝ {len(files)}")
    print(f"{'label':24} {'spans':>8} {'docs':>6}")
    for label, count in label_counts.most_common():
        print(f"{label:24} {count:8} {label_docs[label]:6}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())