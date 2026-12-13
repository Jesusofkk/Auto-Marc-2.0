from html import escape
from pathlib import Path

import httpx
import pytest

from automarc.config import Settings
from automarc.sources import SearchQuery, SourceResult
from automarc.sources.bn_brasil import BNBrasil
from automarc.sources.br_universities import Z3950Target, university_sources
from automarc.sources.brasilapi_cbl import BrasilAPI
from automarc.sources.google_books import GoogleBooks
from automarc.sources.openlibrary import OpenLibrary
from automarc.sources.sru_client import (
    BNF,
    DNB,
    HARVARD,
    LOC,
    SRUClient,
    SRUProfile,
    bn_portugal,
    parse_marcxml,
)
from automarc.sources.wikidata import Wikidata

FIXTURES = Path(__file__).parent / "fixtures"
ISBN = SearchQuery(isbn="0306406152")
TEXT = SearchQuery(title='A "ação"', author="Silva", limit=2)


def mock(response):
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda request: response))


async def test_loc():
    def handle(request):
        assert request.url.params["query"] == 'bath.isbn="9780306406157"'
        assert request.url.params["recordSchema"] == "marcxml"
        return httpx.Response(200, content=(FIXTURES / "loc.xml").read_bytes())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        result = await SRUClient(client, LOC).search(ISBN)
    hit = result.hits[0]
    assert hit.book.isbns == [ISBN.isbn] and hit.book.year == 1981
    assert hit.book.publisher == "Plenum Press" and hit.book.language == "eng"
    assert hit.record["991"]["b"] == "c-GenColl"
    assert len(hit.record.get_fields("020")) == 2
    other = SourceResult.model_validate_json(result.model_dump_json())
    assert other.hits[0].record.as_dict() == hit.record.as_dict()


