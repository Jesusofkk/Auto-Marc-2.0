import csv
from io import StringIO
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, UploadFile

from automarc.db import Batch, ItemStatus, QueueItem
from automarc.sources import SearchQuery
from automarc.vision import ImageDocumentKind

from .schemas import ISBN, BatchName, Event, Item
from .services import MAX_PHOTOS, Service, read_upload

router = APIRouter(prefix="/api/batches", tags=["Lotes e captura"])
type Kind = Annotated[ImageDocumentKind, Form()]


@router.get("")
async def batches(s: Service) -> list[Batch]:
    return s.repo.list_batches()


@router.post("", status_code=201)
async def create(body: BatchName, s: Service) -> Batch:
    batch = s.repo.create_batch(body.name)
    await s.hub.broadcast(Event(type="batch.created", batch_id=batch.id))
    return batch


@router.get("/{batch_id}")
async def get_batch(batch_id: int, s: Service) -> Batch:
    return s.batch(batch_id)


@router.patch("/{batch_id}")
async def rename(batch_id: int, body: BatchName, s: Service) -> Batch:
    s.batch(batch_id)
    batch = s.repo.rename_batch(batch_id, body.name)
    await s.hub.broadcast(Event(type="batch.updated", batch_id=batch_id))
    return batch


@router.delete("/{batch_id}", status_code=204)
async def delete(batch_id: int, s: Service) -> None:
    s.batch(batch_id)
    for row in s.repo.list_items(batch_id, ItemStatus.PENDING):
        s.cancel(row.id)
    s.repo.delete_batch(batch_id)
    if s.session.batch_id == batch_id:
        s.session.revoke()
        await s.hub.close("mobile", 4001)
    await s.hub.broadcast(Event(type="batch.deleted", batch_id=batch_id))


@router.get("/{batch_id}/items", response_model=list[Item])
async def items(batch_id: int, s: Service, status: ItemStatus | None = None):
    s.batch(batch_id)
    return s.repo.list_items(batch_id, status)


@router.post("/{batch_id}/isbn", status_code=202)
async def isbn(batch_id: int, body: ISBN, s: Service) -> QueueItem:
    return (await s.submit(batch_id, [SearchQuery(isbn=body.isbn)]))[0]


@router.post("/{batch_id}/text", status_code=202)
async def text(batch_id: int, body: SearchQuery, s: Service) -> QueueItem:
    return (await s.submit(batch_id, [body]))[0]


@router.post("/{batch_id}/image", status_code=202)
async def image(
    batch_id: int, file: UploadFile, s: Service, kind: Kind = ImageDocumentKind.UNKNOWN
) -> QueueItem:
    data = await read_upload(file, s.settings.vision_max_bytes)
    return (await s.submit(batch_id, [data], kind))[0]


@router.post("/{batch_id}/photos", status_code=202)
async def photos(
    batch_id: int, files: list[UploadFile], s: Service, kind: Kind = ImageDocumentKind.UNKNOWN
) -> list[QueueItem]:
    if not 1 <= len(files) <= 20:
        raise HTTPException(422, "Envie de 1 a 20 fotos")
    data = []
    remaining = MAX_PHOTOS
    for file in files:
        content = await read_upload(file, min(s.settings.vision_max_bytes, remaining))
        data.append(content)
        remaining -= len(content)
    return await s.submit(batch_id, data, kind)


@router.post("/{batch_id}/csv", status_code=202)
async def csv_import(batch_id: int, file: UploadFile, s: Service) -> list[QueueItem]:
    content = await read_upload(file, 1024 * 1024)
    queries = []
    try:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(
            StringIO(text), delimiter=";" if ";" in text.partition("\n")[0] else ",", strict=True
        )
        names = reader.fieldnames or []
        if len(names) != len(set(names)) or set(names) - set(SearchQuery.model_fields):
            raise HTTPException(422, "Cabeçalho CSV inválido")
        for row in reader:
            if None in row or len(queries) >= 200:
                raise HTTPException(422, "Coluna excedente ou mais de 200 linhas")
            queries.append(SearchQuery.model_validate({k: v for k, v in row.items() if v}))
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, f"CSV inválido perto da linha {len(queries) + 2}") from exc
    if not queries:
        raise HTTPException(422, "CSV sem consultas")
    return await s.submit(batch_id, queries)
