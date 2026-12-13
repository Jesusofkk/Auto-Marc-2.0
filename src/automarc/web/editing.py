"""Sincronização das visões bibliográfica e MARC sem reconstruir o registro inteiro."""

from collections import Counter
from copy import deepcopy

from pymarc import Field, Record, Subfield

from automarc.config import Settings, Standard
from automarc.marc.cutter import cutter_code
from automarc.marc.merger import merge_results
from automarc.marc.models import (
    AnnotatedMarcRecord,
    BookMetadata,
    EditionCandidate,
    FieldProvenance,
)
from automarc.marc.normalizer import build_record, normalize_record
from automarc.marc.standards import convert_standard, set_separators
from automarc.sources import SearchQuery, SourceHit, SourceResult
from automarc.sources.base import marc_hit

from .schemas import Cutter

_SINGLE = {
    "080": {"a": "udc"},
    "082": {"a": "ddc"},
    "090": {"a": "call_number"},
    "245": {"a": "title", "b": "subtitle", "c": "responsibility"},
    "250": {"a": "edition"},
    "264": {"a": "place", "b": "publisher", "c": "year"},
    "300": {"a": "extent", "b": "illustrations", "c": "dimensions"},
    "490": {"a": "series"},
    "520": {"a": "summary"},
}
_REPEATED = {"020": "isbns", "100": "authors", "700": "authors", "500": "notes", "650": "subjects"}


def _standard(record: Record) -> Standard:
    return "aacr2" if record.leader[18] == "a" else "rda"


def update_record(item: AnnotatedMarcRecord, record: Record, source: str) -> None:
    previous = item.record.as_dict()
    current = record.as_dict()
    changed = set()
    if previous["leader"] != current["leader"]:
        changed.add("LDR")
    for tag in {f.tag for f in item.record.fields + record.fields}:
        if [f for f in previous["fields"] if tag in f] != [
            f for f in current["fields"] if tag in f
        ]:
            changed.add(tag)
    item.provenance = [p for p in item.provenance if p.tag not in changed]
    counts = Counter(["LDR", *(f.tag for f in record.fields)])
    for tag in sorted(changed):
        for number in range(counts[tag]):
            item.provenance.append(
                FieldProvenance(
                    tag=tag, occurrence=number, source=source, action="generated", needs_review=True
                )
            )
    item.ai_suggested_fields = [t for t in item.ai_suggested_fields if record.get_fields(t)]
    item.record = record


def change_standard(item: AnnotatedMarcRecord, standard: Standard, settings: Settings) -> None:
    record = convert_standard(item.record, standard, agency=settings.agency)

    # Trocar pontuação ou 260/264 não muda a origem da transcrição. As
    # ocorrências podem mudar de índice quando há também 264 de copyright.
    def positions(raw: Record):
        counts = Counter()
        for field in raw.get_fields("245", "260", "264", "300"):
            yield field.tag, counts[field.tag]
            counts[field.tag] += 1

    mapping = dict(zip(positions(item.record), positions(record), strict=True))
    origins = []
    for entry in item.provenance:
        if dest := mapping.get((entry.tag, entry.occurrence)):
            origins.append(entry.model_copy(update={"tag": dest[0], "occurrence": dest[1]}))
    update_record(item, record, f"automarc:{standard}")
    if origins:
        known = {(p.tag, p.occurrence) for p in origins}
        item.provenance = [p for p in item.provenance if (p.tag, p.occurrence) not in known]
        item.provenance.extend(origins)


def edit_marc(item: AnnotatedMarcRecord, raw: Record) -> None:
    record = normalize_record(raw)
    book = marc_hit("manual", record).book
    if record.get_fields("090") and record["090"].get_subfields("a"):
        book.call_number = record["090"]["a"]
    item.book = book
    update_record(item, record, "manual")


def _set(field: Field, code: str, value: str | None) -> None:
    for index, part in enumerate(field.subfields):
        if part.code == code:
            if value:
                field.subfields[index] = Subfield(code, value)
            else:
                field.subfields.pop(index)
            return
    if value:
        pos = next((i for i, s in enumerate(field.subfields) if s.code > code), None)
        field.add_subfield(code, value, pos)


