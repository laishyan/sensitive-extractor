"""Փոքրիկ localhost վեբ ինտերֆեյս։

Մեկ պրոցես՝ մեկ անգամ բեռնված stanza pipeline-ով, որին միանում ես
բրաուզերից՝ տեղադրում տեքստ և ստանում գունավոր արդյունքը։ Ամեն ինչ տեղական
է (on-prem)։

Օգտագործում՝

    python -m sensitive_extractor --serve --open-browser

կամ ``--no-ner`` ռեժիմով (առանց մոդելի՝ ակնթարթային․ օգտակար է UI-ը
փորձարկելու համար)։
"""

from __future__ import annotations

import json
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from .benchmark_api import BenchmarkAPI
from .benchmark_store import RevisionConflict
from .experiment import Experiment
from .extractor import SensitiveExtractor, unique_span_texts
from .highlight import LABEL_COLORS, highlight_html
from .llm import ProviderError
from .storage import RunStore

DEFAULT_SAMPLE = """Ես տվի Եփրեմին 100000 դրամ։

Անուշը զանգահարեց +374 91 123456 համարով, էլ. փոստը՝ anush@example.am։

Բանկային հաշիվ՝ 12345678901234567890, ՀԾՀ՝ 1234567890։

Հանդիպումը՝ 18:42-ին, 05.03.2024։ Սա նախնական հաշվետվություն է՝ ներքին օգտագործման։
"""


