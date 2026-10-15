"""Գլխավոր դետեկտորը՝ NER + POS/lemma + regex + phrases, և merge։

Շերտերը՝

1. ``stanza`` NER՝ անվանված էնտիտիներ։
2. POS/lemma + բառարան՝ անձնանունների ճանաչում/ուղղում (քանի որ հայերենի
   NER-ը թույլ է անունների վրա)։
3. Regex՝ email, հեռախոս, IBAN, հաշվեհամար, ՀԾՀ, ժամ, ամսաթիվ, գումար։
4. Կանոնային արտահայտություններ՝ և՛ ուղիղ, և՛ lemma-ականների վրա հիմնված։
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .lexicon import (
    ARMENIAN_GIVEN_NAMES_LOWER,
    ARMENIAN_MONTHS,
    ARMENIAN_SURNAME_SUFFIXES,
    NON_SENSITIVE_ABBREVIATIONS,
    ORG_CATEGORY_FALSE_POSITIVES,
    ORG_MARKERS,
    SENSITIVE_ABBREVIATIONS,
)
from .model import SensitiveSpan
from .rules import (
    DEFAULT_PHRASE_CONFIDENCE,
    DEFAULT_PHRASES,
    DEFAULT_PRIORITY,
    NER_CONFIDENCE,
    RegexRule,
    default_regex_rules,
)

# NER պիտակներ, որոնք մեզ հետաքրքրում են։
ALLOWED_NER_LABELS: frozenset[str] = frozenset(
    {
        "PERSON",
        "ORGANIZATION",
        "ORG",
        "GPE",
        "LOC",
        "FAC",
        "DATE",
        "TIME",
        "MONEY",
        "PERCENT",
        "CARDINAL",
        "ORDINAL",
    }
)

# «Թվային» պիտակներ. եթե տեքստը թվանշան չի պարունակում և նման է անվան,
# ուղղում ենք PERSON-ի։
NUMERIC_LABELS: frozenset[str] = frozenset(
    {"MONEY", "CARDINAL", "ORDINAL", "PERCENT"}
)

# NER-ի կողմից «անձ» սխալ թեգված բառեր (բայեր/ածականներ/հասցեի հապավումներ)։
INVALID_PERSON_WORDS: frozenset[str] = frozenset(
    {
        "բառացիորեն",
        "իրավաբանական",
        "իրավաբանականին",
        "ք",
        "գ",
        "հասցե",
        "բն",
        "տուն",
        "շենք",
    }
)

_PUNCT_RE = re.compile(r"[«»\"“”„՞՜՛։,.!?—–\-]")
_ARMENIAN_ONLY_RE = re.compile(r"^[Ա-Ֆա-ֆև]+$")
# Մեծատառով սկսվող հայերեն բառ (առանձին token)։
_ARM_WORD_RE = re.compile(r"(?<![Ա-Ֆա-ֆև])([Ա-Ֆ][Ա-Ֆա-ֆև]{1,})(?![Ա-Ֆա-ֆև])")
# Մեծատառով սկսվող լատինատառ բառ։
_LATIN_WORD_RE = re.compile(r"(?<![A-Za-z])([A-Z][A-Za-z\-]{1,})(?![A-Za-z])")

_ORG_CASE_SUFFIXES = ("ին", "ից", "ով", "ի", "ը", "ն")
_ABBREV_SUFFIXES = (
    "ներից",
    "ներում",
    "ներով",
    "ներին",
    "ում",
    "ին",
    "ից",
    "ով",
    "ի",
    "ը",
    "ն",
)
_SUFFIXES = (
    "ներից",
    "ներում",
    "ներով",
    "ներին",
    "ին",
    "ից",
    "ով",
    "ի",
    "ը",
    "ն",
)

# Ժամացույցի ձևաչափ՝ 18:42։
_CLOCK_RE = re.compile(r"\d{1,2}:\d{2}")
# Ամսաթվի նշիչներ (ամիս, թվական, օր, թվային ամսաթիվ)։
_DATE_MARKER_RE = re.compile(
    r"(?:թվական|օրվա|օրը|ամսաթիվ|"
    + "|".join(ARMENIAN_MONTHS)
    + r"|\d{1,2}[./-]\d{1,2}[./-]\d{2,4})"
)


def clean_word(value: str) -> str:
    return _PUNCT_RE.sub("", value).strip()


def normalize_arm_name(value: str) -> str:
    """Հեռացնում է հայերեն հոլովման/հոդի տարածված վերջավորությունները։

    Օգտագործվում է միայն համեմատության համար, ոչ թե տեքստը փոխելու։
    """

    value = clean_word(value)
    for suffix in _SUFFIXES:
        if len(value) > len(suffix) + 2 and value.endswith(suffix):
            return value[: -len(suffix)]
    return value


def looks_like_inflected_arm_name(value: str) -> bool:
    """Մեկ բառով, հայատառ, հոլովված բառ՝ «Եփրեմին», «Սարգսյանը»։

    Հայերենի NER-ը հաճախ անունները թեգում է որպես կազմակերպություն. այս
    օժանդակ ֆունկցիան թույլ է տալիս զգուշորեն ուղղել դեպքերը, երբ բառը
    լատինատառ չէ, բաղադրյալ չէ և չունի կազմակերպության նշիչ։
    """

    value = value.strip()
    if not value or " " in value or "-" in value:
        return False
    if value.lower() in ORG_MARKERS:
        return False
    if not _ARMENIAN_ONLY_RE.match(value):
        return False
    for suffix in _ORG_CASE_SUFFIXES:
        if len(value) > len(suffix) + 2 and value.endswith(suffix):
            return True
    return False


def looks_like_armenian_surname(value: str) -> bool:
    """«...յան» / «...եան» վերջավորությամբ ազգանո՞ւն է։"""

    value = value.strip()
    if not _ARMENIAN_ONLY_RE.match(value):
        return False
    for suffix in ARMENIAN_SURNAME_SUFFIXES:
        if len(value) > len(suffix) + 1 and value.endswith(suffix):
            return True
    return False


def abbreviation_forms(value: str) -> set[str]:
    """Հապավումների հնարավոր ձևերը՝ հոլովված տեսքերով։

    «HR-ին» → {"hrին", "hr"}, «ՀԾՀ-ում» → {"հծհում", "հծհ"}։

    Սովորական ``normalize_arm_name``-ը պաշտպանում է կարճ բառերը (արմատը
    պետք է >2 տառ), իսկ հապավումները հաճախ ընդամենը 2–3 տառ են. այստեղ
    վերջավորությունը հանում ենք նաև կարճ արմատների դեպքում։
    """

    cleaned = clean_word(value).lower()
    forms: set[str] = {cleaned}
    for suffix in _ABBREV_SUFFIXES:
        if cleaned.endswith(suffix) and len(cleaned) > len(suffix):
            forms.add(cleaned[: -len(suffix)])
    return forms


def is_name_like(surface: str, lemma: str | None = None) -> bool:
    """Ստուգում է՝ բառը անձնանուն է (բառարան/lemma/ազգանվան կանոն)։"""

    candidates: set[str] = set()
    candidates.add(normalize_arm_name(surface).lower())
    if lemma:
        candidates.add(normalize_arm_name(str(lemma)).lower())
    if candidates & ARMENIAN_GIVEN_NAMES_LOWER:
        return True
    return looks_like_armenian_surname(surface)


def get_entity_label(ent) -> str | None:
    """Վերադարձնում է entity-ի պիտակը՝ անկախ NER գրադարանից։

    ``stanza``-ն օգտագործում է ``.type``, ``spaCy``-ն՝ ``.label_``։
    """

    for attr in ("type", "label_", "label"):
        if hasattr(ent, attr):
            value = getattr(ent, attr)
            if value is not None:
                return str(value)
    return None


def get_entity_offsets(ent, text: str, search_from: int = 0):
    """Վերադարձնում է ``(start, end)`` character offsets։

    Կարգը՝ ``start_char/end_char`` → ``tokens`` → ``text.find``։

    Ուշադրություն. stanza-ի ``Span.start``-ը token index է, ոչ թե character
    offset, այդ իսկ պատճառով այն չի օգտագործվում որպես ուղիղ offset։
    """

    start = getattr(ent, "start_char", None)
    end = getattr(ent, "end_char", None)
    if (
        isinstance(start, int)
        and isinstance(end, int)
        and 0 <= start < end <= len(text)
    ):
        return start, end

    tokens = getattr(ent, "tokens", None)
    if tokens:
        try:
            s = tokens[0].start_char
            e = tokens[-1].end_char
            if isinstance(s, int) and isinstance(e, int) and 0 <= s < e <= len(text):
                return s, e
        except Exception:
            pass

    needle = str(getattr(ent, "text", "")).strip()
    if not needle:
        return None, None

    idx = text.find(needle, search_from)
    if idx == -1:
        idx = text.find(needle)
    if idx == -1:
        return None, None
    return idx, idx + len(needle)


def spans_overlap(a: SensitiveSpan, b: SensitiveSpan) -> bool:
    return a.start < b.end and b.start < a.end


def add_span(
    spans: list[SensitiveSpan],
    start: int,
    end: int,
    text: str,
    label: str,
    source: str,
    confidence: float,
) -> None:
    if start is None or end is None or start < 0 or end <= start:
        return
    spans.append(
        SensitiveSpan(
            start=start,
            end=end,
            text=text[start:end],
            label=label,
            source=source,
            confidence=confidence,
        )
    )


def merge_spans(
    spans: Iterable[SensitiveSpan],
    priority: dict[str, int] | None = None,
) -> list[SensitiveSpan]:
    """Համադրում է համընկնող spans-երը՝ ըստ priority-ի։

    Ավելի բարձր priority/confidence/երկարություն ունեցող span-ը մնում է,
    համընկնող ավելի թույլերը դուրս են մնում։
    """

    priority = priority or DEFAULT_PRIORITY

    ordered = sorted(
        spans,
        key=lambda s: (
            -priority.get(s.label, 0),
            -s.confidence,
            -(s.end - s.start),
        ),
    )

    selected: list[SensitiveSpan] = []
    for candidate in ordered:
        if any(spans_overlap(candidate, existing) for existing in selected):
            continue
        selected.append(candidate)

    return sorted(selected, key=lambda s: (s.start, s.end))


def unique_span_texts(spans: Iterable[SensitiveSpan]) -> list[str]:
    """Վերադարձնում է spans-երի տեքստերը՝ առանց կրկնությունների, հերթականությամբ։"""

    seen: set[str] = set()
    result: list[str] = []
    for span in spans:
        value = span.text.strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def coalesce_spans(
    spans: list[SensitiveSpan], text: str, max_gap: int = 3
) -> list[SensitiveSpan]:
    """Միացնում է իրար կպած նույն պիտակի spans-երը, եթե արանքում միայն
    բացատ կա։

    Օրինակ՝ «2024 թվականի» + «մարտի 5-ին» → «2024 թվականի մարտի 5-ին»։
    """

    if not spans:
        return spans

    ordered = sorted(spans, key=lambda s: (s.start, s.end))
    result: list[SensitiveSpan] = [ordered[0]]

    for span in ordered[1:]:
        last = result[-1]
        gap = text[last.end : span.start]
        if (
            last.label == span.label
            and len(gap) <= max_gap
            and gap.strip() == ""
        ):
            result[-1] = SensitiveSpan(
                start=last.start,
                end=span.end,
                text=text[last.start : span.end],
                label=last.label,
                source=last.source,
                confidence=min(last.confidence, span.confidence),
            )
        else:
            result.append(span)

    return result


class SensitiveExtractor:
    """Հիմնական դետեկտորը։

    Parameters
    ----------
    nlp:
        stanza pipeline (կամ համատեղելի օբյեկտ)։ ``None`` դեպքում աշխատում են
        բառարանը, regex-ը և phrase rules-ը (առանց NER/POS)։
    phrases:
        Կանոնային արտահայտությունների dict՝ ``{label: [phrase, ...]}``։
        Չտալու դեպքում օգտագործվում են ``DEFAULT_PHRASES``։
    detect_propn_names:
        Միացնում է POS-ի վրա հիմնված անվան հայտնաբերումը (PROPN), երբ NER-ը
        տվյալ բառը չի ծածկել։ Օգտակար է անհայտ անունների recall-ի համար։
    """

    def __init__(
        self,
        nlp=None,
        phrases: dict[str, list[str]] | None = None,
        regex_rules: list[RegexRule] | None = None,
        priority: dict[str, int] | None = None,
        detect_propn_names: bool = True,
        phrase_confidence: dict[str, float] | None = None,
    ) -> None:
        self.nlp = nlp
        self.phrases = phrases if phrases is not None else DEFAULT_PHRASES
        self.regex_rules = regex_rules or default_regex_rules()
        self.priority = priority or DEFAULT_PRIORITY
        self.detect_propn_names = detect_propn_names
        self.phrase_confidence = phrase_confidence or DEFAULT_PHRASE_CONFIDENCE

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def extract(self, text: str) -> list[SensitiveSpan]:
        """Վերադարձնում է բոլոր գտնված կոնֆիդենցիալ spans-երը։"""

        doc = self.nlp(text) if self.nlp is not None else None

        spans: list[SensitiveSpan] = []
        spans.extend(self._from_ner(doc, text))
        spans.extend(self._from_doc_tokens(doc, text))
        spans.extend(self._from_regex(text))
        spans.extend(self._from_phrases(doc, text))
        merged = merge_spans(spans, self.priority)
        return coalesce_spans(merged, text)

    def entity_texts(self, text: str) -> list[str]:
        """Վերադարձնում է ուղղակի բառերի/արտահայտությունների ցանկ։

        Օրինակ՝ ``["Եփրեմին", "100000"]``։ Կրկնվողները մեկ անգամ են։
        """

        return unique_span_texts(self.extract(text))

    # ------------------------------------------------------------------
    # NER
    # ------------------------------------------------------------------
    def _from_ner(self, doc, text: str) -> list[SensitiveSpan]:
        if doc is None:
            return []

        spans: list[SensitiveSpan] = []
        search_position = 0

        for ent in getattr(doc, "ents", []):
            label = get_entity_label(ent)
            if label is None or label not in ALLOWED_NER_LABELS:
                continue

            ent_text = str(getattr(ent, "text", "")).strip()
            if not ent_text:
                continue

            cleaned_lower = clean_word(ent_text).lower()

            # Սխալ «անձ» պիտակներ։
            if label == "PERSON" and cleaned_lower in INVALID_PERSON_WORDS:
                continue

            normalized = normalize_arm_name(ent_text)

            # Հայկական անունները, որ սխալ թեգվել են որպես տեղանք,
            # վերաթեգավորում ենք որպես PERSON։
            if (
                normalized.lower() in ARMENIAN_GIVEN_NAMES_LOWER
                and label in {"GPE", "LOC", "FAC"}
            ):
                label = "PERSON"

            # Թվային պիտակ, բայց թվանշան չկա և բառը նման է անվան →
            # («Եփրեմին» MONEY/ORG ոչ ճիշտ թեգի դեպքում)։
            if label in NUMERIC_LABELS and not any(ch.isdigit() for ch in ent_text):
                if is_name_like(ent_text):
                    label = "PERSON"

            # Ժամի/ամսաթվի խառնում։ «Ժամը»-ն առանց թվանշանի ժամանակ չէ,
            # իսկ ամսաթվի նշիչ պարունակող DATE/TIME-ը դասակարգում ենք ճիշտ։
            if label == "TIME":
                if not any(ch.isdigit() for ch in ent_text):
                    continue
                if (
                    _DATE_MARKER_RE.search(ent_text.lower())
                    and not _CLOCK_RE.search(ent_text)
                ):
                    label = "DATE"
            elif label == "DATE":
                if (
                    _CLOCK_RE.search(ent_text)
                    and not _DATE_MARKER_RE.search(ent_text.lower())
                ):
                    label = "TIME"

            # Բիզնես-կատեգորիաները (հաշվետվության տողերի անվանումներ)
            # կազմակերպություն չեն։
            if label in {"ORGANIZATION", "ORG"}:
                lower = ent_text.lower()
                forms = abbreviation_forms(ent_text)

                # «ՀԾՀ», «ՍՀՀ»-ն իդենտիֆիկատորների հապավումներ են, ոչ թե
                # կազմակերպություններ։
                sensitive_label = next(
                    (
                        SENSITIVE_ABBREVIATIONS[form]
                        for form in forms
                        if form in SENSITIVE_ABBREVIATIONS
                    ),
                    None,
                )
                if sensitive_label is not None:
                    label = sensitive_label
                # «HR», «IT», «CEO» նման դերերը կազմակերպություն չեն։
                elif forms & NON_SENSITIVE_ABBREVIATIONS:
                    continue
                elif any(word in lower for word in ORG_CATEGORY_FALSE_POSITIVES):
                    continue

                # Մեկ բառով, հայատառ, հոլովված բառը ամենայն հավանականությամբ
                # անձ է, ոչ թե կազմակերպություն («Եփրեմին»)։
                elif looks_like_inflected_arm_name(ent_text) or is_name_like(ent_text):
                    label = "PERSON"

            start, end = get_entity_offsets(ent, text, search_position)
            if start is None:
                continue
            search_position = max(search_position, end)

            add_span(
                spans,
                start,
                end,
                text,
                label,
                "ner",
                NER_CONFIDENCE.get(label, 0.75),
            )

        return spans

    # ------------------------------------------------------------------
    # POS / lemma + բառարան
    # ------------------------------------------------------------------
    def _entity_ranges(self, doc) -> list[tuple[int, int]]:
        ranges: list[tuple[int, int]] = []
        for ent in getattr(doc, "ents", []) or []:
            start = getattr(ent, "start_char", None)
            end = getattr(ent, "end_char", None)
            if isinstance(start, int) and isinstance(end, int):
                ranges.append((start, end))
        return ranges

    def _from_doc_tokens(self, doc, text: str) -> list[SensitiveSpan]:
        """Անունների ճանաչում բառարանով, lemma-ով, POS-ով և ազգանվան կանոնով։"""

        spans: list[SensitiveSpan] = []
        entity_ranges = self._entity_ranges(doc) if doc is not None else []

        def covered(start: int, end: int) -> bool:
            return any(start < b and a < end for a, b in entity_ranges)

        words = []
        for sent in getattr(doc, "sentences", []) or []:
            words.extend(getattr(sent, "words", []) or [])

        if words:
            for word in words:
                surface = getattr(word, "text", "") or ""
                surface = surface.strip()
                if not surface or any(ch.isdigit() for ch in surface):
                    continue
                # Միատառ բառերը (օր.՝ «ք.» քաղաքի հապավումը) անուն չեն։
                if len(clean_word(surface)) < 2:
                    continue

                lemma = getattr(word, "lemma", None)
                upos = getattr(word, "upos", None)
                start = getattr(word, "start_char", None)
                end = getattr(word, "end_char", None)
                if not isinstance(start, int) or not isinstance(end, int):
                    continue

                if is_name_like(surface, lemma):
                    add_span(spans, start, end, text, "PERSON", "name_lexicon", 0.70)
                    continue

                if (
                    upos == "PROPN"
                    and self.detect_propn_names
                    and not covered(start, end)
                    and _ARMENIAN_ONLY_RE.match(surface)
                ):
                    add_span(spans, start, end, text, "PERSON", "pos", 0.55)

            return spans

        # Fallback՝ առանց stanza-ի (regex հայատառ/լատինատառ բառերի վրա)։
        for match in _ARM_WORD_RE.finditer(text):
            surface = match.group(1)
            if normalize_arm_name(surface).lower() in ARMENIAN_GIVEN_NAMES_LOWER:
                add_span(
                    spans, match.start(1), match.end(1), text,
                    "PERSON", "name_lexicon", 0.65,
                )

        return spans

    # ------------------------------------------------------------------
    # Regex
    # ------------------------------------------------------------------
    def _from_regex(self, text: str) -> list[SensitiveSpan]:
        spans: list[SensitiveSpan] = []
        for rule in self.regex_rules:
            for match in rule.pattern.finditer(text):
                add_span(
                    spans,
                    match.start(),
                    match.end(),
                    text,
                    rule.label,
                    "regex",
                    rule.confidence,
                )
        return spans

    # ------------------------------------------------------------------
    # Phrases (ուղիղ + lemma-ական)
    # ------------------------------------------------------------------
    def _from_phrases(self, doc, text: str) -> list[SensitiveSpan]:
        spans = self._phrases_raw(text)

        records = self._token_records(doc)
        if records:
            spans.extend(self._phrases_lemma(records, text))

        return spans

    def _phrases_raw(self, text: str) -> list[SensitiveSpan]:
        spans: list[SensitiveSpan] = []
        lower_text = text.lower()

        for label, phrases in self.phrases.items():
            for phrase in phrases:
                if not phrase:
                    continue
                phrase_lower = phrase.lower()
                position = 0
                while True:
                    idx = lower_text.find(phrase_lower, position)
                    if idx == -1:
                        break
                    add_span(
                        spans, idx, idx + len(phrase), text,
                        label, "phrase_rule",
                        self.phrase_confidence.get(label, 0.90),
                    )
                    position = idx + len(phrase)

        return spans

    def _token_records(self, doc) -> list[tuple[int, int, str]]:
        """Վերադարձնում է ``(start, end, base)`` ցանկը, որտեղ ``base``-ը
        lemma-ն կամ բառի հոլովազուրկ ձևն է (փոքրատառ)։
        """

        records: list[tuple[int, int, str]] = []
        for sent in getattr(doc, "sentences", []) or []:
            for word in getattr(sent, "words", []) or []:
                surface = getattr(word, "text", "") or ""
                lemma = getattr(word, "lemma", None) or surface
                start = getattr(word, "start_char", None)
                end = getattr(word, "end_char", None)
                if not isinstance(start, int) or not isinstance(end, int):
                    continue
                base = normalize_arm_name(str(lemma)).lower()
                if not base:
                    continue
                records.append((start, end, base))
        return records

    def _phrases_lemma(
        self, records: list[tuple[int, int, str]], text: str
    ) -> list[SensitiveSpan]:
        spans: list[SensitiveSpan] = []
        bases = [record[2] for record in records]

        for label, phrases in self.phrases.items():
            for phrase in phrases:
                if not phrase:
                    continue
                parts = [
                    normalize_arm_name(part).lower()
                    for part in phrase.split()
                    if part.strip()
                ]
                if not parts:
                    continue
                size = len(parts)
                for i in range(len(bases) - size + 1):
                    if bases[i : i + size] == parts:
                        start = records[i][0]
                        end = records[i + size - 1][1]
                        add_span(
                            spans, start, end, text,
                            label, "phrase_lemma",
                            self.phrase_confidence.get(label, 0.90),
                        )

        return spans
