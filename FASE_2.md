# AutoMARC 2.0 • Fase 2

## Uso

O fluxo abaixo consulta as fontes públicas configuradas. Cada resultado expõe
`source`, `hits`, `cached` e `error`. Em uma aplicação assíncrona, aguarde
`consultar()` no loop existente.

```python
import asyncio

from automarc.config import Settings
from automarc.db import ItemStatus, Repository
from automarc.marc.merger import merge_results
from automarc.sources import SearchQuery
from automarc.sources.orchestrator import search_sources


async def consultar():
    settings = Settings()
    query = SearchQuery(isbn="0-306-40615-2")
    results = await search_sources(query, settings)
    annotated = merge_results(query, results, settings)
    return query, results, annotated


query, results, annotated = asyncio.run(consultar())
repo = Repository()
batch = repo.create_batch("Aquisições")
item = repo.enqueue(batch.id, query.model_dump(mode="json"))
if annotated is not None:
    repo.update_item(item.id, ItemStatus.REVIEW, result=annotated.model_dump(mode="json"))
else:
    errors = [f"{r.source} {r.error}" for r in results if r.error]
    repo.update_item(item.id, ItemStatus.ERROR, error=" | ".join(errors) or "Sem resultados")
```

Para busca textual, use por exemplo
`SearchQuery(title="Dom Casmurro", author="Machado de Assis", year=2019, limit=5)`.
ISBN tem preferência na busca. Ano, editora e edição orientam o cruzamento.
O limite é por fonte. `wikidata=True` em `search_sources` habilita enriquecimento
por ISBN. O Wikidata sozinho não gera registro.

A fila mantém o JSON da consulta e o último resultado. Para recuperar um registro
salvo, use `AnnotatedMarcRecord.model_validate(repo.get_item(item.id).result)`
com a classe de `automarc.marc.models`. Confira `review_reasons`,
`alternatives` e `validation` antes de aprovar. Após revisão,
`automarc.marc.export_records(annotated.record, destino)` usa os exportadores
da Fase 1. Não há aprovação ou exportação automática.

## Critérios de cruzamento

- ISBN-10 e ISBN-13 equivalentes compartilham a chave de consulta. A seleção favorece
  o ISBN solicitado, menos conflitos com a consulta, mais dados de edição
  confirmados, MARC21 válido, MARC21 com pendências e por fim metadados simples.
- Em empate, a ordem configurada no motor é BN Brasil, LoC, BN Portugal, DNB,
  BnF, Harvard, BrasilAPI, Open Library e Google Books. Alvos personalizados
  participam da mesma avaliação de MARC21. A ordem de chegada não decide o resultado.
- ISBNs disjuntos, título, autoria, ano, edição, idioma ou editora divergentes
  separam candidatas. Quando falta ISBN de um lado, o motor exige título compatível
  e ao menos dois pontos em comum entre autoria, ano, editora e edição.
  Um ISBN solicitado sem confirmação exige revisão.
- O motor normaliza uma cópia da base. Preenche os campos descritivos ausentes
  e lacunas em 245, 260/264 e 300. Preserva controles locais, 020 com qualificadores
  e repetições da base. A proveniência usa ocorrência a partir de zero. Em 008,
  `subfield` identifica o intervalo de posições. Capa, título original e autoridades
  mantêm sua origem fora do MARC.

## Configuração

O arquivo `.env` usa UTF-8. Os prazos são em segundos.

| Variável | Padrão ou uso |
| --- | --- |
| AUTOMARC_APP_DATA_DIR | `%LOCALAPPDATA%/AutoMARC` no Windows |
| AUTOMARC_DB_PATH | `automarc.sqlite3` na pasta de dados |
| AUTOMARC_CACHE_TTL | 86400, zero desativa o cache |
| AUTOMARC_HTTP_TIMEOUT | 6 |
| AUTOMARC_Z3950_TIMEOUT | 5 |
| AUTOMARC_SOURCE_TIMEOUT | 12 por conector, incluindo eventual fallback |
| AUTOMARC_BN_BRASIL_Z3950_HOST | Servidor informado pela instituição |
| AUTOMARC_BN_BRASIL_Z3950_DATABASE | Base informada pela instituição |
| AUTOMARC_BN_BRASIL_Z3950_PORT | 210 |
| AUTOMARC_BN_BRASIL_OPAC_URL | Endereço de busca HTTP do catálogo |
| AUTOMARC_BN_BRASIL_OPAC_PARAMETER | Parâmetro da busca, inicialmente `termo` |
| AUTOMARC_BN_PORTUGAL_SRU_URL | Gateway habilitado para a PORBASE |
| AUTOMARC_BN_PORTUGAL_SRU_SCHEMA | `unimarcXchange`, ajustável para `marcxml` |

Com host e base da BN Brasil, a busca tenta Z39.50 e recorre ao OPAC se necessário.
Sem ambos, tenta diretamente o HTTP. O caminho inicial do Sophia é uma hipótese
configurável. O portal retornou HTTP 403 durante a verificação. O fallback lê
MARCXML ou HTML com livros em JSON-LD, sem executar JavaScript.
A BN Portugal entra na lista quando seu gateway é configurado.

Para integrar USP/DEDALUS, UNICAMP ou outras bibliotecas, mantenha um
`httpx.AsyncClient` aberto e acrescente o retorno de
`university_sources(client, targets, settings)` à lista de
`default_sources(client, settings=settings)`. Cada alvo recebe um nome único.
Use `Z3950Target(nome, host, base, porta)` de `sources.br_universities`
ou `SRUProfile(nome, url)` de `sources.sru_client` com os índices CQL do catálogo.
Chame `await Orchestrator(sources, repo, settings).search(query)`.
O cliente Z39.50 implementa Init, Search tipo 1 e Present anônimos, BER de
comprimento definido até 4 MiB e registros MARC21 ISO 2709 octet-aligned.
UNIMARC é projetado em metadados para gerar MARC21 localmente.

O SQLite usa WAL e chaves estrangeiras. O cache separa fonte, perfil de destino
e consulta. Guarda respostas válidas, inclusive vazias. Erros não entram no
cache. A leitura ignora valores vencidos. `repo.purge_expired()` remove essas
linhas. Excluir um lote exclui seus itens, preservando o cache.

## Testes offline

Após `uv sync --locked`, execute `uv run --offline pytest`,
`uv run --offline ruff check .` e `uv run --offline ruff format --check .`.
Os testes usam diretórios temporários, transporte HTTP simulado e TCP em loopback.
As amostras salvas em `tests/fixtures` são respostas da
[LoC](https://lx2.loc.gov/sru/lcdb?version=1.1&operation=searchRetrieve&query=bath.isbn%3D9780306406157&maximumRecords=1&recordSchema=marcxml),
[BrasilAPI](https://brasilapi.com.br/api/isbn/v1/9788545702870) e
[Open Library](https://openlibrary.org/api/books?bibkeys=ISBN:9780140328721&format=json&jscmd=data).
Os testes não baixam novamente essas amostras.

Para conferir os perfis, consulte a [especificação ASN.1 da LoC](https://www.loc.gov/standards/z3950/agency/asn1.html),
[configuração SRU da LoC](https://www.loc.gov/standards/z3950/lcserver.html)
e [formatos e índices da BnF](https://api.bnf.fr/fr/api-sru-catalogue-general).
