# AutoMARC 2.0 • Fase 4B — Interface Web Desktop & Celular como Câmera

## Resumo da Entrega

Interface completa construída sobre os endpoints REST e WebSockets da Fase 4A (`src/automarc/web/`), **100% autocontida e sem qualquer dependência de CDN externo** (pronta para redes com firewall/proxy e empacotamento PyInstaller na Fase 5).

### Assets Locais Embutidos (`src/automarc/web/static/`)

- `vendor/alpine.min.js` — Alpine.js 3.14.8 local
- `vendor/zxing-browser.min.js` — `@zxing/browser` 0.1.5 UMD local (leitura contínua de EAN-13/ISBN)
- `css/automarc.css` — sistema visual editorial/técnico claro, alto contraste, fonte de sistema + monoespaçada nítida para MARC21
- `js/api.js` — cliente REST, tratamento de erros FastAPI, validação ISBN-13, áudio Web Audio API e helpers de Blob/download
- `js/marc-editor.js` — conversão bidirecional `BookMetadata` ↔ Formulário e `MarcRecord` ↔ Tabela MARC21, proveniência e contadores
- `js/desktop.js`, `js/mobile.js`, `js/mobile-live.js` — controladores reativos separados por tela
- `favicon.svg` — ícone vetorial local

### Telas Implementadas (`src/automarc/web/templates/`)

1. **Desktop (`/` — `index.html`)**
   - **Cabeçalho:** gestão de lotes (criar, renomear, excluir, alternar), indicador ao vivo de celulares conectados via `WS /ws/desktop` (reconexão automática), modal de QR Code, Exportação, Configurações e Encerrar AutoMARC (`POST /api/system/shutdown`).
   - **Bancada de Captura (3 abas):**
     - *ISBN / Leitor USB:* campo auto-focado com envio imediato no `Enter` + busca expansível por Título, Autor, Ano, Editora e Edição (`/` foca rapidamente).
     - *Câmera PC & Foto:* arrastar/soltar ou seleção de imagem + webcam local (`getUserMedia`) com captura JPEG e leitor contínuo EAN-13 via ZXing local + seletor de tipo (`Automático`, `Capa`, `Contracapa`, `Ficha CIP`).
     - *Modo Lote:* colagem de vários ISBNs, importação `.csv` / `.txt` (até 200 consultas), upload múltiplo de fotos (até 20) e barra de progresso em tempo real.
   - **Fila do Lote:** filtros (`Todos`, `Em Revisão`, `Aprovados`, `Erros`, `Exportados`), busca rápida, miniatura de capa, contadores de sugestões IA e erros/avisos MARC, navegação por teclado (`Alt+↑` / `Alt+↓`).
   - **Editor Dual + Desambiguação + Validação ao Vivo:**
     - Cartão de desambiguação de edições (`POST /api/items/{id}/edition`).
     - Alternância entre **Formulário Amigável** (`PUT /api/items/{id}/form`) e **Tabela MARC21 Técnica** com `Leader` (24 posições) + campos de controle e subcampos editáveis (`PUT /api/items/{id}/marc`), salvamento via `Ctrl+S`.
     - Badges de proveniência por campo/linha e destaque âmbar `"Sugestão IA — revisar"` para campos gerados por IA com revisão pendente.
     - Ações: *Sugerir lacunas com IA (CDD / 650 / 520)* (`POST /api/items/{id}/ai`), *Assistente Cutter 090* (PHA / Cutter-Sanborn, `POST /api/items/{id}/cutter`), seletor *RDA / AACR2* (`POST /api/items/{id}/standard`), e *Aprovar Registro* (`POST /api/items/{id}/approve`) com confirmação explícita e bloqueio quando há erros estruturais.
   - **Modais:** *Conectar Celular (QR Code)* com abas HTTP e HTTPS (SVG via Blob URL, rotação e revogação de token, pedido remoto `capture.request`), *Exportar Lote* com 5 perfis ILS (**Koha** com `952`, **Biblivre 5**, **Pergamum** com encoding UTF-8/MARC-8/Latin-1 em `.mrc`, **Sophia Biblioteca** e **Padrão Neutro**) e *Configurações* (`GET`/`PATCH /api/settings` + `POST /api/cache/purge`).