PAGE_HTML = """<!DOCTYPE html>
<html lang="hy">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Կոնֆիդենցիալ ինֆորմացիայի դետեկտոր</title>
<style>
:root {
    --bg: #f6f7f9; --card: #ffffff; --border: #e3e6ea;
    --text: #1f2430; --muted: #6b7280; --accent: #2f6feb;
}
* { box-sizing: border-box; }
body {
    margin: 0; background: var(--bg); color: var(--text);
    font-family: -apple-system, "Segoe UI", Roboto, Arial,
        "Noto Sans Armenian", sans-serif;
}
header { max-width: 1000px; margin: 0 auto; padding: 26px 20px 6px; }
header h1 { margin: 0 0 6px; font-size: 24px; }
header p { margin: 0; color: var(--muted); }
main {
    max-width: 1000px; margin: 0 auto; padding: 16px 20px 70px;
    display: grid; gap: 16px;
}
.card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px;
}
label { font-weight: 600; display: block; margin-bottom: 8px; }
textarea {
    width: 100%; min-height: 170px; resize: vertical; padding: 12px;
    border: 1px solid var(--border); border-radius: 8px;
    font: inherit; line-height: 1.6; background: #fff; color: var(--text);
}
.actions {
    display: flex; gap: 8px; align-items: center;
    margin-top: 12px; flex-wrap: wrap;
}
button {
    font: inherit; padding: 9px 16px; border-radius: 8px;
    border: 1px solid transparent; background: var(--accent);
    color: #fff; cursor: pointer;
}
button:hover { filter: brightness(1.05); }
button:disabled { opacity: .6; cursor: default; }
button.ghost { background: #fff; color: var(--text); border-color: var(--border); }
#status { color: var(--muted); font-size: 14px; }
.output { white-space: pre-wrap; line-height: 1.9; font-size: 17px; }
.output mark { border-radius: 4px; padding: 2px 4px; }
.output sup { font-size: 9px; margin-left: 3px; opacity: .65; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td {
    text-align: left; padding: 8px 10px;
    border-bottom: 1px solid var(--border); vertical-align: top;
}
th { color: var(--muted); font-weight: 600; }
.chip {
    display: inline-block; padding: 2px 8px; border-radius: 999px;
    border: 1px solid rgba(0, 0, 0, .08); font-size: 12px;
}
.badge {
    background: #eef1f5; border-radius: 999px; padding: 1px 8px;
    font-size: 13px; color: var(--muted);
}
#texts { margin-top: 12px; }
#texts code {
    background: #eef1f5; padding: 4px 8px; border-radius: 6px;
    margin: 2px; display: inline-block;
}
h2 { font-size: 16px; margin: 0 0 12px; }
.hint { color: var(--muted); font-size: 13px; margin-top: 10px; }
</style>
</head>
<body>
<header>
    <h1>Կոնֆիդենցիալ ինֆորմացիայի դետեկտոր</h1>
    <p>On-prem՝ ամեն ինչ աշխատում է տեղական։ Տեղադրիր տեքստը և ստուգիր։</p>
</header>
<main>
    <section class="card">
        <label for="input">Տեքստ</label>
        <textarea id="input" spellcheck="false"></textarea>
        <div class="actions">
            <button id="check">Ստուգել</button>
            <button id="example" class="ghost">Օրինակ</button>
            <button id="clear" class="ghost">Մաքրել</button>
            <span id="status"></span>
        </div>
        <div class="hint">Ctrl + Enter՝ արագ ստուգել</div>
    </section>

    <section class="card">
        <h2>Արդյունք</h2>
        <div id="output" class="output"></div>
    </section>

    <section class="card">
        <h2>Գտնված էնտիտիներ <span id="count" class="badge">0</span></h2>
        <table>
            <thead>
                <tr>
                    <th>Տեքստ</th><th>Պիտակ</th>
                    <th>Վստ.</th><th>Աղբյուր</th>
                </tr>
            </thead>
            <tbody id="rows"></tbody>
        </table>
        <div id="texts"></div>
    </section>
</main>
<script>
const SAMPLE = SAMPLE_TEXT;
const input = document.getElementById("input");
const output = document.getElementById("output");
const rows = document.getElementById("rows");
const count = document.getElementById("count");
const textsEl = document.getElementById("texts");
const statusEl = document.getElementById("status");
const checkBtn = document.getElementById("check");
const labelColors = {};

input.value = SAMPLE;

function renderEntities(entities, colors) {
    Object.assign(labelColors, colors || {});
    rows.innerHTML = "";
    entities.forEach(function (e) {
        const tr = document.createElement("tr");

        const tdText = document.createElement("td");
        tdText.textContent = e.text;

        const tdLabel = document.createElement("td");
        const chip = document.createElement("span");
        chip.className = "chip";
        chip.textContent = e.label;
        chip.style.background = labelColors[e.label] || "#eeeeee";
        tdLabel.appendChild(chip);

        const tdConf = document.createElement("td");
        tdConf.textContent = Number(e.confidence).toFixed(2);

        const tdSource = document.createElement("td");
        tdSource.textContent = e.source;

        tr.append(tdText, tdLabel, tdConf, tdSource);
        rows.appendChild(tr);
    });
    count.textContent = entities.length;
}

function renderTexts(texts) {
    textsEl.innerHTML = "";
    (texts || []).forEach(function (t) {
        const code = document.createElement("code");
        code.textContent = t;
        textsEl.appendChild(code);
    });
}

async function run() {
    const text = input.value;
    if (!text.trim()) {
        statusEl.textContent = "Տեքստը դատարկ է։";
        return;
    }
    checkBtn.disabled = true;
    statusEl.textContent = "Աշխատում է…";
    const started = performance.now();
    try {
        const response = await fetch("/api/extract", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: text })
        });
        if (!response.ok) {
            throw new Error("HTTP " + response.status);
        }
        const data = await response.json();
        output.innerHTML = data.html;
        renderEntities(data.entities || [], data.label_colors || {});
        renderTexts(data.texts || []);
        const elapsed = data.elapsed_ms != null
            ? data.elapsed_ms
            : Math.round(performance.now() - started);
        statusEl.textContent = "Պատրաստ է՝ " + elapsed + " ms" +
            (data.cached ? " (քեշից)" : "");
    } catch (error) {
        statusEl.textContent = "Սխալ՝ " + error.message;
    } finally {
        checkBtn.disabled = false;
    }
}

checkBtn.addEventListener("click", run);
document.getElementById("example").addEventListener("click", function () {
    input.value = SAMPLE;
});
document.getElementById("clear").addEventListener("click", function () {
    input.value = "";
    output.innerHTML = "";
    rows.innerHTML = "";
    textsEl.innerHTML = "";
    count.textContent = "0";
    statusEl.textContent = "";
});
input.addEventListener("keydown", function (event) {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
        run();
    }
});
</script>
</body>
</html>
"""


