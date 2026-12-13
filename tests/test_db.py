import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from automarc.config import Settings
from automarc.db import ItemStatus, Repository
from automarc.db.database import connect


def test_database(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOMARC_APP_DATA_DIR", str(tmp_path / "revisão"))
    monkeypatch.delenv("AUTOMARC_DB_PATH", raising=False)
    path = Settings(_env_file=None).db_path
    assert path.parent == tmp_path / "revisão"
    repo = Repository(path)
    with connect(path) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        repo.enqueue(123, {})
    batch = repo.create_batch("  Lote 1 ")
    assert batch.name == "Lote 1"
    renamed = repo.rename_batch(batch.id, "História")
    assert repo.list_batches() == [renamed]
    item = repo.enqueue(batch.id, {"title": "Ópera"})
    second = repo.enqueue(batch.id, {})
    result = {"record": {"fields": ["ação", 1]}}
    repo.update_item(item.id, ItemStatus.REVIEW, result=result)
    saved = repo.update_item(item.id, ItemStatus.APPROVED)
    assert saved.result == result
    repo = Repository(path)
    assert repo.get_item(item.id) == saved
    assert repo.list_items(batch.id) == [saved, second]
    assert repo.list_items(batch.id, ItemStatus.PENDING) == [second]
    assert repo.delete_item(second.id)
    with pytest.raises(KeyError):
        repo.update_item(second.id, ItemStatus.ERROR)
    assert repo.delete_batch(batch.id)
    assert repo.get_batch(batch.id) is repo.get_item(item.id) is None


def test_future_schema(tmp_path):
    path = tmp_path / "db"
    with connect(path) as db:
        db.execute("PRAGMA user_version=100")
    with pytest.raises(ValueError, match="recente"):
        Repository(path)


def test_cache(tmp_path):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    repo = Repository(tmp_path / "db", clock=lambda: now)
    repo.put_cache("a", "k", {}, 2)
    repo.put_cache("b", "k", {}, 10)
    repo.put_cache("a", "k", {"t": "Á"}, 5)
    now += timedelta(seconds=4)
    assert repo.get_cache("a", "k").payload == {"t": "Á"}
    now += timedelta(seconds=1)
    assert repo.get_cache("a", "k") is None
    assert repo.purge_expired() == 1
    assert repo.get_cache("b", "k").payload == {}
    repo.put_cache("b", "k", {}, 0)
    assert repo.get_cache("b", "k") is None
