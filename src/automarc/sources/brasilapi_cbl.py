"""BrasilAPI ISBN, incluindo registros da Câmara Brasileira do Livro."""

from automarc.marc.models import BookMetadata

from .base import HttpSource, SearchQuery, SourceHit, extent, valid_isbns, year_of


class BrasilAPI(HttpSource):
    name = "brasilapi_cbl"

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        if not query.isbn:
            return []
        response = await self.client.get(f"https://brasilapi.com.br/api/isbn/v1/{query.isbn}")
        if response.status_code == 404:
            return []
        response.raise_for_status()
        data = response.json()
        size = data.get("dimensions") or {}
        dimensions = None
        if isinstance(size, dict) and size.get("unit") == "CENTIMETER" and size.get("height"):
            dimensions = f"{size['height']} cm"
        book = BookMetadata(
            title=data["title"],
            subtitle=data.get("subtitle") or None,
            authors=data.get("authors") or [],
            isbns=valid_isbns([data.get("isbn") or query.isbn]),
            year=year_of(data.get("year")),
            publisher=data.get("publisher") or None,
            summary=data.get("synopsis") or None,
            subjects=data.get("subjects") or [],
            place=data.get("location") or None,
            extent=extent(data.get("page_count")),
            dimensions=dimensions,
        )
        return [SourceHit(source=self.name, book=book, cover_url=data.get("cover_url") or None)]
