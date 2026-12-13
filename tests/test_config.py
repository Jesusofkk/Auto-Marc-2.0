import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from automarc.config import Settings, data_dir


def test_data_dir(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert data_dir() == Path(__file__).resolve().parents[1] / "src/automarc/data"
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert data_dir() == tmp_path / "data"
    packaged = tmp_path / "automarc/data"
    packaged.mkdir(parents=True)
    assert data_dir() == packaged
    assert not Settings().output_dir.is_relative_to(packaged)


def test_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    Path(".env").write_text("AUTOMARC_OUTPUT_DIR=Saída de livros", encoding="utf-8")
    monkeypatch.delenv("AUTOMARC_OUTPUT_DIR", raising=False)
    assert Settings().output_dir == Path("Saída de livros")
    monkeypatch.setenv("AUTOMARC_OUTPUT_DIR", str(tmp_path))
    assert Settings().output_dir == tmp_path
    monkeypatch.setenv("AUTOMARC_CUTTER_TABLE", "desconhecida")
    with pytest.raises(ValidationError):
        Settings()
