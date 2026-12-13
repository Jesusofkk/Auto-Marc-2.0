"""Da imagem à consulta da Fase 2 ou a um registro provisório para revisão."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime

from automarc.config import Settings
from automarc.marc.merger import merge_results
from automarc.marc.models import AnnotatedMarcRecord, BookMetadata
from automarc.sources import SearchQuery, SourceHit, SourceResult
from automarc.sources.orchestrator import search_sources

from .barcode import ImageInput, prepare_image, read_barcodes
from .models import ExtractedBookData, ImageDocumentKind, VisionAttempt, VisionPipelineResult
from .ocr_local import OCREngine, read_ocr
from .vlm_client import AIError, VLMClient

type Search = Callable[[SearchQuery], Awaitable[list[SourceResult]]]


async def extract_image(
    source: ImageInput,
    settings: Settings | None = None,
    *,
    kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN,
    vlm: VLMClient | None = None,
    ocr_engine: OCREngine | None = None,
) -> VisionPipelineResult:
    """Para no primeiro resultado pesquisável. Não consulta fontes bibliográficas."""
    settings = settings or Settings()
    image = await asyncio.to_thread(prepare_image, source, settings)
    result = VisionPipelineResult()
    for stage in ("barcode", "vlm", "ocr"):
        attempt = VisionAttempt(stage=stage, status="skipped")
        result.attempts.append(attempt)
        try:
            if stage == "barcode":
                numbers = await asyncio.to_thread(read_barcodes, image)
                data = ExtractedBookData(kind=kind, isbns=numbers)
            elif stage == "vlm":
                if not settings.vision_vlm_enabled or settings.ai_provider == "disabled":
                    continue
                data = await (vlm or VLMClient(settings)).extract(image)
            else:
                if not settings.vision_ocr_enabled:
                    continue
                data = await asyncio.to_thread(
                    read_ocr,
                    image,
                    engine=ocr_engine,
                    kind=kind,
                    min_confidence=settings.vision_ocr_min_confidence,
                )
            if query := data.to_query():
                attempt.status = "success"
                result.data = data
                result.query = query
                break
            attempt.status = "empty"
        except Exception as exc:
            # Isolar bibliotecas nativas e provedores sem expor dados da requisição.
            attempt.status = "error"
            attempt.error = str(exc) if isinstance(exc, AIError) else type(exc).__name__
    return result


def _partial_record(
    query: SearchQuery,
    data: ExtractedBookData,
    stage: str,
    settings: Settings,
    now: datetime | None,
) -> AnnotatedMarcRecord:
    values = data.model_dump(exclude={"kind"})
    values["title"] = data.title or "[Título não identificado]"
    source = f"vision:{stage}"
    hit = SourceHit(source=source, book=BookMetadata.model_validate(values))
    # Uma única fonte sintética reaproveita geração, proveniência e validação das Fases 1 e 2.
    annotated = merge_results(query, [SourceResult(source=source, hits=[hit])], settings, now=now)
    assert annotated is not None
    annotated.is_partial = True
    annotated.needs_review = True
    annotated.review_reasons.append("Registro parcial da imagem sem confirmação bibliográfica")
    if not data.title:
        annotated.review_reasons.append("Substituir o título provisório antes de aprovar")
    for field in annotated.provenance:
        if field.source == source:
            field.needs_review = True
            if field.tag == "245" and not data.title:
                field.source = "automarc"
                field.action = "generated"
            else:
                field.ai_generated = stage == "vlm"
    return annotated


async def catalog_image(
    source: ImageInput,
    settings: Settings | None = None,
    *,
    kind: ImageDocumentKind = ImageDocumentKind.UNKNOWN,
    vlm: VLMClient | None = None,
    ocr_engine: OCREngine | None = None,
    search: Search | None = None,
    now: datetime | None = None,
) -> VisionPipelineResult:
    """Aceita Orchestrator.search ou usa as fontes e o cache padrão."""
    settings = settings or Settings()
    result = await extract_image(source, settings, kind=kind, vlm=vlm, ocr_engine=ocr_engine)
    query, data = result.query, result.data
    if query is None or data is None:
        return result
    try:
        result.source_results = (
            await search(query) if search is not None else await search_sources(query, settings)
        )
    except Exception as exc:
        result.source_results = [SourceResult(source="search", error=type(exc).__name__)]
    result.annotated = merge_results(query, result.source_results, settings, now=now)
    if result.annotated is None:
        result.annotated = _partial_record(query, data, result.attempts[-1].stage, settings, now)
    return result
