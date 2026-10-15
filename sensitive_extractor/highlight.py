"""HTML վիզուալիզացիա՝ գտնված spans-երը գունավորելու համար։"""

from __future__ import annotations

from collections.abc import Iterable

from .model import SensitiveSpan

LABEL_COLORS: dict[str, str] = {
    "PERSON": "#ffd6d6",
    "ORGANIZATION": "#d6e8ff",
    "ORG": "#d6e8ff",
    "EMAIL": "#cff4fc",
    "PHONE": "#cff4fc",
    "IBAN": "#cff4fc",
    "BANK_ACCOUNT": "#cff4fc",
    "IDENTIFIER": "#cff4fc",
    "SSN_HY": "#ffccd5",
    "TAX_ID": "#ffccd5",
    "ADDRESS": "#d9f2e6",
    # Անձնական տվյալների կատեգորիաներ (օրենքներից)
    "PERSONAL_DATA": "#e7e0ff",
    "SPECIAL_CATEGORY": "#ffd6f5",
    "BIOMETRIC": "#d8f0ff",
    "HEALTH": "#ffe3e3",
    "PROFESSIONAL_SECRET": "#f0e6d2",
    "FINANCIAL": "#fff3cd",
    "FINANCIAL_AMOUNT": "#ffe5b4",
    "MONEY": "#ffe5b4",
    "CONFIDENTIAL_DOCUMENT": "#e2d9f3",
    "INTERNAL_ACCESS": "#d1e7dd",
    "LEGAL_AUDIT": "#f8d7da",
    "SOURCE_IDENTITY": "#cfe2ff",
    "PRESSURE_OR_THREAT": "#f5c2c7",
    "TIME": "#e7f1ff",
    "DATE": "#e7f1ff",
    "GPE": "#eeeeee",
    "LOC": "#eeeeee",
    "FAC": "#eeeeee",
    "URL": "#eeeeee",
    "PERCENT": "#eeeeee",
    "CARDINAL": "#f1f1f1",
    "ORDINAL": "#f1f1f1",
}


def escape_html(value: str) -> str:
    return (
        value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def highlight_html(text: str, spans: Iterable[SensitiveSpan]) -> str:
    """Վերադարձնում է HTML մարմինը՝ գունավոր ընդգծումներով։"""

    result: list[str] = []
    last_position = 0

    for span in spans:
        result.append(escape_html(text[last_position:span.start]))
        entity_text = escape_html(text[span.start:span.end])
        color = LABEL_COLORS.get(span.label, "#eeeeee")
        result.append(
            f'<mark style="background:{color}; padding:2px 4px; '
            f'border-radius:4px;" title="{span.label} | confidence={span.confidence:.2f}">'
            f"{entity_text}<sup style=\"font-size:9px; margin-left:3px;\">{span.label}</sup>"
            "</mark>"
        )
        last_position = span.end

    result.append(escape_html(text[last_position:]))
    return "".join(result)


def render_document(title: str, text: str, spans: Iterable[SensitiveSpan]) -> str:
    """Ամբողջական, ինքնուրույն HTML էջ։"""

    body = highlight_html(text, spans)
    return f"""<!DOCTYPE html>
<html lang="hy">
<head>
    <meta charset="UTF-8">
    <title>{escape_html(title)}</title>
    <style>
        body {{
            max-width: 1100px;
            margin: 40px auto;
            padding: 20px;
            font-family: Arial, "Noto Sans Armenian", sans-serif;
            font-size: 18px;
            line-height: 1.8;
            white-space: pre-wrap;
        }}
        mark {{ cursor: help; }}
        sup {{ margin-left: 4px; opacity: 0.65; }}
    </style>
</head>
<body>
{body}
</body>
</html>
"""
