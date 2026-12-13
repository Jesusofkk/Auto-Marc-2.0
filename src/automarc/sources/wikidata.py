"""Enriquecimento opcional via WDQS, limitado ao ISBN da edição."""

from automarc.marc.models import BookMetadata

from .base import HttpSource, SearchQuery, SourceHit, language_code


class Wikidata(HttpSource):
    name = "wikidata"

    async def fetch(self, query: SearchQuery) -> list[SourceHit]:
        isbn = query.isbn
        if not isbn:
            return []
        # P212 também é armazenada com hífens. Evita varrer todos os itens com FILTER.
        forms = [isbn] + [
            f"{isbn[:3]}-{isbn[3:i]}-{isbn[i:j]}-{isbn[j:12]}-{isbn[-1]}"
            for i in range(4, 9)
            for j in range(i + 1, 12)
        ]
        literals = " ".join(f'"{s}"' for s in forms)
        sparql = f"""
            SELECT DISTINCT ?title ?language ?original ?author WHERE {{
              VALUES ?isbn {{ {literals} }}
              ?edition wdt:P212 ?isbn; wdt:P1476 ?title .
              OPTIONAL {{ ?edition wdt:P407/wdt:P218 ?language }}
              OPTIONAL {{ ?edition wdt:P629/wdt:P1476 ?original }}
              OPTIONAL {{ ?edition wdt:P50 ?author }}
            }} LIMIT 40"""
        response = await self.client.get(
            "https://query.wikidata.org/sparql",
            params={"query": sparql, "format": "json"},
            headers={"User-Agent": "AutoMARC/2.0 (bibliographic cataloguing)"},
        )
        response.raise_for_status()
        groups = {}
        for row in response.json()["results"]["bindings"]:
            title = row["title"]["value"]
            if title not in groups:
                groups[title] = SourceHit(
                    source=self.name,
                    book=BookMetadata(
                        title=title,
                        isbns=[isbn],
                        language=language_code(row.get("language", {}).get("value")),
                    ),
                    original_title=row.get("original", {}).get("value"),
                )
            uri = row.get("author", {}).get("value")
            if uri and uri not in groups[title].authorities:
                groups[title].authorities.append(uri)
        return list(groups.values())
