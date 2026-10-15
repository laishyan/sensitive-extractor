"""Հրամանային տողի ինտերֆեյս (CLI)։"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .extractor import SensitiveExtractor, unique_span_texts
from .highlight import render_document
from .nlp import DEFAULT_LANG, DEFAULT_PROCESSORS, build_pipeline, download
from .rules import DEFAULT_PHRASES


def _force_utf8() -> None:
    """Windows-ի կոնսոլը հաճախ cp1251/cp1252 է, ինչը չի կարողանում հայերեն
    տպել։ Ստիպում ենք UTF-8, որպեսզի արտածումը չընկնի UnicodeEncodeError-ով։
    """

    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _read_text(args: argparse.Namespace) -> str:
    if args.text is not None:
        return args.text
    if args.file is not None:
        return Path(args.file).read_text(encoding="utf-8")
    # Չտրված դեպքում կարդում ենք stdin-ից։
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit(
        "Տեքստ չի տրվել։ Օգտագործիր --text, --file կամ ուղարկիր stdin-ով։"
    )


def _load_phrases(path: str | None) -> dict[str, list[str]]:
    if not path:
        return DEFAULT_PHRASES
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("Phrases ֆայլը պետք է լինի JSON օբյեկտ՝ {label: [...]}")
    return {str(k): [str(x) for x in v] for k, v in data.items()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sensitive-extractor",
        description=(
            "On-prem հայերեն կոնֆիդենցիալ ինֆորմացիայի արդյունահանում "
            "(stanza NER + POS/lemma + regex + կանոններ)։"
        ),
    )
    parser.add_argument("--text", help="Մուտքային տեքստ ուղղակիորեն։")
    parser.add_argument("--file", help="Մուտքային տեքստի ֆայլ (UTF-8)։")
    parser.add_argument(
        "--json",
        nargs="?",
        const="-",
        default=None,
        metavar="PATH",
        help="JSON արտածում։ Առանց արժեքի՝ տպում է stdout; PATH-ով՝ գրում ֆայլ։",
    )
    parser.add_argument("--html", metavar="PATH", help="HTML վիզուալիզացիայի ֆայլ։")
    parser.add_argument(
        "--texts-only",
        action="store_true",
        help="Տպել միայն գտնված բառերի/արտահայտությունների ցանկը։",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Ներբեռնել stanza-ի մոդելները և դուրս գալ։",
    )
    parser.add_argument("--lang", default=DEFAULT_LANG, help="Լեզու (default: hy)։")
    parser.add_argument(
        "--processors", default=DEFAULT_PROCESSORS, help="stanza processors։"
    )
    parser.add_argument(
        "--model-dir", default=None, help="Մոդելների պանակը (ըստ ցանկության)։"
    )
    parser.add_argument("--gpu", action="store_true", help="Օգտագործել GPU։")
    parser.add_argument(
        "--no-offline",
        action="store_true",
        help="Թույլատրել ցանցի օգտագործումը stanza-ի կողմից (թարմացումներ)։",
    )
    parser.add_argument(
        "--phrases",
        default=None,
        metavar="JSON",
        help="Կանոնային արտահայտությունների JSON ֆայլ (փոխարինում է default-ը)։",
    )
    parser.add_argument(
        "--no-ner",
        action="store_true",
        help="Աշխատել առանց NER-ի (միայն regex + phrases)։",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Սկսել localhost վեբ ինտերֆեյսը (ոչ թե մեկանգամյա CLI արտածում)։",
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="Սերվերի host (default: 127.0.0.1)։"
    )
    parser.add_argument(
        "--port", type=int, default=8765, help="Սերվերի port (default: 8765)։"
    )
    parser.add_argument(
        "--open-browser",
        action="store_true",
        help="--serve ռեժիմում ավտոմատ բացել բրաուզերը։",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _force_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.download:
        print(f"Ներբեռնում եմ stanza մոդելները ({args.lang}) ...")
        download(
            lang=args.lang,
            processors=args.processors,
            model_dir=args.model_dir,
        )
        print("Պատրաստ է։")
        return 0

    phrases = _load_phrases(args.phrases)

    nlp = None
    if not args.no_ner:
        nlp = build_pipeline(
            lang=args.lang,
            processors=args.processors,
            use_gpu=args.gpu,
            offline=not args.no_offline,
            model_dir=args.model_dir,
        )

    extractor = SensitiveExtractor(nlp=nlp, phrases=phrases)

    if args.serve:
        from .server import serve

        serve(
            host=args.host,
            port=args.port,
            extractor=extractor,
            open_browser=args.open_browser,
        )
        return 0

    text = _read_text(args)
    spans = extractor.extract(text)

    if args.html:
        html = render_document("Sensitive Information Detection", text, spans)
        Path(args.html).write_text(html, encoding="utf-8")
        print(f"HTML գրված է՝ {args.html}")

    if args.json is not None:
        payload = {
            "text": text,
            "entities": [s.to_dict() for s in spans],
            "texts": unique_span_texts(spans),
        }
        serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.json == "-":
            print(serialized)
        else:
            Path(args.json).write_text(serialized, encoding="utf-8")
            print(f"JSON գրված է՝ {args.json}")
        return 0

    if args.texts_only:
        print(json.dumps(unique_span_texts(spans), ensure_ascii=False))
        return 0

    for span in spans:
        print(str(span))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
