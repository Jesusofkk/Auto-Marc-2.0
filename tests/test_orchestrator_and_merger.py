import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pymarc import Field, Subfield

from automarc.config import Settings
from automarc.db import ItemStatus, Repository
from automarc.marc import BookMetadata, build_record, serialize
from automarc.marc.merger import merge_results
from automarc.marc.models import AnnotatedMarcRecord
from automarc.sources import SearchQuery, SourceHit, SourceResult
from automarc.sources.base import marc_hit
from automarc.sources.orchestrator import Orchestrator, default_sources
from automarc.sources.sru_client import LOC, SRUClient, SRUProfile

NOW = datetime(2026, 1, 1, tzinfo=UTC)
QUERY = SearchQuery(isbn="0306406152")
OTHER = "9780140328721"


def hit(name="loc", *, marc=False, isbn=QUERY.isbn, title="Ação", **fields):
    book = BookMetadata(title=title, isbns=[isbn] if isbn else [], **fields)
    if marc:
        return marc_hit(name, build_record(book, now=NOW))
    return SourceHit(source=name, book=book)


def merge(*hits, query=QUERY):
    return merge_results(query, [SourceResult(source=h.source, hits=[h]) for h in hits], now=NOW)


async def test_parallel():
    barrier = asyncio.Barrier(3)
    cancelled = asyncio.Event()

    class Fake:
        def __init__(self, name):
            self.name = name

        async def search(self, query):
            await barrier.wait()
            if self.name == "slow":
                try:
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()
            if self.name == "broken":
                raise ConnectionError
            return SourceResult(source=self.name, hits=[hit(self.name)])

    sources = [Fake("slow"), Fake("ok"), Fake("broken")]
    results = await Orchestrator(sources, settings=Settings(source_timeout=0.2)).search(QUERY)
    assert [r.source for r in results] == ["slow", "ok", "broken"]
    assert cancelled.is_set() and "Tempo" in results[0].error
    assert results[1].hits and results[2].error == "ConnectionError"
    with pytest.raises(ValueError, match="único"):
        Orchestrator(sources + sources)


async def test_cached_and_queue(tmp_path):
    now = NOW
    repo = Repository(tmp_path / "db", clock=lambda: now)
    calls = Counter()

    def handle(request):
        calls[request.url.host] += 1
        if request.url.host == "lx2.loc.gov":
            data = (Path(__file__).parent / "fixtures/loc.xml").read_bytes()
            return httpx.Response(200, content=data)
        if request.url.host == "openlibrary.org":
            return httpx.Response(200, json={})
        return httpx.Response(503)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        settings = Settings(
            cache_ttl=10,
            bn_brasil_z3950_host=None,
            bn_portugal_sru_url=None,
            bn_brasil_opac_url="https://example.org/bn",
        )
        sources = default_sources(client, settings=settings, wikidata=True, google_key="secret")
        engine = Orchestrator(sources, repo, settings)
        first = await engine.search(QUERY)
        second = await engine.search(SearchQuery(isbn=QUERY.isbn))
        assert not any(r.cached for r in first)
        assert {r.source for r in second if r.cached} == {"loc", "openlibrary"}
        assert calls["lx2.loc.gov"] == calls["openlibrary.org"] == 1
        assert calls["www.googleapis.com"] == 2
        assert all(not r.error or r.error == "HTTP 503" for r in second)
        now += timedelta(seconds=10)
        assert not any(r.cached for r in await engine.search(QUERY))
        different = SRUClient(client, SRUProfile("loc", "https://example.org"))
        assert not (await Orchestrator([different], repo).search(QUERY))[0].cached
        no_cache = Orchestrator([SRUClient(client, LOC)], repo, Settings(cache_ttl=0))
        assert not (await no_cache.search(QUERY))[0].cached

    item = repo.enqueue(repo.create_batch("Lote").id, QUERY.model_dump(mode="json"))
    merged = merge_results(SearchQuery.model_validate(item.query), second, now=NOW)
    repo.update_item(item.id, ItemStatus.REVIEW, result=merged.model_dump(mode="json"))
    saved = AnnotatedMarcRecord.model_validate(repo.get_item(item.id).result)
    assert saved.record.as_dict() == merged.record.as_dict()
    assert saved.record["991"]["b"] == "c-GenColl"
    for ext in (".mrc", ".xml", ".mrk"):
        assert serialize(saved.record, ext)


