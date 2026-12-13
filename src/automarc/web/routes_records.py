from fastapi import APIRouter, HTTPException

from automarc.marc.ai_assist import suggest_missing_fields
from automarc.marc.models import BookMetadata
from automarc.vision.vlm_client import AIError

from .editing import apply_cutter, change_standard, edit_form, edit_marc, select_edition
from .schemas import Approval, Conversion, Cutter, Edition, Event, Item, MarcEdit, Suggestions
from .services import Service

router = APIRouter(prefix="/api/items", tags=["Revisão"])


@router.get("/{item_id}", response_model=Item)
async def detail(item_id: int, s: Service):
    return s.item(item_id)


@router.delete("/{item_id}", status_code=204)
async def remove(item_id: int, s: Service) -> None:
    row = s.item(item_id)
    s.cancel(item_id)
    s.repo.delete_item(item_id)
    await s.hub.broadcast(Event(type="item.deleted", batch_id=row.batch_id, item_id=item_id))


@router.put("/{item_id}/form")
async def form(item_id: int, body: BookMetadata, s: Service) -> Item:
    row, result = s.editable(item_id)
    edit_form(result, body, s.settings)
    return await s.save(row, result)


@router.put("/{item_id}/marc")
async def marc(item_id: int, body: MarcEdit, s: Service) -> Item:
    row, result = s.editable(item_id)
    edit_marc(result, body.record)
    return await s.save(row, result)


@router.post("/{item_id}/edition")
async def edition(item_id: int, body: Edition, s: Service) -> Item:
    row, result = s.editable(item_id)
    return await s.save(row, select_edition(result, body.index, s.settings))


@router.post("/{item_id}/ai")
async def ai(item_id: int, body: Suggestions, s: Service) -> Item:
    row, result = s.editable(item_id)
    try:
        updated = await suggest_missing_fields(result, s.settings, tags=body.tags)
    except AIError as exc:
        raise HTTPException(502, str(exc)) from exc
    if updated.model_dump(mode="json") == row.result:
        return Item.model_validate(s.item(item_id), from_attributes=True)
    return await s.save(row, updated)


@router.post("/{item_id}/cutter")
async def cutter(item_id: int, body: Cutter, s: Service) -> Item:
    row, result = s.editable(item_id)
    apply_cutter(result, body, s.settings)
    return await s.save(row, result)


@router.post("/{item_id}/standard")
async def standard(item_id: int, body: Conversion, s: Service) -> Item:
    row, result = s.editable(item_id)
    change_standard(result, body.standard, s.settings)
    return await s.save(row, result)


@router.post("/{item_id}/approve")
async def approve(item_id: int, body: Approval, s: Service) -> Item:
    row, result = s.editable(item_id)
    if result.needs_review and not body.confirm_review:
        raise HTTPException(409, "Confirme a revisão do registro")
    return await s.save(row, result, approved=True)
