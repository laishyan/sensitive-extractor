"""Գեներացնում է `conf/phrases_hy.json`-ը `DEFAULT_PHRASES`-ից։

Այսպիսով «ելքի» JSON-ը միշտ համահունչ է կոդի հետ (ներառյալ օրենքներից քաղված
անձնական տվյալների բառապաշարը)։

    python scripts/export_phrases.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sensitive_extractor.rules import DEFAULT_PHRASES  # noqa: E402


def main() -> int:
    out_path = ROOT / "conf" / "phrases_hy.json"
    out_path.write_text(
        json.dumps(DEFAULT_PHRASES, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    groups = len(DEFAULT_PHRASES)
    total = sum(len(v) for v in DEFAULT_PHRASES.values())
    print(f"Գրվեց՝ {out_path} ({groups} խումբ, {total} արտահայտություն)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())