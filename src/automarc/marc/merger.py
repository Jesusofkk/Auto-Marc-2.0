"""Eleição determinística e preenchimento conservador de uma única edição."""

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from datetime import datetime

from pymarc import Record

from automarc.config import Settings
from automarc.sources.base import SearchQuery, SourceHit, SourceResult

from .models import AnnotatedMarcRecord, BookMetadata, EditionCandidate, FieldProvenance
from .normalizer import build_record, normalize_record
from .validator import validate_record

_PRIORITY = (
    "bn_brasil",
    "loc",
    "bn_portugal",
    "dnb",
    "bnf",
    "harvard",
    "brasilapi_cbl",
    "openlibrary",
    "google_books",
)
_LABELS = {"year": "Ano", "edition": "Edição", "publisher": "Editora", "language": "Idioma"}
# A lista positiva impede a importação de números de controle e notações locais.
_FIELDS = {
    "020": {"a": "isbns"},
    "080": {"a": "udc"},
    "082": {"a": "ddc"},
    "100": {"a": "authors"},
    "700": {"a": "authors"},
    "245": {"a": "title", "b": "subtitle", "c": "responsibility"},
    "250": {"a": "edition"},
    "264": {"a": "place", "b": "publisher", "c": "year"},
    "300": {"a": "extent", "b": "illustrations", "c": "dimensions"},
    "490": {"a": "series"},
    "500": {"a": "notes"},
    "520": {"a": "summary"},
    "650": {"a": "subjects"},
}


def _key(value: object) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value).casefold())
    return " ".join(
        re.findall(r"[^\W_]+", "".join(c for c in decomposed if not unicodedata.combining(c)))
    )


def _edition(value: str) -> str:
    number = re.match(r"\d+", value)
    return number[0] if number else _key(value)


def _same_author(a: str, b: str) -> bool:
    left, right = set(_key(a).split()), set(_key(b).split())
    return bool(left and right and (left <= right or right <= left))


def _conflicts(ref: SearchQuery | BookMetadata, book: BookMetadata) -> list[str]:
    reasons = []
    for field, label in _LABELS.items():
        a, b = getattr(ref, field, None), getattr(book, field)
        key = _edition if field == "edition" else _key
        if a and b and key(a) != key(b):
            reasons.append(f"{label} divergente")
    if ref.title and _key(ref.title) != _key(book.title):
        reasons.append("Título divergente")
    authors = ([ref.author] if ref.author else []) if isinstance(ref, SearchQuery) else ref.authors
    if (
        authors
        and book.authors
        and not any(_same_author(a, b) for a in authors for b in book.authors)
    ):
        reasons.append("Autoria divergente")
    return reasons


def _rank(query: SearchQuery, hit: SourceHit) -> tuple:
    book = hit.book
    match = 0
    if query.isbn and book.isbns:
        match = 1 if query.isbn in book.isbns else -1
    matches = sum(
        bool(getattr(query, k) and getattr(book, k)) for k in ("year", "edition", "publisher")
    )
    authority = _PRIORITY.index(hit.source) if hit.source in _PRIORITY else len(_PRIORITY)
    marc = 0
    if hit.record is not None:
        marc = 2 if validate_record(normalize_record(hit.record)).is_valid else 1
    return (
        -match,
        len(_conflicts(query, book)),
        -matches,
        -marc,
        authority,
        -sum(bool(v) for v in book.model_dump().values()),
        hit.source,
        book.model_dump_json(),
    )


def _incompatible(query: SearchQuery, current: BookMetadata, other: BookMetadata) -> list[str]:
    reasons = _conflicts(current, other)
    if query.isbn and other.isbns and query.isbn not in other.isbns:
        reasons.append("ISBN diferente do consultado")
    if current.isbns and other.isbns:
        if set(current.isbns).isdisjoint(other.isbns):
            reasons.append("ISBN de outra edição")
    elif not reasons:
        # Título comum ou dados de obra agregados não identificam a manifestação.
        evidence = sum(
            bool(getattr(current, k) and getattr(other, k))
            for k in ("authors", "year", "publisher", "edition")
        )
        if evidence < 2:
            reasons.append("Edição sem confirmação suficiente")
    for reason in _conflicts(query, other):
        if reason not in reasons:
            reasons.append(reason)
    return reasons


def _combine(query: SearchQuery, base: SourceHit, others: list[SourceHit]):
    book = base.book.model_copy(deep=True)
    origins = {}
    accepted = [base]
    alternatives = []
    for hit in others:
        # Compara também com dados já preenchidos. Uma fonte incompleta não pode
        # servir de ponte entre dois ISBNs, anos ou edições incompatíveis.
        reasons = _incompatible(query, book, hit.book)
        if reasons:
            alternatives.append(
                EditionCandidate(
                    source=hit.source,
                    book=hit.book,
                    record=hit.record,
                    cover_url=hit.cover_url,
                    reasons=reasons,
                )
            )
            continue
        accepted.append(hit)
        for field in (
            "language",
            "country",
            *(v for group in _FIELDS.values() for v in group.values()),
        ):
            if getattr(book, field) or not (value := getattr(hit.book, field)):
                continue
            if field == "authors" and base.record and base.record.get_fields("110", "111", "130"):
                continue
            setattr(book, field, value)
            origins[field] = hit.source
    return book, origins, accepted, alternatives


