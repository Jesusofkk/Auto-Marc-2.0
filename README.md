# AutoMARC 2.0

**[Site oficial](https://jesusofkk.github.io/Auto-Marc-2.0/)** · **[Baixar para Windows x64](https://github.com/Jesusofkk/Auto-Marc-2.0/releases/latest)**

No Windows, dê dois cliques no `.exe` ou extraia o `.zip` completo e abra `AutoMARC.exe` para iniciar mais rápido. O programa abre em **janela própria do Windows** (aplicativo desktop standalone, sem abrir abas no navegador). Basta fechar a janela no `X` ou clicar em **Encerrar** para finalizar tudo limpo.

O executável não tem certificado comercial de assinatura. Se o SmartScreen exibir um aviso, confira a origem e o hash em `SHA256SUMS.txt`. Se você confia no arquivo e a biblioteca permite, escolha **Mais informações → Executar assim mesmo**.

Catalogar pilhas de livros digitando cada subcampo MARC21 na mão consome tempo demais e fica ainda pior quando um livro chega sem código de barras ou só com a capa e a ficha catalográfica na mão.

O **AutoMARC 2.0** é um aplicativo desktop local feito em Python para ajudar bibliotecários e catalogadores nessa rotina. Você bipa o ISBN no computador, sobe uma lista em CSV ou usa a câmera do próprio celular pelo Wi-Fi para fotografar códigos de barras, capas e fichas catalográficas. O programa consulta bases MARC21 e APIs bibliográficas em paralelo, cruza os dados mostrando de onde veio cada campo, deixa você revisar tudo num editor próprio e exporta o lote pronto para importar no **Koha**, **Biblivre 5**, **Pergamum** ou **Sophia Biblioteca**.

Ele roda na sua máquina, guarda histórico e cache em SQLite local e **funciona de graça sem precisar de nenhuma chave de IA** (código de barras + OCR local). Se você quiser usar um modelo de visão (Gemini, OpenAI ou Ollama rodando localmente) para capas difíceis ou sugestões de CDD/assuntos, basta ativar nas configurações.

---

## O que já está funcionando

- **Captura na bancada ou em lote**
  - Digitação/leitor de código de barras USB (foco automático e envio no `Enter`).
  - Busca manual por título, autor, ano, editora e edição.
  - Webcam do PC ou upload de fotos (capa, contracapa ou ficha catalográfica/CIP).
  - Modo lote via CSV/TXT (até 200 consultas por envio) ou upload múltiplo de fotos (até 20 por lote).
- **Celular como câmera pela rede Wi-Fi**
  - Pareamento por **QR Code** com token temporário e sincronização em tempo real via WebSocket.
  - **Modo Câmera Nativa (HTTP):** zero aviso de certificado no celular; abre a câmera do aparelho com foco completo para capas e fichas e manda direto para a fila no PC.
  - **Modo Scanner Contínuo ao Vivo (HTTPS local):** lê códigos de barras ISBN em sequência direto no viewfinder, com beep, vibração e botão para fotografar capas quando não houver código de barras.
- **Pipeline de leitura de imagem em cascata**
  1. Leitura local de código de barras EAN-13/ISBN (`zxing-cpp`).
  2. Modelo de visão via API (opcional: Gemini, OpenAI ou Ollama local), se você habilitar.
  3. Fallback para OCR 100% local (`rapidocr-onnxruntime`), com parser voltado para capas e fichas catalográficas brasileiras.
- **Cruzamento de bases MARC21 e APIs abertas**
  - **Fontes consultadas:** Biblioteca Nacional do Brasil (Z39.50 em Python puro + fallback OPAC), Library of Congress, Harvard, BN Portugal (quando configurada), DNB, BnF, BrasilAPI/CBL, Open Library, Google Books e Wikidata (além de suporte programático a catálogos universitários como USP/UNICAMP).
  - **Registro-base + preenchimento de lacunas:** elege o melhor registro MARC21 encontrado e só completa o que estiver faltando usando as outras fontes, guardando a **proveniência** de cada campo.
  - Quando a busca por capa retorna edições diferentes, o sistema lista as candidatas lado a lado para você escolher a correta.
  - Se o livro não existir em base nenhuma, ele ainda monta um registro parcial a partir da imagem e marca tudo para revisão.
- **Revisão, validação e dados locais**
  - **Editor dual:** alterne entre um formulário bibliográfico simples e a **Tabela MARC21 técnica** (Leader, campos de controle, indicadores e subcampos).
  - **Validador MARC21 ao vivo:** checa Leader, `008`, `245`, `020`, limites de tamanho do ISO 2709 e impede aprovar registros com erro estrutural.
  - **Norma RDA ou AACR2:** conversão estrutural entre RDA (`264`, `336/337/338`, `040 $e rda`) e AACR2 (`260`).
  - **Assistente de Cutter (`090`):** tabelas **PHA** (padrão no Brasil) e **Cutter-Sanborn** embutidas.
  - **Sugestão sob demanda com IA (opcional):** botão para sugerir lacunas de CDD (`082`), assuntos em português (`650`) e resumo (`520`). Todo campo sugerido fica destacado como pendente até o catalogador revisar e aprovar.
- **Exportação para os principais sistemas**
  - Formatos **`.mrc`** (ISO 2709), **`.mrk`** (MARCMaker / MarcEdit) e **`.xml`** (MARCXML).
  - Perfis prontos para **Koha** (com suporte opcional a exemplar `952`), **Biblivre 5**, **Pergamum** (incluindo opção de encoding **UTF-8**, **MARC-8** ou **Latin-1** em `.mrc`), **Sophia Biblioteca** e **Padrão Neutro**.
- **Interface 100% autocontida**
  - Sem dependência de CDNs externos (Alpine.js, `@zxing/browser` e CSS ficam embutidos no projeto), pensando em redes de bibliotecas com firewall ou proxy restrito.

---

## Como rodar localmente

Você precisa de **Python 3.12** e **[uv](https://docs.astral.sh/uv/)** instalados.

No PowerShell (Windows):

```powershell
git clone https://github.com/Jesusofkk/Auto-Marc-2.0.git
cd Auto-Marc-2.0
uv sync --locked
uv run automarc
```

O programa abre em janela própria usando WebView2 nativo do Windows. Se preferir abrir no navegador tradicional ou rodar apenas o servidor em segundo plano, use `uv run automarc --browser` ou `uv run automarc --headless`. Se as portas 8000 ou 8443 estiverem em uso por outro programa, o AutoMARC escolhe portas próximas e registra os endereços em `%LOCALAPPDATA%\AutoMARC\automarc.log`.

A documentação interativa da API fica disponível em `http://127.0.0.1:8000/docs` enquanto o servidor estiver rodando.

### Modo portátil e empacotamento no Windows

Para guardar banco, configurações, certificados e log junto do executável, crie um arquivo vazio chamado `portable.flag` ao lado dele antes de abrir. Use uma pasta com permissão de escrita. Os dados vão para a subpasta `data`. Os lotes já existentes em `%LOCALAPPDATA%\AutoMARC` não são movidos automaticamente.

Para gerar o ZIP, o executável único e o arquivo de hashes em `dist/release/`, rode no Windows x64 com Python 3.12 e uv

```powershell
uv run --locked --with pyinstaller==6.22.3 scripts/build_windows.py
```

---

## Usando o celular como câmera no Wi-Fi

Com o computador e o celular na **mesma rede Wi-Fi**:

1. Abra o AutoMARC no PC, crie ou selecione um lote e clique em **Conectar Celular (QR Code)**.
2. Escolha o modo que fizer mais sentido na hora:
   - **Câmera Nativa (HTTP, porta 8000):** escaneie o QR Code e comece a fotografar capas, contracapas ou fichas catalográficas. Não mostra aviso de certificado e aproveita o autofoco nativo do aparelho.
   - **Scanner Contínuo ao Vivo (HTTPS, porta 8443):** ideal para bipar vários ISBNs seguidos na estante. Na primeira vez, o navegador do celular vai avisar sobre o certificado local autoassinado gerado pelo seu PC (*Avançado → Continuar*); depois disso, a câmera abre ao vivo com leitura contínua de código de barras.

> **Dica se você usa VPN ou tem mais de uma placa de rede:** o AutoMARC detecta o IP da LAN automaticamente, mas se ele pegar o IP errado da VPN, basta definir `AUTOMARC_MOBILE_LAN_IP=192.168.x.x` no arquivo `.env` e reiniciar.

---

## Configuração opcional (`.env`)

O projeto funciona direto sem criar `.env`. As preferências da interface ficam salvas em `%LOCALAPPDATA%\AutoMARC\settings.json` (e o banco SQLite em `automarc.sqlite3` na mesma pasta).

Se quiser ativar IA para capas difíceis (VLM) ou sugestões de campos faltantes, crie um `.env` na raiz (ou configure pela tela de Configurações):

```env
# Provedores aceitos: disabled | gemini | openai | ollama
AUTOMARC_AI_PROVIDER=gemini
AUTOMARC_AI_MODEL=gemini-2.5-flash
AUTOMARC_AI_API_KEY=sua-chave-aqui
AUTOMARC_VISION_VLM_ENABLED=true

# Exemplo para rodar 100% local com Ollama:
# AUTOMARC_AI_PROVIDER=ollama
# AUTOMARC_AI_MODEL=qwen2.5vl
# AUTOMARC_AI_BASE_URL=http://127.0.0.1:11434/v1
# AUTOMARC_VISION_VLM_ENABLED=true

# Opcional: dados padrão da sua biblioteca
AUTOMARC_AGENCY=BR-SpUSP
AUTOMARC_STANDARD=rda
AUTOMARC_CUTTER_TABLE=pha
```

> Chaves digitadas pela interface valem apenas durante a sessão atual; para mantê-las entre reinicializações, use o `.env`. Todas as variáveis aceitas podem ser consultadas em `src/automarc/config.py`.

---

## Um aviso honesto antes de importar em massa

- O OCR local pode perder acentos em capas muito estilizadas, e conversões entre RDA e AACR2 ou sugestões de IA são um apoio — não substituem o olhar do catalogador. Por isso nada é aprovado ou exportado automaticamente.
- Antes de subir centenas de registros de uma vez no seu **Koha**, **Biblivre**, **Pergamum** ou **Sophia**, faça sempre um teste de importação com um lote pequeno (3 a 5 livros) para confirmar os códigos locais da sua instalação.

---

## Estrutura do projeto

```text
src/automarc/
├── config.py / config_store.py  # Configurações (.env + settings.json) e caminhos seguros para _MEIPASS
├── main.py                      # Entrypoint dual HTTP + HTTPS e abertura do navegador
├── data/                        # Tabelas estáticas (PHA, Cutter-Sanborn e artigos não-alfabetáveis)
├── db/                          # SQLite em modo WAL (lotes, fila de revisão e cache com TTL)
├── marc/                        # ISBN, Cutter, normalizador, validador, merger, RDA/AACR2, perfis ILS e IA
├── sources/                     # Cliente Z39.50 em Python puro, SRU, BN Brasil, BrasilAPI, Open Library, Google Books, Wikidata
├── vision/                      # Pipeline em cascata: zxing-cpp -> VLM HTTP -> RapidOCR + parser de CIP/capa
├── mobile/                      # Certificado TLS local, pareamento por QR Code e hub WebSocket
└── web/                         # FastAPI, rotas REST/WS, templates Desktop/Mobile e assets 100% locais
```

---

## Andamento do projeto

- [x] **Fase 1:** Núcleo MARC21, ISBN, Cutter PHA/Cutter-Sanborn, validador e serialização `.mrc`/`.mrk`/`.xml`
- [x] **Fase 2:** Cache/fila em SQLite, conectores Z39.50/SRU/APIs e motor de cruzamento com proveniência
- [x] **Fase 3:** Visão em cascata (`zxing-cpp` → VLM → `RapidOCR`), parser de ficha catalográfica e sugestão por IA
- [x] **Fase 4A:** Servidor dual HTTP/HTTPS, pareamento do celular, API REST/WebSocket, RDA/AACR2 e perfis ILS
- [x] **Fase 4B:** Interface web Desktop, Editor Dual, páginas Mobile e assets 100% locais
- [x] **Fase 5:** Executável e ZIP para Windows x64, GitHub Release e site oficial no GitHub Pages

---

## Licença

Distribuído em domínio público sob a licença [The Unlicense](LICENSE).