2. **Mobile — Câmera Nativa HTTP (`/mobile` — `mobile.html`)**
   - Extrai `#token` e `batch_id` do fragmento e remove-os da URL via `history.replaceState`.
   - Conecta ao `WS /ws/mobile`, exibe badge de conexão/lote e destaca pedidos vindos do PC (`capture.request`).
   - Seletor grande de tipo de foto, botão principal abrindo `<input type="file" accept="image/*" capture="environment">` com upload imediato para `POST /api/mobile/capture`, campo opcional de ISBN manual (`POST /api/mobile/isbn`) e lista dos últimos envios da sessão.

3. **Mobile — Scanner Contínuo ao Vivo HTTPS (`/mobile/live` — `mobile_live.html`)**
   - Viewfinder tela cheia (`getUserMedia` câmera traseira) com mira central, botão de lanterna (quando suportado pelo aparelho) e controle de som.
   - Decodificação contínua de EAN-13/ISBN (`978`/`979`) com `@zxing/browser` local, debounce de 4 segundos, beep via Web Audio API e vibração (`navigator.vibrate`).
   - Botão flutuante **Fotografar Capa / Ficha** que captura o frame do vídeo em JPEG e envia para `POST /api/mobile/capture` sem sair do viewfinder.
   - Fallback amigável com link direto para `/mobile` (preservando o pareamento) caso a câmera seja bloqueada ou acessada sem HTTPS.

---

## Como Testar o Fluxo Completo com Celular na Rede Wi-Fi

1. **Inicie o AutoMARC no PC** (na mesma rede Wi-Fi do celular):
   ```powershell
   uv run automarc
   ```
   *(Para iniciar sem abrir o navegador automaticamente: `$env:AUTOMARC_OPEN_BROWSER="false"; uv run automarc`.)*
   Se o PC tiver VPN ou mais de uma placa de rede, defina `AUTOMARC_MOBILE_LAN_IP=<IP_WIFI_DO_PC>` no `.env`.

2. **Abra o Pareamento no Desktop:**
   - Acesse `http://127.0.0.1:8000/`.
   - Selecione ou crie um lote e clique em **Conectar Celular (QR Code)**.

3. **Teste o Modo 1 — Câmera Nativa (HTTP, porta 8000):**
   - Na aba **Câmera Nativa (HTTP — Recomendado)**, aponte a câmera do celular para o QR Code.
   - Sem aviso de certificado, o celular conecta instantaneamente e o topo do Desktop passa a exibir **1 celular conectado**.
   - Escolha `Capa` ou `Ficha CIP`, toque em **Fotografar Livro** e confirme o surgimento automático do registro na Fila do Lote no Desktop.

4. **Teste o Modo 2 — Scanner Contínuo ao Vivo (HTTPS, porta 8443):**
   - Na aba **Scanner Contínuo ao Vivo (HTTPS)**, leia o QR Code no celular.
   - Na primeira vez, aceite o certificado local autoassinado (*Avançado → Continuar*).
   - Aponte o celular para o código de barras ISBN de livros na estante: o aparelho bipa/vibra e envia automaticamente para o PC. Para livros sem código de barras, toque em **Fotografar Capa / Ficha** na barra inferior.

5. **Revise, Aprove e Exporte no Desktop:**
   - Edite em **Formulário Amigável** ou **Tabela MARC21 Técnica**, clique em **Aprovar Registro** e depois em **Exportar Lote** escolhendo o perfil do seu ILS (`.mrc`, `.mrk` ou `.xml`).

## Verificação Offline

```powershell
uv run --offline pytest -v
uv run --offline ruff check .
uv run --offline ruff format --check .
```
