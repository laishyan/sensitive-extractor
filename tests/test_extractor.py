"""Թեստեր՝ առանց stanza մոդելի (regex + phrases + merge)։

Integration թեստերը, որոնք իրական մոդել են պահանջում, նշված են
``@pytest.mark.skipif``-ով։
"""

from __future__ import annotations

from sensitive_extractor.extractor import SensitiveExtractor, merge_spans
from sensitive_extractor.model import SensitiveSpan


# ----------------------------------------------------------------------
# Fake NER, որպեսզի ստուգենք NER-ի հետ աշխատանքը առանց մոդելի։
# ----------------------------------------------------------------------
class FakeToken:
    def __init__(self, start_char: int, end_char: int) -> None:
        self.start_char = start_char
        self.end_char = end_char


class FakeEntity:
    def __init__(self, text: str, type_: str, start: int, end: int) -> None:
        self.text = text
        self.type = type_
        self.start_char = start
        self.end_char = end


class FakeDoc:
    def __init__(self, entities=None, sentences=None) -> None:
        self.ents = entities or []
        self.sentences = sentences or []


class FakeWord:
    def __init__(
        self,
        text: str,
        start_char: int,
        end_char: int,
        upos: str = "NOUN",
        lemma: str | None = None,
    ) -> None:
        self.text = text
        self.start_char = start_char
        self.end_char = end_char
        self.upos = upos
        self.lemma = lemma if lemma is not None else text


class FakeSentence:
    def __init__(self, words: list[FakeWord]) -> None:
        self.words = words


class FakeNLP:
    """Նախապես սահմանված entities-ներ վերադարձնող կեղծ pipeline։"""

    def __init__(self, entities: list[tuple[str, str]]) -> None:
        self._entities = entities

    def __call__(self, text: str) -> FakeDoc:
        entities = []
        for needle, label in self._entities:
            start = text.find(needle)
            if start != -1:
                entities.append(
                    FakeEntity(needle, label, start, start + len(needle))
                )
        return FakeDoc(entities)


class FakeTokenNLP:
    """Կեղծ pipeline, որը վերադարձնում է նախապես սահմանված բառեր՝
    ունիկալ ``(text, upos, lemma)``-ով, և գտնում դրանց offsets-ները։"""

    def __init__(self, words: list[tuple[str, str, str]]) -> None:
        self._words = words

    def __call__(self, text: str) -> FakeDoc:
        words: list[FakeWord] = []
        cursor = 0
        for surface, upos, lemma in self._words:
            start = text.find(surface, cursor)
            if start == -1:
                start = text.find(surface)
            if start == -1:
                continue
            end = start + len(surface)
            words.append(FakeWord(surface, start, end, upos, lemma))
            cursor = end
        return FakeDoc(entities=[], sentences=[FakeSentence(words)])


# ----------------------------------------------------------------------
# Regex
# ----------------------------------------------------------------------
def test_regex_amount_and_phone():
    extractor = SensitiveExtractor(nlp=None)
    text = "Փոխանցիր 100000 դրամ հաշվեհամարին +374 91 123456"
    texts = extractor.entity_texts(text)
    assert "100000" in texts
    assert any("374" in t for t in texts)


def test_regex_time_and_date():
    extractor = SensitiveExtractor(nlp=None)
    text = "Հանդիպումը՝ 18:42-ին, 05.03.2024։"
    labels = {s.label for s in extractor.extract(text)}
    assert "TIME" in labels
    assert "DATE" in labels


def test_regex_bank_account_beats_ssn():
    extractor = SensitiveExtractor(nlp=None)
    text = "Հաշիվ՝ 12345678901234567890"
    spans = extractor.extract(text)
    assert len(spans) == 1
    assert spans[0].label == "BANK_ACCOUNT"