def _provenance(record: Record, source: str, generated: bool) -> list[FieldProvenance]:
    result = []
    counts = Counter()
    for tag in ["LDR", *(f.tag for f in record.fields)]:
        local = generated and tag in ("LDR", "003", "005", "008", "040")
        result.append(
            FieldProvenance(
                tag=tag,
                occurrence=counts[tag],
                source="automarc" if local else source,
                action="generated" if local else "base",
            )
        )
        counts[tag] += 1
    return result


def _fill(
    record: Record,
    template: Record,
    origins: dict[str, str],
    trace: list[FieldProvenance],
    *,
    generated: bool,
) -> None:
    """Adiciona campos novos e somente subcampos ausentes em áreas compostas."""
    if generated:
        # Só o registro criado localmente usa os padrões da Fase 1. Recalcular
        # com a língua e a entrada principal definitivas antes de anotar lacunas.
        record["245"].indicators = template["245"].indicators
        record["008"].data = template["008"].data
    if not record.get_fields("008"):
        generated = True
        record.add_ordered_field(template["008"])
        trace.append(FieldProvenance(tag="008", source="automarc", action="generated"))
    fixed = record["008"]
    if len(fixed.data) == 40:
        for key, start, end in (("year", 6, 15), ("country", 15, 18), ("language", 35, 38)):
            old = fixed.data[start:end]
            if key in origins and (
                generated or not old.strip("| ") or key == "year" and old == "nuuuuuuuu"
            ):
                fixed.data = fixed.data[:start] + template["008"].data[start:end] + fixed.data[end:]
                trace.append(
                    FieldProvenance(
                        tag="008",
                        subfield=f"{start:02}-{end - 1:02}",
                        source=origins[key],
                        action="filled",
                    )
                )
    for field in template.fields:
        mapping = _FIELDS.get(field.tag, {})
        if not any(key in origins for key in mapping.values()):
            continue
        existing = record.get_fields(field.tag)
        target = None
        if field.tag in ("245", "300") and existing:
            target = existing[0]
        if field.tag == "264":
            target = next((f for f in existing if f.indicator2 == "1"), None)
            if target is None and record.get_fields("260"):
                target = record["260"]
        if target is None:
            record.add_ordered_field(field)
            source = next(origins[k] for k in mapping.values() if k in origins)
            occurrence = len(existing)
            trace.append(
                FieldProvenance(
                    tag=field.tag, occurrence=occurrence, source=source, action="filled"
                )
            )
            for code, key in mapping.items():
                if key in origins and origins[key] != source:
                    trace.append(
                        FieldProvenance(
                            tag=field.tag,
                            occurrence=occurrence,
                            subfield=code,
                            source=origins[key],
                            action="filled",
                        )
                    )
            continue
        for code, value in field.subfields:
            key = mapping[code]
            if key not in origins or target.get_subfields(code):
                continue
            pos = next(
                (i for i, s in enumerate(target.subfields) if s.code in mapping and s.code > code),
                None,
            )
            target.add_subfield(code, value, pos)
            trace.append(
                FieldProvenance(
                    tag=target.tag,
                    subfield=code,
                    occurrence=record.get_fields(target.tag).index(target),
                    source=origins[key],
                    action="filled",
                )
            )


def merge_results(
    query: SearchQuery,
    results: Iterable[SourceResult],
    settings: Settings | None = None,
    *,
    now: datetime | None = None,
) -> AnnotatedMarcRecord | None:
    """Retorna None sem descrição bibliográfica. Wikidata é apenas enriquecimento."""
    hits = [hit for result in results for hit in result.hits]
    ranked = sorted((h for h in hits if h.source != "wikidata"), key=lambda h: _rank(query, h))
    if not ranked:
        return None
    base = ranked[0]
    others = ranked[1:] + [h for h in hits if h.source == "wikidata"]
    book, origins, accepted, alternatives = _combine(query, base, others)
    settings = settings or Settings()
    template = build_record(book, settings, now=now)
    record = (
        normalize_record(base.record)
        if base.record is not None
        else build_record(base.book, settings, now=now)
    )
    trace = _provenance(record, base.source, base.record is None)
    _fill(record, template, origins, trace, generated=base.record is None)
    validation = validate_record(record)
    reasons = _conflicts(query, book)
    if query.isbn and query.isbn not in book.isbns:
        reasons.append("ISBN consultado não confirmado")
    if alternatives:
        reasons.append("Há candidatas incompatíveis")
    if not validation.is_valid:
        reasons.append("Registro com erros de validação")
    cover = next((h for h in accepted if h.cover_url), None)
    original = next((h for h in accepted if h.original_title), None)
    authorities = next((h for h in accepted if h.authorities), None)
    enrichment = {
        k: h.source for k, h in (("original_title", original), ("authorities", authorities)) if h
    }
    return AnnotatedMarcRecord(
        base_source=base.source,
        book=book,
        record=record,
        provenance=trace,
        alternatives=alternatives,
        validation=validation,
        needs_review=bool(reasons),
        review_reasons=reasons,
        cover_url=cover.cover_url if cover else None,
        cover_source=cover.source if cover else None,
        original_title=original.original_title if original else None,
        authorities=authorities.authorities if authorities else [],
        enrichment_sources=enrichment,
    )
