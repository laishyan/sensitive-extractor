"""Server-ի թեստեր՝ առանց stanza մոդելի (nlp=None)։"""

from __future__ import annotations

import json
import threading
import urllib.request

from sensitive_extractor.extractor import SensitiveExtractor
from sensitive_extractor.server import build_server, render_page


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


def test_server_end_to_end_without_ner():
    extractor = SensitiveExtractor(nlp=None)
    httpd = build_server(host="127.0.0.1", port=0, extractor=extractor)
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
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=5)