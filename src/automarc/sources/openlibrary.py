"""Books API para ISBN e Search API por edição para título e autor."""

from automarc.marc.models import BookMetadata

from .base import HttpSource, SearchQuery, SourceHit, extent, language_code, valid_isbns, year_of


def _first(values):
    return next(iter(values or []), None)


class OpenLibrary(HttpSource):
    name = "openlibrary"

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        if query.isbn:
            key = f"ISBN:{query.isbn}"
            response = await self.client.get(
                "https://openlibrary.org/api/books",
                params={"bibkeys": key, "format": "json", "jscmd": "data"},
            )
            response.raise_for_status()
            data = response.json().get(key)
            if not data:
                return []
            ids = data.get("identifiers") or {}
            isbns = valid_isbns((ids.get("isbn_13") or []) + (ids.get("isbn_10") or []))
            book = BookMetadata(
                title=data["title"],
                subtitle=data.get("subtitle") or None,
                authors=[a["name"] for a in data.get("authors") or [] if a.get("name")],
                isbns=isbns or [query.isbn],
                year=year_of(data.get("publish_date")),
                publisher=(_first(data.get("publishers")) or {}).get("name"),
                place=(_first(data.get("publish_places")) or {}).get("name"),
                subjects=[s["name"] for s in data.get("subjects") or [] if s.get("name")],
                extent=extent(data.get("number_of_pages")),
            )
            covers = data.get("cover") or {}
            return [
                SourceHit(
                    source=self.name,
                    book=book,
                    cover_url=covers.get("large") or covers.get("medium") or covers.get("small"),
                )
            ]

        params = {
            "fields": "title,author_name,editions,editions.title,editions.isbn,"
            "editions.publisher,editions.publish_date,editions.language,editions.cover_i",
            "limit": query.limit,
        }
        if query.title:
            params["title"] = query.title
        if query.author:
            params["author"] = query.author
        response = await self.client.get("https://openlibrary.org/search.json", params=params)
        response.raise_for_status()
        hits = []
        for work in response.json()["docs"]:
            for ed in (work.get("editions") or {}).get("docs") or [{}]:
                if not (ed.get("title") or work.get("title")):
                    continue
                book = BookMetadata(
                    title=ed.get("title") or work["title"],
                    authors=work.get("author_name") or [],
                    isbns=valid_isbns(ed.get("isbn") or []),
                    publisher=_first(ed.get("publisher")),
                    year=year_of(_first(ed.get("publish_date"))),
                    language=language_code(_first(ed.get("language"))),
                )
                cover = ed.get("cover_i")
                url = f"https://covers.openlibrary.org/b/id/{cover}-L.jpg" if cover else None
                hits.append(SourceHit(source=self.name, book=book, cover_url=url))
        return hits
