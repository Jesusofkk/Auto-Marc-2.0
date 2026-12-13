from fastapi import APIRouter, HTTPException

from automarc.config_store import SettingsPatch, public_settings, save_settings

from .schemas import Event
from .services import Service

router = APIRouter(prefix="/api", tags=["Sistema"])


@router.get("/health")
async def health(s: Service) -> dict:
    return {
        "status": "ok",
        "mobile_enabled": s.settings.mobile_enabled,
        "http_port": s.settings.http_port,
        "https_port": s.settings.https_port,
    }


@router.get("/settings")
async def settings(s: Service) -> SettingsPatch:
    return public_settings(s.settings)


@router.patch("/settings")
async def update_settings(patch: SettingsPatch, s: Service) -> SettingsPatch:
    s.settings = save_settings(s.settings, patch)
    await s.hub.broadcast(Event(type="settings.updated"))
    return public_settings(s.settings)


@router.post("/cache/purge")
async def purge(s: Service) -> dict[str, int]:
    return {"deleted": s.repo.purge_expired()}


@router.post("/system/shutdown", status_code=202)
async def shutdown(s: Service) -> dict[str, bool]:
    if s.shutdown is None:
        raise HTTPException(409, "Encerramento indisponível neste servidor")
    s.shutdown()
    return {"stopping": True}
