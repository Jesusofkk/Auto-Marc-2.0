import asyncio
import json
import ssl
import time
from io import BytesIO
from pathlib import Path

import httpx
import pytest
import zxingcpp
from fastapi.testclient import TestClient
from PIL import Image
from pymarc import Record
from starlette.websockets import WebSocketDisconnect
from websockets.asyncio.client import connect

from automarc.config import Settings
from automarc.config_store import load_settings
from automarc.main import serve
from automarc.marc.models import BookMetadata
from automarc.sources import SourceHit, SourceResult
from automarc.vision.vlm_client import AIError
from automarc.web.app import create_app

NUMBER = "9780306406157"
BATCH = "/api/batches/1"
ITEM = "/api/items/1"
PAIR = "/api/mobile/pairing"


async def search(query):
    if query.title == "Vazio":
        return []
    book = BookMetadata(
        title="A história", authors=["Assis, Machado de"], year=2021, isbns=[NUMBER]
    )
    other = book.model_copy(update={"year": 2001})
    return [
        SourceResult(source="loc", hits=[SourceHit(source="loc", book=b) for b in [book, other]])
    ]


@pytest.fixture
def settings(tmp_path):
    return Settings(
        app_data_dir=tmp_path,
        mobile_lan_ip="127.0.0.1",
        open_browser=False,
        ai_provider="disabled",
        vision_ocr_enabled=False,
        ai_api_key=None,
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings, search=search)) as c:
        assert c.post("/api/batches", json={"name": "Obras"}).status_code == 201
        yield c


def done(c, url=ITEM):
    for _ in range(100):
        data = c.get(url).json()
        if data["status"] != "pending":
            return data
        time.sleep(0.01)
    pytest.fail("Item não processado")


def capture(c):
    assert c.post(BATCH + "/isbn", json={"isbn": "0306406152"}).status_code == 202
    data = done(c)
    assert data["status"] == "review", data
    return data["result"]


def png():
    pixels = zxingcpp.write_barcode_to_image(
        zxingcpp.create_barcode(NUMBER, zxingcpp.EAN13), scale=3
    )
    stream = BytesIO()
    Image.frombytes("L", pixels.shape[::-1], bytes(pixels)).save(stream, "PNG")
    return ("foto.png", stream.getvalue(), "image/png")


def test_system(client, settings):
    for path in ("/", "/mobile", "/mobile/live", "/api/health", "/docs", "/openapi.json"):
        assert client.get(path).status_code == 200
    url = "/api/settings"
    assert client.get(url).json()["standard"] == "rda"
    assert client.patch(url, json={"db_path": "bad"}).status_code == 422
    invalid = client.patch(url, json={"ai_api_key": "privada", "language": "pt"})
    assert invalid.status_code == 422 and "privada" not in invalid.text
    saved = client.patch(url, json={"ai_api_key": "privada", "standard": "aacr2"})
    assert saved.json()["ai_api_key"] == "**********"
    assert client.patch(url, json=saved.json()).status_code == 200
    assert client.app.state.services.settings.ai_api_key.get_secret_value() == "privada"
    assert "privada" not in settings.settings_path.read_text()
    assert load_settings(settings).standard == "aacr2"
    assert load_settings(settings).ai_api_key is None
    assert client.post("/api/cache/purge").json() == {"deleted": 0}
    assert client.post("/api/system/shutdown").status_code == 409
    assert client.get(url, headers={"Origin": "https://example.org"}).status_code == 403
    assert client.get(url, headers={"host": "example.org"}).status_code == 403


def test_network(settings):
    with TestClient(create_app(settings), client=("192.168.1.10", 42)) as lan:
        assert lan.get("/mobile").status_code == 200
        for path in ["/api/settings", PAIR, "/api/batches", "/docs", "/"]:
            assert lan.get(path).status_code == 403
        with pytest.raises(WebSocketDisconnect):
            with lan.websocket_connect("/ws/desktop"):
                pass


