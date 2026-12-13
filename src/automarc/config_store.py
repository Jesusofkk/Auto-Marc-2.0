"""Preferências locais. A chave digitada na UI vale somente nesta sessão."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import ConfigDict, create_model

from .config import Settings

EDITABLE = (
    "language",
    "country",
    "agency",
    "cutter_table",
    "standard",
    "export_profile",
    "pergamum_encoding",
    "koha_branch",
    "koha_item_type",
    "cache_ttl",
    "ai_provider",
    "ai_model",
    "ai_api_key",
    "ai_timeout",
    "vision_ocr_enabled",
    "vision_vlm_enabled",
    "vision_ocr_min_confidence",
)
# Compartilha tipos, restrições e padrões com o .env. Só aplica campos presentes.
SettingsPatch = create_model(
    "SettingsPatch",
    __config__=ConfigDict(extra="forbid"),
    **{
        key: (Settings.model_fields[key].rebuild_annotation(), Settings.model_fields[key].default)
        for key in EDITABLE
    },
)
MASK = "**********"


def public_settings(settings: Settings) -> dict:
    return settings.model_dump(mode="json", include=set(EDITABLE))


def _merge(settings: Settings, patch: SettingsPatch) -> Settings:
    values = patch.model_dump(exclude_unset=True)
    if (key := values.get("ai_api_key")) and key.get_secret_value() == MASK:
        del values["ai_api_key"]
    if values.get("ai_provider", settings.ai_provider) != settings.ai_provider:
        values.setdefault("ai_api_key", None)
        values["ai_base_url"] = None
    return Settings(**(settings.model_dump() | values))


def load_settings(base: Settings | None = None) -> Settings:
    base = base or Settings()
    if not base.settings_path.exists():
        return base
    patch = SettingsPatch.model_validate_json(base.settings_path.read_bytes())
    patch.model_fields_set.discard("ai_api_key")
    return _merge(base, patch)


def save_settings(settings: Settings, patch: SettingsPatch) -> Settings:
    updated = _merge(settings, patch)
    path = updated.settings_path
    path.parent.mkdir(parents=True, exist_ok=True)
    data = public_settings(updated)
    data.pop("ai_api_key")
    stream = NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return updated
