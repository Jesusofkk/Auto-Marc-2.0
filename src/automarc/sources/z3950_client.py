"""Subconjunto Z39.50v3 anônimo, BER com comprimentos definidos e MARC21 ISO 2709.

ASN.1: https://www.loc.gov/standards/z3950/agency/asn1.html
As etiquetas em hexadecimal incluem classe e bit constructed. [31..127]
usam dois octetos. Somente os nós esperados da resposta são percorridos.
"""

import asyncio
from collections.abc import Iterator
from contextlib import suppress

from pymarc import MARCReader

from .base import SearchQuery, SourceHit, SourceResult, marc_hit

_MAX = 4 * 1024 * 1024
_BIB1 = bytes.fromhex("2a 86 48 ce 13 03 01")
_MARC21 = bytes.fromhex("2a 86 48 ce 13 05 0a")


class Z3950Error(ValueError):
    """Diagnóstico do servidor ou APDU incompatível."""


def _tlv(tag: int, data: bytes) -> bytes:
    size = len(data)
    length = size.to_bytes(max(1, (size.bit_length() + 7) // 8))
    if size >= 128:
        length = bytes([0x80 | len(length)]) + length
    return tag.to_bytes(1 if tag <= 255 else 2) + length + data


def _int(tag: int, value: int) -> bytes:
    return _tlv(tag, value.to_bytes(value.bit_length() // 8 + 1))


def _init() -> bytes:
    return _tlv(
        0xB4,
        _tlv(0x83, b"\x05\xe0")
        + _tlv(0x84, b"\x06\xc0")
        + _int(0x85, _MAX)
        + _int(0x86, _MAX)
        + _tlv(0x9F6F, b"AutoMARC"),
    )


def _term(use: int, value: str) -> bytes:
    attribute = _tlv(0x30, _int(0x9F78, 1) + _int(0x9F79, use))
    pair = _tlv(0xBF2C, attribute) + _tlv(0x9F2D, value.encode("utf-8"))
    return _tlv(0xA0, _tlv(0xBF66, pair))


def _search(database: str, query: SearchQuery) -> bytes:
    if query.isbn:
        rpn = _term(7, query.isbn)
    else:
        title = _term(4, query.title) if query.title else b""
        author = _term(1003, query.author) if query.author else b""
        rpn = title or author
        if title and author:
            rpn = _tlv(0xA1, title + author + _tlv(0xBF2E, b"\x80\x00"))
    # Sem piggyback: solicitar os registros por Present.
    return _tlv(
        0xB6,
        _int(0x8D, 0)
        + _int(0x8E, 1)
        + _int(0x8F, 0)
        + _tlv(0x90, b"\xff")
        + _tlv(0x91, b"default")
        + _tlv(0xB2, _tlv(0x9F69, database.encode("utf-8")))
        + _tlv(0x9F68, _MARC21)
        + _tlv(0xB5, _tlv(0xA1, _tlv(6, _BIB1) + rpn)),
    )


def _present(count: int) -> bytes:
    return _tlv(
        0xB8,
        _tlv(0x9F1F, b"default")
        + _int(0x9E, 1)
        + _int(0x9D, count)
        + _tlv(0xB3, _tlv(0x80, b"F"))
        + _tlv(0x9F68, _MARC21),
    )


def _length_size(first: int) -> int:
    if first < 128:
        return 0
    if first == 128 or first > 132:
        raise Z3950Error("Comprimento BER indefinido ou excessivo")
    return first & 127


def _fields(data: bytes) -> Iterator[tuple[int, bytes]]:
    pos = 0
    while pos < len(data):
        start = pos
        pos += 1
        if data[start] & 31 == 31:
            while pos < len(data) and data[pos] & 128:
                pos += 1
                if pos - start > 4:
                    raise Z3950Error("Etiqueta BER excessiva")
            pos += 1
        if pos >= len(data):
            raise Z3950Error("Etiqueta BER truncada")
        tag = int.from_bytes(data[start:pos])
        size = data[pos]
        pos += 1
        if n := _length_size(size):
            size = int.from_bytes(data[pos : pos + n])
            pos += n
        if pos + size > len(data):
            raise Z3950Error("Conteúdo BER truncado")
        yield tag, data[pos : pos + size]
        pos += size


def _get(data: bytes, tag: int) -> bytes:
    for key, value in _fields(data):
        if key == tag:
            return value
    raise Z3950Error(f"Resposta sem etiqueta {tag:x}")


def _number(data: bytes, tag: int) -> int:
    raw = _get(data, tag)
    if not 1 <= len(raw) <= 8:
        raise Z3950Error("Número BER inválido")
    return int.from_bytes(raw)


async def _exchange(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, request: bytes
) -> bytes:
    writer.write(request)
    await writer.drain()
    tag, size = await reader.readexactly(2)
    if tag != request[0] + 1:
        raise Z3950Error(f"APDU inesperada {tag:x}")
    if n := _length_size(size):
        size = int.from_bytes(await reader.readexactly(n))
    if size > _MAX:
        raise Z3950Error("APDU excede o limite")
    data = await reader.readexactly(size)
    for key, value in _fields(data):
        if key == 0xBF8102:
            raise Z3950Error(f"Diagnóstico Bib-1 {_number(value, 2)}")
        if key == 0xBF814D:
            raise Z3950Error("Diagnósticos múltiplos de Z39.50")
    return data


def _records(data: bytes, name: str, limit: int) -> list[SourceHit]:
    hits = []
    for tag, entry in _fields(_get(data, 0xBC)):
        if tag != 0x30:
            raise Z3950Error("Esperado NamePlusRecord")
        choice = _get(entry, 0xA1)
        if choice.startswith(b"\xa2"):
            continue  # surrogateDiagnostic, apenas este registro falhou
        external = _get(_get(choice, 0xA1), 0x28)
        fields = dict(_fields(external))
        if fields.get(6, _MARC21) != _MARC21 or 0x81 not in fields:
            raise Z3950Error("Esperado MARC21 octet-aligned")
        raw = fields[0x81]
        if not raw.endswith(b"\x1d") or not raw[:5].isdigit() or int(raw[:5]) != len(raw):
            raise Z3950Error("Registro ISO 2709 inválido")
        record = next(iter(MARCReader(raw)), None)
        if record is None:
            raise Z3950Error("Registro MARC21 ilegível")
        hits.append(marc_hit(name, record))
        if len(hits) >= limit:
            break
    if not hits:
        raise Z3950Error("Nenhum registro recuperável")
    return hits


class Z3950Client:
    def __init__(self, name: str, host: str, database: str, port: int = 210, *, timeout: float = 5):
        self.name, self.host, self.database = name, host, database
        self.port, self.timeout = port, timeout
        self.cache_namespace = f"z3950://{host}:{port}/{database}"

    async def search(self, query: SearchQuery) -> SourceResult:
        async with asyncio.timeout(self.timeout):
            reader, writer = await asyncio.open_connection(self.host, self.port)
            try:
                init = await _exchange(reader, writer, _init())
                if not _number(init, 0x8C):
                    raise Z3950Error("Inicialização recusada")
                search = await _exchange(reader, writer, _search(self.database, query))
                if not _number(search, 0x96):
                    raise Z3950Error("Busca recusada")
                count = min(query.limit, _number(search, 0x97))
                if not count:
                    return SourceResult(source=self.name)
                present = await _exchange(reader, writer, _present(count))
                if _number(present, 0x9B) >= 5:
                    raise Z3950Error("Present recusado")
                return SourceResult(source=self.name, hits=_records(present, self.name, count))
            finally:
                writer.close()
                with suppress(OSError):
                    await writer.wait_closed()
