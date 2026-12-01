"""Server-ի թեստեր՝ առանց stanza մոդելի (nlp=None)։"""

from __future__ import annotations

import json
import threading
import urllib.request
from uuid import uuid4

import pytest

from sensitive_extractor.extractor import SensitiveExtractor
from sensitive_extractor.server import build_server, render_page
from sensitive_extractor.storage import RunStore


def _request(url: str, data: dict | None = None):
    if data is not None:
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
        )
    else:
        request = urllib.request.Request(url)
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, response.read().decode("utf-8")


def test_render_page_embeds_sample():
    page = render_page('Օրինակ "չակերտներով"')
    assert "Օրինակ" in page
    assert "<textarea" in page


def test_server_end_to_end_without_ner(tmp_path):
    extractor = SensitiveExtractor(nlp=None)
    store = RunStore("sqlite:///" + str(tmp_path / "runs.db"))
    httpd = build_server(host="127.0.0.1", port=0, extractor=extractor, store=store)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    host, port = httpd.server_address[:2]
    base = f"http://{host}:{port}"

    try:
        status, body = _request(base + "/")
        assert status == 200
        assert "Կոնֆիդենցիալ" in body

        status, body = _request(base + "/api/health")
        assert status == 200
        assert json.loads(body)["ok"] is True

        status, body = _request(
            base + "/api/extract",
            {"text": "Ես տվի Եփրեմին 100000 դրամ"},
        )
        assert status == 200
        data = json.loads(body)
        assert "100000" in data["texts"]
        assert "<mark" in data["html"]
        assert any(e["label"] == "FINANCIAL_AMOUNT" for e in data["entities"])
        assert "FINANCIAL_AMOUNT" in data["label_colors"]
        assert "elapsed_ms" in data
        assert data["cached"] is False

        # Նույն տեքստը երկրորդ անգամ → քեշից։
        status, body = _request(
            base + "/api/extract",
            {"text": "Ես տվի Եփրեմին 100000 դրամ"},
        )
        assert status == 200
        assert json.loads(body)["cached"] is True

        status, body = _request(base + "/api/config")
        assert json.loads(body)["database"] == "sqlite"
        status, body = _request(base + "/extractor")
        assert status == 200

        run_id = str(uuid4())
        payload = {"text": "Անուշը test@example.com", "request_id": run_id, "use_openai": False}
        status, body = _request(base + "/api/compare", payload)
        saved = json.loads(body)
        assert saved["status"] == "ner_only"
        assert saved["llm"] is None
        status, body = _request(base + "/api/runs/" + run_id)
        assert json.loads(body) == saved
        status, body = _request(base + "/api/runs")
        assert json.loads(body)["runs"][0]["id"] == run_id
        with pytest.raises(urllib.error.HTTPError) as error:
            _request(base + "/api/compare", {"text": "", "request_id": str(uuid4())})
        assert error.value.code == 400
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)
