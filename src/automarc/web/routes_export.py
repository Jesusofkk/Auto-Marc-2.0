import asyncio

from fastapi import APIRouter, HTTPException, Response

from automarc.db import ItemStatus
from automarc.marc.models import AnnotatedMarcRecord
from automarc.marc.profiles import serialize_profile

from .schemas import Event, Export
from .services import Service

router = APIRouter(tags=["Exportação"])
_MEDIA = {"mrc": "application/marc", "xml": "application/marcxml+xml", "mrk": "text/plain"}


@router.post("/api/batches/{batch_id}/export", response_class=Response)
async def export(batch_id: int, body: Export, s: Service) -> Response:
    s.batch(batch_id)
    settings = s.settings
    profile = body.profile or settings.export_profile
    encoding = body.encoding or (
        settings.pergamum_encoding if profile == "pergamum" and body.format == "mrc" else "utf-8"
    )
    ids = set(body.item_ids or [])
    rows = [
        row
        for row in s.repo.list_items(batch_id)
        if row.status in (ItemStatus.APPROVED, ItemStatus.EXPORTED)
        and row.result
        and (not ids or row.id in ids)
    ]
    if not rows or ids and len(ids) != len(rows):
        raise HTTPException(409, "Selecione itens aprovados deste lote")

    def render() -> bytes:
        records = [AnnotatedMarcRecord.model_validate(r.result) for r in rows]
        if any(r.needs_review for r in records):
            raise HTTPException(409, "Há revisões pendentes")
        return serialize_profile(
            (r.record for r in records),
            "." + body.format,
            profile,
            encoding=encoding,
            branch=body.koha_branch or settings.koha_branch,
            item_type=body.koha_item_type or settings.koha_item_type,
        )

    content = await asyncio.to_thread(render)
    try:
        s.repo.mark_exported(rows)
    except KeyError as exc:
        raise HTTPException(409, "Lote alterado durante a exportação") from exc
    await s.hub.broadcast(Event(type="export.ready", batch_id=batch_id, count=len(rows)))
    filename = f"automarc-{batch_id}-{profile}.{body.format}"
    return Response(
        content,
        media_type=_MEDIA[body.format],
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Record-Count": str(len(rows)),
        },
    )
