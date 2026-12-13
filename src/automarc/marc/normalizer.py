"""Criação de monografias textuais e normalização conservadora de registros."""

import re
import unicodedata
from copy import deepcopy
from datetime import UTC, datetime

from pymarc import Field, Record, Subfield

from automarc.config import Settings

from .cutter import cutter_code, non_filing_count
from .isbn import is_valid_isbn, to_isbn13
from .models import BookMetadata


def _fixed(book: BookMetadata, settings: Settings, instant: datetime) -> str:
    dates = f"s{book.year:04d}    " if book.year else "nuuuuuuuu"
    country = (book.country or settings.country).ljust(3)
    # Livros: 18-21 ilustrações, 22-31 não codificados, 32 indefinido, 33-34.
    illustrations = "a   " if book.illustrations else "||||"
    books = illustrations + "|" * 10 + " ||"
    language = book.language or settings.language
    return instant.strftime("%y%m%d") + dates + country + books + language + " d"


def build_record(
    book: BookMetadata, settings: Settings | None = None, *, now: datetime | None = None
) -> Record:
    """Gera registro mínimo em UTF-8. A notação local 090 depende de call_number."""
    settings = settings or Settings()
    instant = now or datetime.now(UTC)
    if instant.utcoffset() is None:
        raise ValueError("Informe um horário com fuso")
    instant = instant.astimezone(UTC)
    record = Record(leader="00000nam a22000007c 4500", force_utf8=True)

    def add(tag: str, indicators: str = "  ", **values: str | None) -> None:
        parts = [Subfield(code, value) for code, value in values.items() if value]
        if parts:
            record.add_field(Field(tag, list(indicators), parts))

    if book.control_number:
        record.add_field(Field("001", data=book.control_number))
        if settings.agency:
            record.add_field(Field("003", data=settings.agency))
    record.add_field(Field("005", data=instant.strftime("%Y%m%d%H%M%S.%f")[:16]))
    record.add_field(Field("008", data=_fixed(book, settings, instant)))
    for isbn in book.isbns:
        add("020", a=isbn)
    if settings.agency:
        add("040", a=settings.agency, b="por", c=settings.agency)
    add("080", a=book.udc)
    add("082", " 4", a=book.ddc)
    lang = book.language or settings.language
    if book.call_number:
        notation = None
        if book.authors:
            notation = cutter_code(
                book.authors[0], book.title, table=settings.cutter_table, language=lang
            )
        add("090", a=book.call_number, b=notation)
    if book.authors:
        add("100", "1 " if "," in book.authors[0] else "0 ", a=book.authors[0])
    indicators = ("1" if book.authors else "0") + str(non_filing_count(book.title, lang))
    add("245", indicators, a=book.title, b=book.subtitle, c=book.responsibility)
    add("250", a=book.edition)
    add("264", " 1", a=book.place, b=book.publisher, c=f"{book.year:04d}" if book.year else None)
    add("300", a=book.extent, b=book.illustrations, c=book.dimensions)
    add("490", "0 ", a=book.series)
    for note in book.notes:
        add("500", a=note)
    add("520", a=book.summary)
    for subject in dict.fromkeys(book.subjects):
        add("650", " 4", a=subject)
    for name in book.authors[1:]:
        add("700", "1 " if "," in name else "0 ", a=name)
    return record


def normalize_record(record: Record) -> Record:
    """Normaliza uma cópia já decodificada, sem perder campos locais ou repetidos.

    Preserva 008, decisões de indicadores da fonte, qualificadores e 020$z.
    ISBNs duvidosos ficam disponíveis para diagnóstico pelo validador.
    """
    if not record.to_unicode:
        raise ValueError("Decodifique o registro para Unicode antes de normalizar")
    result = deepcopy(record)
    result.leader.coding_scheme = "a"
    result.force_utf8 = True
    for field in result.fields:
        if field.control_field:
            continue
        parts = []
        for code, value in field.subfields:
            value = unicodedata.normalize("NFC", value)
            if field.tag == "020" and code == "a":
                # Antes de 2013 a qualificação costumava estar no próprio $a.
                legacy = re.fullmatch(r"([^()]+)\(([^()]+)\)\s*", value)
                if legacy and legacy[2].strip() and is_valid_isbn(legacy[1]):
                    parts.append(Subfield("a", to_isbn13(legacy[1])))
                    parts.append(Subfield("q", legacy[2].strip()))
                    continue
                if is_valid_isbn(value):
                    value = to_isbn13(value)
            parts.append(Subfield(code, value))
        field.subfields = parts
    return result
