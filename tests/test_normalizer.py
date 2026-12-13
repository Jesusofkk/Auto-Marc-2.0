from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from pymarc import Field, Subfield

from automarc.config import Settings
from automarc.marc.models import BookMetadata
from automarc.marc.normalizer import build_record, normalize_record

NOW = datetime(2026, 3, 2, 14, 5, 6, 700000, tzinfo=UTC)


def test_book():
    book = BookMetadata(
        title="  A   ação ",
        subtitle="Histórias",
        responsibility="João Silva",
        authors=["Silva, João", "Assis, Ana"],
        isbns=["0-306-40615-2", "9780306406157"],
        year=2024,
        control_number="0012",
        place="São Paulo",
        publisher="Edição",
        extent="350 páginas",
        illustrations="ilustrações",
        dimensions="21 cm",
        call_number="869",
        ddc="869",
        udc="821",
        edition="2. ed.",
        series="Série A",
        notes=["Nota 1", "Nota 2"],
        summary="Síntese",
        subjects=["Arte", "Arte", "Música"],
    )
    r = build_record(
        book, Settings(agency="BR-Test", cutter_table="pha", language="por", country="bl"), now=NOW
    )
    assert str(r.leader) == "00000nam a22000007c 4500"
    assert r["001"].data == "0012" and r["003"].data == r["040"]["a"] == "BR-Test"
    assert r["005"].data == "20260302140506.7"
    fixed = r["008"].data
    assert len(fixed) == 40
    assert fixed[:22] == "260302s2024    bl a   "
    assert fixed[32:] == " ||por d"
    assert r.get_fields("020") == [r["020"]]
    assert r["020"]["a"] == "9780306406157"
    assert r["090"]["b"] == "S578a"
    assert r["100"]["a"] == "Silva, João" and r["700"]["a"] == "Assis, Ana"
    assert r["245"].indicators == ("1", "2")
    assert r["245"].get_subfields("a", "b", "c") == ["A ação", "Histórias", "João Silva"]
    assert r["264"].indicator2 == "1" and r["264"]["c"] == "2024"
    assert r["300"]["c"] == "21 cm"
    assert [f["a"] for f in r.get_fields("650")] == ["Arte", "Música"]
    assert len(r.get_fields("500")) == 2
    assert [f.tag for f in r.fields] == sorted(f.tag for f in r.fields)


def test_minimal():
    r = build_record(BookMetadata(title="The book", language="eng", country="xxu"))
    assert r["245"].indicators == ("0", "4")
    assert r["008"].data[6:18] == "nuuuuuuuuxxu"
    assert not r.get_fields("001", "003", "020", "100", "264", "300", "090")


@pytest.mark.parametrize(
    "args",
    [
        {"title": " "},
        {"title": "a\x1fb"},
        {"title": "B", "isbns": ["123"]},
        {"title": "B", "language": "pt"},
        {"title": "A", "year": 10000},
    ],
)
def test_bad_input(args):
    with pytest.raises(ValidationError):
        BookMetadata(**args)


def test_external_record_preserved():
    r = build_record(BookMetadata(title="Título"))
    r.leader.coding_scheme = " "
    r.add_field(
        Field(
            "020",
            [" ", " "],
            [Subfield("a", "0306406152"), Subfield("q", "brochura"), Subfield("z", "000")],
        )
    )
    r.add_field(Field("999", [" ", " "], [Subfield("x", "ação")]))
    n = normalize_record(r)
    assert n["999"]["x"] == "ação" and n["999"]["x"] != r["999"]["x"]
    assert n["020"].get_subfields("a", "q", "z") == ["9780306406157", "brochura", "000"]
    assert r["020"]["a"] == "0306406152"
    assert n.leader[9] == "a" and r.leader[9] == " "
    assert normalize_record(n).as_dict() == n.as_dict()


def test_legacy_isbn():
    r = build_record(BookMetadata(title="Título"))
    old = "0-306-40615-2 (brochura)"
    r.add_field(Field("020", [" ", " "], [Subfield("a", old), Subfield("c", "R$30")]))
    r.add_field(Field("020", [" ", " "], [Subfield("a", "123 (capa dura)")]))
    first, second = normalize_record(r).get_fields("020")
    assert first.get_subfields("a", "q", "c") == ["9780306406157", "brochura", "R$30"]
    assert second["a"] == "123 (capa dura)"
    assert r["020"]["a"] == old
