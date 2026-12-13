"""SRU/CQL. Preserva MARC21 e projeta UNIMARC em metadados, sem confundir etiquetas."""

from dataclasses import dataclass

import httpx
from lxml import etree
from pymarc import Field, Record, Subfield

from automarc.marc.models import BookMetadata

from .base import (
    HttpSource,
    SearchQuery,
    SourceHit,
    language_code,
    marc_hit,
    valid_isbns,
    year_of,
)


@dataclass(frozen=True)
class SRUProfile:
    name: str
    url: str
    isbn: str = "bath.isbn"
    title: str = "dc.title"
    author: str = "dc.creator"
    schema: str = "marcxml"
    version: str = "1.2"
    restriction: str = ""


LOC = SRUProfile("loc", "https://lx2.loc.gov/sru/lcdb", version="1.1")
HARVARD = SRUProfile(
    "harvard",
    "https://hvd.alma.exlibrisgroup.com/view/sru/01HVD_INST",
    "alma.isbn",
    "alma.title",
    "alma.creator",
)
DNB = SRUProfile(
    "dnb", "https://services.dnb.de/sru/dnb", "isbn", "tit", "per", "MARC21-xml", "1.1"
)
BNF = SRUProfile(
    "bnf",
    "https://catalogue.bnf.fr/api/SRU",
    "bib.isbn",
    "bib.title",
    "bib.author",
    "unimarcXchange",
    restriction='bib.recordtype any "mon" and bib.doctype any "a"',
)


def bn_portugal(url: str, *, schema: str = "unimarcXchange") -> SRUProfile:
    """Informe o gateway SRU habilitado para a PORBASE."""
    return SRUProfile("bn_portugal", url, schema=schema)


def _cql(profile: SRUProfile, query: SearchQuery) -> str:
    if query.isbn:
        return f'{profile.isbn}="{query.isbn}"'
    clauses = []
    for index, term in ((profile.title, query.title), (profile.author, query.author)):
        if term:
            quoted = "".join("\\" + c if c in '\\"?*^' else c for c in term)
            clauses.append(f'{index}="{quoted}"')
    return " and ".join(clauses)


def _unimarc(source: str, node: etree._Element) -> SourceHit:
    def values(tag: str, code: str = "a") -> list[str]:
        return [
            s.text
            for s in node.findall(f"{{*}}datafield[@tag='{tag}']/{{*}}subfield[@code='{code}']")
            if s.text and s.text.strip()
        ]

    def first(tag: str, code: str = "a") -> str | None:
        return next(iter(values(tag, code)), None)

    authors = []
    for field in node.findall("{*}datafield"):
        if field.get("tag") in ("700", "701"):
            parts = [
                s.text
                for s in field.findall("{*}subfield")
                if s.get("code") in ("a", "b") and s.text
            ]
            if parts:
                authors.append(", ".join(parts))
    book = BookMetadata(
        title=first("200"),
        subtitle=first("200", "e"),
        responsibility=first("200", "f"),
        authors=authors,
        isbns=valid_isbns(values("010")),
        language=language_code(first("101")),
        edition=first("205"),
        place=first("214") or first("210"),
        publisher=first("214", "c") or first("210", "c"),
        year=year_of(first("214", "d") or first("210", "d")),
        extent=first("215"),
        series=first("225"),
        summary=first("330"),
        subjects=values("606"),
        ddc=first("676"),
        udc=first("675"),
    )
    return SourceHit(source=source, book=book)


def _marc21(node: etree._Element) -> Record:
    leader = node.findtext("{*}leader")
    if not leader or len(leader) != 24:
        raise ValueError("Líder MARCXML inválido")
    record = Record(leader=leader)
    for child in node:
        tag = child.get("tag")
        if child.tag in ("controlfield", "{http://www.loc.gov/MARC21/slim}controlfield"):
            record.add_field(Field(tag, data=child.text or ""))
        elif child.tag in ("datafield", "{http://www.loc.gov/MARC21/slim}datafield"):
            indicators = [child.get("ind1", " "), child.get("ind2", " ")]
            parts = []
            for sub in child.findall("{*}subfield"):
                code, value = sub.get("code"), sub.text or ""
                # A DNB delimita o trecho não ordenável com SOS/ST (U+0098/U+009C).
                if tag == "245" and code == "a" and value.startswith("\x98") and "\x9c" in value:
                    article, rest = value[1:].split("\x9c", 1)
                    count = len(article) + len(rest) - len(rest.lstrip())
                    if indicators[1] == "0" and count <= 9 and rest.strip():
                        indicators[1] = str(count)
                parts.append(Subfield(code, value.replace("\x98", "").replace("\x9c", "")))
            record.add_field(Field(tag, indicators, parts))
    return record


def _xml(data: bytes) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(data, parser)
    if root.getroottree().docinfo.doctype:
        raise ValueError("DTD não permitida em MARCXML")
    return root


def parse_marcxml(data: bytes, source: str, *, schema: str = "marcxml") -> list[SourceHit]:
    """Aceita record/collection, SRU recordPacking xml ou string e diagnósticos."""
    root = _xml(data)
    diagnostic = root.find(".//{*}diagnostic")
    problem = None
    if diagnostic is not None:
        reason = diagnostic.findtext("{*}message") or diagnostic.findtext("{*}uri")
        problem = ValueError(f"Diagnóstico SRU: {reason}")
    hits = []
    containers = root.findall(".//{*}recordData") or [root]
    for container in containers:
        if not len(container) and (container.text or "").lstrip().startswith("<"):
            try:
                container = _xml(container.text.strip().encode("utf-8"))
            except (etree.XMLSyntaxError, ValueError) as exc:
                problem = exc
                continue
        for node in container.iter("{*}record"):
            if node.find("{*}datafield") is None:
                continue
            fmt = node.get("format", schema).lower()
            try:
                if "unimarc" in fmt:
                    hits.append(_unimarc(source, node))
                elif fmt in ("marcxml", "marc21", "marc21-xml", "usmarc"):
                    hits.append(marc_hit(source, _marc21(node)))
                else:
                    raise ValueError(f"Formato MARC desconhecido: {fmt}")
            except (TypeError, ValueError, IndexError) as exc:
                problem = exc
    if not hits and problem is not None:
        raise problem
    if not hits and root.findtext("{*}numberOfRecords") != "0":
        raise ValueError("Resposta sem registros MARC reconhecíveis")
    return hits


class SRUClient(HttpSource):
    def __init__(self, client: httpx.AsyncClient, profile: SRUProfile):
        super().__init__(client)
        self.name = profile.name
        self.profile = profile
        self.cache_namespace = repr(profile)

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        profile = self.profile
        cql = _cql(profile, query)
        if profile.restriction:
            cql = f"({cql}) and {profile.restriction}"
        response = await self.client.get(
            profile.url,
            params={
                "operation": "searchRetrieve",
                "version": profile.version,
                "recordSchema": profile.schema,
                "recordPacking": "xml",
                "query": cql,
                "maximumRecords": query.limit,
            },
        )
        response.raise_for_status()
        return parse_marcxml(response.content, self.name, schema=profile.schema)
