"""Conversão estrutural para monografias impressas. A transcrição exige revisão."""

from pymarc import Field, Record, Subfield

from automarc.config import Standard

from .normalizer import normalize_record

_PRINT = {
    "336": ("texto", "txt", "rdacontent"),
    "337": ("não mediado", "n", "rdamedia"),
    "338": ("volume", "nc", "rdacarrier"),
}
_SEPARATORS = {
    "245": {"b": " :", "c": " /"},
    "260": {"b": " :", "c": ","},
    "264": {"b": " :", "c": ","},
    "300": {"b": " :", "c": " ;"},
}


def set_separators(field: Field, *, rda: bool) -> None:
    """Ajusta os separadores antes que uma edição altere os subcampos adjacentes."""
    if field.tag not in _SEPARATORS or (field.tag == "264" and field.indicator2 != "1"):
        return
    parts = field.subfields
    for i in range(1, len(parts)):
        prev = parts[i - 1]
        sep = _SEPARATORS[field.tag].get(parts[i].code)
        if not sep or prev.code not in ("a", "b"):
            continue
        value = prev.value.rstrip().removesuffix(sep.strip()).rstrip()
        parts[i - 1] = Subfield(prev.code, value if rda else value + sep)


def convert_standard(record: Record, standard: Standard, *, agency: str | None = None) -> Record:
    if standard not in ("rda", "aacr2"):
        raise ValueError("Norma inválida")
    result = normalize_record(record)
    rda = standard == "rda"
    result.leader.cataloging_form = "c" if rda else "a"
    if rda and not result.get_fields("040"):
        parts = (
            [Subfield("a", agency), Subfield("b", "por"), Subfield("c", agency)] if agency else []
        )
        result.add_ordered_field(Field("040", [" ", " "], parts + [Subfield("e", "rda")]))
    for field in list(result.fields):
        if field.tag == "040":
            field.subfields = [
                s for s in field.subfields if not (s.code == "e" and s.value.lower() == "rda")
            ]
            if rda:
                field.add_subfield("e", "rda")
            elif not field.subfields:
                result.remove_field(field)
        elif rda and field.tag == "260":
            field.tag = "264"
            field.indicator2 = "1"
        elif not rda and field.tag == "264" and field.indicator2 == "1":
            field.tag = "260"
            field.indicator2 = " "
        elif not rda and field.tag in _PRINT:
            # Preserva descrições adicionais de outros suportes.
            if field.get_subfields("b") == [_PRINT[field.tag][1]] and all(
                s.code in "ab2" for s in field.subfields
            ):
                result.remove_field(field)
        set_separators(field, rda=rda)
    if rda:
        for tag, values in _PRINT.items():
            if not result.get_fields(tag):
                parts = [Subfield(k, v) for k, v in zip("ab2", values, strict=True)]
                result.add_ordered_field(Field(tag, [" ", " "], parts))
    return result
