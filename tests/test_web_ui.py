"""Testes da Fase 4B: templates HTML, assets 100% locais e acesso LAN mobile."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from automarc.config import Settings
from automarc.web.app import create_app

WEB_ROOT = Path(__file__).resolve().parents[1] / "src" / "automarc" / "web"
CDN_PATTERNS = (
    "https://",
    "http://",
    "//cdn.",
    "unpkg.com",
    "jsdelivr.net",
    "googleapis.com",
    "cdnjs.cloudflare.com",
)
STATIC_REF_RE = re.compile(r"""(?:src|href)=["'](/static/[^"']+)["']""")


@pytest.fixture
def ui_client(tmp_path):
    settings = Settings(
        app_data_dir=tmp_path,
        mobile_lan_ip="127.0.0.1",
        open_browser=False,
        ai_provider="disabled",
        vision_ocr_enabled=False,
    )
    with TestClient(create_app(settings)) as client:
        yield client


def test_pages_render_and_reference_only_local_assets(ui_client):
    expected_markers = {
        "/": [
            "AutoMARC 2.0",
            "automarcDesktop()",
            "/static/vendor/alpine.min.js",
            "/static/vendor/zxing-browser.min.js",
            "/static/css/automarc.css",
            "/static/js/desktop.js",
            "/static/js/marc-editor.js",
            "Conectar Celular (QR Code)",
            "Formulário Amigável",
            "Tabela MARC21 Técnica",
            "Exportar Lote",
        ],
        "/mobile": [
            "automarcMobile()",
            "/static/vendor/alpine.min.js",
            "/static/css/automarc.css",
            "/static/js/mobile.js",
            'capture="environment"',
        ],
        "/mobile/live": [
            "automarcMobileLive()",
            "/static/vendor/alpine.min.js",
            "/static/vendor/zxing-browser.min.js",
            "/static/css/automarc.css",
            "/static/js/mobile-live.js",
            "Fotografar Capa / Ficha",
        ],
    }

    referenced_assets: set[str] = set()
    for path, markers in expected_markers.items():
        resp = ui_client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        html = resp.text
        lower = html.lower()
        for bad in CDN_PATTERNS:
            assert bad not in lower, f"Referência externa proibida '{bad}' encontrada em {path}"
        for marker in markers:
            assert marker in html, f"Marcador esperado '{marker}' ausente em {path}"
        referenced_assets.update(STATIC_REF_RE.findall(html))

    assert referenced_assets, "Nenhum asset /static/ encontrado nos templates"
    for asset_path in sorted(referenced_assets):
        asset_resp = ui_client.get(asset_path)
        assert asset_resp.status_code == 200, f"Asset local ausente: {asset_path}"
        assert len(asset_resp.content) > 0


def test_no_external_cdn_in_templates_css_or_custom_js():
    files = [
        *sorted((WEB_ROOT / "templates").glob("*.html")),
        *sorted((WEB_ROOT / "static" / "css").glob("*.css")),
        *sorted((WEB_ROOT / "static" / "js").glob("*.js")),
    ]
    assert files
    for file_path in files:
        content = file_path.read_text(encoding="utf-8").lower()
        for bad in CDN_PATTERNS:
            assert bad not in content, f"URL externa '{bad}' encontrada em {file_path.name}"


def test_mobile_pages_and_static_assets_accessible_on_lan(tmp_path):
    settings = Settings(
        app_data_dir=tmp_path,
        mobile_lan_ip="127.0.0.1",
        open_browser=False,
        mobile_enabled=True,
    )
    with TestClient(create_app(settings), client=("192.168.1.42", 54321)) as lan:
        for path in (
            "/mobile",
            "/mobile/live",
            "/static/css/automarc.css",
            "/static/vendor/alpine.min.js",
            "/static/vendor/zxing-browser.min.js",
            "/static/js/api.js",
            "/static/js/mobile.js",
            "/static/js/mobile-live.js",
        ):
            resp = lan.get(path)
            assert resp.status_code == 200, f"Falha LAN em {path}: {resp.status_code}"
