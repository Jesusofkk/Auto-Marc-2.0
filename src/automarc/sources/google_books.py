"""Google Books Volumes."""

import httpx

from automarc.marc.models import BookMetadata

from .base import HttpSource, SearchQuery, SourceHit, extent, language_code, valid_isbns, year_of


class GoogleBooks(HttpSource):
    name = "google_books"

    def __init__(self, client: httpx.AsyncClient, *, api_key: str | None = None):
        super().__init__(client)
        self.api_key = api_key

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        terms = []
        if query.isbn:
            terms.append(f"isbn:{query.isbn}")
        else:
            for key, value in (("intitle", query.title), ("inauthor", query.author)):
                if value:
                    terms.append(f'{key}:"{value.replace(chr(34), " ")}"')
        params = {"q": " ".join(terms), "maxResults": query.limit, "printType": "books"}
        if self.api_key:
            params["key"] = self.api_key
        response = await self.client.get(
            "https://www.googleapis.com/books/v1/volumes", params=params
        )
        response.raise_for_status()
        hits = []
        for item in response.json().get("items") or []:
            info = item.get("volumeInfo") or {}
            if not info.get("title"):
                continue
            identifiers = [
                i.get("identifier")
                for i in info.get("industryIdentifiers") or []
                if i.get("type") in ("ISBN_10", "ISBN_13")
            ]
            images = info.get("imageLinks") or {}
            cover = images.get("thumbnail") or images.get("smallThumbnail")
            book = BookMetadata(
                title=info["title"],
                subtitle=info.get("subtitle") or None,
                authors=info.get("authors") or [],
                isbns=valid_isbns(identifiers),
                publisher=info.get("publisher") or None,
                year=year_of(info.get("publishedDate")),
                summary=info.get("description") or None,
                subjects=info.get("categories") or [],
                language=language_code(info.get("language")),
                extent=extent(info.get("pageCount")),
            )
            hits.append(SourceHit(source=self.name, book=book, cover_url=cover))
        return hits
