import json
from datetime import UTC, datetime
from io import BytesIO
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import zxingcpp
from PIL import Image

from automarc.config import Settings
from automarc.marc import serialize
from automarc.marc.models import BookMetadata
from automarc.sources import SearchQuery, SourceHit, SourceResult
from automarc.sources.orchestrator import Orchestrator
from automarc.vision import (
    ExtractedBookData,
    VisionPipelineResult,
    catalog_image,
    extract_image,
)
from automarc.vision.vlm_client import AIError, VLMClient

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def photo():
    buffer = BytesIO()
    Image.new("RGB", (160, 100), "white").save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def settings():
    return Settings(
        ai_provider="ollama",
        ai_model="local",
        vision_vlm_enabled=True,
        vision_ocr_enabled=True,
        vision_ocr_min_confidence=0.5,
    )


@pytest.mark.parametrize("provider", ["openai", "ollama", "gemini"])
async def test_provider_contract(provider):
    settings = Settings(
        ai_provider=provider,
        ai_model="teste",
        ai_base_url=None,
        ai_api_key=None if provider == "ollama" else "segredo",
    )
    assert "segredo" not in repr(settings)

    def respond(request):
        assert "segredo" not in str(request.url)
        body = json.loads(request.content)
        data = json.dumps(
            {
                "title": "Física",
                "isbns": ["0-306-40615-2", "9780306406157", "123"],
                "publisher": None,
                "language": "pt-BR",
            }
        )
        if provider == "gemini":
            assert request.url.path == "/v1beta/models/teste:generateContent"
            assert request.headers["x-goog-api-key"] == "segredo"
            assert body["contents"][0]["parts"][1]["inlineData"]["data"].startswith("/9j/")
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"text": "pensamento", "thought": True},
                                    {"text": data},
                                ]
                            }
                        }
                    ]
                },
            )
        assert request.url.path == "/v1/chat/completions"
        if provider == "ollama":
            assert request.url.host == "127.0.0.1" and "authorization" not in request.headers
        else:
            assert request.headers["authorization"] == "Bearer segredo"
        image_url = body["messages"][0]["content"][1]["image_url"]["url"]
        assert image_url.startswith("data:image/jpeg;base64,/9j/")
        content = f"```json\n{data}\n```"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        data = await VLMClient(settings, client).extract(Image.new("RGB", (50, 50)))
        assert not client.is_closed
    assert data.title == "Física" and data.language == "por"
    assert data.isbns == ["9780306406157"]