def edit_form(item: AnnotatedMarcRecord, book: BookMetadata, settings: Settings) -> None:
    changed = {
        key for key in BookMetadata.model_fields if getattr(item.book, key) != getattr(book, key)
    }
    template = build_record(book, settings)
    record = deepcopy(item.record)
    standard = _standard(record)
    if "control_number" in changed:
        record.remove_fields("001")
        if not book.control_number:
            record.remove_fields("003")
        for f in template.get_fields("001", "003"):
            if not record.get_fields(f.tag):
                record.add_ordered_field(f)
    if not record.get_fields("008"):
        record.add_ordered_field(template["008"])
    fixed = record["008"]
    for key, start, end in [
        ("year", 6, 15),
        ("country", 15, 18),
        ("illustrations", 18, 22),
        ("language", 35, 38),
    ]:
        if key in changed:
            fixed.data = fixed.data[:start] + template["008"].data[start:end] + fixed.data[end:]
    for tag, key in _REPEATED.items():
        if key in changed:
            record.remove_fields(tag)
            for field in template.get_fields(tag):
                record.add_ordered_field(field)
    for tag, mapping in _SINGLE.items():
        if not changed.intersection(mapping.values()):
            continue
        dest = "260" if tag == "264" and standard == "aacr2" else tag
        target = next(
            (f for f in record.get_fields(dest) if dest != "264" or f.indicator2 == "1"), None
        )
        if target is None:
            for field in template.get_fields(tag):
                record.add_ordered_field(field)
            continue
        if standard == "aacr2":
            set_separators(target, rda=True)
        for code, key in mapping.items():
            if key in changed:
                value = getattr(book, key)
                _set(target, code, f"{value:04d}" if key == "year" and value else value)
        if not target.subfields or (tag == "090" and not book.call_number):
            record.remove_field(target)
    if changed.intersection({"title", "language", "authors"}):
        record["245"].indicator2 = template["245"].indicator2
        record["245"].indicator1 = "1" if record.get_fields("100", "110", "111", "130") else "0"
    if changed.intersection({"authors", "title", "language", "call_number"}) and record.get_fields(
        "090"
    ):
        if book.call_number:
            _set(record["090"], "b", template["090"].get("b"))
    item.book = book
    update_record(item, convert_standard(record, standard, agency=settings.agency), "manual")


def apply_cutter(item: AnnotatedMarcRecord, options: Cutter, settings: Settings) -> None:
    book = item.book
    if not book.authors:
        raise ValueError("Informe o autor")
    notation = cutter_code(
        book.authors[0],
        book.title,
        table=options.table or settings.cutter_table,
        language=book.language or settings.language,
    )
    record = deepcopy(item.record)
    if not record.get_fields("090"):
        record.add_ordered_field(Field("090", [" ", " "], [Subfield("b", notation)]))
    if options.call_number:
        book.call_number = options.call_number
        _set(record["090"], "a", options.call_number)
    _set(record["090"], "b", notation)
    update_record(item, record, "automarc:cutter")


def select_edition(
    item: AnnotatedMarcRecord, index: int, settings: Settings
) -> AnnotatedMarcRecord:
    if index >= len(item.alternatives):
        raise ValueError("Edição inexistente")
    chosen = item.alternatives[index]
    hit = SourceHit(**chosen.model_dump(exclude={"reasons"}))
    result = merge_results(
        SearchQuery(title=chosen.book.title),
        [SourceResult(source=chosen.source, hits=[hit])],
        settings,
    )
    if result is None:
        raise ValueError("Edição sem base bibliográfica")
    result.alternatives = list(item.alternatives)
    result.alternatives[index] = EditionCandidate(
        source=item.base_source,
        book=item.book,
        record=item.record,
        cover_url=item.cover_url,
        reasons=["Seleção anterior"],
    )
    result.review_reasons.append("Conferir a edição selecionada")
    change_standard(result, _standard(item.record), settings)
    return result