def test_batches(client):
    assert client.get("/api/batches").json() == [client.get(BATCH).json()]
    assert client.patch(BATCH, json={"name": "Novo"}).json()["name"] == "Novo"
    assert client.post(BATCH + "/isbn", json={"isbn": "123"}).status_code == 422
    assert client.post(BATCH + "/text", json={"title": "Vazio"}).status_code == 202
    assert done(client)["status"] == "error"
    assert client.post(ITEM + "/approve", json={"confirm_review": True}).status_code == 409
    assert client.delete(ITEM).status_code == 204
    assert client.get(ITEM).status_code == 404
    bad = ("bad.csv", b"isbn\n0306406152\n000\n")
    assert client.post(BATCH + "/csv", files={"file": bad}).status_code == 422
    assert client.get(BATCH + "/items").json() == []
    csv = ("books.csv", "isbn;title\n0306406152;\n;História".encode("utf-8-sig"))
    assert len(client.post(BATCH + "/csv", files={"file": csv}).json()) == 2
    for i in [1, 2]:
        assert done(client, f"/api/items/{i}")["status"] == "review"
    assert len(client.get(BATCH + "/items?status=review").json()) == 2
    assert client.delete(BATCH).status_code == 204
    assert client.get(BATCH).status_code == 404
    assert client.get(ITEM).status_code == 404


def test_review(client, monkeypatch):
    info = capture(client)
    assert info["alternatives"][0]["book"]["year"] == 2021
    assert client.post(ITEM + "/edition", json={"index": 9}).status_code == 422
    selected = client.post(ITEM + "/edition", json={"index": 0}).json()["result"]
    assert selected["book"]["year"] == 2021
    marc = selected["record"]
    extra = {"999": {"ind1": " ", "ind2": " ", "subfields": [{"a": "Local"}]}}
    marc["fields"].append(extra)
    title = next(f["245"] for f in marc["fields"] if "245" in f)
    title["subfields"][0]["a"] = "A obra"
    data = client.put(ITEM + "/marc", json={"record": marc}).json()["result"]
    assert data["book"]["title"] == "A obra"
    title["ind1"] = "XX"
    assert client.put(ITEM + "/marc", json={"record": marc}).status_code == 422
    form = data["book"] | {"subtitle": "teste", "year": 1990, "call_number": "123"}
    edited = client.put(ITEM + "/form", json=form).json()["result"]
    assert extra in edited["record"]["fields"]
    assert "1990" in next(f["008"] for f in edited["record"]["fields"] if "008" in f)
    assert client.post(ITEM + "/cutter", json={"table": "cutter_sanborn"}).status_code == 200
    legacy = client.post(ITEM + "/standard", json={"standard": "aacr2"}).json()["result"]
    assert legacy["record"]["leader"][18] == "a"
    assert client.post(ITEM + "/ai", json={}).json()["result"] == legacy

    async def failed(*args, **kwargs):
        raise AIError("Falha simulada")

    monkeypatch.setattr("automarc.web.routes_records.suggest_missing_fields", failed)
    assert client.post(ITEM + "/ai", json={}).status_code == 502
    assert client.get(ITEM).json()["result"] == legacy


def test_export(client):
    capture(client)
    url = BATCH + "/export"
    assert client.post(url, json={}).status_code == 409
    assert client.post(ITEM + "/approve", json={}).status_code == 409
    approved = client.post(ITEM + "/approve", json={"confirm_review": True}).json()
    assert approved["status"] == "approved" and not approved["result"]["needs_review"]
    assert client.post(url, json={"profile": "koha"}).status_code == 422
    assert client.get(ITEM).json()["status"] == "approved"
    response = client.post(
        url, json={"profile": "koha", "koha_branch": "HQ", "koha_item_type": "BK"}
    )
    assert Record(data=response.content)["952"]["a"] == "HQ"
    assert response.headers["X-Record-Count"] == "1"
    assert client.get(ITEM).json()["status"] == "exported"
    assert client.post(url, json={"format": "xml"}).content.startswith(b"<?xml")
    assert b"=245" in client.post(url, json={"format": "mrk"}).content
    assert client.post(url, json={"item_ids": [1, 44]}).status_code == 409
    assert client.post(ITEM + "/standard", json={"standard": "aacr2"}).json()["status"] == "review"


