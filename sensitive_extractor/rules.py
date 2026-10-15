"""Regex կանոններ, կոնֆիդենցիալ արտահայտություններ և պրիորիտետներ։"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .personal_data import (
    LAW_EXTRA_PHRASES,
    PERSONAL_DATA_CONFIDENCE,
    PERSONAL_DATA_PHRASES,
)


@dataclass(frozen=True)
class RegexRule:
    """Մեկ regex կանոն։

    ``finditer``-ի ամեն match դառնում է առանձին ``SensitiveSpan``։
    """

    label: str
    pattern: re.Pattern[str]
    confidence: float


# Հայերեն քանակական բառեր (числ. բառերով գրված գումարների համար)։
_NUM_WORD = (
    r"(?:մեկ|երկու|երեք|չորս|հինգ|վեց|յոթ|ութ|ինը|տաս|տասն|"
    r"քսան|երեսուն|քառասուն|հիսուն|վաթսուն|յոթանասուն|ութսուն|"
    r"իննսուն|հարյուր|հազար|միլիոն|միլիարդ)"
)

# Թվանշանով գումար՝ «100000», «100,000», «1 000 000» և այլն։
_AMOUNT_DIGITS = r"(?:\d{1,3}(?:[ \u00a0,]\d{3})+|\d{2,})"

_CURRENCY = r"(?:դրամ|դր\.?|AMD|USD|EUR|RUB|GBP|\$|€|₽)"

# Հայերեն ամիսների անունները՝ հոլովված ձևերի հետ («մարտի», «օգոստոսի»)։
_ARMENIAN_MONTH = (
    r"(?:հունվար|փետրվար|մարտ|ապրիլ|մայիս|հունիս|հուլիս|օգոստոս|"
    r"սեպտեմբեր|հոկտեմբեր|նոյեմբեր|դեկտեմբեր)(?:ի|ին)?"
)

# Հասցեների բաղադրիչներ։
_STREET_TYPE = (
    r"(?:փողոց|պողոտա|նրբանցք|խճուղի|մայրուղի|փակուղի|միկրոշրջան)"
)
_ADDRESS_UNIT = r"(?:տուն|շենք|բնակարան|բն\.?|մասնաշենք)"
_ADDRESS_PREFIX = (
    r"(?:[Ա-ՖA-Z][Ա-Ֆա-ֆA-Za-z0-9.\-]*"
    r"(?:\s+[Ա-ՖA-Z][Ա-Ֆա-ֆA-Za-z0-9.\-]*){0,3}\s+)?"
)


def default_regex_rules() -> list[RegexRule]:
    """Վերադարձնում է regex կանոնների ցանկը։

    Կանոնները միտումնավոր «պահպանողական» են՝ ավելի քիչ false positive
    ստանալու համար. համընկնումների համադրումը կատարվում է ըստ priority-ի։
    """

    return [
        # Էլ. փոստ
        RegexRule(
            "EMAIL",
            re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
            0.99,
        ),
        # Հայկական հեռախոսահամար՝ +374 XX XX XX XX կամ 0XX XXXXXX
        # (առանց համատեքստի մերկ 8-նիշանոցը հեռախոս չենք համարում, որպեսզի
        #  ՀՎՀՀ-ի 8 թվանշանը չընկնի PHONE-ի տակ)
        RegexRule(
            "PHONE",
            re.compile(
                r"(?<!\d)(?:\+?374|0)[\s\-]?\d{2}[\s\-]?\d{2}"
                r"[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"
            ),
            0.95,
        ),
        # Միջազգային ձևաչափ (պահուստ)
        RegexRule(
            "PHONE",
            re.compile(
                r"(?<!\d)\+\d{1,3}[\s\-]?\d{2,4}[\s\-]?\d{2,4}[\s\-]?\d{2,4}(?!\d)"
            ),
            0.90,
        ),
        # IBAN (նաև հայկական AM...)։ Նախքան BANK_ACCOUNT՝ ավելի բարձր priority։
        RegexRule(
            "IBAN",
            re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
            0.95,
        ),
        # Հայկական բանկային հաշվեհամար՝ 20 թվանշան։
        RegexRule(
            "BANK_ACCOUNT",
            re.compile(r"(?<!\d)\d{20}(?!\d)"),
            0.85,
        ),
        # ՀԾՀ / ՍՀՀ համար՝ հապավումով և 10 թվանշանով
        RegexRule(
            "SSN_HY",
            re.compile(
                r"(?<![Ա-Ֆա-ֆ\w])(?:ՀԾՀ|ՍՀՀ)[\s:#՝։\-]*\d{10}(?!\d)"
            ),
            0.97,
        ),
        # ՀՎՀՀ (հարկ վճարողի հաշվառման համար)՝ 8 թվանշան
        RegexRule(
            "TAX_ID",
            re.compile(
                r"(?<![Ա-Ֆա-ֆ\w])(?:ՀՎՀՀ|ՀՎՀ|հարկ վճարողի)"
                r"[\s:#՝։\-]*\d{8}(?!\d)",
                re.IGNORECASE,
            ),
            0.97,
        ),
        # Մերկ 10-նիշանոցը՝ որպես ՀԾՀ (ցածր վստահություն)
        RegexRule(
            "SSN_HY",
            re.compile(r"(?<!\d)\d{10}(?!\d)"),
            0.60,
        ),
        # Ժամ՝ 18:42 կամ 18:42-ին
        RegexRule(
            "TIME",
            re.compile(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?:-ին)?"),
            0.99,
        ),
        # Ամսաթիվ՝ DD.MM.YYYY / DD/MM/YYYY / DD-MM-YYYY
        RegexRule(
            "DATE",
            re.compile(
                r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])"
                r"[./\-](?:0?[1-9]|1[0-2])[./\-](?:19|20)\d{2}(?!\d)"
            ),
            0.95,
        ),
        # Հայերեն ամսաթիվ՝ «2024 թվականի», «2024 թ.»
        RegexRule(
            "DATE",
            re.compile(r"(?<![\d\w])(?:19|20)\d{2}\s*(?:թվական(?:ի|ին)?|թ\.?)"),
            0.95,
        ),
        # Հայերեն ամսաթիվ՝ «մարտի 5-ին», «օգոստոսի 3»
        RegexRule(
            "DATE",
            re.compile(
                rf"\b{_ARMENIAN_MONTH}\s+(?:0?[1-9]|[12]\d|3[01])(?:-ին)?\b"
            ),
            0.90,
        ),
        # Հայերեն ամսաթիվ՝ «5 մարտի»
        RegexRule(
            "DATE",
            re.compile(
                rf"\b(?:0?[1-9]|[12]\d|3[01])\s+{_ARMENIAN_MONTH}\b"
            ),
            0.90,
        ),
        # Թվանշանային գումար՝ բառացիորեն հաջորդող արժույթով («100000 դրամ»)։
        # Match-ը միայն թիվն է (lookahead-ով ստուգում ենք արժույթը)։
        RegexRule(
            "FINANCIAL_AMOUNT",
            re.compile(
                rf"(?<![\d.,]){_AMOUNT_DIGITS}(?=\s*{_CURRENCY})",
                re.IGNORECASE,
            ),
            0.90,
        ),
        # Բառերով գումար՝ «չորս հարյուր հազար», «յոթ հարյուր քսան հազար»։
        RegexRule(
            "FINANCIAL_AMOUNT",
            re.compile(
                rf"\b{_NUM_WORD}(?:\s+{_NUM_WORD})*\s+"
                rf"(?:հարյուր|հազար|միլիոն|միլիարդ)"
                rf"(?:\s+{_NUM_WORD})*\b",
                re.IGNORECASE,
            ),
            0.75,
        ),
        # Ընդհանուր իդենտի֖իկատորներ՝ ID, Account, ՀԾՀ և այլն։
        RegexRule(
            "IDENTIFIER",
            re.compile(
                r"\b(?:ID|Account|ACC|Client|User|ՀԾՀ|ՍՀՀ|ՀՎՀՀ|նույնականացման)"
                r"[\s:#՝։\-–—`'«»,.]*[A-Za-z0-9Ա-Ֆա-ֆ_\-]{4,}\b",
                re.IGNORECASE,
            ),
            0.95,
        ),
        # Հայերեն ինքնության դաշտ + արժեք՝ «անձնագրի համար` AB1234567»,
        # «նույնականացման համար` 01234567»
        RegexRule(
            "IDENTIFIER",
            re.compile(
                r"(?:անձնագրի|նույնականացման|հաշվառման)\s+համար"
                r"[\s:#՝։\-–—`'«»,.]*[A-Za-z0-9Ա-Ֆա-ֆ_\-]{5,}",
                re.IGNORECASE,
            ),
            0.95,
        ),
        # Հայերեն հասցե՝ «Աբովյան փողոց 5 տուն 3», «պողոտա 45, բն. 12»
        RegexRule(
            "ADDRESS",
            re.compile(
                _ADDRESS_PREFIX
                + _STREET_TYPE
                + r"\s+\d+[Ա-ՖA-Za-z0-9/\-]*"
                + r"(?:\s*,?\s*"
                + _ADDRESS_UNIT
                + r"\s*\d+[Ա-ՖA-Za-z0-9/\-]*)*"
            ),
            0.85,
        ),
        # URL
        RegexRule(
            "URL",
            re.compile(r"\bhttps?://[^\s<>\"')]+"),
            0.90,
        ),
    ]


# NER պիտակների վստահության դեֆոլտ արժեքներ։
NER_CONFIDENCE: dict[str, float] = {
    "PERSON": 0.90,
    "ORGANIZATION": 0.85,
    "ORG": 0.85,
    "GPE": 0.75,
    "LOC": 0.75,
    "DATE": 0.80,
    "TIME": 0.80,
    "MONEY": 0.95,
    "PERCENT": 0.85,
    "CARDINAL": 0.60,
    "ORDINAL": 0.55,
    "FAC": 0.70,
}


# Ամեն ինչից առաջ պրիորիտետները որոշում են, թե overlapping spans-ից որը
# կմնա merge-ի ժամանակ։
DEFAULT_PRIORITY: dict[str, int] = {
    "EMAIL": 100,
    "PHONE": 100,
    "IBAN": 100,
    "TAX_ID": 99,
    "IDENTIFIER": 97,
    "SSN_HY": 96,
    "BANK_ACCOUNT": 95,
    "ADDRESS": 93,
    # Օրենքներից քաղված անձնական տվյալների կատեգորիաներ։
    "SPECIAL_CATEGORY": 94,
    "BIOMETRIC": 94,
    "PROFESSIONAL_SECRET": 93,
    "PERSONAL_DATA": 91,
    "HEALTH": 90,
    "PRESSURE_OR_THREAT": 92,
    "SOURCE_IDENTITY": 90,
    "CONFIDENTIAL_DOCUMENT": 88,
    "INTERNAL_ACCESS": 88,
    # Գումարի regex-ը միտումնավոր MONEY-ից բարձր է, որ «100000 դրամ»-ից
    # վերցնենք հենց թիվը («100000»), ոչ թե արժույթի բառը։
    "FINANCIAL_AMOUNT": 89,
    "MONEY": 86,
    "LEGAL_AUDIT": 85,
    "FINANCIAL": 84,
    "PERSON": 80,
    "ORGANIZATION": 80,
    "ORG": 80,
    "TIME": 78,
    "DATE": 70,
    "GPE": 65,
    "LOC": 65,
    "FAC": 60,
    "URL": 60,
    "PERCENT": 55,
    "ORDINAL": 40,
    "CARDINAL": 30,
}


# Կանոնային արտահայտություններ։ Սրանք ընդհանուր են, ոչ թե մեկ կոնկրետ
# տեքստի համար. ցանկության դեպքում կարելի է ընդլայնել conf/phrases_hy.json-ով։
DEFAULT_PHRASES: dict[str, list[str]] = {
    "CONFIDENTIAL_DOCUMENT": [
        "նախնական հաշվետվություն",
        "վերջնական հաշվետվություն",
        "նախնական տարբերակ",
        "վերջնական տարբերակ",
        "սկզբնական տվյալներ",
        "ֆայլի տարբերակների ցուցակ",
        "փաստաթուղթը չպետք է",
        "գաղտնի",
        "չհրապարակել",
        "ներքին օգտագործման",
    ],
    "INTERNAL_ACCESS": [
        "սահմանափակ պանակ",
        "սահմանափակ հասանելիություն",
        "ներքին պանակ",
        "միայն ծառայողական օգտագործման",
        "ֆայլը բացվել է",
    ],
    "FINANCIAL": [
        "վճարված գումար",
        "պայմանագրային գումար",
        "լրացուցիչ համաձայնագիր",
        "լրացուցիչ համաձայնագրեր",
        "ֆինանսական հաշվետվություն",
        "արտաքին խորհրդատվություն",
        "հատուկ ծառայություններ",
        "շահույթ",
        "կորուստ",
    ],
    "LEGAL_AUDIT": [
        "ներքին աուդիտ",
        "իրավական պարտավորություն",
        "ներքին կանոն",
        "վերահսկողական ստուգում",
        "նախաքննություն",
    ],
    "SOURCE_IDENTITY": [
        "աղբյուրը վտանգի տակ",
        "անհայտ համար",
        "չբացահայտել աղբյուրը",
        "ձայնը ճանաչեցի",
    ],
    "PRESSURE_OR_THREAT": [
        "դադարիր հետաքրքրվել",
        "դադարեցրու հետաքրքրությունը",
        "փակիր ստուգումը",
        "ավելորդ խնդիր",
        "սպառնալիք",
        "ճնշում",
    ],
}

# Ավելացնում ենք օրենքներից քաղված անձնական տվյալների բառապաշարը։
DEFAULT_PHRASES.update(PERSONAL_DATA_PHRASES)

# Ընդլայնում ենք գոյություն ունեցող խմբերը (առանց կրկնության)։
for _label, _extras in LAW_EXTRA_PHRASES.items():
    _existing = DEFAULT_PHRASES.setdefault(_label, [])
    for _term in _extras:
        if _term not in _existing:
            _existing.append(_term)

# Ըստ label-ի՝ phrase rule-ի վստահությունը։
DEFAULT_PHRASE_CONFIDENCE: dict[str, float] = {
    "CONFIDENTIAL_DOCUMENT": 0.90,
    "INTERNAL_ACCESS": 0.90,
    "FINANCIAL": 0.90,
    "LEGAL_AUDIT": 0.90,
    "SOURCE_IDENTITY": 0.90,
    "PRESSURE_OR_THREAT": 0.90,
    **PERSONAL_DATA_CONFIDENCE,
}
