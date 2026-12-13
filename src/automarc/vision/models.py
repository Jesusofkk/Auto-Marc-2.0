"""Uma leitura pode identificar a edição mesmo sem um título legível."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from automarc.marc.isbn import to_isbn13
from automarc.marc.models import AnnotatedMarcRecord, Text
from automarc.sources import SearchQuery, SourceResult
from automarc.sources.base import valid_isbns


class ImageDocumentKind(StrEnum):
    UNKNOWN = "unknown"
    COVER = "cover"
    BACK_COVER = "back_cover"
    CIP = "cip"


class ExtractedBookData(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN
    isbns: list[str] = Field(default_factory=list)
    title: Text | None = None
    subtitle: Text | None = None
    authors: list[Text] = Field(default_factory=list)
    responsibility: Text | None = None
    edition: Text | None = None
    place: Text | None = None
    publisher: Text | None = None
    year: int | None = Field(default=None, ge=1, le=9999)
    extent: Text | None = None
    dimensions: Text | None = None
    illustrations: Text | None = None
    language: str | None = Field(default=None, pattern="^[a-z]{3}$")
    subjects: list[Text] = Field(default_factory=list)
    ddc: Text | None = None
    udc: Text | None = None

    @field_validator("isbns")
    @classmethod
    def canonical_isbns(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(to_isbn13(s) for s in valid_isbns(values)))

    def to_query(self) -> SearchQuery | None:
        if not (self.isbns or self.title or self.authors):
            return None
        return SearchQuery(
            isbn=self.isbns[0] if self.isbns else None,
            title=self.title,
            author=self.authors[0] if self.authors else None,
            year=self.year,
            edition=self.edition,
            publisher=self.publisher,
        )


class VisionAttempt(BaseModel):
    stage: Literal["barcode", "vlm", "ocr"]
    status: Literal["success", "empty", "skipped", "error"]
    error: str | None = None


class VisionPipelineResult(BaseModel):
    data: ExtractedBookData | None = None
    attempts: list[VisionAttempt] = Field(default_factory=list)
    query: SearchQuery | None = None
    source_results: list[SourceResult] = Field(default_factory=list)
    annotated: AnnotatedMarcRecord | None = None