def test_conversion_preserves_transcription(client):
    result = capture(client)
    book = result["book"] | {"subtitle": "Parte I", "publisher": "Editora"}
    row = client.put(ITEM + "/form", json=book).json()
    for entry in row["result"]["provenance"]:
        if entry["tag"] in {"245", "264"}:
            entry.update(source="vision:vlm", ai_generated=True)
    client.app.state.services.repo.update_item(1, "review", result=row["result"])
    legacy = client.post(ITEM + "/standard", json={"standard": "aacr2"}).json()["result"]
    assert {p["tag"] for p in legacy["provenance"] if p["ai_generated"]} == {"245", "260"}
    book["subtitle"] = None
    edited = client.put(ITEM + "/form", json=book).json()["result"]
    title = next(f["245"] for f in edited["record"]["fields"] if "245" in f)
    assert title["subfields"] == [{"a": "A história"}]


def test_images(client):
    assert (
        client.post(BATCH + "/image", files={"file": png()}, data={"kind": "cover"}).status_code
        == 202
    )
    data = done(client)
    assert data["query"] == {"image": True, "kind": "cover"}
    assert data["result"]["book"]["isbns"] == [NUMBER]
    assert (
        client.post(
            BATCH + "/photos", files=[("files", png()), ("files", ("bad", b"bad"))]
        ).status_code
        == 202
    )
    assert done(client, "/api/items/2")["status"] == "review"
    assert done(client, "/api/items/3")["status"] == "error"


def test_pairing(client):
    assert client.get(PAIR).status_code == 404
    token = client.post(PAIR, json={"batch_id": 1}).json()["token"]
    assert client.get(PAIR).json()["token"] == token
    headers = {"Authorization": "Bearer " + token}
    url = "/api/mobile/isbn"
    assert client.post(url, json={"isbn": NUMBER}).status_code == 401
    with client.websocket_connect("/ws/desktop") as desktop:
        assert desktop.receive_json()["type"] == "connected"
        desktop.send_json({"type": "ping"})
        assert desktop.receive_json()["type"] == "pong"
        with client.websocket_connect("/ws/mobile") as mobile:
            mobile.send_json({"token": token})
            assert mobile.receive_json() == {"type": "connected", "batch_id": 1}
            assert desktop.receive_json()["type"] == "mobile.connected"
            desktop.send_json({"type": "capture.request", "kind": "cip"})
            assert mobile.receive_json() == {"type": "capture.request", "kind": "cip"}
            post = client.post(url, json={"isbn": NUMBER}, headers=headers)
            assert post.json() == {"item_id": 1, "status": "pending"}
            assert mobile.receive_json()["type"] == "capture.accepted"
            assert desktop.receive_json()["type"] == "item.pending"
            assert desktop.receive_json()["status"] == "review"
            assert (
                client.post(
                    "/api/mobile/capture", files={"file": png()}, headers=headers
                ).status_code
                == 202
            )
            client.post(PAIR, json={"batch_id": 1})
            assert mobile.receive_json()["type"] == "capture.accepted"
            assert mobile.receive()["code"] == 4001
    assert client.post(url, json={"isbn": NUMBER}, headers=headers).status_code == 401
    with client.websocket_connect("/ws/mobile") as ws:
        ws.send_json({"token": token})
        assert ws.receive()["code"] == 4001
    assert client.delete(PAIR).status_code == 204


