"""ARLIS (arlis.am) որոնումից փաստաթղթերի հավաքում։

Օգտագործում է arlis.am-ի ներքին JSON endpoint-ը.

    GET /hy/search/page/{page}?<urlencoded JSON> &order_by=

որտեղ JSON-ը պարունակում է `simple_text` (որոնվող տեքստ), իսկ
ոչ պարտադիր՝ `text_filter` (1 = միայն վերնագրում, 0 = վերնագրում և
տեքստում) և `status` (կարգավիճակների ցանկ)։

Ամբողջ տեքստը վերցվում է ակտի էջից՝ `/hy/acts/{id}/latest`։

Օրինակներ.

    python scripts/arlis_fetch.py --query "անձնական տվյալներ" --scope title --download
    python scripts/arlis_fetch.py --query "անձնական տվյալներ" --scope full --max-pages 3
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

BASE = "https://www.arlis.am"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)

LABEL_ACT_NUMBER = "Ակտի համար"
LABEL_ENACTED = "Ընդունման ամսաթիվ"
LABEL_EFFECTIVE = "Ուժի մեջ մտնելու ամսաթիվ"
LABEL_STATUS = "Կարգավիճակ"


# ----------------------------------------------------------------------
# HTTP
# ----------------------------------------------------------------------
def http_get(url: str, accept: str, retries: int = 3, timeout: int = 60) -> str:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": accept,
        "Accept-Language": "hy",
        "Referer": f"{BASE}/hy/search",
        "X-Requested-With": "XMLHttpRequest",
    }
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(min(2 * attempt, 6))
    raise RuntimeError(f"GET failed: {url} ({last_error})")


def build_search_url(
    query: str,
    page: int,
    text_filter: str,
    status: str,
) -> str:
    params: dict[str, str] = {"simple_text": query}
    if status:
        params["status"] = status
    if text_filter:
        params["text_filter"] = text_filter
    encoded = urllib.parse.quote(json.dumps(params, ensure_ascii=False))
    return f"{BASE}/hy/search/page/{page}?{encoded}&order_by="


# ----------------------------------------------------------------------
# Որոնման արդյունքների քարտերի parsing
# ----------------------------------------------------------------------
def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").replace("`", "")).strip()


def parse_cards(fragment: str) -> list[dict]:
    """Վերլուծում է ARLIS-ի JSON-ի `html` դաշտը՝ վերադարձնելով քարտերը։"""

    cards: list[dict] = []
    chunks = fragment.split('<div class="act-card ')[1:]

    for chunk in chunks:
        href_match = re.search(r'href="(/hy/acts/(\d+)/latest)"', chunk)
        if not href_match:
            continue
        href = href_match.group(1)
        act_id = href_match.group(2)

        title_match = re.search(
            r'class="text-content color-blue[^"]*">\s*(.*?)\s*</span>',
            chunk,
            re.DOTALL,
        )
        title = _clean(title_match.group(1)) if title_match else None

        meta: dict[str, str] = {}
        for label, value in re.findall(
            r'class="act-card__about-title[^"]*">\s*(.*?)\s*</div>'
            r'.*?class="act-card__about-value[^"]*">\s*(.*?)\s*</div>',
            chunk,
            re.DOTALL,
        ):
            meta[_clean(label)] = _clean(value)

        status_match = re.search(
            r'class="act-card__status[^"]*">.*?<span>(.*?)</span>',
            chunk,
            re.DOTALL,
        )
        status = _clean(status_match.group(1)) if status_match else None

        cards.append(
            {
                "id": act_id,
                "title": title,
                "act_number": meta.get(LABEL_ACT_NUMBER),
                "enacted": meta.get(LABEL_ENACTED),
                "effective": meta.get(LABEL_EFFECTIVE),
                "status": status or meta.get(LABEL_STATUS),
                "url": f"{BASE}{href}",
            }
        )

    return cards


def total_pages(fragment: str) -> int:
    pages = [int(x) for x in re.findall(r'data-page="(\d+)"', fragment)]
    return max(pages) if pages else 1


def total_count(fragment: str) -> int | None:
    match = re.search(
        r"result_count'\)\.innerHTML\s*=\s*[`(]\s*\(?<b>(\d+)</b>", fragment
    )
    return int(match.group(1)) if match else None


def collect_results(
    query: str,
    scope: str,
    status: str,
    max_pages: int,
    sleep: float,
) -> list[dict]:
    text_filter = "1" if scope == "title" else "0"
    collected: list[dict] = []
    seen: set[str] = set()

    page = 1
    while page <= max_pages:
        body = http_get(
            build_search_url(query, page, text_filter, status),
            accept="application/json",
        )
        fragment = json.loads(body).get("html", "")

        cards = parse_cards(fragment)
        if not cards:
            break

        new = 0
        for card in cards:
            if card["id"] in seen:
                continue
            seen.add(card["id"])
            card["query"] = query
            card["scope"] = scope
            collected.append(card)
            new += 1
        print(f"  էջ {page}: +{new} (ընդհանուր {len(collected)})")

        if new == 0:
            break
        page += 1
        time.sleep(sleep)

    return collected


# ----------------------------------------------------------------------
# Ակտի ամբողջ տեքստի extraction
# ----------------------------------------------------------------------
class _SectionParser(HTMLParser):
    """Հավաքում է `act-block__section` div-երի տեքստը։"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[str] = []
        self._depth = 0
        self._capture_depth: int | None = None
        self._skip = 0
        self._current: list[str] = []

    def handle_starttag(self, tag, attrs):  # noqa: D102
        attr_map = dict(attrs)
        classes = attr_map.get("class") or ""

        if self._capture_depth is not None and tag in ("script", "style"):
            self._skip += 1

        if tag == "div":
            self._depth += 1
            if self._capture_depth is None and "act-block__section" in classes:
                self._capture_depth = self._depth
                self._current = []

        if self._capture_depth is not None and not self._skip:
            if tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4"):
                self._current.append("\n")

    def handle_endtag(self, tag):  # noqa: D102
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag == "div":
            if (
                self._capture_depth is not None
                and self._depth == self._capture_depth
            ):
                self.blocks.append("".join(self._current))
                self._capture_depth = None
                self._current = []
            self._depth -= 1

    def handle_data(self, data):  # noqa: D102
        if self._capture_depth is not None and not self._skip:
            self._current.append(data)