@pytest.mark.parametrize("profile", [HARVARD, DNB, BNF, bn_portugal("https://example.org/pt")])
async def test_sru_cql(profile):
    def handle(request):
        params = request.url.params
        expected = f'{profile.title}="A \\"ação\\"" and {profile.author}="Silva"'
        if profile is BNF:
            expected = f'({expected}) and bib.recordtype any "mon" and bib.doctype any "a"'
        assert params["query"] == expected
        assert params["maximumRecords"] == "2"
        assert params["recordSchema"] == profile.schema
        return httpx.Response(200, text="<r><numberOfRecords>0</numberOfRecords></r>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        assert not (await SRUClient(client, profile).search(TEXT)).hits


def test_dnb_mixed_records():
    data = """<collection xmlns="http://www.loc.gov/MARC21/slim">
        <record><leader>incompleto</leader><datafield tag="245"/></record>
        <record><leader>00000nam a22000008c 4500</leader>
        <datafield tag="245" ind1="1" ind2="0">
        <subfield code="a">\x98Der\x9c Prozess</subfield>
        </datafield></record></collection>"""
    [hit] = parse_marcxml(data.encode(encoding="utf-8"), "dnb")
    assert hit.book.title == "Der Prozess"
    assert hit.record["245"].indicator2 == "4"


def test_unimarc_string():
    xml = """<record format="UNIMARC" xmlns="info:lc/xmlns/marcxchange-v2">
        <datafield tag="200"><subfield code="a">Ação</subfield></datafield>
        <datafield tag="010"><subfield code="a">0306406152</subfield></datafield>
        <datafield tag="700"><subfield code="a">Silva</subfield>
        <subfield code="b">Ana</subfield></datafield></record>"""
    data = f"<r><recordData>{escape(xml)}</recordData></r>".encode()
    hit = parse_marcxml(data, "bnf")[0]
    assert hit.record is None and hit.book.title == "Ação"
    assert hit.book.isbns == [ISBN.isbn] and hit.book.authors == ["Silva, Ana"]


@pytest.mark.parametrize(
    ("xml", "reason"),
    [
        (b"<r><diagnostic><message>index</message></diagnostic></r>", "index"),
        (b'<!DOCTYPE r [<!ENTITY a SYSTEM "file:///x">]><r>&a;</r>', "DTD"),
        (b"<html/>", "sem registros"),
    ],
)
def test_sru_invalid(xml, reason):
    with pytest.raises(ValueError, match=reason):
        parse_marcxml(xml, "loc")


async def test_brazil():
    async with mock(httpx.Response(200, content=(FIXTURES / "brasilapi.json").read_bytes())) as c:
        api = BrasilAPI(c)
        result = await api.search(SearchQuery(isbn="9788545702870"))
        assert not (await api.search(TEXT)).hits
    book = result.hits[0].book
    assert book.title == "Akira" and book.year == 2017
    assert book.extent == "364 páginas" and book.dimensions == "25.7 cm"
    assert "mangá" in book.subjects and book.summary
    async with mock(httpx.Response(404)) as c:
        assert not (await BrasilAPI(c).search(ISBN)).hits


async def test_open_library():
    async with mock(httpx.Response(200, content=(FIXTURES / "openlibrary.json").read_bytes())) as c:
        hit = (await OpenLibrary(c).search(SearchQuery(isbn="9780140328721"))).hits[0]
        assert hit.book.authors == ["Roald Dahl"] and hit.book.year == 1988
        assert hit.book.publisher == "Puffin" and hit.cover_url.endswith("-L.jpg")
    work = {
        "title": "Ação",
        "isbn": ["9780140328721"],
        "author_name": ["Silva"],
        "editions": {
            "docs": [{"isbn": ["0306406152", "bad"], "cover_i": 5}, {"isbn": ["9780804429573"]}]
        },
    }
    async with mock(httpx.Response(200, json={"docs": [work]})) as c:
        a, b = (await OpenLibrary(c).search(TEXT)).hits
        assert a.book.isbns == [ISBN.isbn] and b.book.isbns == ["9780804429573"]
        assert a.cover_url.endswith("/5-L.jpg")


@pytest.mark.parametrize("query", [ISBN, TEXT])
async def test_google(query):
    def handle(request):
        q = request.url.params["q"]
        if query.isbn:
            assert q == "isbn:9780306406157"
        else:
            assert "intitle:" in q and 'inauthor:"Silva"' in q
        info = {
            "title": "Livro",
            "publishedDate": "2000-04",
            "pageCount": 23,
            "industryIdentifiers": [{"type": "ISBN_10", "identifier": "0306406152"}],
            "language": "pt-BR",
            "description": "Resumo",
            "imageLinks": {"thumbnail": "https://a"},
        }
        return httpx.Response(200, json={"items": [{}, {"volumeInfo": info}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as c:
        hit = (await GoogleBooks(c).search(query)).hits[0]
        assert hit.book.summary == "Resumo" and hit.book.language == "por"
        assert hit.book.isbns == [ISBN.isbn] and hit.cover_url == "https://a"
        assert hit.book.extent == "23 páginas" and hit.book.year == 2000


async def test_wikidata():
    row = {
        "title": {"value": "Livro"},
        "language": {"value": "pt"},
        "original": {"value": "Book"},
        "author": {"value": "http://www.wikidata.org/entity/Q1"},
    }
    async with mock(httpx.Response(200, json={"results": {"bindings": [row, row]}})) as c:
        hit = (await Wikidata(c).search(ISBN)).hits[0]
        assert hit.book.language == "por" and hit.original_title == "Book"
        assert len(hit.authorities) == 1
        assert not (await Wikidata(c).search(TEXT)).hits


async def test_bn_and_universities():
    class Down:
        async def search(self, query):
            raise TimeoutError

    page = """<html><script type="application/ld+json">
    {"@type":"Book","name":"História","isbn":"0306406152","author":{"name":"João"}}
    </script></html>"""
    async with mock(httpx.Response(200, text=page)) as c:
        hit = (await BNBrasil(c, Down()).search(ISBN)).hits[0]
        assert hit.book.title == "História" and hit.book.authors == ["João"]
        targets = [
            Z3950Target("usp", "example.org", "USP"),
            SRUProfile("unicamp", "https://example.org"),
        ]
        z, sru = university_sources(c, targets, Settings(z3950_timeout=2))
        assert z.database == "USP" and z.timeout == 2 and sru.name == "unicamp"
    async with mock(httpx.Response(403)) as c:
        with pytest.raises(httpx.HTTPStatusError):
            await BNBrasil(c).search(ISBN)