def render_page(sample_text: str = DEFAULT_SAMPLE) -> str:
    """Վերադարձնում է էջի HTML-ը՝ ներդրված օրինակով։"""

    sample_json = json.dumps(sample_text, ensure_ascii=False)
    return PAGE_HTML.replace("SAMPLE_TEXT", sample_json)


def make_handler(
    extractor: SensitiveExtractor, page_html: str, store=None, provider=None
):
    """Ստեղծում է HTTP handler-ի դասը՝ կցված extractor-ին։"""

    lock = threading.Lock()
    experiment = Experiment(extractor, store or RunStore(), provider, lock)
    benchmark = BenchmarkAPI(experiment)
    comparison_page = Path(__file__).with_name("comparison.html").read_bytes()
    # Նույն տեքստի կրկնակի ստուգումները վերադարձվում են ակնթարթորեն։
    cache: dict[str, dict] = {}
    cache_limit = 128

    class Handler(BaseHTTPRequestHandler):
        server_version = "SensitiveExtractor/0.2"

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def do_GET(self) -> None:  # noqa: N802 (stdlib API)
            if self.path in ("/", "/index.html"):
                self._send(200, comparison_page, "text/html; charset=utf-8")
            elif self.path == "/benchmark":
                self._send(
                    200,
                    Path(__file__).with_name("benchmark.html").read_bytes(),
                    "text/html; charset=utf-8",
                )
            elif self.path.startswith("/api/benchmark/"):
                try:
                    if "/download/" in self.path:
                        content, mime = benchmark.download(self.path)
                        self._send(200, content, mime)
                    else:
                        self._send_json(200, benchmark.get(self.path))
                except (ValueError, FileNotFoundError) as exc:
                    self._send_json(400, {"error": str(exc)})
                except Exception:
                    self._send_json(
                        503, {"error": "Cannot read the benchmark database or export."}
                    )
            elif self.path == "/extractor":
                self._send(200, page_html.encode("utf-8"), "text/html; charset=utf-8")
            elif self.path == "/api/health":
                self._send_json(200, {"ok": True})
            elif self.path == "/api/config":
                self._send_json(200, experiment.configuration())
            elif self.path == "/api/runs":
                try:
                    self._send_json(200, {"runs": experiment.store.recent()})
                except Exception:
                    self._send_json(
                        503, {"error": "Cannot read the comparison database."}
                    )
            elif self.path.startswith("/api/runs/"):
                try:
                    run_id = str(uuid.UUID(urlsplit(self.path).path.rsplit("/", 1)[-1]))
                    run = experiment.store.get(run_id)
                    self._send_json(
                        200 if run else 404, run or {"error": "Run not found."}
                    )
                except ValueError:
                    self._send_json(400, {"error": "Invalid run ID."})
                except Exception:
                    self._send_json(
                        503, {"error": "Cannot read the comparison database."}
                    )
            else:
                self._send(404, b"Not found", "text/plain; charset=utf-8")

        def do_POST(self) -> None:  # noqa: N802 (stdlib API)
            if self.path not in (
                "/api/extract",
                "/api/compare",
                "/api/benchmark/review",
                "/api/benchmark/export",
                "/api/benchmark/start",
            ):
                self._send(404, b"Not found", "text/plain; charset=utf-8")
                return

            if (
                self.path != "/api/extract"
                and self.headers.get_content_type() != "application/json"
            ):
                self._send_json(415, {"error": "Use Content-Type: application/json."})
                return

            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0 or length > 200000:
                    self._send_json(413, {"error": "Request body is too large."})
                    return
                raw = self.rfile.read(length)
                data = json.loads(raw.decode("utf-8") or "{}")
                if not isinstance(data, dict) or not isinstance(
                    data.get("text", ""), str
                ):
                    raise ValueError("Expected an object with a text string.")
                text = data.get("text", "")
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "invalid JSON body"})
                return

            if self.path == "/api/compare":
                try:
                    if not text.strip() or len(text) > 10000:
                        raise ValueError("Enter between 1 and 10,000 characters.")
                    use_openai = data.get("use_openai", True)
                    if type(use_openai) is not bool:
                        raise ValueError("use_openai must be true or false.")
                    run_id = str(uuid.UUID(data["request_id"]))
                    run = experiment.run(text, run_id, use_openai)
                    self._send_json(200, run)
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    message = (
                        str(exc)
                        if isinstance(exc, ValueError)
                        else "A valid UUID request_id is required."
                    )
                    self._send_json(400, {"error": message})
                except ProviderError as exc:
                    self._send_json(503, {"error": str(exc)})
                except Exception:
                    self._send_json(
                        503,
                        {
                            "error": "Cannot save the run. Check the SQL connection before retrying."
                        },
                    )
                return

            if self.path.startswith("/api/benchmark/"):
                try:
                    self._send_json(200, benchmark.post(self.path, data))
                except RevisionConflict as exc:
                    self._send_json(409, {"error": str(exc)})
                except (ValueError, KeyError, TypeError, AttributeError) as exc:
                    self._send_json(
                        400,
                        {
                            "error": str(exc)
                            if isinstance(exc, ValueError)
                            else "Invalid benchmark request."
                        },
                    )
                except Exception:
                    self._send_json(
                        503,
                        {
                            "error": "Cannot save the benchmark record or generate the report."
                        },
                    )
                return

            started = time.perf_counter()
            is_cached = False
            with lock:
                result = cache.get(text)
                if result is None:
                    spans = extractor.extract(text)
                    result = {
                        "html": highlight_html(text, spans),
                        "entities": [span.to_dict() for span in spans],
                        "texts": unique_span_texts(spans),
                    }
                    if len(cache) >= cache_limit:
                        cache.clear()
                    cache[text] = result
                else:
                    is_cached = True

            payload = dict(result)
            payload["label_colors"] = LABEL_COLORS
            payload["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 1)
            payload["cached"] = is_cached
            self._send_json(200, payload)

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            # Կոնսոլը մաքուր պահելու համար չենք տպում ամեն հարցում։
            pass

    return Handler


def build_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    extractor: SensitiveExtractor | None = None,
    store: RunStore | None = None,
    provider=None,
) -> ThreadingHTTPServer:
    """Կառուցում է (բայց չի սկսում) HTTP սերվերը։"""

    if extractor is None:
        raise ValueError("extractor-ը պարտադիր է")
    handler = make_handler(extractor, render_page(), store, provider)
    return ThreadingHTTPServer((host, port), handler)


def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    extractor: SensitiveExtractor | None = None,
    open_browser: bool = False,
) -> None:
    """Սկսում է localhost սերվերը (արգելափակող)։"""

    httpd = build_server(host=host, port=port, extractor=extractor)
    actual_host, actual_port = httpd.server_address[:2]
    url = f"http://{actual_host}:{actual_port}/"

    # Warmup. Առանց սրա՝ ամենաառաջին հարցումը լինում է դանդաղ (lazy init)։
    print("Warmup…")
    try:
        extractor.extract("Տաքացում՝ Եփրեմին 100000 դրամ 05.03.2024 18:42-ին։")
    except Exception:
        pass

    print(f"Սերվերը աշխատում է՝ {url}")
    print("Կանգնեցնելու համար՝ Ctrl+C")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nԿանգնեցվում է…")
    finally:
        httpd.server_close()