def extract_act_text(html: str) -> str:
    parser = _SectionParser()
    parser.feed(html)
    if not parser.blocks:
        return ""
    longest = max(parser.blocks, key=len)
    longest = longest.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in longest.split("\n")]
    lines = [line for line in lines if line]
    return "\n".join(lines)


def fetch_act_text(url: str, sleep: float) -> str:
    html = http_get(url, accept="text/html")
    time.sleep(sleep)
    return extract_act_text(html)


# ----------------------------------------------------------------------
# Ամփոփ Ֆայլեր
# ----------------------------------------------------------------------
def slugify(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"[^\w\u0530-\u058f]+", "_", value, flags=re.UNICODE)
    return value.strip("_") or "query"


def write_outputs(
    out_dir: Path,
    query: str,
    results: list[dict],
    texts: dict[str, str],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    texts_dir = out_dir / "texts"
    texts_dir.mkdir(exist_ok=True)

    records = []
    for item in results:
        text = texts.get(item["id"], "")
        record = dict(item)
        record["chars"] = len(text)
        records.append(record)
        if text:
            (texts_dir / f"{item['id']}.txt").write_text(text, encoding="utf-8")

    (out_dir / "results.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    lines = [f"# {query}", f"# հավաքված՝ {len(records)}", ""]
    for record in records:
        lines.append(
            f"- {record.get('title')} | {record.get('act_number')} | "
            f"{record.get('enacted')} | {record.get('status')} | "
            f"{record['url']}"
        )
    (out_dir / "index.md").write_text("\n".join(lines), encoding="utf-8")


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="ARLIS փաստաթղթերի հավաքում")
    parser.add_argument("--query", required=True, help="որոնվող տեքստ")
    parser.add_argument(
        "--scope",
        choices=["title", "full"],
        default="title",
        help="title = միայն վերնագրում, full = վերնագրում և տեքստում",
    )
    parser.add_argument(
        "--status",
        default="",
        help="կարգավիճակների ցանկ (դատարկ՝ բոլորը)",
    )
    parser.add_argument("--max-pages", type=int, default=500)
    parser.add_argument("--limit", type=int, default=0, help="առավելագույն փաստաթուղթ")
    parser.add_argument("--download", action="store_true", help="ներբեռնել ամբողջ տեքստը")
    parser.add_argument("--out", default="data/arlis", help="ելքային պանակ")
    parser.add_argument("--sleep", type=float, default=0.4, help="դադար request-ների միջև")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    print(f"Որոնում՝ {args.query!r} ({args.scope})")
    results = collect_results(
        query=args.query,
        scope=args.scope,
        status=args.status,
        max_pages=args.max_pages,
        sleep=args.sleep,
    )
    if args.limit:
        results = results[: args.limit]
    print(f"Գտնվեց՝ {len(results)} փաստաթուղթ")

    texts: dict[str, str] = {}
    if args.download:
        for i, item in enumerate(results, 1):
            text = fetch_act_text(item["url"], sleep=args.sleep)
            texts[item["id"]] = text
            print(f"  [{i}/{len(results)}] {item['id']}՝ {len(text)} նշան")

    out_dir = Path(args.out) / slugify(args.query)
    write_outputs(out_dir, args.query, results, texts)
    print(f"Պահվեց՝ {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
