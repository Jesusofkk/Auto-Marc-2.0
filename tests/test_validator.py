import pytest
from pymarc import Field, Subfield

from automarc.marc.models import BookMetadata
from automarc.marc.normalizer import build_record
from automarc.marc.validator import validate_record


@pytest.fixture
def record():
    return build_record(BookMetadata(title="Livro", isbns=["0306406152"], year=1999))


def test_valid(record):
    assert validate_record(record).issues == []
    record.remove_fields("020", "264")
    result = validate_record(record)
    assert result.is_valid
    assert {i.tag for i in result.warnings} == {"020", "264"}


def test_errors(record):
    record.remove_fields("008")
    record["005"].data = "20259999120101.0"
    record["020"]["a"] = "0306406153"
    record["245"].indicator2 = "5"
    record.leader.coding_scheme = " "
    record.add_field(Field("245", [" ", " "], [Subfield("b", "Sem título")]))
    result = validate_record(record)
    assert not result.is_valid
    assert {i.tag for i in result.errors} == {"LDR", "005", "008", "020", "245"}


@pytest.mark.parametrize("bad", ["curto", " " * 40, "990000" + " " * 34])
def test_invalid_fixed(record, bad):
    record["008"].data = bad
    assert validate_record(record).errors[0].tag == "008"


def test_required_and_repeatable(record):
    record.remove_fields("245")
    record.add_field(Field("100", ["1", " "], [Subfield("a", "Autor")]))
    record.add_field(Field("110", ["2", " "], [Subfield("a", "Entidade")]))
    record.add_field(Field("020", [" ", " "], [Subfield("z", "cancelado")]))
    assert {i.tag for i in validate_record(record).errors} == {"245", "1XX"}


@pytest.mark.parametrize("value", ["A\x1dB", "A\x1fB", "A\x00B", "", "ç" * 5000])
def test_invalid_content(record, value):
    record["245"]["a"] = value
    assert validate_record(record).errors[0].tag == "245"


def test_record_length(record):
    for _ in range(11):
        record.add_field(Field("500", [" ", " "], [Subfield("a", "x" * 9500)]))
    assert validate_record(record).errors[0].tag == "LDR"


def test_isbns_in_separate_fields(record):
    record["020"].add_subfield("a", "9780804429573")
    assert validate_record(record).errors[0].tag == "020"


def test_invalid_indicator(record):
    record["245"].indicator2 = "²"
    assert validate_record(record).errors[0].tag == "245"
