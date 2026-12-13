import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import httpx
import pytest
from pymarc import Field, Subfield

from automarc.config import Settings
from automarc.marc.ai_assist import suggest_missing_fields
from automarc.marc.merger import merge_results
from automarc.marc.models import AnnotatedMarcRecord, BookMetadata
from automarc.marc.validator import validate_record
from automarc.sources import SearchQuery, SourceHit, SourceResult
from automarc.vision.vlm_client import AIError, VLMClient


@pytest.fixture
def settings():
    return Settings(ai_provider="ollama", ai_model="teste", ai_api_key=None, ai_base_url=None)


@pytest.fixture
def base(settings):
    book = BookMetadata(title="A leitura", authors=["Sousa, Rita"], notes=["Nota privada"])
    hit = SourceHit(source="loc", book=book)
    return merge_results(
        SearchQuery(title=book.title),
        [SourceResult(source="loc", hits=[hit])],
        settings,
        now=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_phase_two_json_and_env(base, monkeypatch):
    old = base.model_dump(mode="json")
    del old["ai_suggested_fields"], old["is_partial"]
    for entry in old["provenance"]:
        del entry["ai_generated"], entry["needs_review"]
    restored = AnnotatedMarcRecord.model_validate(old)
    assert restored.model_dump(mode="json") == base.model_dump(mode="json")
    monkeypatch.setenv("AUTOMARC_VISION_VLM_ENABLED", "true")
    monkeypatch.setenv("AUTOMARC_AI_PROVIDER", "gemini")
    monkeypatch.setenv("AUTOMARC_AI_API_KEY", "privada")
    config = Settings()
    assert config.vision_vlm_enabled and config.ai_provider == "gemini"
    assert "privada" not in config.model_dump_json()


async def test_suggestions_and_roundtrip(base, settings):
    before = base.model_dump_json()

    def respond(request):
        prompt = json.loads(request.content)["messages"][0]["content"]
        assert len(prompt) == 1 and "A leitura" in prompt[0]["text"]
        assert "Nota privada" not in prompt[0]["text"]
        data = json.dumps(
            {
                "ddc": "028.5",
                "subjects": [" Leitura ", "leitura", "Educação"],
                "summary": "Uma reflexão sobre leitura.",
                "title": "Substituição",
                "isbn": "123",
            }
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": data}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await suggest_missing_fields(base, settings, client=VLMClient(settings, client))
    assert base.model_dump_json() == before and not base.needs_review
    assert result.book.title == "A leitura" and not result.book.isbns
    assert result.record["082"]["a"] == result.book.ddc == "028.5"
    assert result.record["520"]["a"] == result.book.summary == "Uma reflexão sobre leitura."
    assert [f["a"] for f in result.record.get_fields("650")] == ["Leitura", "Educação"]
    assert result.book.subjects == ["Leitura", "Educação"]
    saved = AnnotatedMarcRecord.model_validate_json(result.model_dump_json())
    assert saved.needs_review and "IA" in saved.review_reasons[-1]
    assert set(saved.ai_suggested_fields) == {"082", "520", "650"}
    assert saved.validation == validate_record(saved.record)
    assert saved.validation.is_valid
    assert {
        (p.tag, p.occurrence) for p in saved.provenance if p.ai_generated and p.needs_review
    } == {
        ("082", 0),
        ("520", 0),
        ("650", 0),
        ("650", 1),
    }
    client = AsyncMock()
    repeated = await suggest_missing_fields(saved, settings, client=client)
    client.generate_json.assert_not_called()
    assert repeated.model_dump_json() == saved.model_dump_json()


async def test_existing_fields_in_either_representation(base, settings):
    base.book.ddc = "100"
    base.record.add_ordered_field(Field("650", [" ", "0"], [Subfield("a", "Reading")]))
    base.review_reasons.append("Conferir edição")
    base.needs_review = True
    client = AsyncMock()
    client.generate_json.return_value = {"ddc": "200", "subjects": ["Outro"], "summary": "Resumo"}
    result = await suggest_missing_fields(base, settings, client=client)
    assert result.book.ddc == "100" and not result.record.get_fields("082")
    assert result.record["650"]["a"] == "Reading" and not result.book.subjects
    assert result.ai_suggested_fields == ["520"]
    assert result.review_reasons[0] == "Conferir edição"


async def test_restrict_tags_and_reject_invalid_suggestions(base, settings):
    client = AsyncMock()
    client.generate_json.return_value = {
        "ddc": "sem classe",
        "subjects": [" ", None, "a\x00b"],
        "summary": "Não solicitado",
    }
    result = await suggest_missing_fields(base, settings, tags=["082", "650"], client=client)
    assert result.model_dump_json() == base.model_dump_json()
    client.generate_json.return_value = {"summary": "a" * 1501}
    assert not (await suggest_missing_fields(base, settings, client=client)).needs_review


async def test_disabled_and_provider_error(base, settings):
    client = AsyncMock()
    settings.ai_provider = "disabled"
    await suggest_missing_fields(base, settings, client=client)
    client.generate_json.assert_not_called()
    settings.ai_provider = "openai"
    with pytest.raises(AIError, match="Chave"):
        await suggest_missing_fields(base, settings)
    assert not base.needs_review and base.ai_suggested_fields == []
