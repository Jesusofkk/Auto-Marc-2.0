"""Exportação de um registro ou lote, em UTF-8 sem BOM."""

from collections.abc import Iterable, Iterator
from copy import copy
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

from lxml import etree
from pymarc import Leader, Record, record_to_xml

from .validator import validate_record

_NAMESPACE = "http://www.loc.gov/MARC21/slim"
_MNEMONICS = str.maketrans({"$": "{24}", "\\": "{5C}", "{": "{7B}", "}": "{7D}"})
type Records = Record | Iterable[Record]


def _checked(records: Records) -> Iterator[tuple[Record, bytes]]:
    batch = (records,) if isinstance(records, Record) else records
    count = 0
    for count, record in enumerate(batch, 1):
        result = validate_record(record)
        if not result.is_valid:
            details = " | ".join(f"{issue.tag} {issue.message}" for issue in result.errors)
            raise ValueError(f"Registro {count} inválido. {details}")
        # O pymarc calcula tamanho e endereço base só nos bytes do ISO 2709.
        clone = copy(record)
        clone.leader = Leader(str(record.leader))
        raw = clone.as_marc()
        clone.leader = Leader(raw[:24].decode("ascii"))
        yield clone, raw
    if not count:
        raise ValueError("Lote vazio")


def _maker(record: Record) -> bytes:
    lines = [f"=LDR  {record.leader}"]
    for field in record.fields:
        if field.control_field:
            body = field.data.translate(_MNEMONICS).replace(" ", "\\")
        else:
            indicators = "".join(field.indicators).replace(" ", "\\")
            body = indicators + "".join(
                "$" + code + text.translate(_MNEMONICS) for code, text in field.subfields
            )
        lines.append(f"={field.tag}  {body}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")


def _write(records: Records, stream: BinaryIO, extension: str) -> None:
    if extension == ".xml":
        with etree.xmlfile(stream, encoding="UTF-8") as xml:
            xml.write_declaration()
            with xml.element("collection", nsmap={None: _NAMESPACE}):
                for record, _ in _checked(records):
                    xml.write(etree.fromstring(record_to_xml(record)))
    elif extension in {".mrc", ".mrk"}:
        for record, raw in _checked(records):
            stream.write(raw if extension == ".mrc" else _maker(record))
    else:
        raise ValueError("Extensão esperada .mrc, .mrk ou .xml")


def serialize(records: Records, extension: str) -> bytes:
    """Serializa em memória para consumo por outros módulos."""
    buffer = BytesIO()
    _write(records, buffer, extension.lower())
    return buffer.getvalue()


def export_records(records: Records, destination: Path | str) -> Path:
    """Seleciona o formato pela extensão e substitui o destino só após fechar o lote."""
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=target.parent, delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            _write(records, stream, target.suffix.lower())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
