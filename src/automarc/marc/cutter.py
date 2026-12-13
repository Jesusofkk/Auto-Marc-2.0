"""Notação por sobrenome ou entrada catalográfica, com marca de obra opcional."""

import json
import re
import unicodedata
from bisect import bisect_left, bisect_right
from functools import cache

from automarc.config import CutterTable, data_dir


@cache
def _articles() -> dict[str, list[str]]:
    return json.loads((data_dir() / "non_filing.json").read_text(encoding="utf-8"))


def non_filing_count(title: str, language: str = "por") -> int:
    """Número de caracteres a desprezar em 245, segundo indicador."""
    text = title.replace("’", "'")
    for article in _articles().get(language, []):
        boundary = "" if article.endswith("'") else r"(?=\s)"
        match = re.match(r"^\W*" + re.escape(article) + boundary + r"\W*(?=\w)", text, re.I)
        if match:
            if match.end() > 9:
                raise ValueError("O indicador de não ordenação admite no máximo 9 caracteres")
            return match.end()
    return 0


def _letters(value: str) -> str:
    return re.sub("[^a-z]", "", unicodedata.normalize("NFKD", value.casefold()))


@cache
def _index(table: CutterTable) -> tuple[list[str], list[str]]:
    filename = {"pha": "pha_table.json", "cutter_sanborn": "cutter_sanborn.json"}.get(table)
    if not filename:
        raise ValueError("Tabela de autor desconhecida")
    entries = json.loads((data_dir() / filename).read_text(encoding="utf-8"))["entries"]
    # Na Cutter, a vírgula separa as subdivisões por prenome do sobrenome seguinte.
    indexed = []
    for name, number in entries.items():
        surname, comma, given = name.partition(",")
        indexed.append((_letters(surname) + comma + _letters(given), number))
    indexed.sort()
    return [k for k, _ in indexed], [v for _, v in indexed]


def cutter_code(
    heading: str, title: str | None = None, *, table: CutterTable = "pha", language: str = "por"
) -> str:
    """Informe o sobrenome ou 'Sobrenome, Prenome'. Não infere sobrenomes compostos."""
    surname, _, given = heading.partition(",")
    key = _letters(surname)
    if not key:
        raise ValueError("Entrada sem letras latinas para notação")
    if given.strip() and table == "cutter_sanborn":
        key += "," + _letters(given)
    keys, codes = _index(table)
    # Intervalo anterior, limitado à inicial (inclusive antes de Aa, Ba, ...).
    pos = max(bisect_right(keys, key) - 1, bisect_left(keys, key[0]))
    mark = ""
    if title:
        mark = _letters(title[non_filing_count(title, language) :])[:1]
    return key[0].upper() + codes[pos] + mark
