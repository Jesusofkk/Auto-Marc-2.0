"""Validação do perfil de livros do AutoMARC, antes da serialização."""

import re
from datetime import datetime

from pymarc import Field, Record

from .isbn import is_valid_isbn
from .models import ValidationIssue, ValidationResult

_INVALID = re.compile(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")
_MAIN = ("100", "110", "111", "130")


def _valid_date(value: str, fmt: str) -> bool:
    try:
        datetime.strptime(value, fmt)
    except ValueError:
        return False
    return True


def _fixed_error(field: Field) -> str | None:
    value = field.data
    if field.tag == "005" and not (
        re.fullmatch(r"[0-9]{14}\.[0-9]", value) and _valid_date(value, "%Y%m%d%H%M%S.%f")
    ):
        return "Data de transação inválida"
    if field.tag == "006" and len(value) != 18:
        return "O campo deve ter 18 posições"
    if field.tag == "008":
        if len(value) != 40 or not value.isascii():
            return "O campo deve ter 40 posições ASCII"
        if not value[:6].isdigit() or not _valid_date(value[:6], "%y%m%d"):
            return "Data de entrada inválida"
        if value[6] not in "bcdeikmnpqrstu|":
            return "Tipo de data inválido"
        if value[6] == "s" and not re.fullmatch("[0-9u|]{4}[ |]{4}", value[7:15]):
            return "Ano de publicação inválido"
        if not re.fullmatch(r"[a-z]{2}[a-z ]|\|{3}", value[15:18]):
            return "Código de lugar inválido"
        if not re.fullmatch(r"[a-z]{3}|[ ]{3}|\|{3}", value[35:38]):
            return "Código de idioma inválido"
    return None


def validate_record(record: Record) -> ValidationResult:
    """Retorna todos os diagnósticos, sem alterar o registro da fonte."""
    result = ValidationResult()

    def error(tag: str, message: str) -> None:
        result.issues.append(ValidationIssue(severity="error", tag=tag, message=message))

    def warn(tag: str, message: str) -> None:
        result.issues.append(ValidationIssue(severity="warning", tag=tag, message=message))

    leader = str(record.leader)
    if not re.fullmatch(r"[0-9 ]{5}[acdnp]am[ a]a22[0-9 ]{5}[ 0-9uz][ acinu][ abc]4500", leader):
        error("LDR", "Esperado líder MARC21 de 24 posições para livro em UTF-8")
    if not record.to_unicode:
        error("LDR", "Decodifique o registro antes de validar")
        return result
    for tag in ("001", "003", "005", "008", "245"):
        count = len(record.get_fields(tag))
        if count > 1:
            error(tag, "Campo não repetível")
        if not count and tag in {"008", "245"}:
            error(tag, "Campo obrigatório neste perfil")
    if len(record.get_fields(*_MAIN)) > 1:
        error("1XX", "Apenas uma entrada principal é permitida")
    if not record.get_fields("020"):
        warn("020", "Livro sem ISBN")
    if not record.get_fields("260", "264"):
        warn("264", "Sem dados de publicação")
    if record.get_fields("003") and not record.get_fields("001"):
        error("003", "Identificador de agência sem número de controle 001")

    # Líder, entradas de diretório, fim do diretório e fim do registro.
    size = 24 + 12 * len(record.fields) + 2
    seen_data = False
    for field in record.fields:
        tag = field.tag
        if not re.fullmatch("[0-9]{3}", tag) or tag == "000":
            error(tag, "Etiqueta numérica MARC21 inválida")
            continue
        if field.control_field:
            if seen_data:
                error(tag, "Campo de controle após campo de dados")
            if not isinstance(field.data, str) or not field.data or _INVALID.search(field.data):
                error(tag, "Campo de controle vazio ou com caracteres inválidos")
                continue
            if problem := _fixed_error(field):
                error(tag, problem)
        else:
            seen_data = True
            if not all(re.fullmatch("[ 0-9a-z]", i) for i in field.indicators):
                error(tag, "Indicador inválido")
                continue
            if not field.subfields:
                error(tag, "Campo sem subcampos")
                continue
            if any(
                not re.fullmatch("[a-z0-9]", code)
                or not isinstance(value, str)
                or not value.strip()
                or _INVALID.search(value)
                for code, value in field.subfields
            ):
                error(tag, "Código ou conteúdo de subcampo inválido")
                continue
            if tag == "245":
                if len(field.get_subfields("a")) != 1:
                    error(tag, "Informe exatamente um título em $a")
                if field.indicator1 not in ("0", "1") or not field.indicator2.isdigit():
                    error(tag, "Indicadores do título inválidos")
                elif field.get_subfields("a") and int(field.indicator2) >= len(field["a"]):
                    error(tag, "Indicador de não ordenação descarta o título inteiro")
            if tag == "020":
                if field.indicators != (" ", " ") or len(field.get_subfields("a")) > 1:
                    error(tag, "Use indicadores em branco e apenas um $a por campo 020")
                for isbn in field.get_subfields("a"):
                    if not is_valid_isbn(isbn):
                        error(tag, "ISBN inválido em $a. Confira a fonte ou use $z")
            if tag == "264" and field.indicator2 not in "01234":
                error(tag, "Função da entidade inválida")
        length = len(field.as_marc(encoding="utf-8"))
        if length > 9999:
            error(tag, "Campo excede 9.999 bytes em ISO 2709")
        size += length
    if size > 99999:
        error("LDR", "Registro excede 99.999 bytes em ISO 2709")
    return result
