"""Contratos públicos da Fase 4A."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from automarc.config import CutterTable, Encoding, Profile, Standard
from automarc.db import ItemStatus, QueueItem
from automarc.marc.isbn import to_isbn13
from automarc.marc.models import AnnotatedMarcRecord, MarcRecord, Text
from automarc.vision import ImageDocumentKind


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BatchName(Input):
    name: Text


class BatchRef(Input):
    batch_id: int = Field(gt=0)


class ISBN(Input):
    isbn: Text

    @field_validator("isbn")
    @classmethod
    def canonical(cls, value: str) -> str:
        return to_isbn13(value)


class Item(QueueItem):
    result: AnnotatedMarcRecord | None


class Edition(Input):
    index: int = Field(ge=0)


class Suggestions(Input):
    tags: list[Literal["082", "650", "520"]] = ["082", "650", "520"]


class Conversion(Input):
    standard: Standard


class Cutter(Input):
    table: CutterTable | None = None
    call_number: Text | None = None


class Approval(Input):
    confirm_review: bool = False


class MarcEdit(Input):
    record: MarcRecord

    @field_validator("record", mode="before")
    @classmethod
    def check_shape(cls, value):
        return MarcJSON.model_validate(value).model_dump()


type Code = Annotated[str, Field(pattern="^[a-z0-9]$")]
type Indicator = Annotated[str, Field(pattern="^[ 0-9a-z]$")]


class DataField(Input):
    ind1: Indicator
    ind2: Indicator
    subfields: list[Annotated[dict[Code, str], Field(min_length=1, max_length=1)]]


class MarcJSON(Input):
    leader: str = Field(min_length=24, max_length=24)
    fields: list[
        Annotated[
            dict[Annotated[str, Field(pattern="^[0-9]{3}$")], str | DataField],
            Field(min_length=1, max_length=1),
        ]
    ]

    @model_validator(mode="after")
    def field_types(self) -> Self:
        for field in self.fields:
            tag, value = next(iter(field.items()))
            if tag == "000" or tag.startswith("00") != isinstance(value, str):
                raise ValueError("Tipo incompatível com a etiqueta MARC")
        return self


class Export(Input):
    format: Literal["mrc", "mrk", "xml"] = "mrc"
    profile: Profile | None = None
    encoding: Encoding | None = None
    koha_branch: Text | None = None
    koha_item_type: Text | None = None
    item_ids: list[int] | None = Field(default=None, min_length=1)


class Pairing(BaseModel):
    batch_id: int
    token: str
    expires_at: datetime
    http_url: str
    https_url: str
    http_qr_svg: str
    https_qr_svg: str


class Receipt(BaseModel):
    item_id: int
    status: ItemStatus


class Command(Input):
    type: Literal["ping", "capture.request"]
    kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN


class Event(BaseModel):
    type: Literal[
        "connected",
        "pong",
        "error",
        "mobile.connected",
        "mobile.disconnected",
        "capture.request",
        "capture.accepted",
        "batch.created",
        "batch.updated",
        "batch.deleted",
        "item.pending",
        "item.updated",
        "item.deleted",
        "export.ready",
        "settings.updated",
    ]
    batch_id: int | None = None
    item_id: int | None = None
    status: ItemStatus | None = None
    kind: ImageDocumentKind | None = None
    count: int | None = None
    message: str | None = None