@pytest.mark.parametrize("content", ["texto", "[]", '{"year": -1}', '{"control_number":"x"}'])
async def test_invalid_response(content):
    def respond(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    settings = Settings(ai_provider="ollama", ai_model="teste")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(AIError):
            await VLMClient(settings, client).extract(Image.new("RGB", (1, 1)))


async def test_barcode_short_circuits_and_searches(settings):
    code = zxingcpp.create_barcode("9780306406157", zxingcpp.EAN13)
    pixels = zxingcpp.write_barcode_to_image(code, scale=3)
    buffer = BytesIO()
    Image.frombytes("L", pixels.shape[::-1], bytes(pixels)).save(buffer, "PNG")
    book = BookMetadata(title="Física", isbns=["0306406152"])
    hit = SourceHit(source="loc", book=book)
    search = AsyncMock(return_value=[SourceResult(source="loc", hits=[hit])])
    vlm, ocr = AsyncMock(), Mock()
    result = await catalog_image(
        buffer.getvalue(),
        settings,
        search=search,
        vlm=vlm,
        ocr_engine=ocr,
        now=NOW,
    )
    search.assert_awaited_once_with(SearchQuery(isbn="9780306406157"))
    assert result.annotated.base_source == "loc" and not result.annotated.is_partial
    assert len(result.attempts) == 1 and result.attempts[0].stage == "barcode"
    vlm.extract.assert_not_called()
    ocr.assert_not_called()


async def test_vlm_to_partial(photo, settings):
    vlm, ocr = AsyncMock(), Mock()
    vlm.extract.return_value = ExtractedBookData(
        title="Chuva",
        authors=["Silva, Ana"],
        publisher="Lua",
        year=2019,
        edition="2. ed.",
    )
    search = AsyncMock(return_value=[SourceResult(source="loc", error="HTTP 500")])
    result = await catalog_image(
        photo,
        settings,
        vlm=vlm,
        ocr_engine=ocr,
        search=search,
        now=NOW,
    )
    ocr.assert_not_called()
    search.assert_awaited_once_with(
        SearchQuery(
            title="Chuva",
            author="Silva, Ana",
            publisher="Lua",
            year=2019,
            edition="2. ed.",
        )
    )
    saved = VisionPipelineResult.model_validate_json(result.model_dump_json())
    assert saved.source_results[0].error == "HTTP 500"
    record = saved.annotated
    assert record.needs_review and record.is_partial and record.validation.is_valid
    assert record.record["245"]["a"] == "Chuva" and record.record["264"]["c"] == "2019"
    assert {f.tag for f in record.provenance if f.ai_generated and f.needs_review} == {
        "100",
        "245",
        "250",
        "264",
    }


@pytest.mark.parametrize("failure", ["timeout", "status", "empty", "invalid"])
async def test_vlm_failure_to_ocr(photo, settings, failure):
    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("segredo")
        if failure == "status":
            return httpx.Response(429, text="segredo")
        content = '{"isbns":["123"]}' if failure == "empty" else "segredo"
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await catalog_image(
            photo,
            settings,
            vlm=VLMClient(settings, client),
            ocr_engine=lambda _: ([[[], "ISBN 9780306406157", 0.99]], None),
            search=AsyncMock(side_effect=OSError("segredo")),
            now=NOW,
        )
    assert [a.status for a in result.attempts] == [
        "empty",
        "empty" if failure == "empty" else "error",
        "success",
    ]
    assert "segredo" not in result.model_dump_json()
    assert result.annotated.record["020"]["a"] == "9780306406157"
    assert result.annotated.record["245"]["a"] == "[Título não identificado]"
    assert result.annotated.is_partial and result.annotated.needs_review
    assert not any(p.ai_generated for p in result.annotated.provenance)


async def test_no_query_and_no_ai(photo, settings):
    settings.vision_vlm_enabled = False
    vlm, search = AsyncMock(), AsyncMock()
    result = await catalog_image(
        photo, settings, vlm=vlm, search=search, ocr_engine=lambda _: (None, None)
    )
    assert result.query is result.annotated is None
    assert [a.status for a in result.attempts] == ["empty", "skipped", "empty"]
    vlm.extract.assert_not_called()
    search.assert_not_called()
    settings.vision_ocr_enabled = False
    assert (await extract_image(photo, settings)).attempts[-1].status == "skipped"


async def test_local_engine_failure_is_reported(photo, settings):
    settings.ai_provider = "disabled"
    result = await extract_image(photo, settings, ocr_engine=Mock(side_effect=RuntimeError))
    assert result.query is None
    assert result.attempts[-1].error == "RuntimeError"


async def test_cip_through_orchestrator_and_marc(photo, settings):
    settings.ai_provider = "disabled"
    lines = [
        "Ficha catalográfica",
        "Silva, João",
        "O jardim / João Silva.",
        "São Paulo : Lua, 2025.",
        "ISBN 9780306406157",
        "1. Jardins 2. Plantas I. Título.",
        "CDD 635.9",
    ]
    result = await catalog_image(
        photo,
        settings,
        ocr_engine=lambda _: ([[[], line, 0.95] for line in lines], None),
        search=Orchestrator([], settings=settings).search,
        now=NOW,
    )
    record = result.annotated
    assert record.is_partial and record.needs_review and record.base_source == "vision:ocr"
    assert record.record["245"]["a"] == "O jardim"
    assert record.record["100"]["a"] == "Silva, João"
    assert record.record["082"]["a"] == "635.9"
    assert record.record["264"]["a"] == "São Paulo"
    assert [f["a"] for f in record.record.get_fields("650")] == ["Jardins", "Plantas"]
    for extension in (".xml", ".mrc", ".mrk"):
        assert b"O jardim" in serialize(record.record, extension)
