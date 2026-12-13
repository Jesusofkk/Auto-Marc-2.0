"""Biblioteca Nacional do Brasil, com alternativa HTTP para catálogos públicos."""

import asyncio
import json

import httpx
from lxml import html

from automarc.marc.models import BookMetadata

from .base import HttpSource, SearchQuery, SourceConnector, SourceHit, valid_isbns, year_of
from .sru_client import parse_marcxml


def _names(value: object) -> list[str]:
    names = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            item = item.get("name")
        if isinstance(item, str) and item.strip():
            names.append(item)
    return names


def _books(data: dict | list):
    for item in data if isinstance(data, list) else [data]:
        if not isinstance(item, dict):
            continue
        if item.get("@type") == "Book" and item.get("name"):
            yield item
        for key in ("@graph", "itemListElement", "item"):
            if key in item:
                yield from _books(item[key])


class BNBrasil(HttpSource):
    name = "bn_brasil"

    def __init__(
        self,
        client: httpx.AsyncClient,
        z3950: SourceConnector | None = None,
        *,
        opac_url: str = "https://acervo.bn.gov.br/sophia_web/busca",
        parameter: str = "termo",
    ):
        super().__init__(client)
        self.z3950 = z3950
        self.opac_url = opac_url
        self.parameter = parameter
        self.cache_namespace = f"{getattr(z3950, 'cache_namespace', '')}|{opac_url}|{parameter}"

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        if self.z3950:
            try:
                result = await self.z3950.search(query)
                if result.hits:
                    return [h.model_copy(update={"source": self.name}) for h in result.hits]
            except (OSError, asyncio.IncompleteReadError, ValueError):
                pass
        term = query.isbn or " ".join(s for s in (query.title, query.author) if s)
        response = await self.client.get(self.opac_url, params={self.parameter: term})
        response.raise_for_status()
        if "html" not in response.headers.get("content-type", "") and not (
            response.content.lstrip().lower().startswith((b"<!doctype html", b"<html"))
        ):
            return parse_marcxml(response.content, self.name)
        page = html.fromstring(response.text)
        hits = []
        for script in page.xpath('//script[@type="application/ld+json"]/text()'):
            try:
                data = json.loads(script)
            except json.JSONDecodeError:
                continue
            for item in _books(data):
                pub = _names(item.get("publisher"))
                hits.append(
                    SourceHit(
                        source=self.name,
                        book=BookMetadata(
                            title=item["name"],
                            authors=_names(item.get("author")),
                            publisher=pub[0] if pub else None,
                            year=year_of(item.get("datePublished")),
                            isbns=valid_isbns(_names(item.get("isbn"))),
                            edition=item.get("bookEdition"),
                        ),
                    )
                )
        if not hits:
            raise ValueError("OPAC sem dados bibliográficos estruturados")
        return hits