def test_authority_and_gaps():
    base = hit(marc=True, authors=["Silva, João"], publisher="Plenum", subjects=["A", "B"])
    raw = base.record
    raw.add_field(Field("999", [" ", " "], [Subfield("x", "Local")]))
    raw["020"].add_subfield("z", "Cancelado")
    before = raw.as_dict()
    donor = hit(
        "google_books",
        authors=["João Silva"],
        place="São Paulo",
        year=2001,
        summary="Resumo",
        subjects=["C"],
        subtitle="Estudos",
        control_number="não importar",
    )
    donor.cover_url = "https://example.org/capa"
    merged = merge(donor, base)
    assert merged.base_source == "loc" and merged.validation.is_valid
    assert merged.record["999"]["x"] == "Local" and merged.record["020"]["z"] == "Cancelado"
    assert merged.record["245"]["b"] == "Estudos" and merged.record["520"]["a"] == "Resumo"
    assert merged.record["264"].get_subfields("a", "b", "c") == ["São Paulo", "Plenum", "2001"]
    assert merged.record["008"].data[6:11] == "s2001"
    assert not merged.record.get_fields("001")
    assert merged.book.subjects == ["A", "B"] and merged.cover_source == "google_books"
    assert [p.occurrence for p in merged.provenance if p.tag == "650"] == [0, 1]
    assert any(
        p.source == "google_books" and p.tag == "264" and p.subfield == "c"
        for p in merged.provenance
    )
    assert raw.as_dict() == before and base.book.year is None
    assert merge(base, donor).model_dump_json() == merged.model_dump_json()


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"isbn": OTHER}, "ISBN"),
        ({"language": "eng"}, "Idioma"),
        ({"title": "Outro"}, "Título"),
        ({"year": 2010}, "Ano"),
        ({"edition": "3. ed."}, "Edição"),
        ({"publisher": "XYZ"}, "Editora"),
        ({"authors": ["Outro"]}, "Autoria"),
    ],
)
def test_conflict(changes, reason):
    base = hit(marc=True, authors=["Ana"], year=2000, edition="2. ed.", publisher="ABC")
    other = hit("google_books", summary="Errado", **changes)
    other.cover_url = "https://example.org/outra"
    merged = merge(base, other)
    assert merged.needs_review and merged.cover_url is None
    assert not merged.record.get_fields("520")
    assert any(reason in r for r in merged.alternatives[0].reasons)


def test_specificity():
    wrong = hit("bn_brasil", isbn=OTHER, marc=True, year=2010)
    right = hit("openlibrary", year=2000)
    assert merge(wrong, right).base_source == "openlibrary"
    query = SearchQuery(title="Acao", year=2000)
    assert merge(wrong, right, query=query).base_source == "openlibrary"
    assert merge(wrong).needs_review
    assert merge() is None
    assert merge(hit("wikidata")) is None


def test_incomplete_base():
    base = hit("bn_brasil", marc=True, isbn=None, authors=["Ana"], year=2010)
    first = hit("loc", authors=["Ana"], year=2010)
    second = hit("google_books", authors=["Ana"], year=2010, isbn=OTHER, summary="Outra")
    merged = merge(base, first, second, query=SearchQuery(title="Ação"))
    assert merged.book.isbns == [QUERY.isbn] and not merged.book.summary
    assert len(merged.alternatives) == 1


def test_enrichment():
    base = hit("openlibrary", title="The book")
    donor = hit("google_books", title="The book", authors=["Ana"])
    wiki = hit("wikidata", title="The book", language="eng")
    wiki.authorities = ["Q1"]
    wiki.original_title = "O livro"
    merged = merge(base, donor, wiki)
    assert merged.record["008"].data[35:38] == "eng"
    assert merged.record["245"].indicators == ("1", "4")
    assert merged.authorities == ["Q1"] and merged.original_title == "O livro"
    assert merged.enrichment_sources["authorities"] == "wikidata"
    assert not merged.needs_review


def test_invalid_query():
    with pytest.raises(ValueError):
        SearchQuery()
    with pytest.raises(ValueError):
        SearchQuery(isbn="123")


def test_marc_json_schema():
    for mode in ("validation", "serialization"):
        schema = AnnotatedMarcRecord.model_json_schema(mode=mode)
        assert schema["properties"]["record"]["required"] == ["leader", "fields"]
        assert "SourceHit" in SourceResult.model_json_schema(mode=mode)["$defs"]


async def test_institutional_settings(monkeypatch):
    monkeypatch.setenv("AUTOMARC_BN_BRASIL_Z3950_HOST", "catalogue.example.org")
    monkeypatch.setenv("AUTOMARC_BN_BRASIL_Z3950_DATABASE", "EXAMPLE")
    monkeypatch.setenv("AUTOMARC_BN_BRASIL_Z3950_PORT", "2100")
    monkeypatch.setenv("AUTOMARC_BN_PORTUGAL_SRU_URL", "https://example.org/pt")
    settings = Settings(_env_file=None, z3950_timeout=3)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: None)) as client:
        sources = {s.name: s for s in default_sources(client, settings=settings)}
        primary = sources["bn_brasil"].z3950
        assert (primary.host, primary.port) == ("catalogue.example.org", 2100)
        assert primary.database == "EXAMPLE" and primary.timeout == 3
        assert sources["bn_portugal"].profile.url == "https://example.org/pt"
        assert "wikidata" not in sources
