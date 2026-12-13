import json
import string

import pytest

from automarc.config import data_dir
from automarc.marc.cutter import cutter_code, non_filing_count


def test_tables():
    for name, count in [("pha_table", 13730), ("cutter_sanborn", 12330)]:
        entries = json.loads((data_dir() / f"{name}.json").read_text("utf-8"))["entries"]
        assert len(entries) == count
        assert {k[0] for k in entries} == set(string.ascii_uppercase)
        assert all(v.isdigit() and 1 <= len(v) <= 3 for v in entries.values())


def test_author():
    assert cutter_code("Sílva, João", "A árvore") == "S578a"
    assert cutter_code("Silva, João", "O céu", table="cutter_sanborn") == "S586c"
    assert cutter_code("Assis", "Dom Casmurro") == "A865d"
    assert cutter_code("Assis", table="cutter_sanborn") == "A848"
    assert cutter_code("Abbot, Maria", table="cutter_sanborn") == "A128"
    assert cutter_code("B", table="cutter_sanborn") == "B111"
    with pytest.raises(ValueError):
        cutter_code("123")


@pytest.mark.parametrize(
    ("title", "lang", "count"),
    [
        ("Os livros", "por", 3),
        ("Oceano", "por", 0),
        ("“Uma história”", "por", 5),
        ("The sea", "eng", 4),
        ("The sea", "por", 0),
        ("L’été", "fre", 2),
        ("Las flores", "spa", 4),
        ("A", "por", 0),
        ("O «livro»", "por", 3),
    ],
)
def test_articles(title, lang, count):
    assert non_filing_count(title, lang) == count
