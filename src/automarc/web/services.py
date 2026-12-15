"""Fila do processo local, compartilhada entre HTTP e HTTPS."""

import asyncio
import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, UploadFile

from automarc.config import Settings
from automarc.db import Batch, ItemStatus, QueueItem, Repository
from automarc.marc.merger import merge_results
from automarc.marc.models import AnnotatedMarcRecord
from automarc.marc.validator import validate_record
from automarc.mobile.hub import Hub
from automarc.mobile.session import MobileSession
from automarc.sources import SearchQuery
from automarc.sources.orchestrator import search_sources
from automarc.vision import ImageDocumentKind, catalog_image
from automarc.vision.pipeline import Search

from .editing import change_standard
from .schemas import Event, Item

MAX_PHOTOS = 64 * 1024 * 1024


async def read_upload(file: UploadFile, limit: int) -> bytes:
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, "Arquivo ou lote acima do limite")
    if not content:
        raise HTTPException(422, "Arquivo vazio")
    return content


class Services:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        session: MobileSession,
        search: Search | None,
        shutdown: Callable[[], None] | None,
    ):
        self.settings = settings
        self.repo = repo
        self.session = session
        self.search = search
        self.shutdown = shutdown
        self.hub = Hub()
        self.slots = asyncio.Semaphore(3)
        self.jobs: dict[int, asyncio.Task] = {}
        self.photo_bytes = 0

    def batch(self, batch_id: int) -> Batch:
        batch = self.repo.get_batch(batch_id)
        if batch is None:
            raise HTTPException(404, "Lote inexistente")
        return batch

    def item(self, item_id: int) -> QueueItem:
        item = self.repo.get_item(item_id)
        if item is None:
            raise HTTPException(404, "Item inexistente")
        return item

    def editable(self, item_id: int) -> tuple[QueueItem, AnnotatedMarcRecord]:
        item = self.item(item_id)
        if item.result is None:
            raise HTTPException(409, "Item sem registro")
        return item, AnnotatedMarcRecord.model_validate(item.result)

    async def save(
        self, previous: QueueItem, result: AnnotatedMarcRecord, *, approved: bool = False
    ) -> Item:
        if self.repo.get_item(previous.id) != previous:
            raise HTTPException(409, "O item mudou durante a operação")
        result.validation = validate_record(result.record)
        status = ItemStatus.APPROVED if approved else ItemStatus.REVIEW
        if approved:
            if not result.validation.is_valid or "[Título não identificado]" in result.book.title:
                raise HTTPException(409, "Corrija os erros e o título provisório antes de aprovar")
            result.needs_review = False
            result.review_reasons.clear()
            for field in result.provenance:
                field.needs_review = False
        else:
            result.needs_review = True
        row = self.repo.update_item(previous.id, status, result=result.model_dump(mode="json"))
        await self.notify(row)
        return Item.model_validate(row, from_attributes=True)

    async def notify(self, row: QueueItem) -> None:
        await self.hub.broadcast(
            Event(
                type="item.pending" if row.status == ItemStatus.PENDING else "item.updated",
                batch_id=row.batch_id,
                item_id=row.id,
                status=row.status,
            )
        )

    async def submit(
        self,
        batch_id: int,
        inputs: list[SearchQuery | bytes],
        kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN,
    ) -> list[QueueItem]:
        self.batch(batch_id)
        size = sum(len(v) for v in inputs if isinstance(v, bytes))
        if self.photo_bytes + size > MAX_PHOTOS or len(self.jobs) + len(inputs) > 500:
            raise HTTPException(429, "Fila cheia, aguarde o processamento")
        queries = [
            v.model_dump(mode="json", exclude_none=True)
            if isinstance(v, SearchQuery)
            else {"kind": kind.value, "image": True}
            for v in inputs
        ]
        rows = self.repo.enqueue_many(batch_id, queries)
        for row, value in zip(rows, inputs, strict=True):
            task = asyncio.create_task(self._run(row, value, kind, self.settings))
            self.jobs[row.id] = task
            length = len(value) if isinstance(value, bytes) else 0
            self.photo_bytes += length
            task.add_done_callback(lambda t, i=row.id, n=length: self._finished(i, n, t))
        return rows

    def _finished(self, item_id: int, length: int, task: asyncio.Task) -> None:
        self.photo_bytes -= length
        if self.jobs.get(item_id) is task:
            self.jobs.pop(item_id)
        if not task.cancelled() and (error := task.exception()):
            logging.error("Falha na fila do item %d (%s)", item_id, type(error).__name__)

    async def _run(
        self,
        row: QueueItem,
        value: SearchQuery | bytes,
        kind: ImageDocumentKind,
        settings: Settings,
    ) -> None:
        try:
            await self.notify(row)
            async with self.slots:
                if isinstance(value, bytes):
                    vision = await catalog_image(value, settings, kind=kind, search=self.search)
                    result = vision.annotated
                    error = "Imagem sem dados identificáveis"
                else:
                    hits = (
                        await self.search(value)
                        if self.search
                        else await search_sources(value, settings)
                    )
                    result = merge_results(value, hits, settings)
                    error = "Sem resultados bibliográficos"
                if result is not None:
                    change_standard(result, settings.standard, settings)
                    await self.save(row, result)
                    return
        except Exception as exc:
            logging.exception("Falha na captura do item %d", row.id)
            if type(exc) is ValueError and str(exc):
                error = str(exc)
            else:
                error = f"Falha na captura ({type(exc).__name__})"
        if self.repo.get_item(row.id) == row:
            await self.notify(self.repo.update_item(row.id, ItemStatus.ERROR, error=error))

    def cancel(self, item_id: int) -> None:
        if job := self.jobs.get(item_id):
            job.cancel()

    async def close(self) -> None:
        active = list(self.jobs.items())
        for item_id, job in active:
            job.cancel()
            row = self.repo.get_item(item_id)
            if row and row.status == ItemStatus.PENDING:
                self.repo.update_item(item_id, ItemStatus.ERROR, error="Captura interrompida")
        await asyncio.gather(*(job for _, job in active), return_exceptions=True)
        self.session.revoke()
        await self.hub.close("mobile")
        await self.hub.close("desktop")


def services(request: Request) -> Services:
    return request.app.state.services


Service = Annotated[Services, Depends(services)]