def test_provider_and_limits(client, settings):
    url = "/api/settings"
    initial = settings.model_copy(
        update={"ai_provider": "openai", "ai_base_url": "https://example.org"}
    )
    client.patch(url, json={"ai_provider": "openai", "ai_api_key": "private"})
    changed = client.patch(url, json={"ai_provider": "gemini", "ai_api_key": "**********"})
    assert changed.json()["ai_api_key"] is None
    assert load_settings(initial).ai_base_url is None
    client.app.state.services.settings.vision_max_bytes = 5
    assert client.post(BATCH + "/image", files={"file": png()}).status_code == 413
    assert client.get(BATCH + "/items").json() == []


def test_partial_review(settings):
    async def none(query):
        return []

    with TestClient(create_app(settings, search=none)) as c:
        c.post("/api/batches", json={"name": "Parcial"})
        c.post(BATCH + "/image", files={"file": png()})
        data = done(c)
        assert data["result"]["is_partial"]
        url = ITEM + "/approve"
        assert c.post(url, json={"confirm_review": True}).status_code == 409
        book = data["result"]["book"] | {"title": "Revisto"}
        assert c.put(ITEM + "/form", json=book).status_code == 200
        assert c.post(url, json={"confirm_review": True}).status_code == 200


def test_shutdown_pending(settings):
    async def wait(query):
        await asyncio.Event().wait()

    app = create_app(settings, search=wait)
    with TestClient(app) as c:
        c.post("/api/batches", json={"name": "Interrompido"})
        c.post(BATCH + "/text", json={"title": "Aguardar"})
        assert c.get(ITEM).json()["status"] == "pending"
    assert app.state.services.repo.get_item(1).status == "error"


def test_expiration(settings):
    settings.mobile_token_ttl = 1
    with TestClient(create_app(settings)) as c:
        c.post("/api/batches", json={"name": "Expiração"})
        pair = c.post(PAIR, json={"batch_id": 1}).json()
        with c.websocket_connect("/ws/mobile") as ws:
            ws.send_json({"token": pair["token"]})
            assert ws.receive_json()["type"] == "connected"
            assert ws.receive()["code"] == 4001
        assert c.get(PAIR).status_code == 404


async def test_dual(settings, unused_tcp_port_factory):
    settings.http_port = unused_tcp_port_factory()
    settings.https_port = unused_tcp_port_factory()
    task = asyncio.create_task(serve(settings))
    try:
        crt = Path(settings.app_data_dir) / "certs/local.crt"
        http = f"http://127.0.0.1:{settings.http_port}"
        https = f"https://127.0.0.1:{settings.https_port}"
        for _ in range(100):
            if task.done():
                await task
            if crt.exists():
                break
            await asyncio.sleep(0.02)
        context = ssl.create_default_context(cafile=str(crt))
        async with httpx.AsyncClient(verify=context, trust_env=False) as c:
            for _ in range(100):
                try:
                    assert (await c.get(http + "/")).status_code == 200
                    break
                except httpx.ConnectError:
                    await asyncio.sleep(0.02)
            assert (await c.get(https + "/mobile/live")).status_code == 200
            await c.post(http + "/api/batches", json={"name": "Dual"})
            assert (await c.get(https + BATCH)).json()["name"] == "Dual"
            pair = (await c.post(http + PAIR, json={"batch_id": 1})).json()
            async with (
                asyncio.timeout(5),
                connect(
                    http.replace("http", "ws") + "/ws/desktop", origin=http, proxy=None
                ) as desktop,
                connect(
                    https.replace("https", "wss") + "/ws/mobile",
                    ssl=context,
                    origin=https,
                    proxy=None,
                ) as mobile,
            ):
                assert json.loads(await desktop.recv())["type"] == "connected"
                await mobile.send(json.dumps({"token": pair["token"]}))
                assert json.loads(await mobile.recv())["batch_id"] == 1
                assert json.loads(await desktop.recv())["type"] == "mobile.connected"
                await desktop.send('{"type":"capture.request"}')
                assert json.loads(await mobile.recv())["type"] == "capture.request"
            assert (await c.post(https + "/api/system/shutdown")).status_code == 202
        await asyncio.wait_for(task, 5)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
