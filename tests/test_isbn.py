import pytest

from automarc.marc.isbn import clean_isbn, is_valid_isbn, to_isbn10, to_isbn13


@pytest.mark.parametrize(
    ("short", "long"),
    [
        ("0-306-40615-2", "9780306406157"),
        ("ISBN-10: 0 8044 2957 x", "9780804429573"),
    ],
)
def test_roundtrip(short, long):
    assert is_valid_isbn(short)
    assert to_isbn13(short) == to_isbn13("ISBN-13: " + long) == long
    assert to_isbn10(long) == to_isbn10(short) == clean_isbn(short)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "9780306406150",
        "0306406151",
        "X306406152",
        "0000000000",
        "4006381333931",
        "9790060115615",
        "0306406152abc",
        "ISBN ISBN 0306406152",
    ],
)
def test_invalid(bad):
    assert not is_valid_isbn(bad)
    with pytest.raises(ValueError):
        to_isbn13(bad)


def test_979():
    assert is_valid_isbn("979-10-90636-07-1")
    with pytest.raises(ValueError, match="979"):
        to_isbn10("9791090636071")