def test_spelled_out_amount():
    extractor = SensitiveExtractor(nlp=None)
    text = "Պայմանագիրը՝ չորս հարյուր հազար դրամ։"
    texts = extractor.entity_texts(text)
    assert any("չորս հարյուր հազար" in t for t in texts)


# ----------------------------------------------------------------------
# Phrases
# ----------------------------------------------------------------------
def test_phrase_rule():
    extractor = SensitiveExtractor(nlp=None)
    text = "Սա նախնական հաշվետվություն է՝ ներքին օգտագործման։"
    labels = {s.label for s in extractor.extract(text)}
    assert "CONFIDENTIAL_DOCUMENT" in labels


# ----------------------------------------------------------------------
# NER (fake)
# ----------------------------------------------------------------------
def test_ner_person_and_name_correction():
    nlp = FakeNLP([("Արամը", "GPE"), ("Նարինեն", "PERSON")])
    extractor = SensitiveExtractor(nlp=nlp)
    text = "Արամը հանդիպեց Նարինենին։"
    spans = extractor.extract(text)
    labels = {s.text: s.label for s in spans}
    assert labels["Արամը"] == "PERSON"  # GPE -> PERSON ուղղում
    assert labels["Նարինեն"] == "PERSON"


def test_ner_org_category_false_positive_removed():
    nlp = FakeNLP([("արտաքին խորհրդատվություն", "ORGANIZATION")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Ծախսերը՝ արտաքին խորհրդատվություն։")
    assert all(s.label != "ORGANIZATION" for s in spans)


def test_ner_invalid_person_word_removed():
    nlp = FakeNLP([("Բառացիորեն", "PERSON")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Բառացիորեն այդպես էր։")
    assert all(s.label != "PERSON" for s in spans)


def test_ner_single_token_org_reclassified_as_person():
    nlp = FakeNLP([("Եփրեմին", "ORGANIZATION")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Ես տվի Եփրեմին 100000 դրամ")
    labels = {s.text: s.label for s in spans}
    assert labels["Եփրեմին"] == "PERSON"


def test_ner_latin_company_stays_org():
    nlp = FakeNLP([("Northbridge-ով", "ORGANIZATION")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Խոսել եմ Northbridge-ով։")
    labels = {s.text: s.label for s in spans}
    assert labels["Northbridge-ով"] == "ORGANIZATION"


def test_lexicon_detects_known_name_without_ner():
    extractor = SensitiveExtractor(nlp=None)
    texts = extractor.entity_texts("Անուշը եկավ տուն։")
    assert "Անուշը" in texts


def test_lexicon_ignores_lowercase_word():
    extractor = SensitiveExtractor(nlp=None)
    texts = extractor.entity_texts("անուշ երազ էր։")
    assert all("անուշ" not in t.lower() for t in texts)


# ----------------------------------------------------------------------
# Lemma / POS
# ----------------------------------------------------------------------
def test_money_without_digits_reclassified_as_person():
    # stanza-ն կարող է անունը թեգել որպես MONEY/ORG. Անունը պետք է դառնա PERSON։
    nlp = FakeNLP([("Եփրեմին", "MONEY")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Ես տվի Եփրեմին 100000 դրամ")
    labels = {s.text: s.label for s in spans}
    assert labels["Եփրեմին"] == "PERSON"


def test_lemma_matches_name_not_in_surface_form():
    # «Եփրեմին» NOUN է, lemma-ն՝ «եփրեմ» (անուն բառարանի մեջ է)։
    nlp = FakeTokenNLP([("Եփրեմին", "NOUN", "եփրեմ")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Ես տվի Եփրեմին 100000 դրամ")
    labels = {s.text: s.label for s in spans}
    assert labels["Եփրեմին"] == "PERSON"


def test_surname_rule_via_propn():
    nlp = FakeTokenNLP([("Փաշինյանը", "PROPN", "Փաշինյան")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Փաշինյանը հանդիպեց։")
    labels = {s.text: s.label for s in spans}
    assert labels["Փաշինյանը"] == "PERSON"


def test_unseen_propn_name_fallback():
    # Բառարանի մեջ չկա, NER-ը չի ծածկել, բայց PROPN է ու հայատառ։
    nlp = FakeTokenNLP([("Բաղդասար", "PROPN", "Բաղդասար")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Բաղդասար եկավ։")
    labels = {s.text: s.label for s in spans}
    assert labels["Բաղդասար"] == "PERSON"


def test_propn_fallback_can_be_disabled():
    nlp = FakeTokenNLP([("Բաղդասար", "PROPN", "Բաղդասար")])
    extractor = SensitiveExtractor(nlp=nlp, detect_propn_names=False)
    texts = extractor.entity_texts("Բաղդասար եկավ։")
    assert "Բաղդասար" not in texts


def test_lemma_phrase_matching():
    # Տեքստում «հաշվետվության», phrase-ը՝ «նախնական հաշվետվություն»։
    nlp = FakeTokenNLP(
        [
            ("Սա", "DET", "սա"),
            ("նախնական", "ADJ", "նախնական"),
            ("հաշվետվության", "NOUN", "հաշվետվություն"),
            ("մասին", "ADP", "մասին"),
        ]
    )
    extractor = SensitiveExtractor(nlp=nlp)
    labels = {s.label for s in extractor.extract("Սա նախնական հաշվետվության մասին")}
    assert "CONFIDENTIAL_DOCUMENT" in labels


# ----------------------------------------------------------------------
# Մասնագիտություն / դեր՝ ոչ կազմակերպություն
# ----------------------------------------------------------------------
def test_hr_profession_is_not_organization():
    nlp = FakeNLP([("HR", "ORGANIZATION")])
    extractor = SensitiveExtractor(nlp=nlp)
    texts = extractor.entity_texts("Նա աշխատում է որպես HR մասնագետ։")
    assert "HR" not in texts


def test_hr_with_suffix_is_not_organization():
    nlp = FakeNLP([("HR-ին", "ORGANIZATION")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Ես դիմեցի HR-ին։")
    assert all(s.label != "ORGANIZATION" for s in spans)


def test_hr_department_is_not_organization():
    nlp = FakeNLP([("HR բաժնի", "ORGANIZATION")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Նա HR բաժնի ղեկավարն է։")
    assert all(s.label != "ORGANIZATION" for s in spans)


# ----------------------------------------------------------------------
# Ժամ vs ամսաթիվ
# ----------------------------------------------------------------------
def test_bare_jam_word_is_not_time():
    nlp = FakeNLP([("Ժամը", "TIME")])
    extractor = SensitiveExtractor(nlp=nlp)
    texts = extractor.entity_texts("Ժամը 18:42-ին հանդիպում է։")
    assert "Ժամը" not in texts
    assert "18:42-ին" in texts


def test_date_tagged_as_time_is_corrected():
    nlp = FakeNLP([("05.03.2024", "TIME")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Փաստաթուղթը՝ 05.03.2024։")
    labels = {s.text: s.label for s in spans}
    assert labels["05.03.2024"] == "DATE"


def test_clock_tagged_as_date_is_corrected():
    nlp = FakeNLP([("18:42-ին", "DATE")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Հանդիպումը՝ 18:42-ին։")
    labels = {s.text: s.label for s in spans}
    assert labels["18:42-ին"] == "TIME"


def test_armenian_textual_date_split_and_coalesced():
    extractor = SensitiveExtractor(nlp=None)
    text = "Հանդիպումը՝ 2024 թվականի մարտի 5-ին ժամը 18:42-ին։"
    spans = extractor.extract(text)
    labels = {s.text: s.label for s in spans}
    assert labels.get("2024 թվականի մարտի 5-ին") == "DATE"
    assert labels.get("18:42-ին") == "TIME"


# ----------------------------------------------------------------------
# ՀՎՀՀ / հեռախոս
# ----------------------------------------------------------------------
def test_tax_id_is_not_phone():
    extractor = SensitiveExtractor(nlp=None)
    spans = extractor.extract("ՀՎՀՀ՝ 01234567")
    labels = [s.label for s in spans]
    assert "PHONE" not in labels
    assert "TAX_ID" in labels
    assert "01234567" in next(s for s in spans if s.label == "TAX_ID").text


def test_armenian_phone_still_detected():
    extractor = SensitiveExtractor(nlp=None)
    texts = extractor.entity_texts("Զանգիր +374 91 123456 համարով։")
    assert any("374" in t for t in texts)


# ----------------------------------------------------------------------
# Հասցե
# ----------------------------------------------------------------------
def test_address_detected():
    extractor = SensitiveExtractor(nlp=None)
    spans = extractor.extract("Աբովյան փողոց 5 տուն 3 հասցեում։")
    labels = {s.text: s.label for s in spans}
    assert labels.get("Աբովյան փողոց 5 տուն 3") == "ADDRESS"


def test_address_overrides_person_and_cardinal():
    nlp = FakeNLP([("Աբովյան", "PERSON"), ("5", "CARDINAL")])
    extractor = SensitiveExtractor(nlp=nlp)
    spans = extractor.extract("Աբովյան փողոց 5 տուն 3 հասցեում։")
    assert not any(s.label == "PERSON" for s in spans)
    assert any(s.label == "ADDRESS" for s in spans)


def test_address_with_apartment():
    extractor = SensitiveExtractor(nlp=None)
    spans = extractor.extract("Հյուսիսային պողոտա 12, բն. 4 հասցեում։")
    labels = {s.text: s.label for s in spans}
    assert labels.get("Հյուսիսային պողոտա 12, բն. 4") == "ADDRESS"


def test_address_with_two_word_street():
    extractor = SensitiveExtractor(nlp=None)
    spans = extractor.extract("ք. Վանաձոր, Տիգրան Մեծի պողոտա 45, բն. 12")
    assert any(s.label == "ADDRESS" for s in spans)


def test_single_letter_abbreviation_not_person():
    nlp = FakeTokenNLP([("ք", "PROPN", "ք")])
    extractor = SensitiveExtractor(nlp=nlp)
    texts = extractor.entity_texts("ք. Վանաձոր")
    assert "ք" not in texts


# ----------------------------------------------------------------------
# Օրենքներից քաղված անձնական տվյալների կատեգորիաներ
# ----------------------------------------------------------------------
def test_personal_data_category():
    extractor = SensitiveExtractor(nlp=None)
    text = "անձնական տվյալ` ֆիզիկական անձին վերաբերող ցանկացած տեղեկություն"
    labels = {s.label for s in extractor.extract(text)}
    assert "PERSONAL_DATA" in labels


def test_special_category():
    extractor = SensitiveExtractor(nlp=None)
    text = (
        "հատուկ կատեգորիայի անձնական տվյալ` անձի ռասայական, ազգային "
        "պատկանելությանը, քաղաքական հայացքներին, կրոնական համոզմունքներին, "
        "արհեստակցական միությանն անդամակցությանը, առողջական վիճակին ու "
        "սեռական կյանքին վերաբերող տեղեկություններ"
    )
    labels = {s.label for s in extractor.extract(text)}
    assert "SPECIAL_CATEGORY" in labels


def test_biometric_category():
    extractor = SensitiveExtractor(nlp=None)
    text = (
        "կենսաչափական անձնական տվյալներ` անձի ֆիզիկական և կենսաբանական "
        "առանձնահատկությունները"
    )
    labels = {s.label for s in extractor.extract(text)}
    assert "BIOMETRIC" in labels


def test_professional_secret():
    extractor = SensitiveExtractor(nlp=None)
    text = "Պետական, բանկային, նոտարական, փաստաբանական, ապահովագրական գաղտնիք"
    labels = {s.label for s in extractor.extract(text)}
    assert "PROFESSIONAL_SECRET" in labels


def test_identifier_field_with_value():
    extractor = SensitiveExtractor(nlp=None)
    spans = extractor.extract("անձնագրի համար` AB1234567")
    identifiers = [s for s in spans if s.label == "IDENTIFIER"]
    assert identifiers
    assert "AB1234567" in identifiers[0].text


def test_law_excerpt_detects_multiple_categories():
    extractor = SensitiveExtractor(nlp=None)
    text = (
        "Առանց անձի համաձայնության արգելվում է հատուկ կատեգորիայի անձնական "
        "տվյալներ մշակելը։ Կենսաչափական անձնական տվյալներ մշակվում են միայն "
        "տվյալների սուբյեկտի համաձայնությամբ։ Պահպանվում է բժշկական գաղտնիքը։"
    )
    labels = {s.label for s in extractor.extract(text)}
    assert {
        "SPECIAL_CATEGORY",
        "BIOMETRIC",
        "PROFESSIONAL_SECRET",
        "PERSONAL_DATA",
    } <= labels


# ----------------------------------------------------------------------
# Ընդլայնված բառապաշար՝ 1062 փաստաթղթերից
# ----------------------------------------------------------------------
def test_financial_terms_from_laws():
    extractor = SensitiveExtractor(nlp=None)
    text = "Վարկային պատմությունը և կենսաթոշակային տվյալները պահվում են։"
    labels = {s.label for s in extractor.extract(text)}
    assert "FINANCIAL" in labels


def test_legal_terms_from_laws():
    extractor = SensitiveExtractor(nlp=None)
    text = "Քրեական գործը և դատվածության տվյալները՝ վարչական վարույթի հետ։"
    labels = {s.label for s in extractor.extract(text)}
    assert "LEGAL_AUDIT" in labels


def test_health_terms_expanded():
    extractor = SensitiveExtractor(nlp=None)
    text = "Հոգեբուժական և քրոնիկ հիվանդությունների պատմությունը։"
    labels = {s.label for s in extractor.extract(text)}
    assert "HEALTH" in labels


def test_biometric_media_terms():
    extractor = SensitiveExtractor(nlp=None)
    text = "Տեսախցիկի ձայնագրությունը և դեմքի պատկերը՝ կենսաչափական տվյալներ։"
    labels = {s.label for s in extractor.extract(text)}
    assert "BIOMETRIC" in labels


def test_passport_identifier_field():
    extractor = SensitiveExtractor(nlp=None)
    text = "Անձնագիր` AB1234567"
    labels = {s.label for s in extractor.extract(text)}
    assert "IDENTIFIER" in labels


# ----------------------------------------------------------------------
# Merge
# ----------------------------------------------------------------------
def test_merge_prefers_priority():
    text = "100000"
    spans = [
        SensitiveSpan(0, 6, text, "CARDINAL", "ner", 0.6),
        SensitiveSpan(0, 6, text, "FINANCIAL_AMOUNT", "regex", 0.9),
    ]
    merged = merge_spans(spans)
    assert len(merged) == 1
    assert merged[0].label == "FINANCIAL_AMOUNT"


def test_merge_non_overlapping_kept():
    spans = [
        SensitiveSpan(0, 4, "Արամ", "PERSON", "ner", 0.9),
        SensitiveSpan(5, 11, "100000", "FINANCIAL_AMOUNT", "regex", 0.9),
    ]
    merged = merge_spans(spans)
    assert len(merged) == 2


# ----------------------------------------------------------------------
# UX օրինակ՝ հենց օգտագործողի դեպքը (առանց NER-ի կստանանք միայն 100000)
# ----------------------------------------------------------------------
def test_user_example_regex_part():
    extractor = SensitiveExtractor(nlp=None)
    texts = extractor.entity_texts("Ես տվի Եփրեմին 100000 դրամ")
    assert "100000" in texts
