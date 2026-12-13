"""Consultas concorrentes, com isolamento de falhas e cache por alvo e consulta."""

import asyncio
import hashlib
import logging
import sqlite3
from collections.abc import Iterable

import httpx

from automarc.config import Settings
from automarc.db import Repository

from .base import SearchQuery, SourceConnector, SourceResult
from .bn_brasil import BNBrasil
from .br_universities import Z3950Target
from .brasilapi_cbl import BrasilAPI
from .google_books import GoogleBooks
from .openlibrary import OpenLibrary
from .sru_client import BNF, DNB, HARVARD, LOC, SRUClient, bn_portugal
from .wikidata import Wikidata

_logger = logging.getLogger(__name__)


def default_sources(
    client: httpx.AsyncClient,
    *,
    bn: BNBrasil | None = None,
    settings: Settings | None = None,
    wikidata: bool = False,
    google_key: str | None = None,
) -> list[SourceConnector]:
    settings = settings or Settings()
    if bn is None:
        host, database = settings.bn_brasil_z3950_host, settings.bn_brasil_z3950_database
        primary = None
        if host and database:
            primary = Z3950Target(
                "bn_brasil", host, database, settings.bn_brasil_z3950_port
            ).connector(settings)
        bn = BNBrasil(
            client,
            primary,
            opac_url=settings.bn_brasil_opac_url,
            parameter=settings.bn_brasil_opac_parameter,
        )
    sources: list[SourceConnector] = [
        bn,
        *(SRUClient(client, p) for p in (LOC, HARVARD, DNB, BNF)),
        BrasilAPI(client),
        OpenLibrary(client),
        GoogleBooks(client, api_key=google_key),
    ]
    if settings.bn_portugal_sru_url:
        profile = bn_portugal(settings.bn_portugal_sru_url, schema=settings.bn_portugal_sru_schema)
        sources.append(SRUClient(client, profile))
    if wikidata:
        sources.append(Wikidata(client))
    return sources


def _key(source: SourceConnector, query: SearchQuery) -> str:
    target = getattr(source, "cache_namespace", "")
    data = f"v1|{target}|{query.model_dump_json()}"
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


class Orchestrator:
    def __init__(
        self,
        sources: Iterable[SourceConnector],
        repository: Repository | None = None,
        settings: Settings | None = None,
    ):
        self.sources = list(sources)
        names = [s.name for s in self.sources]
        if len(set(names)) != len(names):
            raise ValueError("Cada fonte precisa de um nome único")
        self.repository = repository
        self.settings = settings or Settings()

    async def search(self, query: SearchQuery) -> list[SourceResult]:
        """Ordem de configuração, independente da latência das fontes."""
        return await asyncio.gather(*(self._one(source, query) for source in self.sources))

    async def _one(self, source: SourceConnector, query: SearchQuery) -> SourceResult:
        key = _key(source, query)
        cache = self.repository if self.settings.cache_ttl else None
        if cache is not None:
            try:
                entry = await asyncio.to_thread(cache.get_cache, source.name, key)
                if entry:
                    saved = SourceResult.model_validate(entry.payload)
                    if saved.source == source.name and not saved.error:
                        return saved.model_copy(update={"cached": True})
            except (sqlite3.Error, OSError, ValueError):
                _logger.warning("Cache indisponível ou inválido para %s", source.name)

        try:
            async with asyncio.timeout(self.settings.source_timeout):
                result = await source.search(query)
        except (TimeoutError, httpx.TimeoutException):
            return SourceResult(source=source.name, error="Tempo limite excedido")
        except httpx.HTTPStatusError as exc:
            return SourceResult(source=source.name, error=f"HTTP {exc.response.status_code}")
        except Exception as exc:
            # Não expor URL com chave da API nem comprometer as demais fontes.
            reason = str(exc) if type(exc) is ValueError else type(exc).__name__
            return SourceResult(source=source.name, error=reason[:300])

        if cache is not None and not result.error:
            try:
                await asyncio.to_thread(
                    cache.put_cache,
                    source.name,
                    key,
                    result.model_dump(mode="json"),
                    self.settings.cache_ttl,
                )
            except (sqlite3.Error, OSError, ValueError, OverflowError):
                _logger.warning("Não foi possível gravar o cache de %s", source.name)
        return result


async def search_sources(
    query: SearchQuery, settings: Settings | None = None, *, wikidata: bool = False
) -> list[SourceResult]:
    """Atalho com cliente compartilhado e cache persistente para a configuração padrão."""
    settings = settings or Settings()
    repository = None
    if settings.cache_ttl:
        try:
            repository = await asyncio.to_thread(Repository, settings.db_path)
        except (sqlite3.Error, OSError, ValueError):
            _logger.warning("Consulta sem cache, banco indisponível")
    async with httpx.AsyncClient(
        timeout=settings.http_timeout, headers={"User-Agent": "AutoMARC/2.0"}
    ) as client:
        return await Orchestrator(
            default_sources(client, settings=settings, wikidata=wikidata), repository, settings
        ).search(query)
