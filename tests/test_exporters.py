from io import BytesIO

import pytest
from lxml import etree
from pymarc import MARCReader, parse_xml_to_array

from automarc.marc.exporters import export_records, serialize
from automarc.marc.models import BookMetadata
from automarc.marc.normalizer import build_record


@pytest.fixture
def book():
    return build_record(
        BookMetadata(
            title="A canção & o mar <azul>",
            authors=["Silva, João", "Assis, Ana"],
            subjects=["Ficção", "Música"],
            notes=[r"R$50 {valor} \ teste"],
            year=2007,
            isbns=["9780306406157"],
            control_number="123",
        )
    )


@pytest.mark.parametrize("ext", [".mrc", ".xml"])
def test_roundtrip(ext, book):
    before = book.as_dict()
    other = build_record(BookMetadata(title="Outro livro"))
    data = serialize(iter([book, other]), ext)
    assert book.as_dict() == before
    if ext == ".mrc":
        assert data.endswith(b"\x1d")
        assert int(data[:5]) == data.index(b"\x1d") + 1
        base = int(data[12:17])
        assert data[base - 1] == 0x1E
        assert data[9:10] == b"a"
        decoded = list(MARCReader(data))
    else:
        root = etree.fromstring(data)
        ns = "{http://www.loc.gov/MARC21/slim}"
        assert root.tag == ns + "collection"
        assert len(root.findall(ns + "record")) == 2
        assert b"&amp;" in data and b"&lt;azul&gt;" in data
        decoded = parse_xml_to_array(BytesIO(data), strict=True)
    assert len(decoded) == 2
    for source, result in zip([book, other], decoded, strict=True):
        assert result.as_dict()["fields"] == source.as_dict()["fields"]
        assert str(result.leader).encode("ascii") == source.as_marc()[:24]


def test_maker(book):
    text = serialize([book, book], ".mrk").decode("utf-8")
    assert text.startswith("=LDR  ")
    assert text.count("\r\n\r\n") == 2
    assert "\n" not in text.replace("\r\n", "")
    assert r"=020  \\$a9780306406157" in text
    assert r"=100  1\$aSilva, João" in text
    assert "=245  12$aA canção & o mar <azul>" in text
    assert r"=500  \\$aR{24}50 {7B}valor{7D} {5C} teste" in text
    assert "=008  " + book["008"].data.replace(" ", "\\") in text


@pytest.mark.parametrize("ext", [".mrc", ".mrk", ".xml"])
def test_file(tmp_path, book, ext):
    dest = tmp_path / "Saída final" / ("ação" + ext.upper())
    assert export_records(book, dest) == dest
    original = dest.read_bytes()
    assert original == serialize(book, ext)
    invalid = build_record(BookMetadata(title="B"))
    invalid.remove_fields("245")
    with pytest.raises(ValueError, match="Registro 2.*245"):
        export_records([book, invalid], dest)
    assert dest.read_bytes() == original
    assert list(dest.parent.iterdir()) == [dest]
    with pytest.raises(ValueError, match="vazio"):
        export_records([], dest)
    assert dest.read_bytes() == original


def test_bad_extension(book, tmp_path):
    with pytest.raises(ValueError, match="Extensão"):
        export_records(book, tmp_path / "bad.csv")
    assert not list(tmp_path.iterdir())
