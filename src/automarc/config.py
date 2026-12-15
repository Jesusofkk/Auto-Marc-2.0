"""Recursos somente para leitura e configurações AUTOMARC_*."""

import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

type CutterTable = Literal["pha", "cutter_sanborn"]
type Standard = Literal["rda", "aacr2"]
type Profile = Literal["neutral", "koha", "biblivre", "pergamum", "sophia"]
type Encoding = Literal["utf-8", "marc-8", "latin-1"]
type UIMode = Literal["desktop", "browser", "headless"]


def data_dir() -> Path:
    """No PyInstaller incluir os JSONs em automarc/data (--collect-data automarc)."""
    root = getattr(sys, "_MEIPASS", None)
    if root is None:
        return Path(__file__).resolve().parent / "data"
    root = Path(root)
    packaged = root / "automarc" / "data"
    return packaged if packaged.is_dir() else root / "data"


def app_data_dir() -> Path:
    """Dados mutáveis do usuário, independentes de _MEIPASS e da pasta de exportação."""
    if getattr(sys, "frozen", False):
        folder = Path(sys.executable).parent
        if (folder / "portable.flag").is_file():
            return folder / "data"
    local = os.environ.get("LOCALAPPDATA")
    return (Path(local) if local else Path.home() / ".local" / "share") / "AutoMARC"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AUTOMARC_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    output_dir: Path = Field(default_factory=lambda: Path.home() / "AutoMARC")
    cutter_table: CutterTable = "pha"
    language: str = Field(default="por", pattern="^[a-z]{3}$")
    country: str = Field(default="bl", pattern="^[a-z]{2,3}$")
    agency: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]+$")
    app_data_dir: Path = Field(default_factory=app_data_dir)
    db_path: Path = Field(default_factory=lambda data: data["app_data_dir"] / "automarc.sqlite3")
    http_timeout: float = Field(default=6, gt=0, allow_inf_nan=False)
    z3950_timeout: float = Field(default=5, gt=0, allow_inf_nan=False)
    source_timeout: float = Field(default=12, gt=0, allow_inf_nan=False)
    cache_ttl: int = Field(default=86400, ge=0)  # segundos, 0 desativa
    bn_brasil_z3950_host: str | None = None
    bn_brasil_z3950_port: int = Field(default=210, ge=1, le=65535)
    bn_brasil_z3950_database: str | None = None
    bn_brasil_opac_url: str = "https://acervo.bn.gov.br/sophia_web/busca"
    bn_brasil_opac_parameter: str = "termo"
    bn_portugal_sru_url: str | None = None
    bn_portugal_sru_schema: str = "unimarcXchange"

    ai_provider: Literal["disabled", "gemini", "openai", "ollama"] = "disabled"
    ai_base_url: str | None = None
    ai_api_key: SecretStr | None = None
    ai_model: str | None = None
    ai_timeout: float = Field(default=30, gt=0, allow_inf_nan=False)
    vision_vlm_enabled: bool = False
    vision_ocr_enabled: bool = True
    vision_max_bytes: int = Field(default=30 * 1024 * 1024, gt=0)
    vision_max_pixels: int = Field(default=120_000_000, gt=0)
    vision_max_side: int = Field(default=2400, gt=0)
    vision_ocr_min_confidence: float = Field(default=0.5, ge=0, le=1)

    http_port: int = Field(8000, ge=1, le=65535)
    https_port: int = Field(8443, ge=1, le=65535)
    ui_mode: UIMode = "desktop"
    open_browser: bool = True
    mobile_enabled: bool = True
    mobile_lan_ip: str | None = None
    mobile_token_ttl: int = Field(900, ge=1, le=86400)
    standard: Standard = "rda"
    export_profile: Profile = "neutral"
    pergamum_encoding: Encoding = "utf-8"
    koha_branch: str | None = None
    koha_item_type: str | None = None

    @property
    def settings_path(self) -> Path:
        return self.app_data_dir / "settings.json"
