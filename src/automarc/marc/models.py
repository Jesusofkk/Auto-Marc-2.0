"""Contrato de entrada comum às fontes bibliográficas e diagnóstico de saída."""

import json
import unicodedata
from io import StringIO
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    InstanceOf,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
    field_validator,
)
from pymarc import JSONReader, Record

from .isbn import to_isbn13


def _text(value: str) -> str:
    if any(unicodedata.category(c) in {"Cc", "Cs"} and c not in "\t\r\n" for c in value):
        raise ValueError("Caractere de controle em texto bibliográfico")
    return unicodedata.normalize("NFC", " ".join(value.split()))


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1), AfterValidator(_text)]


class BookMetadata(BaseModel):
    """Autores em forma de entrada (Sobrenome, Prenome), em ordem de responsabilidade.

    responsibility guarda a transcrição da folha de rosto. Os dados descritivos
    devem vir sem a pontuação de separação entre subcampos (LDR/18 = c).
    """

    model_config = ConfigDict(extra="forbid")

    title: Text
    subtitle: Text | None = None
    responsibility: Text | None = None
    authors: list[Text] = Field(default_factory=list)
    isbns: list[str] = Field(default_factory=list)
    control_number: Text | None = None
    language: str | None = Field(default=None, pattern="^[a-z]{3}$")
    country: str | None = Field(default=None, pattern="^[a-z]{2,3}$")
    edition: Text | None = None
    place: Text | None = None
    publisher: Text | None = None
    year: int | None = Field(default=None, ge=1, le=9999)
    extent: Text | None = None
    illustrations: Text | None = None
    dimensions: Text | None = None
    series: Text | None = None
    notes: list[Text] = Field(default_factory=list)
    summary: Text | None = None
    subjects: list[Text] = Field(default_factory=list)
    ddc: Text | None = None
    udc: Text | None = None
    call_number: Text | None = None

    @field_validator("isbns")
    @classmethod
    def canonical_isbns(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(to_isbn13(value) for value in values))


class ValidationIssue(BaseModel):
    severity: Literal["error", "warning"]
    tag: str
    message: str


class ValidationResult(BaseModel):
    issues: list[ValidationIssue] = Field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def is_valid(self) -> bool:
        return not self.errors


def _read_record(value: object) -> object:
    if isinstance(value, dict):
        try:
            return next(iter(JSONReader(StringIO(json.dumps([value], ensure_ascii=False)))))
        except (KeyError, TypeError, IndexError, AttributeError, StopIteration) as exc:
            raise ValueError("Registro MARC JSON inválido") from exc
    return value


MarcRecord = Annotated[
    InstanceOf[Record],
    BeforeValidator(_read_record),
    PlainSerializer(lambda record: record.as_dict(), return_type=dict, when_used="json"),
    WithJsonSchema(
        {
            "type": "object",
            "required": ["leader", "fields"],
            "properties": {
                "leader": {"type": "string", "minLength": 24, "maxLength": 24},
                "fields": {"type": "array", "items": {"type": "object"}},
            },
        }
    ),
]


class FieldProvenance(BaseModel):
    """Ocorrência do campo a partir de zero, com subcampo para preenchimentos parciais."""

    tag: str
    occurrence: int = 0
    subfield: str | None = None
    source: str
    action: Literal["base", "filled", "generated"]
    ai_generated: bool = False
    needs_review: bool = False


class EditionCandidate(BaseModel):
    source: str
    book: BookMetadata
    reasons: list[str]
    cover_url: str | None = None
    record: MarcRecord | None = None


class AnnotatedMarcRecord(BaseModel):
    base_source: str
    record: MarcRecord
    book: BookMetadata
    provenance: list[FieldProvenance]
    alternatives: list[EditionCandidate] = Field(default_factory=list)
    cover_url: str | None = None
    cover_source: str | None = None
    original_title: str | None = None
    authorities: list[str] = Field(default_factory=list)
    validation: ValidationResult
    needs_review: bool
    review_reasons: list[str] = Field(default_factory=list)
    enrichment_sources: dict[str, str] = Field(default_factory=dict)
    is_partial: bool = False
    ai_suggested_fields: list[str] = Field(default_factory=list)
