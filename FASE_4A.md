# AutoMARC 2.0 • Fase 4A

## Execução no Windows

Na raiz do projeto, com Python 3.12 e uv, execute no PowerShell

```powershell
uv sync --locked
uv run automarc
```

Também funciona `uv run python -m automarc.main`. O navegador abre em
[http://127.0.0.1:8000/](http://127.0.0.1:8000/). A referência interativa
fica em [Swagger UI](http://127.0.0.1:8000/docs), com o esquema em
[/openapi.json](http://127.0.0.1:8000/openapi.json). Use Ctrl+C ou a rota de
encerramento. Os dois servidores Uvicorn compartilham aplicação, fila, hub,
pareamento e ciclo de vida. Execute um único processo.

| Variável em `.env` | Padrão | Efeito |
| --- | --- | --- |
| AUTOMARC_HTTP_PORT | 8000 | HTTP e WS |
| AUTOMARC_HTTPS_PORT | 8443 | HTTPS e WSS, porta diferente da anterior |
| AUTOMARC_OPEN_BROWSER | true | Abre a página local após as duas portas iniciarem |
| AUTOMARC_MOBILE_ENABLED | true | Também escuta no IPv4 da LAN. Com false, restringe a loopback e desativa a câmera móvel |
| AUTOMARC_MOBILE_LAN_IP | automático | IPv4 da interface Wi-Fi deste PC. Configure se houver VPN ou várias placas |
| AUTOMARC_MOBILE_TOKEN_TTL | 900 | Validade absoluta em segundos, de 1 a 86400 |
| AUTOMARC_APP_DATA_DIR | %LOCALAPPDATA%/AutoMARC | Pasta dos dados mutáveis |
| AUTOMARC_STANDARD | rda | Norma de novas capturas |
| AUTOMARC_EXPORT_PROFILE | neutral | Destino inicial dos downloads |
| AUTOMARC_PERGAMUM_ENCODING | utf-8 | Codificação inicial de Pergamum em MRC |
| AUTOMARC_KOHA_BRANCH, AUTOMARC_KOHA_ITEM_TYPE | vazios | Códigos locais de biblioteca e tipo de exemplar |

Demais variáveis em [Fase 2](FASE_2.md) e [Fase 3](FASE_3.md).
O servidor usa loopback e o IP selecionado, com fallback para 127.0.0.1
se não houver rota de rede. Nesse caso, o QR só funciona no PC.
Reinicie após mudar o IP ou as portas. Para a Fase 5, incluir
`automarc/data`, `automarc/web/templates` e `automarc/web/static` em
`_MEIPASS`. O banco, as preferências e as chaves TLS ficam fora do pacote.

## Convenções para a Fase 4B

- Use URLs relativas na mesma origem. O desktop acessa pelo loopback.
  As rotas administrativas, o catálogo, o pareamento e o WS do desktop
  exigem conexão local e host local. O servidor ignora cabeçalhos de proxy.
- `GET /`, `GET /mobile` e `GET /mobile/live` retornam HTML 200. São os três
  templates Jinja2 a substituir na Fase 4B. Arquivos locais em `/static/`.
  As páginas móveis são públicas na LAN quando habilitadas. Os uploads exigem token.
- Salvo indicação, corpos e respostas são JSON UTF-8, sucesso 200. Datas em UTC
  ISO 8601. IDs inteiros. Campos de texto opcionais vazios devem ir como
  `null` ou ser omitidos. Nas tabelas, `—` indica ausência de corpo.
- Uma falha pode trazer `{"detail":"Pareamento inválido ou expirado"}` ou
  `{"detail":[{"loc":["body","isbn"],"msg":"..."}]}`. Trate 401 como novo
  pareamento, 403 como restrição de acesso, 404 como ausência, 409 como
  conflito de estado, 413 como tamanho excedido, 422 como entrada inválida,
  429 como fila cheia e 502 como falha da IA. Em 204, não tente ler JSON.
- Renderize metadados de fontes externas como texto. Para QR, prefira atribuir
  ao `src` de uma imagem uma URL de Blob com tipo `image/svg+xml`. O SVG contém
  o segredo de pareamento.

## Sistema e preferências

| Método e caminho | Corpo | Resposta |
| --- | --- | --- |
| GET /api/health | — | `{"status":"ok","mobile_enabled":true,"http_port":8000,"https_port":8443}` |
| GET /api/settings | — | Objeto de preferências abaixo |
| PATCH /api/settings | Subconjunto das propriedades abaixo | Preferências completas atualizadas |
| POST /api/cache/purge | — | `{"deleted":2}` conta apenas entradas vencidas |
| POST /api/system/shutdown | — | 202 `{"stopping":true}` encerra ambas as portas. 409 em uma fábrica sem callback |

```json
{
  "language":"por", "country":"bl", "agency":null, "cutter_table":"pha",
  "standard":"rda", "export_profile":"neutral", "pergamum_encoding":"utf-8",
  "koha_branch":null, "koha_item_type":null, "cache_ttl":86400,
  "ai_provider":"disabled", "ai_model":null, "ai_api_key":null, "ai_timeout":30,
  "vision_ocr_enabled":true, "vision_vlm_enabled":false, "vision_ocr_min_confidence":0.5
}
```

`cutter_table` aceita `pha` ou `cutter_sanborn`. Provedores possíveis são
`disabled`, `openai`, `gemini` e `ollama`. Com VLM habilitado e provedor
configurado, uma foto sem código pode ser enviada para esse provedor.
Os tempos são em segundos e a confiança varia de 0 a 1. A norma só afeta
capturas futuras. As opções persistidas em `settings.json` prevalecem sobre
os padrões e o ambiente. A gravação usa substituição atômica.

Chave definida aparece como `"**********"`. Omitir ou reenviar a máscara
preserva a chave para o mesmo provedor. Envie `null` para limpá-la na sessão.
Chaves digitadas valem só no processo. Para persistir, use
`AUTOMARC_AI_API_KEY` com `AUTOMARC_AI_PROVIDER` no ambiente ou no `.env`.
Ao trocar de provedor, informe nova chave se necessária. O backend descarta
a chave anterior e a base personalizada nessa troca. URLs de provedores,
caminhos, portas e limites do servidor não são editáveis pelo PATCH.

## Lotes e captura

| Método e caminho | Corpo | Resposta |
| --- | --- | --- |
| GET /api/batches | — | `Batch[]` |
| POST /api/batches | `{"name":"Aquisições"}` | 201 `Batch` |
| GET /api/batches/{batch_id} | — | `Batch` |
| PATCH /api/batches/{batch_id} | `{"name":"Acervo 2026"}` | `Batch` |
| DELETE /api/batches/{batch_id} | — | 204. Cancela tarefas, exclui itens e revoga o pareamento do lote |
| GET /api/batches/{batch_id}/items | — | `Item[]` por ID. Filtro opcional `?status=review` |
| POST /api/batches/{batch_id}/isbn | `{"isbn":"0-306-40615-2"}` | 202 `Item` |
| POST /api/batches/{batch_id}/text | `SearchQuery` | 202 `Item` |
| POST /api/batches/{batch_id}/image | Multipart `file`, opcional `kind` | 202 `Item` |
| POST /api/batches/{batch_id}/photos | Multipart `files` repetido, opcional `kind` comum | 202 `Item[]` |
| POST /api/batches/{batch_id}/csv | Multipart `file` | 202 `Item[]` |

Exemplo de `Batch` e de `Item` recém-criado em uma listagem

```json
{
  "batch":{"id":1,"name":"Aquisições","created_at":"2026-12-13T12:00:00Z"},
  "item":{
    "id":7,"batch_id":1,"status":"pending",
    "query":{"isbn":"9780306406157","limit":5},"result":null,"error":null,
    "created_at":"2026-12-13T12:00:01Z","updated_at":"2026-12-13T12:00:01Z"
  }
}
```

Cada endpoint retorna diretamente o objeto ou a lista indicada na tabela,
sem as chaves de exemplo `batch` e `item`. Para `SearchQuery`, envie ao menos
ISBN, título ou autor. O ISBN é convertido para ISBN-13. Ano de 1 a 9999,
limite de 1 a 40 por fonte, padrão 5.

```json
{"title":"Dom Casmurro","author":"Machado de Assis","year":2019,
 "edition":"2","publisher":"Exemplo","isbn":null,"limit":5}
```

CSV em UTF-8 com ou sem BOM, vírgula ou ponto e vírgula, cabeçalho com os
nomes acima. Até 1 MiB e 200 consultas. Um erro de entrada rejeita o lote
inteiro antes de enfileirar.

```csv
isbn;title;author;year
0306406152;;;
;Dom Casmurro;Machado de Assis;2019
```

Fotos JPEG, PNG, WebP, BMP ou TIFF, até 20 por lote, com o limite por foto
de `vision_max_bytes` (20 MiB por padrão). `kind` aceita `unknown` (padrão),
`cover`, `back_cover` ou `cip`. Use FormData e deixe o navegador incluir o
boundary. A fila guarda `{"image":true,"kind":"cip"}`, sem bytes nem caminho.
Há até 500 tarefas, 64 MiB de fotos enfileiradas e 3 processamentos simultâneos.

**Fluxo**. Após 202, mostre os IDs e atualize por WS ou GET. A consulta pode
terminar em `error` com mensagem em `error`, ou em `review` com `result`.
Uma foto legível sem confirmação bibliográfica pode produzir um registro
parcial. Uma imagem corrompida falha no processamento em segundo plano.
O encerramento normal marca capturas interrompidas como erro. Para tentar
novamente, faça nova captura.

## Revisão e edição

| Método e caminho | Corpo | Resposta |
| --- | --- | --- |
| GET /api/items/{item_id} | — | `Item` |
| DELETE /api/items/{item_id} | — | 204, cancela a tarefa se pendente |
| PUT /api/items/{item_id}/form | `BookMetadata` completo, diretamente | `Item` |
| PUT /api/items/{item_id}/marc | `{"record": ...}` com o MARC JSON completo | `Item` |
| POST /api/items/{item_id}/edition | `{"index":0}` | `Item` com a alternativa escolhida. A edição anterior ocupa o índice selecionado |
| POST /api/items/{item_id}/ai | `{"tags":["082","650","520"]}` ou `{}` para todas | `Item`. Preenche somente lacunas. Sem sugestões, o estado fica igual |
| POST /api/items/{item_id}/cutter | `{"table":"pha","call_number":"869.3"}` ou `{}` | `Item` com 090$b calculado pelo primeiro autor. Número opcional em 090$a |
| POST /api/items/{item_id}/standard | `{"standard":"aacr2"}` ou `{"standard":"rda"}` | `Item` convertido |
| POST /api/items/{item_id}/approve | `{"confirm_review":true}` | `Item` aprovado |

O formulário deve partir de `item.result.book`. O PUT é uma substituição,
portanto propriedades opcionais omitidas voltam aos padrões. As listas
alteradas substituem suas ocorrências mapeadas. Para preservar qualificadores
ou autoridades nas próprias listas que vai alterar, prefira a edição MARC.

```json
{
  "title":"Dom Casmurro","subtitle":null,"responsibility":"Machado de Assis",
  "authors":["Assis, Machado de"],"isbns":[],"control_number":null,
  "language":"por","country":"bl","edition":null,"place":"São Paulo",
  "publisher":"Exemplo","year":2019,"extent":"240 páginas",
  "illustrations":null,"dimensions":"21 cm","series":null,"notes":[],
  "summary":null,"subjects":["Romance brasileiro"],"ddc":"869.3",
  "udc":null,"call_number":"869.3"
}
```

O MARC JSON segue `pymarc.Record.as_dict()`. Mantenha o líder com 24
posições, espaços dos indicadores e campos de controle, ordem e repetições.
Cada objeto da lista tem uma única etiqueta ou código. Exemplo mínimo do PUT

```json
{
  "record":{
    "leader":"00000nam a22000007c 4500",
    "fields":[
      {"008":"261213s2019    bl |||||||||||||| ||por d"},
      {"245":{"ind1":"0","ind2":"0","subfields":[{"a":"Dom Casmurro"}]}}
    ]
  }
}
```

O backend projeta o MARC de volta em `book`. Um título 245$a é necessário
para a projeção. Conferir sempre os diagnósticos retornados. O objeto
`result` é um `AnnotatedMarcRecord` da Fase 3, com estas propriedades

| Propriedades | Conteúdo |
| --- | --- |
| `base_source`, `record`, `book` | Fonte eleita, MARC e formulário completos |
| `alternatives` | Lista de `{source,book,record,cover_url,reasons}`. Índices a partir de zero, MARC e capa podem ser nulos |
| `provenance` | Lista de `{tag,occurrence,subfield,source,action,ai_generated,needs_review}`. Ocorrência começa em zero. Ação `base`, `filled` ou `generated` |
| `validation` | `{"issues":[{"severity":"warning","tag":"020","message":"Livro sem ISBN"}]}`. Gravidades `error` e `warning` |
| `needs_review`, `is_partial` | Booleanos de revisão pendente e origem parcial |
| `review_reasons`, `ai_suggested_fields` | Listas de motivos e etiquetas sugeridas |
| `cover_url`, `cover_source`, `original_title` | Textos opcionais, podem ser nulos |
| `authorities`, `enrichment_sources` | Lista de nomes e mapa de propriedade para fonte |

Mostre alternativas, sugestões e diagnósticos antes de confirmar. Alterações
reabrem `review`, inclusive após exportação. Aprovar exige confirmação quando
`needs_review` está ativo. Erros de validação e o título provisório impedem
aprovação mesmo com confirmação. Aprovar limpa pendências, mantém a origem
parcial e os indicadores de geração por IA e muda para `approved`.

### Escopo das normas

Conversão estrutural para monografias textuais impressas. O padrão RDA
usa LDR/18 `c`, 040$e `rda`, publicação 264 com segundo indicador 1 e
preenche 336/337/338 ausentes com texto, não mediado e volume. AACR2 usa
LDR/18 `a`, publicação 260, retira o marcador RDA e os campos simples
de suporte impresso correspondentes. Ajusta separadores entre subcampos
em 245, publicação e 300. Preserva outros usos de 264, inclusive copyright.
Confira agência, abreviações, pontuação final, suportes e transcrição na obra.
A conversão não certifica conformidade integral e pode perder detalhes
dos campos substituídos. Referências da LoC sobre
[líder](https://www.loc.gov/marc/bibliographic/bdleader.html) e
[funções de 264](https://www.loc.gov/marc/bibliographic/bd264.html).

## Exportação

`POST /api/batches/{batch_id}/export` aceita `{}` ou opções como

```json
{"format":"mrc","profile":"koha","koha_branch":"CENTRAL",
 "koha_item_type":"LIVRO","encoding":"utf-8","item_ids":[7,9]}
```

Sem IDs, inclui todos os `approved` e `exported` do lote, na ordem do banco.
Com IDs, exige que todos estejam aptos e pertençam ao lote. Sem itens aptos,
com pendências ou se o registro mudar durante a geração, responde 409.
O sucesso é binário, com `Content-Disposition: attachment` e `X-Record-Count`.
Use `response.blob()` após verificar `response.ok`. Só a geração completa
marca os itens como `exported`. O servidor não sabe se o usuário salvou o
arquivo. Repetir o download é permitido. O MARC salvo não sofre as
transformações do perfil.

| `format` | Conteúdo |
| --- | --- |
| `mrc` (padrão) | ISO 2709, `application/marc` |
| `mrk` | MARCMaker UTF-8, `text/plain` |
| `xml` | MARCXML UTF-8, `application/marcxml+xml` |

| `profile` | Transformação na cópia |
| --- | --- |
| `neutral` | Preserva os campos, UTF-8 |
| `koha` | Mantém 952 existentes com $a, $b e $y. Se ausente, cria um 952 com biblioteca em $a e $b, tipo em $y e 090$a/$b em $o quando disponível. Use códigos cadastrados no [Koha](https://koha-community.org/manual/25.05/en/html/cataloging.html) |
| `biblivre` | Biblivre 5, bibliográfico UTF-8 sem 952 e 999 |
| `sophia` | Sophia Biblioteca, mesma política bibliográfica UTF-8 sem 952 e 999 |
| `pergamum` | Bibliográfico sem 952 e 999, com opção de codificação legada em MRC |

Sem perfil explícito, usa `export_profile` das preferências. Os perfis são
políticas locais de intercâmbio. Valide um lote pequeno na instalação de
destino antes de importar em massa. Use o neutro se 952 ou 999 contiverem
dados locais necessários. Não há homologação em instalações reais dos ILS.

O padrão é `utf-8`, salvo configuração específica do Pergamum em MRC.
Exemplo legado `{"profile":"pergamum","format":"mrc","encoding":"marc-8"}`.
Suporte ao [MARC-8](https://www.loc.gov/marc/specifications/speccharmarc8.html)
latino (ASCII e ANSEL) e a `latin-1` (ISO-8859-1, opção legada fora do
MARC21 padrão). Ambos usam LDR/09 em branco. Caracteres não representáveis
ou combinações incompatíveis retornam 422. Não há substituição silenciosa.

## Celular como câmera

No desktop, selecione o lote e solicite um novo pareamento. Exiba o QR
HTTP para captura nativa ou o HTTPS para scanner ao vivo. Há uma sessão
ativa por processo. Vários celulares podem usar o mesmo token e recebem
os mesmos pedidos de captura.

| Método e caminho | Entrada | Resposta |
| --- | --- | --- |
| POST /api/mobile/pairing | Desktop `{"batch_id":1}` | `Pairing`. Rotaciona o segredo e fecha celulares anteriores |
| GET /api/mobile/pairing | Desktop, sem corpo | `Pairing` atual sem prorrogar, ou 404 |
| DELETE /api/mobile/pairing | Desktop, sem corpo | 204, revoga e desconecta |
| POST /api/mobile/isbn | Celular `{"isbn":"9780306406157"}` | 202 `{"item_id":7,"status":"pending"}` |
| POST /api/mobile/capture | Celular, multipart `file` e `kind` opcional | 202, mesmo recibo |

Exemplo abreviado de `Pairing`

```json
{
  "batch_id":1,"token":"SEGREDO","expires_at":"2026-12-13T12:15:00Z",
  "http_url":"http://192.168.1.10:8000/mobile#token=SEGREDO&batch_id=1",
  "https_url":"https://192.168.1.10:8443/mobile/live#token=SEGREDO&batch_id=1",
  "http_qr_svg":"<svg>...</svg>","https_qr_svg":"<svg>...</svg>"
}
```

Na página móvel, extraia o token com
`new URLSearchParams(location.hash.slice(1)).get("token")`, mantenha-o
em memória e remova o fragmento do histórico via `history.replaceState`.
Os dois POSTs móveis exigem `Authorization: Bearer SEGREDO`. O servidor
determina o lote pelo token. Não envie a foto por WS. Após expiração,
revogação, troca de lote ou reinício, leia o novo QR.

O certificado autoassinado fica em `certs/local.crt` e a chave privada
em `certs/local.key` na pasta de dados. SAN cobre IPv4 selecionado,
127.0.0.1 e localhost. O servidor reutiliza o par válido e o renova
ao trocar o IP, se inválido ou perto do vencimento. Não compartilhe a
chave privada. O celular pode apresentar aviso de confiança. Para câmera
ao vivo, o navegador precisa aceitar o contexto seguro e conceder a
permissão da câmera. HTTP transmite dados e token em claro. Prefira HTTPS
e use a rede local de confiança. Se necessário, limite a liberação das
portas no firewall ao perfil privado da rede.

## WebSockets

Use `ws:` em HTTP ou `wss:` em HTTPS, no mesmo host e porta da página.
Cada mensagem é um objeto JSON em quadro de texto de até 8192 bytes.
Os eventos são notificações transitórias. Na reconexão, consulte o lote
novamente por REST. A autenticação do celular segue a orientação de evitar
segredos na query e validar expiração durante a conexão, conforme
[OWASP WebSocket Security](https://cheatsheetseries.owasp.org/cheatsheets/WebSocket_Security_Cheat_Sheet.html).

1. Abra `/ws/desktop` no PC. O servidor envia `{"type":"connected","count":0}`.
2. Abra `/ws/mobile` no celular. A primeira mensagem em até 5 segundos deve
   ser `{"token":"SEGREDO"}`. O servidor responde `{"type":"connected","batch_id":1}`.
3. O desktop pode enviar `{"type":"capture.request","kind":"cip"}`.
   O celular recebe o pedido e a UI oferece a captura. Use o POST móvel
   correspondente para enviar a foto ou o ISBN. A captura também pode
   partir do celular sem pedido prévio.
4. Ambos podem enviar `{"type":"ping"}` e recebem `{"type":"pong"}`.
   Comando inválido ou falta de câmera resulta em `{"type":"error","message":"..."}`.
   Autenticação ausente, inválida, vencida ou revogada fecha o WS móvel
   com código 4001. Origem proibida pode recusar o handshake.

| Destinatário | `type` enviado pelo servidor | Outras propriedades |
| --- | --- | --- |
| Desktop | `connected` | `count` de celulares |
| Celular | `connected` | `batch_id` |
| Ambos | `pong`, `error` | Apenas o erro traz `message` |
| Desktop | `mobile.connected`, `mobile.disconnected` | `batch_id`, `count` atualizado |
| Desktop | `batch.created`, `batch.updated`, `batch.deleted` | `batch_id` |
| Desktop | `item.pending`, `item.updated` | `batch_id`, `item_id`, `status`. Busque o detalhe via GET |
| Desktop | `item.deleted` | `batch_id`, `item_id` |
| Desktop | `export.ready` | `batch_id`, `count` de registros. Atualize a lista |
| Desktop | `settings.updated` | Sem dados de configuração. Releia o GET |
| Celular | `capture.request` | `kind`, padrão `unknown` |
| Celular | `capture.accepted` | `item_id`, `status` igual a `pending` |

## Verificação offline

```powershell
uv run --offline pytest -q
uv run --offline ruff check .
uv run --offline ruff format --check .
```

Para testes de integração, use a fábrica
`automarc.web.app.create_app(settings, repo, search=busca, session=sessao, shutdown=callback)`.
Todos os argumentos são opcionais. A busca assíncrona recebe `SearchQuery`
e retorna `list[SourceResult]`. Use `TestClient` como gerenciador de contexto
para executar o ciclo de vida. A suíte usa diretórios temporários,
fontes simuladas, imagens em memória e portas de loopback, inclusive TLS e WSS.
