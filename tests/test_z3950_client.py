import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest

from automarc.marc import BookMetadata, build_record
from automarc.sources import SearchQuery
from automarc.sources.z3950_client import Z3950Client, Z3950Error

INIT = bytes.fromhex("b5 15 830205e0 840206c0 8503400000 8603400000 8c01ff")
FOUND = bytes.fromhex("b7 0c 970102 980100 990101 9601ff")
EMPTY = bytes.fromhex("b7 0c 970100 980100 990100 9601ff")


def wrapped(tag, body):
    return bytes([tag, 0x82]) + len(body).to_bytes(2) + body


def present():
    raw = build_record(
        BookMetadata(title="Edição", isbns=["0306406152"], summary="á" * 200),
        now=datetime(2020, 1, 1, tzinfo=UTC),
    ).as_marc()
    external = wrapped(0x28, bytes.fromhex("06072a8648ce13050a") + wrapped(0x81, raw))
    record = wrapped(0x30, b"\x80\x02BN" + wrapped(0xA1, wrapped(0xA1, external)))
    return wrapped(0xB9, bytes.fromhex("980102 990100 9b0100") + wrapped(0xBC, record * 2))


@asynccontextmanager
async def server(*responses):
    requests = []
    done = asyncio.Event()

    async def handle(reader, writer):
        try:
            for reply in responses:
                tag, length = await reader.readexactly(2)
                if length > 127:
                    length = int.from_bytes(await reader.readexactly(length - 128))
                requests.append(bytes([tag]) + await reader.readexactly(length))
                if reply is None:
                    await reader.read()
                    break
                writer.write(reply[:1])
                await writer.drain()
                await asyncio.sleep(0)
                writer.write(reply[1:])
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
            done.set()

    async with await asyncio.start_server(handle, "127.0.0.1", 0) as tcp:
        port = tcp.sockets[0].getsockname()[1]
        yield Z3950Client("bn", "127.0.0.1", "BN", port, timeout=2), requests
        await asyncio.wait_for(done.wait(), 2)


async def test_isbn():
    async with server(INIT, FOUND, present()) as (client, requests):
        result = await client.search(SearchQuery(isbn="0306406152"))
    assert len(result.hits) == 2
    assert result.hits[0].book.title == "Edição"
    assert result.hits[0].record["020"]["a"] == "9780306406157"
    init, search, request = requests
    assert init.startswith(bytes.fromhex("b4 830205e0 840206c0"))
    assert search.startswith(b"\xb6") and b"\x9fi\x02BN" in search
    assert bytes.fromhex("06072a8648ce130301") in search
    assert bytes.fromhex("9f7801019f7901079f2d0d") + b"9780306406157" in search
    assert request.startswith(b"\xb8\x9f\x1f\x07default\x9e\x01\x01\x9d\x01\x02")
    assert request.endswith(bytes.fromhex("9f68072a8648ce13050a"))


async def test_empty():
    async with server(INIT, EMPTY) as (client, requests):
        assert not (await client.search(SearchQuery(title="Ação" * 40, author="Assis"))).hits
    assert len(requests) == 2
    assert ("Ação" * 40).encode("utf-8") in requests[1]
    assert bytes.fromhex("9f790104") in requests[1]
    assert bytes.fromhex("9f790203eb") in requests[1]
    assert requests[1].endswith(bytes.fromhex("bf2e028000"))


@pytest.mark.parametrize(
    ("replies", "message"),
    [
        ([bytes.fromhex("b5038c0100")], "recusada"),
        ([INIT, bytes.fromhex("b707bf81020302010d")], "Bib-1 13"),
        ([bytes.fromhex("b5847fffffff")], "limite"),
        ([bytes.fromhex("b580")], "indefinido"),
        ([bytes.fromhex("b5038c0200")], "truncado"),
        ([INIT, FOUND, bytes.fromhex("b9039b0105")], "Present"),
    ],
)
async def test_protocol_errors(replies, message):
    async with server(*replies) as (client, _):
        with pytest.raises(Z3950Error, match=message):
            await client.search(SearchQuery(title="Livro"))


async def test_timeout():
    async with server(None) as (client, _):
        client.timeout = 0.2
        with pytest.raises(TimeoutError):
            await client.search(SearchQuery(author="Pessoa"))
