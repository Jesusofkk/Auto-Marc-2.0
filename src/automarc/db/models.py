"""Contratos da fila de revisão e do cache."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, JsonValue

from automarc.marc.models import Text


class ItemStatus(StrEnum):
    PENDING = "pending"
    REVIEW = "review"
    APPROVED = "approved"
    ERROR = "error"
    EXPORTED = "exported"


class Batch(BaseModel):
    id: int
    name: Text
    created_at: datetime


class QueueItem(BaseModel):
    id: int
    batch_id: int
    status: ItemStatus
    query: dict[str, JsonValue]
    result: dict[str, JsonValue] | None
    error: str | None
    created_at: datetime
    updated_at: datetime


class CacheEntry(BaseModel):
    source: str
    key: str
    payload: dict[str, JsonValue]
    created_at: datetime
    expires_at: datetime
