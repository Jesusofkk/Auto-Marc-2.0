import pytest
from pymarc import Field, Record, Subfield

from automarc.marc.models import BookMetadata
from automarc.marc.normalizer import build_record
from automarc.marc.profiles import apply_profile, serialize_profile
from automarc.marc.standards import convert_standard
from automarc.marc.validator import validate_record


@pytest.fixture
def book():
    return build_record(
        BookMetadata(
            title="Ação",
            subtitle="São Luís",
            year=2020,
            publisher="Café",
            place="Belém",
            call_number="123",
        )
    )


def test_conversion(book):
    book.add_ordered_field(Field("264", [" ", "4"], [Subfield("c", "©2020")]))
    rda = convert_standard(book, "rda", agency="BR")
    assert rda["040"]["e"] == "rda"
    assert [rda[t]["b"] for t in ("336", "337", "338")] == ["txt", "n", "nc"]
    legacy = convert_standard(rda, "aacr2")
    assert legacy.leader[18] == "a"
    assert legacy["260"]["b"] == "Café,"
    assert legacy["245"]["a"] == "Ação :"
    assert legacy["264"]["c"] == "©2020"
    assert not legacy.get_fields("336", "337", "338")
    assert legacy["040"]["a"] == "BR"
    assert convert_standard(legacy, "rda").as_dict() == rda.as_dict()
    for rec, std in [(rda, "rda"), (legacy, "aacr2")]:
        assert validate_record(rec).is_valid
        assert convert_standard(rec, std).as_dict() == rec.as_dict()
    assert not book.get_fields("260", "336")


def test_koha(book):
    with pytest.raises(ValueError):
        apply_profile(book, "koha")
    copy = apply_profile(book, "koha", branch="HQ", item_type="BK")
    assert copy["952"].get_subfields("a", "b", "y", "o") == ["HQ", "HQ", "BK", "123"]
    assert len(apply_profile(copy, "koha").get_fields("952")) == 1
    assert not book.get_fields("952")
    for profile in ("biblivre", "pergamum", "sophia"):
        assert not apply_profile(copy, profile).get_fields("952")
    assert apply_profile(copy, "neutral").get_fields("952")


@pytest.mark.parametrize("encoding", ["utf-8", "marc-8", "latin-1"])
def test_directory_and_accents(book, encoding):
    raw = serialize_profile(book, ".mrc", "pergamum", encoding=encoding)
    assert int(raw[:5]) == len(raw)
    assert raw[9:10] == (b"a" if encoding == "utf-8" else b" ")
    if encoding == "latin-1":
        assert "Ação".encode("latin-1") in raw
    else:
        assert Record(data=raw)["245"]["a"] == "Ação"
    assert book.leader[9] == "a"


@pytest.mark.parametrize("encoding", ["marc-8", "latin-1"])
def test_no_loss(encoding):
    rec = build_record(BookMetadata(title="東京"))
    for ext in (".mrc", ".xml", ".mrk"):
        with pytest.raises(ValueError):
            serialize_profile(rec, ext, "pergamum", encoding=encoding)
