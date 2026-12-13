"""Uma conexão por operação para uso também em threads do asyncio."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

_MIGRATIONS = (
    (
        """CREATE TABLE batches (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL)""",
        """CREATE TABLE queue (
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
            status TEXT NOT NULL
                CHECK(status IN ('pending','review','approved','error','exported')),
            query TEXT NOT NULL, result TEXT, error TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
        "CREATE INDEX queue_batch ON queue(batch_id, id)",
        """CREATE TABLE cache (
            source TEXT NOT NULL, key TEXT NOT NULL, payload TEXT NOT NULL,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
            PRIMARY KEY(source, key))""",
        "CREATE INDEX cache_expiration ON cache(expires_at)",
    ),
)


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=3)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        yield db


def initialize(path: Path) -> None:
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(_MIGRATIONS):
            raise ValueError("Banco criado por uma versão mais recente do AutoMARC")
        for index in range(version, len(_MIGRATIONS)):
            for statement in _MIGRATIONS[index]:
                db.execute(statement)
            db.execute(f"PRAGMA user_version={index + 1}")
