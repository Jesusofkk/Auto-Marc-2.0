"""CRUD transacional. Datas em UTC com largura fixa para comparação no SQLite."""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import JsonValue, TypeAdapter

from automarc.config import Settings
from automarc.marc.models import Text

from .database import connect, initialize
from .models import Batch, CacheEntry, ItemStatus, QueueItem

_name = TypeAdapter(Text)
type Payload = dict[str, JsonValue]


def _encode(value: Payload) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _item(row: sqlite3.Row) -> QueueItem:
    data = dict(row)
    for key in ("query", "result"):
        if data[key] is not None:
            data[key] = json.loads(data[key])
    return QueueItem(**data)


class Repository:
    def __init__(self, path: Path | None = None, *, clock: Callable[[], datetime] | None = None):
        self.path = path or Settings().db_path
        self.clock = clock or (lambda: datetime.now(UTC))
        initialize(self.path)

    def _timestamp(self, offset: int = 0) -> str:
        now = self.clock().astimezone(UTC) + timedelta(seconds=offset)
        return now.isoformat(timespec="microseconds")

    def create_batch(self, name: str) -> Batch:
        with connect(self.path) as db:
            row = db.execute(
                "INSERT INTO batches(name,created_at) VALUES(?,?) RETURNING *",
                (_name.validate_python(name), self._timestamp()),
            ).fetchone()
            return Batch(**row)

    def get_batch(self, batch_id: int) -> Batch | None:
        with connect(self.path) as db:
            row = db.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
            return Batch(**row) if row else None

    def list_batches(self) -> list[Batch]:
        with connect(self.path) as db:
            return [Batch(**row) for row in db.execute("SELECT * FROM batches ORDER BY id")]

    def rename_batch(self, batch_id: int, name: str) -> Batch:
        with connect(self.path) as db:
            row = db.execute(
                "UPDATE batches SET name=? WHERE id=? RETURNING *",
                (_name.validate_python(name), batch_id),
            ).fetchone()
            if row is None:
                raise KeyError(batch_id)
            return Batch(**row)

    def delete_batch(self, batch_id: int) -> bool:
        with connect(self.path) as db:
            return bool(db.execute("DELETE FROM batches WHERE id=?", (batch_id,)).rowcount)

    def enqueue(self, batch_id: int, query: Payload) -> QueueItem:
        return self.enqueue_many(batch_id, [query])[0]

    def enqueue_many(self, batch_id: int, queries: list[Payload]) -> list[QueueItem]:
        now = self._timestamp()
        with connect(self.path) as db:
            items = []
            for query in queries:
                row = db.execute(
                    """INSERT INTO queue(batch_id,status,query,created_at,updated_at)
                       VALUES(?,?,?,?,?) RETURNING *""",
                    (batch_id, ItemStatus.PENDING, _encode(query), now, now),
                ).fetchone()
                items.append(_item(row))
            return items

    def mark_exported(self, items: list[QueueItem]) -> None:
        """Confirma o lote inteiro apenas se as versões serializadas ainda são atuais."""
        with connect(self.path) as db:
            for item in items:
                changed = db.execute(
                    """UPDATE queue SET status='exported', updated_at=?
                       WHERE id=? AND batch_id=? AND updated_at=?
                       AND status IN ('approved','exported')""",
                    (
                        self._timestamp(),
                        item.id,
                        item.batch_id,
                        item.updated_at.isoformat(timespec="microseconds"),
                    ),
                )
                if not changed.rowcount:
                    raise KeyError(item.id)

    def get_item(self, item_id: int) -> QueueItem | None:
        with connect(self.path) as db:
            row = db.execute("SELECT * FROM queue WHERE id=?", (item_id,)).fetchone()
            return _item(row) if row else None

    def list_items(self, batch_id: int, status: ItemStatus | None = None) -> list[QueueItem]:
        with connect(self.path) as db:
            rows = db.execute(
                "SELECT * FROM queue WHERE batch_id=? AND (? IS NULL OR status=?) ORDER BY id",
                (batch_id, status, status),
            )
            return [_item(row) for row in rows]

    def update_item(
        self,
        item_id: int,
        status: ItemStatus,
        *,
        result: Payload | None = None,
        error: str | None = None,
    ) -> QueueItem:
        with connect(self.path) as db:
            row = db.execute(
                """UPDATE queue SET status=?, result=COALESCE(?,result), error=?, updated_at=?
                   WHERE id=? RETURNING *""",
                (
                    ItemStatus(status),
                    _encode(result) if result is not None else None,
                    error,
                    self._timestamp(),
                    item_id,
                ),
            ).fetchone()
            if row is None:
                raise KeyError(item_id)
            return _item(row)

    def delete_item(self, item_id: int) -> bool:
        with connect(self.path) as db:
            return bool(db.execute("DELETE FROM queue WHERE id=?", (item_id,)).rowcount)

    def put_cache(self, source: str, key: str, payload: Payload, ttl: int) -> None:
        if ttl <= 0:
            self.delete_cache(source, key)
            return
        with connect(self.path) as db:
            db.execute(
                """INSERT INTO cache VALUES(?,?,?,?,?)
                   ON CONFLICT(source,key) DO UPDATE SET payload=excluded.payload,
                   created_at=excluded.created_at, expires_at=excluded.expires_at""",
                (source, key, _encode(payload), self._timestamp(), self._timestamp(ttl)),
            )

    def get_cache(self, source: str, key: str) -> CacheEntry | None:
        with connect(self.path) as db:
            row = db.execute(
                "SELECT * FROM cache WHERE source=? AND key=? AND expires_at>?",
                (source, key, self._timestamp()),
            ).fetchone()
            if row is None:
                return None
            data = dict(row)
            data["payload"] = json.loads(data["payload"])
            return CacheEntry(**data)

    def delete_cache(self, source: str, key: str) -> bool:
        with connect(self.path) as db:
            return bool(
                db.execute("DELETE FROM cache WHERE source=? AND key=?", (source, key)).rowcount
            )

    def purge_expired(self) -> int:
        with connect(self.path) as db:
            return db.execute(
                "DELETE FROM cache WHERE expires_at<=?", (self._timestamp(),)
            ).rowcount
