"""Contratos independentes de transporte e utilitários de leitura das fontes."""

import re
from typing import Protocol, Self

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pymarc import Record

from automarc.marc.isbn import is_valid_isbn, to_isbn13
from automarc.marc.models import BookMetadata, MarcRecord, Text
from automarc.marc.normalizer import normalize_record


class SearchQuery(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    isbn: str | None = None
    title: Text | None = None
    author: Text | None = None
    year: int | None = Field(None, ge=1, le=9999)
    edition: Text | None = None
    publisher: Text | None = None
    limit: int = Field(5, ge=1, le=40)

    @field_validator("isbn")
    @classmethod
    def canonical(cls, value: str | None) -> str | None:
        return to_isbn13(value) if value else None

    @model_validator(mode="after")
    def check_terms(self) -> Self:
        if not (self.isbn or self.title or self.author):
            raise ValueError("Informe ISBN, título ou autor")
        return self


class SourceHit(BaseModel):
    source: Text
    book: BookMetadata
    record: MarcRecord | None = None
    cover_url: str | None = None
    original_title: str | None = None
    authorities: list[str] = Field(default_factory=list)


class SourceResult(BaseModel):
    source: Text
    hits: list[SourceHit] = Field(default_factory=list)
    error: str | None = None
    cached: bool = False


class SourceConnector(Protocol):
    name: str

    async def search(self, query: SearchQuery) -> SourceResult: ...


class HttpSource:
    """O chamador mantém o ciclo de vida do AsyncClient compartilhado."""

    name: str

    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def search(self, query: SearchQuery) -> SourceResult:
        return SourceResult(source=self.name, hits=(await self.fetch(query))[: query.limit])

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        raise NotImplementedError


def year_of(value: object) -> int | None:
    match = re.search(r"(?<!\d)[1-9]\d{3}(?!\d)", str(value))
    return int(match[0]) if match else None


def valid_isbns(values: list) -> list[str]:
    return [s for s in values if isinstance(s, str) and is_valid_isbn(s)]


def language_code(value: str | None) -> str | None:
    codes = {
        "pt": "por",
        "en": "eng",
        "fr": "fre",
        "fra": "fre",
        "de": "ger",
        "deu": "ger",
        "it": "ita",
        "es": "spa",
        "ja": "jpn",
        "ru": "rus",
        "zh": "chi",
        "zho": "chi",
    }
    code = (value or "").lower().split("-")[0]
    return codes.get(code, code if re.fullmatch("[a-z]{3}", code) else None)


def extent(pages: object) -> str | None:
    return f"{pages} páginas" if re.fullmatch("[1-9][0-9]*", str(pages)) else None


def marc_hit(source: str, raw: Record) -> SourceHit:
    """Projeta apenas campos comparáveis. O registro preserva a descrição original."""
    record = normalize_record(raw)
    fixed = record["008"].data if record.get_fields("008") else ""
    pub = next((f for f in record.get_fields("264") if f.indicator2 == "1"), None)
    if pub is None and record.get_fields("260"):
        pub = record["260"]

    def values(tag: str, code: str = "a") -> list[str]:
        return [s for f in record.get_fields(tag) for s in f.get_subfields(code) if s.strip()]

    def first(tag: str, code: str = "a") -> str | None:
        return next(iter(values(tag, code)), "").rstrip(" /:;,") or None

    def publication(code: str) -> str | None:
        if pub is not None and (parts := pub.get_subfields(code)):
            return parts[0].rstrip(" /:;,") or None
        return None

    book = BookMetadata(
        title=first("245"),
        subtitle=first("245", "b"),
        responsibility=first("245", "c"),
        isbns=valid_isbns(values("020")),
        authors=values("100") + values("700"),
        control_number=record["001"].data if record.get_fields("001") else None,
        language=language_code(fixed[35:38]),
        country=fixed[15:18].strip() if re.fullmatch("[a-z]{2,3}", fixed[15:18].strip()) else None,
        publisher=publication("b"),
        place=publication("a"),
        year=year_of(publication("c")) or year_of(fixed[7:11]),
        edition=first("250"),
        extent=first("300"),
        illustrations=first("300", "b"),
        dimensions=first("300", "c"),
        series=first("490"),
        summary=first("520"),
        notes=values("500"),
        subjects=values("650"),
        ddc=first("082"),
        udc=first("080"),
    )
    return SourceHit(source=source, book=book, record=record)
