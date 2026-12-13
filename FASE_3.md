# AutoMARC 2.0 • Fase 3

## Da câmera ao registro

As duas funções assíncronas recebem bytes de uma foto ou um caminho local confiável.
Para uploads, passe os bytes. Um texto é interpretado como caminho no computador.
O Pillow aceita JPEG, PNG, WebP, BMP e TIFF, aplica a orientação EXIF, reduz a foto e
descarta metadados. Uma imagem inválida ou acima dos limites gera `ValueError`.
A leitura do arquivo também pode gerar `OSError`.

```python
from automarc.config import Settings
from automarc.vision import ImageDocumentKind, catalog_image, extract_image


async def ler_no_pc(caminho):
    local = Settings(ai_provider="disabled", vision_vlm_enabled=False)
    leitura = await extract_image(caminho, local)
    return leitura.data, leitura.query, leitura.attempts


async def catalogar_foto(foto: bytes, tipo=ImageDocumentKind.UNKNOWN):
    resultado = await catalog_image(foto, Settings(), kind=tipo)
    if resultado.annotated is None:
        return {
            "solicitar_nova_foto": True,
            "tentativas": [etapa.model_dump(mode="json") for etapa in resultado.attempts],
        }
    return resultado.model_dump(mode="json")
```

- `extract_image` encerra a cascata assim que obtém um ISBN válido, título ou autoria.
  O zxing-cpp tenta ler EAN-13. Se necessário e autorizado pelas configurações,
  o modelo de visão recebe uma cópia JPEG. Falhas de rede, JSON inválido ou
  ausência de termos pesquisáveis permitem tentar o RapidOCR local.
- `attempts` registra as etapas alcançadas com status `success`, `empty`, `error`
  ou `skipped`. O RapidOCR carrega os modelos instalados com o pacote somente no
  primeiro uso. O processamento local roda fora do loop assíncrono.
- O parser de OCR aceita `COVER`, `BACK_COVER`, `CIP` e `UNKNOWN`.
  Com `UNKNOWN`, procura sinais de ficha e assume capa nos demais casos.
  Indique `BACK_COVER` para evitar tratar a sinopse como título. Confira acentos,
  grafia, autoria e ordem das linhas. A leitura local pode perder diacríticos.
- `catalog_image` consulta as fontes da Fase 2 com os termos extraídos, mesmo
  com a IA desativada. As fontes recebem dados bibliográficos. A foto fica fora
  da consulta e do JSON de resultado. Para usar conectores próprios, passe
  `search=orquestrador.search`. Para obter registros parciais sem rede, use
  `Settings(ai_provider="disabled")` e `search=Orchestrator([]).search` de
  `automarc.sources.orchestrator`.
- `source_results` guarda as respostas e falhas. `merge_results` mantém as regras
  de seleção de edição da Fase 2. Se não houver base bibliográfica, uma fonte
  provisória `vision:barcode`, `vision:vlm` ou `vision:ocr` gera um registro
  com `is_partial=True` e `needs_review=True`. Substitua
  `[Título não identificado]` quando a leitura fornecer apenas ISBN ou autoria.
  Sem termos para a busca, `query` e `annotated` ficam vazios.
- Para retomar o fluxo completo, use `VisionPipelineResult.model_validate(payload)`.
  Para manter o formato da fila da Fase 2, grave apenas
  `resultado.annotated.model_dump(mode="json")` como resultado do item.

## Sugestões sob demanda

```python
from automarc.config import Settings
from automarc.marc.ai_assist import suggest_missing_fields
from automarc.vision.vlm_client import AIError


async def sugerir_assuntos_e_cdd(registro):
    try:
        copia = await suggest_missing_fields(registro, Settings(), tags=["650", "082"])
    except AIError as erro:
        return registro, str(erro)
    return copia, None
```

A chamada envia ao provedor um recorte textual dos metadados. Sem `tags`, solicita
CDD (082), assuntos em português do Brasil (650) e resumo (520). Só adiciona
campos ausentes tanto no MARC quanto em `book`. O original permanece intacto.
Com IA desativada ou sem lacunas, devolve uma cópia sem consultar o provedor.

A Fase 4 deve manter o item em revisão enquanto `needs_review` estiver ativo.
Mostre `review_reasons`, `validation`, `alternatives` e `ai_suggested_fields`.
Em `provenance`, cada sugestão traz origem, ocorrência a partir de zero,
`ai_generated=True` e `needs_review=True`. Esses indicadores também identificam
transcrições do VLM no registro parcial. A validação estrutural não confirma
a exatidão da classificação, dos assuntos ou do resumo. Os exportadores da
Fase 1 recebem o MARC bruto e não conhecem o estado da revisão.

## Configuração em .env

| Variável | Padrão e uso |
| --- | --- |
| AUTOMARC_AI_PROVIDER | `disabled`, ou escolha `gemini`, `openai` ou `ollama` |
| AUTOMARC_AI_MODEL | Nome do modelo no provedor, obrigatório para usar IA. Para fotos, escolha um modelo com visão |
| AUTOMARC_AI_API_KEY | Chave do Gemini ou OpenAI. Opcional para Ollama e servidores compatíveis próprios |
| AUTOMARC_AI_BASE_URL | Base da API com versão, sem o sufixo da operação |
| AUTOMARC_AI_TIMEOUT | 30 segundos |
| AUTOMARC_VISION_VLM_ENABLED | `false`. Use `true` para permitir o envio da foto ao provedor configurado após falha do código de barras |
| AUTOMARC_VISION_OCR_ENABLED | `true` |
| AUTOMARC_VISION_OCR_MIN_CONFIDENCE | 0.5 por linha, entre 0 e 1 |
| AUTOMARC_VISION_MAX_BYTES | 20971520 por arquivo |
| AUTOMARC_VISION_MAX_PIXELS | 50000000 antes do redimensionamento |
| AUTOMARC_VISION_MAX_SIDE | 2400 pixels no maior lado após redimensionamento |

O cliente usa [Gemini REST](https://ai.google.dev/api/generate-content) na base
`https://generativelanguage.googleapis.com/v1beta` ou Chat Completions na base
`https://api.openai.com/v1`. A opção [Ollama](https://docs.ollama.com/api/openai-compatibility)
usa `http://127.0.0.1:11434/v1`. Em servidores compatíveis, configure a base
com a versão esperada pelo servidor. A URL configurada recebe os dados e a chave.

## Verificação offline

Após instalar as dependências com `uv sync --locked`, execute
`uv run --offline pytest`, `uv run --offline ruff check .` e
`uv run --offline ruff format --check .`. Os testes de visão geram os códigos
de barras em memória, simulam HTTP com `httpx.MockTransport` e injetam um motor
de OCR. Nenhum modelo é baixado ou inicializado pela suíte.
