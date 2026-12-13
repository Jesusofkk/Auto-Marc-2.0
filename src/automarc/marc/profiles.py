"""Transformações apenas na cópia exportada. Internamente sempre Unicode."""

import unicodedata
from collections.abc import Iterable
from copy import deepcopy

from pymarc import Field, Record, Subfield
from pymarc.marc8_mapping import CODESETS

from automarc.config import Encoding, Profile

from .exporters import serialize
from .validator import validate_record

_ANSEL = {chr(code): chr(byte) for byte, (code, _) in CODESETS[0x45].items()}


def apply_profile(
    record: Record, profile: Profile, *, branch: str | None = None, item_type: str | None = None
) -> Record:
    result = deepcopy(record)
    if profile == "koha":
        if not result.get_fields("952"):
            if not (branch and branch.strip() and item_type and item_type.strip()):
                raise ValueError("Informe biblioteca e tipo de exemplar do Koha")
            parts = [Subfield("a", branch), Subfield("b", branch), Subfield("y", item_type)]
            if result.get_fields("090"):
                call = " ".join(result["090"].get_subfields("a", "b"))
                if call:
                    parts.append(Subfield("o", call))
            result.add_ordered_field(Field("952", [" ", " "], parts))
        for field in result.get_fields("952"):
            if not all(field.get_subfields(code) for code in "aby"):
                raise ValueError("Exemplar Koha exige 952 $a, $b e $y")
    elif profile in ("biblivre", "sophia", "pergamum"):
        # Exportação bibliográfica sem exemplares e identificadores internos do Koha.
        result.remove_fields("952", "999")
    elif profile != "neutral":
        raise ValueError("Perfil desconhecido")
    return result


def _ansel(text: str) -> str:
    # Um caractere Latin-1 por byte, para que pymarc recalcule o diretório ISO 2709.
    out = []
    for char in unicodedata.normalize("NFD", text):
        if char.isascii():
            out.append(char)
        elif char not in _ANSEL:
            raise ValueError(f"Caractere U+{ord(char):04X} fora do MARC-8 latino")
        elif unicodedata.combining(char):
            if not out:
                raise ValueError("Diacrítico MARC-8 sem letra")
            out.insert(-1, _ANSEL[char])
        else:
            out.append(_ANSEL[char])
    return "".join(out)


def _legacy(record: Record, encoding: Encoding) -> bytes:
    if not validate_record(record).is_valid:
        raise ValueError("Registro inválido para exportação")
    record.force_utf8 = record.to_unicode = False
    record.leader.coding_scheme = " "
    if encoding == "marc-8":
        for field in record.fields:
            if field.control_field:
                field.data = _ansel(field.data)
            else:
                field.subfields = [Subfield(k, _ansel(v)) for k, v in field.subfields]
    try:
        return record.as_marc()
    except UnicodeEncodeError as exc:
        raise ValueError("Caractere não representável em Latin-1") from exc


def serialize_profile(
    records: Record | Iterable[Record],
    extension: str,
    profile: Profile = "neutral",
    *,
    encoding: Encoding = "utf-8",
    branch: str | None = None,
    item_type: str | None = None,
) -> bytes:
    batch = [records] if isinstance(records, Record) else records
    copies = (apply_profile(r, profile, branch=branch, item_type=item_type) for r in batch)
    if encoding == "utf-8":
        return serialize(copies, extension)
    if (
        profile != "pergamum"
        or extension.lower() != ".mrc"
        or encoding not in ("marc-8", "latin-1")
    ):
        raise ValueError("Codificação legada somente para Pergamum .mrc")
    data = b"".join(_legacy(r, encoding) for r in copies)
    if not data:
        raise ValueError("Lote vazio")
    return data
