/* Aplicação Desktop Reativa — AutoMARC 2.0 */
function automarcDesktop() {
  const AM = window.AutoMARC;
  const ED = window.AutoMARCEditor;

  return {
    // Estado global
    health: { status: "ok", mobile_enabled: true, http_port: 8000, https_port: 8443 },
    settings: {
      language: "por",
      country: "bl",
      agency: null,
      cutter_table: "pha",
      standard: "rda",
      export_profile: "neutral",
      pergamum_encoding: "utf-8",
      koha_branch: null,
      koha_item_type: null,
      cache_ttl: 86400,
      ai_provider: "disabled",
      ai_model: null,
      ai_api_key: null,
      ai_timeout: 30,
      vision_ocr_enabled: true,
      vision_vlm_enabled: false,
      vision_ocr_min_confidence: 0.5,
    },

    // WebSocket & Mobile
    wsConnected: false,
    wsSocket: null,
    wsRetryMs: 1000,
    wsPingTimer: null,
    mobileCount: 0,
    pairing: null,
    qrHttpUrl: "",
    qrHttpsUrl: "",

    // Lotes e Fila
    batches: [],
    activeBatchId: null,
    items: [],
    selectedItemId: null,
    queueFilter: "all",
    queueSearch: "",
    loadingItems: false,

    // Bancada de Captura
    captureCollapsed: false,
    captureTab: "isbn",
    isbnInput: "",
    isbnBusy: false,
    showTextSearch: false,
    textQuery: { title: "", author: "", year: "", publisher: "", edition: "" },
    textBusy: false,
    imageKind: "unknown",
    imageDragging: false,
    imageBusy: false,
    batchIsbnText: "",
    batchKind: "unknown",
    batchBusy: false,

    // Webcam PC
    webcamActive: false,
    webcamStream: null,
    webcamScanOn: false,
    webcamReader: null,
    webcamControls: null,
    webcamLastScan: {},
    webcamError: "",

    // Editor Dual
    editorMode: "form", // 'form' | 'marc'
    formModel: ED.bookToForm(null),
    marcLeader: "00000nam a22000007c 4500",
    marcRows: [],
    editorDirty: false,
    savingEditor: false,
    aiBusy: false,
    cutterOpen: false,
    cutterTable: "pha",
    cutterCallNumber: "",
    cutterBusy: false,
    standardBusy: false,
    approveBusy: false,
    confirmingReview: false,
    disambigOpen: false,
    editionBusyIdx: null,

    // Modais
    activeModal: null, // 'qr' | 'export' | 'settings' | 'shutdown' | 'batch_create' | 'batch_rename' | 'batch_delete'
    qrTab: "http",
    qrBusy: false,
    batchModalName: "",
    batchModalBusy: false,

    exportOpts: {
      profile: "neutral",
      format: "mrc",
      encoding: "utf-8",
      koha_branch: "",
      koha_item_type: "",
      only_approved: false,
    },
    exportBusy: false,

    settingsDraft: {},
    settingsApiKeyInput: "",
    settingsClearKey: false,
    settingsBusy: false,
    purgeBusy: false,
    shutdownBusy: false,
    serverStopped: false,

    // Toasts
    toasts: [],
    toastSeq: 0,

    // Catálogos auxiliares expostos ao template
    profiles: AM.ILS_PROFILES,
    kindLabels: AM.KIND_LABELS,

    async init() {
      this.setupKeyboardShortcuts();
      await Promise.all([this.loadHealth(), this.loadSettings(), this.loadBatches()]);
      if (this.batches.length === 0) {
        try {
          const created = await AM.apiFetch("/api/batches", {
            method: "POST",
            json: { name: "Lote Principal" },
          });
          this.batches = [created];
        } catch (err) {
          this.notify(err.message, "danger");
        }
      }
      if (this.batches.length > 0) {
        await this.selectBatch(this.batches[0].id, false);
      }
      await this.refreshPairing(true);
      this.connectWs();
      this.$nextTick(() => this.focusIsbn());
    },

    setupKeyboardShortcuts() {
      window.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          if (this.activeModal) {
            this.closeModal();
            return;
          }
          if (this.cutterOpen) {
            this.cutterOpen = false;
            return;
          }
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
          if (this.selectedItem && this.selectedItem.result && !this.activeModal) {
            e.preventDefault();
            this.saveActiveEditor();
          }
          return;
        }
        if (e.altKey && e.key.toLowerCase() === "n") {
          e.preventDefault();
          this.captureCollapsed = false;
          this.captureTab = "isbn";
          this.$nextTick(() => this.focusIsbn());
          return;
        }
        if (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
          e.preventDefault();
          this.stepQueue(e.key === "ArrowDown" ? 1 : -1);
          return;
        }
        const tag = (document.activeElement && document.activeElement.tagName) || "";
        if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(tag) && !this.activeModal) {
          e.preventDefault();
          this.captureCollapsed = false;
          this.captureTab = "isbn";
          this.$nextTick(() => this.focusIsbn());
        }
      });
    },

    focusIsbn() {
      if (this.$refs.isbnInput) {
        this.$refs.isbnInput.focus();
        this.$refs.isbnInput.select();
      }
    },

    notify(message, tone = "info", duration = 4200) {
      const id = ++this.toastSeq;
      this.toasts.push({ id, message, tone });
      setTimeout(() => {
        this.toasts = this.toasts.filter((t) => t.id !== id);
      }, duration);
    },

    // =========================================================================
    // Sistema e Preferências
    // =========================================================================
    async loadHealth() {
      try {
        this.health = await AM.apiFetch("/api/health");
      } catch {
        // Ignorado no boot inicial
      }
    },

    async loadSettings() {
      try {
        this.settings = await AM.apiFetch("/api/settings");
        this.cutterTable = this.settings.cutter_table || "pha";
      } catch (err) {
        this.notify(`Erro ao carregar preferências: ${err.message}`, "danger");
      }
    },

    openSettingsModal() {
      this.settingsDraft = { ...this.settings };
      this.settingsApiKeyInput = "";
      this.settingsClearKey = false;
      this.activeModal = "settings";
    },

    async saveSettings() {
      this.settingsBusy = true;
      try {
        const d = this.settingsDraft;
        const patch = {
          language: (d.language || "por").trim().toLowerCase(),
          country: (d.country || "bl").trim().toLowerCase(),
          agency: d.agency && String(d.agency).trim() ? String(d.agency).trim() : null,
          cutter_table: d.cutter_table,
          standard: d.standard,
          export_profile: d.export_profile,
          pergamum_encoding: d.pergamum_encoding,
          koha_branch: d.koha_branch && String(d.koha_branch).trim() ? String(d.koha_branch).trim() : null,
          koha_item_type: d.koha_item_type && String(d.koha_item_type).trim() ? String(d.koha_item_type).trim() : null,
          cache_ttl: Number(d.cache_ttl ?? 86400),
          ai_provider: d.ai_provider,
          ai_model: d.ai_model && String(d.ai_model).trim() ? String(d.ai_model).trim() : null,
          ai_timeout: Number(d.ai_timeout ?? 30),
          vision_ocr_enabled: Boolean(d.vision_ocr_enabled),
          vision_vlm_enabled: Boolean(d.vision_vlm_enabled),
          vision_ocr_min_confidence: Number(d.vision_ocr_min_confidence ?? 0.5),
        };
        if (this.settingsClearKey) {
          patch.ai_api_key = null;
        } else if (this.settingsApiKeyInput.trim()) {
          patch.ai_api_key = this.settingsApiKeyInput.trim();
        }
        this.settings = await AM.apiFetch("/api/settings", { method: "PATCH", json: patch });
        this.cutterTable = this.settings.cutter_table || "pha";
        this.notify("Configurações salvas.", "success");
        this.closeModal();
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.settingsBusy = false;
      }
    },

    async purgeCache() {
      this.purgeBusy = true;
      try {
        const res = await AM.apiFetch("/api/cache/purge", { method: "POST" });
        this.notify(`Cache limpo: ${res.deleted} registro(s) expirado(s) removido(s).`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.purgeBusy = false;
      }
    },

    async confirmShutdown() {
      this.shutdownBusy = true;
      try {
        await AM.apiFetch("/api/system/shutdown", { method: "POST" });
        this.serverStopped = true;
        this.closeModal();
        const shutdownMsg = window.pywebview
          ? "Encerrando o AutoMARC..."
          : "AutoMARC encerrando... Você já pode fechar esta aba.";
        this.notify(shutdownMsg, "warning", 10000);
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.shutdownBusy = false;
      }
    },

    // =========================================================================
    // WebSocket Desktop
    // =========================================================================
    connectWs() {
      if (this.serverStopped) return;
      if (this.wsSocket) {
        try {
          this.wsSocket.close();
        } catch {
          // ignore
        }
      }
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${location.host}/ws/desktop`);
      this.wsSocket = ws;

      ws.addEventListener("open", () => {
        this.wsConnected = true;
        this.wsRetryMs = 1000;
        clearInterval(this.wsPingTimer);
        this.wsPingTimer = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping" }));
          }
        }, 25000);
      });

      ws.addEventListener("message", (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          this.handleWsEvent(msg);
        } catch {
          // ignore malformed frame
        }
      });

      ws.addEventListener("close", () => {
        this.wsConnected = false;
        clearInterval(this.wsPingTimer);
        if (!this.serverStopped) {
          const wait = this.wsRetryMs;
          this.wsRetryMs = Math.min(this.wsRetryMs * 1.6, 10000);
          setTimeout(() => {
            if (!this.serverStopped) {
              this.connectWs();
              if (this.activeBatchId) this.loadItems(this.activeBatchId, true);
            }
          }, wait);
        }
      });
    },

    async handleWsEvent(evt) {
      switch (evt.type) {
        case "connected":
          this.mobileCount = evt.count ?? 0;
          break;
        case "mobile.connected":
          this.mobileCount = evt.count ?? this.mobileCount + 1;
          this.notify("Celular conectado à bancada.", "success");
          break;
        case "mobile.disconnected":
          this.mobileCount = evt.count ?? 0;
          break;
        case "batch.created":
        case "batch.updated":
        case "batch.deleted":
          await this.loadBatches();
          if (evt.type === "batch.deleted" && evt.batch_id === this.activeBatchId) {
            this.activeBatchId = this.batches.length ? this.batches[0].id : null;
            this.items = [];
            this.selectedItemId = null;
            if (this.activeBatchId) await this.loadItems(this.activeBatchId);
          }
          break;
        case "item.pending":
        case "item.updated":
          if (evt.batch_id === this.activeBatchId && evt.item_id) {
            await this.refreshSingleItem(evt.item_id);
          }
          break;
        case "item.deleted":
          if (evt.batch_id === this.activeBatchId) {
            this.items = this.items.filter((i) => i.id !== evt.item_id);
            if (this.selectedItemId === evt.item_id) {
              this.selectItem(this.filteredItems[0] ? this.filteredItems[0].id : null);
            }
          }
          break;
        case "export.ready":
          if (evt.batch_id === this.activeBatchId) {
            await this.loadItems(this.activeBatchId, true);
          }
          break;
        case "settings.updated":
          await this.loadSettings();
          break;
        case "error":
          if (evt.message) this.notify(evt.message, "warning");
          break;
        default:
          break;
      }
    },

    sendMobileCaptureRequest(kind = "unknown") {
      if (!this.wsSocket || this.wsSocket.readyState !== WebSocket.OPEN) {
        this.notify("WebSocket desconectado.", "warning");
        return;
      }
      this.wsSocket.send(JSON.stringify({ type: "capture.request", kind }));
      this.notify(`Pedido de captura (${AM.KIND_LABELS[kind] || kind}) enviado ao celular.`, "info");
    },

    // =========================================================================
    // Lotes
    // =========================================================================
    get activeBatch() {
      return this.batches.find((b) => b.id === this.activeBatchId) || null;
    },

    async loadBatches() {
      try {
        this.batches = await AM.apiFetch("/api/batches");
      } catch (err) {
        this.notify(`Erro ao listar lotes: ${err.message}`, "danger");
      }
    },

    async selectBatch(batchId, syncMobile = true) {
      const id = Number(batchId);
      if (!id) return;
      this.activeBatchId = id;
      this.selectedItemId = null;
      this.editorDirty = false;
      this.confirmingReview = false;
      await this.loadItems(id);
      if (this.items.length > 0) {
        this.selectItem(this.items[0].id);
      }
      if (syncMobile && this.pairing && this.pairing.batch_id !== id) {
        if (this.mobileCount === 0) {
          await this.rotatePairing(true);
        } else {
          this.notify("O celular ainda está pareado no lote anterior. Use 'Conectar Celular' para sincronizar.", "warning", 6000);
        }
      }
    },

    openBatchModal(mode) {
      if (mode === "batch_create") {
        this.batchModalName = "";
      } else if (mode === "batch_rename" && this.activeBatch) {
        this.batchModalName = this.activeBatch.name;
      }
      this.activeModal = mode;
    },

    async submitBatchModal() {
      const name = this.batchModalName.trim();
      if (!name && this.activeModal !== "batch_delete") {
        this.notify("Informe o nome do lote.", "warning");
        return;
      }
      this.batchModalBusy = true;
      try {
        if (this.activeModal === "batch_create") {
          const created = await AM.apiFetch("/api/batches", { method: "POST", json: { name } });
          await this.loadBatches();
          await this.selectBatch(created.id, true);
          this.notify(`Lote "${created.name}" criado.`, "success");
        } else if (this.activeModal === "batch_rename" && this.activeBatchId) {
          const updated = await AM.apiFetch(`/api/batches/${this.activeBatchId}`, {
            method: "PATCH",
            json: { name },
          });
          await this.loadBatches();
          this.notify(`Lote renomeado para "${updated.name}".`, "success");
        } else if (this.activeModal === "batch_delete" && this.activeBatchId) {
          const delId = this.activeBatchId;
          await AM.apiFetch(`/api/batches/${delId}`, { method: "DELETE" });
          await this.loadBatches();
          this.items = [];
          this.selectedItemId = null;
          if (this.batches.length > 0) {
            await this.selectBatch(this.batches[0].id, false);
          } else {
            this.activeBatchId = null;
          }
          await this.refreshPairing(true);
          this.notify("Lote excluído.", "info");
        }
        this.closeModal();
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.batchModalBusy = false;
      }
    },

    // =========================================================================
    // Fila de Itens
    // =========================================================================
    async loadItems(batchId, keepSelection = false) {
      this.loadingItems = true;
      try {
        const list = await AM.apiFetch(`/api/batches/${batchId}/items`);
        this.items = list;
        if (keepSelection && this.selectedItemId) {
          const current = this.items.find((i) => i.id === this.selectedItemId);
          if (current && !this.editorDirty) {
            this.syncEditorFromItem(current);
          }
        }
      } catch (err) {
        this.notify(`Erro ao carregar fila: ${err.message}`, "danger");
      } finally {
        this.loadingItems = false;
      }
    },

    async refreshSingleItem(itemId) {
      try {
        const item = await AM.apiFetch(`/api/items/${itemId}`);
        if (item.batch_id !== this.activeBatchId) return;
        const idx = this.items.findIndex((i) => i.id === item.id);
        if (idx >= 0) {
          this.items.splice(idx, 1, item);
        } else {
          this.items.push(item);
        }
        if (this.selectedItemId === null) {
          this.selectItem(item.id);
        } else if (this.selectedItemId === item.id && !this.editorDirty) {
          this.syncEditorFromItem(item);
        }
      } catch {
        // item pode ter sido excluído
      }
    },

    get queueCounts() {
      const c = { all: this.items.length, pending: 0, review: 0, approved: 0, error: 0, exported: 0 };
      for (const item of this.items) {
        if (c[item.status] !== undefined) c[item.status]++;
      }
      return c;
    },

    get batchProgress() {
      const total = this.items.length;
      const pending = this.queueCounts.pending;
      const done = total - pending;
      const pct = total > 0 ? Math.round((done / total) * 100) : 0;
      return { total, pending, done, pct };
    },

    get filteredItems() {
      const q = this.queueSearch.trim().toLowerCase();
      return this.items.filter((item) => {
        if (this.queueFilter !== "all" && item.status !== this.queueFilter) return false;
        if (!q) return true;
        const title = this.itemTitle(item).toLowerCase();
        const isbn = this.itemIsbn(item).toLowerCase();
        const authors = ((item.result && item.result.book && item.result.book.authors) || [])
          .join(" ")
          .toLowerCase();
        return title.includes(q) || isbn.includes(q) || authors.includes(q) || String(item.id) === q;
      });
    },

    get selectedItem() {
      return this.items.find((i) => i.id === this.selectedItemId) || null;
    },

    selectItem(itemId) {
      this.selectedItemId = itemId;
      this.confirmingReview = false;
      this.cutterOpen = false;
      const item = this.selectedItem;
      this.syncEditorFromItem(item);
    },

    stepQueue(delta) {
      const list = this.filteredItems;
      if (!list.length) return;
      const idx = list.findIndex((i) => i.id === this.selectedItemId);
      const next = idx < 0 ? 0 : Math.max(0, Math.min(list.length - 1, idx + delta));
      this.selectItem(list[next].id);
    },

    syncEditorFromItem(item) {
      this.editorDirty = false;
      if (!item || !item.result) {
        this.formModel = ED.bookToForm(null);
        this.marcLeader = "00000nam a22000007c 4500";
        this.marcRows = [];
        return;
      }
      this.formModel = ED.bookToForm(item.result.book);
      const rec = ED.recordToEditor(item.result.record);
      this.marcLeader = rec.leader;
      this.marcRows = rec.rows;
      this.cutterCallNumber = item.result.book.call_number || item.result.book.ddc || "";
    },

    async deleteItem(itemId, evt) {
      if (evt) evt.stopPropagation();
      try {
        await AM.apiFetch(`/api/items/${itemId}`, { method: "DELETE" });
        this.items = this.items.filter((i) => i.id !== itemId);
        if (this.selectedItemId === itemId) {
          this.selectItem(this.filteredItems[0] ? this.filteredItems[0].id : null);
        }
        this.notify("Item removido da fila.", "info");
      } catch (err) {
        this.notify(err.message, "danger");
      }
    },

    // Helpers de exibição da fila
    itemTitle(item) {
      if (item.result && item.result.book && item.result.book.title) {
        return item.result.book.title;
      }
      if (item.query) {
        if (item.query.title) return item.query.title;
        if (item.query.isbn) return `ISBN ${item.query.isbn}`;
        if (item.query.image) {
          const kind = AM.KIND_LABELS[item.query.kind] || "Imagem";
          return `Foto (${kind}) #${item.id}`;
        }
      }
      return `Item #${item.id}`;
    },

    itemIsbn(item) {
      if (item.result && item.result.book && item.result.book.isbns && item.result.book.isbns.length) {
        return item.result.book.isbns[0];
      }
      return (item.query && item.query.isbn) || "";
    },

    itemCover(item) {
      return (item.result && item.result.cover_url) || null;
    },

    statusLabel(status) {
      return (AM.STATUS_META[status] && AM.STATUS_META[status].label) || status;
    },

    statusClass(status) {
      return (AM.STATUS_META[status] && AM.STATUS_META[status].cls) || "badge-neutral";
    },

    plural(n, singular, plural) {
      return `${n} ${n === 1 ? singular : plural}`;
    },

    itemYear(item) {
      return item && item.result && item.result.book && item.result.book.year
        ? String(item.result.book.year)
        : "";
    },

    itemAiCount(item) {
      return item && item.result ? ED.countPendingAi(item.result) : 0;
    },

    itemValidation(item) {
      return item && item.result ? ED.countValidation(item.result) : { errors: 0, warnings: 0, issues: [] };
    },

    // =========================================================================
    // Captura: ISBN, Texto, Imagem, Webcam, Lote
    // =========================================================================
    async submitIsbn() {
      const raw = this.isbnInput.trim();
      if (!raw || !this.activeBatchId) return;
      this.isbnBusy = true;
      try {
        const item = await AM.apiFetch(`/api/batches/${this.activeBatchId}/isbn`, {
          method: "POST",
          json: { isbn: raw },
        });
        this.isbnInput = "";
        this.upsertItem(item);
        this.notify(`ISBN ${raw} enfileirado (#${item.id}).`, "success", 2400);
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.isbnBusy = false;
        this.$nextTick(() => this.focusIsbn());
      }
    },

    async submitTextSearch() {
      if (!this.activeBatchId) return;
      const body = {};
      if (this.textQuery.title.trim()) body.title = this.textQuery.title.trim();
      if (this.textQuery.author.trim()) body.author = this.textQuery.author.trim();
      if (this.textQuery.publisher.trim()) body.publisher = this.textQuery.publisher.trim();
      if (this.textQuery.edition.trim()) body.edition = this.textQuery.edition.trim();
      if (String(this.textQuery.year || "").trim()) {
        body.year = Number.parseInt(String(this.textQuery.year).trim(), 10);
      }
      if (!body.title && !body.author) {
        this.notify("Informe pelo menos Título ou Autor.", "warning");
        return;
      }
      this.textBusy = true;
      try {
        const item = await AM.apiFetch(`/api/batches/${this.activeBatchId}/text`, {
          method: "POST",
          json: body,
        });
        this.upsertItem(item);
        this.textQuery = { title: "", author: "", year: "", publisher: "", edition: "" };
        this.notify(`Busca bibliográfica enfileirada (#${item.id}).`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.textBusy = false;
      }
    },

    async uploadSingleImage(file) {
      if (!file || !this.activeBatchId) return;
      this.imageBusy = true;
      try {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("kind", this.imageKind);
        const item = await AM.apiFetch(`/api/batches/${this.activeBatchId}/image`, {
          method: "POST",
          body: fd,
        });
        this.upsertItem(item);
        this.notify(`Foto enviada para análise (#${item.id}).`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.imageBusy = false;
      }
    },

    onSingleImageInput(evt) {
      const file = evt.target.files && evt.target.files[0];
      if (file) this.uploadSingleImage(file);
      evt.target.value = "";
    },

    onDropImage(evt) {
      this.imageDragging = false;
      const files = Array.from(evt.dataTransfer.files || []).filter((f) => f.type.startsWith("image/"));
      if (files.length === 1) {
        this.uploadSingleImage(files[0]);
      } else if (files.length > 1) {
        this.uploadMultiplePhotos(files);
      }
    },

    async startWebcam() {
      this.webcamError = "";
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        this.webcamError = "Navegador sem acesso à webcam neste contexto.";
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment", width: { ideal: 1280 }, height: { ideal: 720 } },
          audio: false,
        });
        this.webcamStream = stream;
        this.webcamActive = true;
        await this.$nextTick();
        if (this.$refs.pcWebcamVideo) {
          this.$refs.pcWebcamVideo.srcObject = stream;
          await this.$refs.pcWebcamVideo.play();
        }
      } catch (err) {
        this.webcamError = `Não foi possível iniciar a webcam: ${err.message || "permissão negada"}`;
      }
    },

    stopWebcam() {
      this.stopWebcamBarcodeScan();
      if (this.webcamStream) {
        this.webcamStream.getTracks().forEach((t) => t.stop());
        this.webcamStream = null;
      }
      this.webcamActive = false;
    },

    async toggleWebcamBarcodeScan() {
      if (this.webcamScanOn) {
        this.stopWebcamBarcodeScan();
        return;
      }
      if (!this.webcamActive || !this.webcamStream || !window.ZXingBrowser) {
        this.notify("Ative a webcam primeiro.", "warning");
        return;
      }
      try {
        const reader = new window.ZXingBrowser.BrowserMultiFormatOneDReader();
        this.webcamReader = reader;
        this.webcamScanOn = true;
        this.webcamControls = await reader.decodeFromStream(
          this.webcamStream,
          this.$refs.pcWebcamVideo,
          (result) => {
            if (!result) return;
            const text = AM.cleanIsbnDigits(result.getText());
            if (!AM.isValidIsbn13(text)) return;
            const now = Date.now();
            if (this.webcamLastScan[text] && now - this.webcamLastScan[text] < 4000) return;
            this.webcamLastScan[text] = now;
            AM.playScanBeep(true);
            this.enqueueIsbnDirect(text);
          }
        );
      } catch (err) {
        this.webcamScanOn = false;
        this.notify(`Erro no leitor ZXing: ${err.message}`, "danger");
      }
    },

    stopWebcamBarcodeScan() {
      if (this.webcamControls) {
        try {
          this.webcamControls.stop();
        } catch {
          // ignore
        }
        this.webcamControls = null;
      }
      this.webcamScanOn = false;
    },

    async enqueueIsbnDirect(isbn) {
      if (!this.activeBatchId) return;
      try {
        const item = await AM.apiFetch(`/api/batches/${this.activeBatchId}/isbn`, {
          method: "POST",
          json: { isbn },
        });
        this.upsertItem(item);
        this.notify(`Webcam leu ISBN ${isbn} (#${item.id}).`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      }
    },

    async captureWebcamFrame() {
      const video = this.$refs.pcWebcamVideo;
      if (!video || !video.videoWidth) return;
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      canvas.toBlob(
        async (blob) => {
          if (!blob) return;
          const file = new File([blob], `webcam-${Date.now()}.jpg`, { type: "image/jpeg" });
          await this.uploadSingleImage(file);
        },
        "image/jpeg",
        0.92
      );
    },

    async submitBatchIsbns() {
      if (!this.activeBatchId) return;
      const lines = this.batchIsbnText
        .split(/[\r\n,;]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      if (!lines.length) {
        this.notify("Cole ao menos um ISBN (um por linha).", "warning");
        return;
      }
      const csvContent = "isbn\n" + lines.join("\n") + "\n";
      const file = new File([csvContent], "isbns.csv", { type: "text/csv" });
      await this.uploadCsvFile(file, true);
    },

    async onCsvFileInput(evt) {
      const file = evt.target.files && evt.target.files[0];
      evt.target.value = "";
      if (!file) return;
      const text = await file.text();
      const firstLine = text.split(/\r?\n/, 1)[0] || "";
      const known = new Set(["isbn", "title", "author", "year", "edition", "publisher", "limit"]);
      const cols = firstLine
        .replace(/^\uFEFF/, "")
        .split(/[;,]/)
        .map((c) => c.trim().toLowerCase())
        .filter(Boolean);
      const hasHeader = cols.length > 0 && cols.every((c) => known.has(c));
      if (hasHeader) {
        await this.uploadCsvFile(file, false);
      } else {
        // Arquivo .txt simples com um ISBN por linha
        const lines = text
          .split(/\r?\n/)
          .map((l) => l.trim())
          .filter(Boolean);
        const wrapped = new File(["isbn\n" + lines.join("\n") + "\n"], "lista.csv", { type: "text/csv" });
        await this.uploadCsvFile(wrapped, false);
      }
    },

    async uploadCsvFile(file, clearTextarea) {
      if (!this.activeBatchId) return;
      this.batchBusy = true;
      try {
        const fd = new FormData();
        fd.append("file", file);
        const created = await AM.apiFetch(`/api/batches/${this.activeBatchId}/csv`, {
          method: "POST",
          body: fd,
        });
        created.forEach((it) => this.upsertItem(it));
        if (clearTextarea) this.batchIsbnText = "";
        this.notify(`${created.length} consulta(s) enfileirada(s) em lote.`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.batchBusy = false;
      }
    },

    async onMultiPhotosInput(evt) {
      const files = Array.from(evt.target.files || []);
      evt.target.value = "";
      if (files.length) await this.uploadMultiplePhotos(files);
    },

    async uploadMultiplePhotos(files) {
      if (!this.activeBatchId) return;
      if (files.length > 20) {
        this.notify("Envie no máximo 20 fotos por lote.", "warning");
        return;
      }
      this.batchBusy = true;
      try {
        const fd = new FormData();
        files.forEach((f) => fd.append("files", f));
        fd.append("kind", this.batchKind);
        const created = await AM.apiFetch(`/api/batches/${this.activeBatchId}/photos`, {
          method: "POST",
          body: fd,
        });
        created.forEach((it) => this.upsertItem(it));
        this.notify(`${created.length} foto(s) enfileirada(s) para análise.`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.batchBusy = false;
      }
    },

    upsertItem(item) {
      const idx = this.items.findIndex((i) => i.id === item.id);
      if (idx >= 0) this.items.splice(idx, 1, item);
      else this.items.push(item);
      if (this.selectedItemId === null) this.selectItem(item.id);
    },

    // =========================================================================
    // Editor Dual, Desambiguação, IA, Cutter, Norma e Aprovação
    // =========================================================================
    get currentStandard() {
      const item = this.selectedItem;
      return item && item.result ? ED.detectStandard(item.result.record) : "rda";
    },

    get currentCutter() {
      const item = this.selectedItem;
      return item && item.result ? ED.extractCutter(item.result.record) : "";
    },

    get selectedValidation() {
      return this.itemValidation(this.selectedItem);
    },

    get approvalBlocker() {
      const item = this.selectedItem;
      if (!item || !item.result) return "Registro indisponível.";
      if (this.editorDirty) return "Salve as alterações antes de aprovar.";
      if (this.selectedValidation.errors > 0) {
        return `Corrija ${this.selectedValidation.errors} erro(s) MARC21 antes de aprovar.`;
      }
      if ((item.result.book.title || "").includes("[Título não identificado]")) {
        return "Substitua o título provisório antes de aprovar.";
      }
      return "";
    },

    sourceLabel(src) {
      return AM.sourceLabel(src);
    },

    fieldProvenance(tags, subfield = null) {
      const item = this.selectedItem;
      return item && item.result ? ED.provenanceForTags(item.result, tags, subfield) : [];
    },

    fieldHasAiReview(tags, subfield = null) {
      const item = this.selectedItem;
      return item && item.result ? ED.hasAiReview(item.result, tags, subfield) : false;
    },

    rowProvenance(row) {
      const item = this.selectedItem;
      return item && item.result ? ED.provenanceForRow(item.result, row.tag, row.occurrence) : [];
    },

    rowHasAiReview(row) {
      const item = this.selectedItem;
      return item && item.result ? ED.rowHasAiReview(item.result, row.tag, row.occurrence) : false;
    },

    switchEditorMode(mode) {
      if (this.editorMode === mode) return;
      if (this.editorDirty) {
        this.notify("Salve ou descarte as alterações antes de trocar de aba.", "warning");
        return;
      }
      this.editorMode = mode;
    },

    markDirty() {
      this.editorDirty = true;
      this.confirmingReview = false;
    },

    discardChanges() {
      this.syncEditorFromItem(this.selectedItem);
      this.notify("Alterações descartadas.", "info");
    },

    async saveActiveEditor() {
      if (this.editorMode === "form") await this.saveForm();
      else await this.saveMarc();
    },

    async saveForm() {
      const item = this.selectedItem;
      if (!item || !item.result) return;
      this.savingEditor = true;
      try {
        const payload = ED.formToBook(this.formModel);
        const updated = await AM.apiFetch(`/api/items/${item.id}/form`, {
          method: "PUT",
          json: payload,
        });
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        this.notify("Formulário salvo e MARC21 atualizado.", "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.savingEditor = false;
      }
    },

    async saveMarc() {
      const item = this.selectedItem;
      if (!item || !item.result) return;
      this.savingEditor = true;
      try {
        const record = ED.editorToRecord(this.marcLeader, this.marcRows);
        const updated = await AM.apiFetch(`/api/items/${item.id}/marc`, {
          method: "PUT",
          json: { record },
        });
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        this.notify("Tabela MARC21 salva e sincronizada.", "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.savingEditor = false;
      }
    },

    // Manipulação de linhas MARC21
    onMarcTagChange(row) {
      const tag = String(row.tag || "").trim();
      const ctrl = ED.isControlTag(tag);
      row.isControl = ctrl;
      if (!ctrl && (!row.subfields || row.subfields.length === 0)) {
        row.subfields = [{ uid: `sf-${Date.now()}`, code: "a", value: "" }];
      }
      this.markDirty();
    },

    addMarcField() {
      this.marcRows.push({
        uid: `r-${Date.now()}-${Math.random()}`,
        tag: "500",
        occurrence: 0,
        isControl: false,
        controlValue: "",
        ind1: " ",
        ind2: " ",
        subfields: [{ uid: `sf-${Date.now()}`, code: "a", value: "" }],
      });
      this.markDirty();
    },

    removeMarcField(index) {
      this.marcRows.splice(index, 1);
      this.markDirty();
    },

    addSubfield(row) {
      row.subfields.push({ uid: `sf-${Date.now()}-${Math.random()}`, code: "a", value: "" });
      this.markDirty();
    },

    removeSubfield(row, sIdx) {
      row.subfields.splice(sIdx, 1);
      this.markDirty();
    },

    async selectEdition(index) {
      const item = this.selectedItem;
      if (!item) return;
      this.editionBusyIdx = index;
      try {
        const updated = await AM.apiFetch(`/api/items/${item.id}/edition`, {
          method: "POST",
          json: { index },
        });
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        this.notify("Edição alternativa selecionada.", "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.editionBusyIdx = null;
      }
    },

    async runAiSuggest() {
      const item = this.selectedItem;
      if (!item || !item.result) return;
      if (this.settings.ai_provider === "disabled") {
        this.notify("IA desativada. Configure um provedor (Gemini, OpenAI ou Ollama) em Configurações.", "warning", 5500);
        return;
      }
      this.aiBusy = true;
      try {
        const before = JSON.stringify(item.result.record);
        const updated = await AM.apiFetch(`/api/items/${item.id}/ai`, {
          method: "POST",
          json: { tags: ["082", "650", "520"] },
        });
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        const after = JSON.stringify(updated.result.record);
        if (before === after) {
          this.notify("Nenhuma lacuna elegível (082, 650, 520) precisou de sugestão.", "info");
        } else {
          this.notify("Sugestões de IA aplicadas. Revise os campos destacados em âmbar.", "success", 5000);
        }
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.aiBusy = false;
      }
    },

    async recalculateCutter() {
      const item = this.selectedItem;
      if (!item || !item.result) return;
      this.cutterBusy = true;
      try {
        const body = { table: this.cutterTable };
        if (this.cutterCallNumber.trim()) body.call_number = this.cutterCallNumber.trim();
        const updated = await AM.apiFetch(`/api/items/${item.id}/cutter`, {
          method: "POST",
          json: body,
        });
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        this.cutterOpen = false;
        this.notify(`Cutter recalculado (${this.currentCutter}).`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.cutterBusy = false;
      }
    },

    async changeStandard(standard) {
      const item = this.selectedItem;
      if (!item || !item.result || this.currentStandard === standard) return;
      this.standardBusy = true;
      try {
        const updated = await AM.apiFetch(`/api/items/${item.id}/standard`, {
          method: "POST",
          json: { standard },
        });
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        this.notify(`Registro convertido para ${standard.toUpperCase()}.`, "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.standardBusy = false;
      }
    },

    async approveRecord(forceConfirm = false) {
      const item = this.selectedItem;
      if (!item || !item.result || this.approvalBlocker) return;
      if (item.result.needs_review && !forceConfirm) {
        this.confirmingReview = true;
        return;
      }
      this.approveBusy = true;
      try {
        const updated = await AM.apiFetch(`/api/items/${item.id}/approve`, {
          method: "POST",
          json: { confirm_review: true },
        });
        this.confirmingReview = false;
        this.upsertItem(updated);
        this.syncEditorFromItem(updated);
        this.notify("Registro aprovado e pronto para exportação.", "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.approveBusy = false;
      }
    },

    // =========================================================================
    // Pareamento Mobile (QR Code)
    // =========================================================================
    setQrUrls(pair) {
      if (this.qrHttpUrl) URL.revokeObjectURL(this.qrHttpUrl);
      if (this.qrHttpsUrl) URL.revokeObjectURL(this.qrHttpsUrl);
      this.qrHttpUrl = pair ? AM.svgToBlobUrl(pair.http_qr_svg) : "";
      this.qrHttpsUrl = pair ? AM.svgToBlobUrl(pair.https_qr_svg) : "";
    },

    async refreshPairing(silent = false) {
      try {
        const pair = await AM.apiFetch("/api/mobile/pairing");
        this.pairing = pair;
        this.setQrUrls(pair);
      } catch (err) {
        if (err.status === 404) {
          this.pairing = null;
          this.setQrUrls(null);
        } else if (!silent) {
          this.notify(err.message, "danger");
        }
      }
    },

    async openQrModal() {
      this.activeModal = "qr";
      this.qrTab = "http";
      await this.refreshPairing(true);
      if (!this.pairing && this.activeBatchId && this.health.mobile_enabled) {
        await this.rotatePairing(true);
      }
    },

    async rotatePairing(silent = false) {
      if (!this.activeBatchId) {
        this.notify("Crie ou selecione um lote antes de parear o celular.", "warning");
        return;
      }
      this.qrBusy = true;
      try {
        const pair = await AM.apiFetch("/api/mobile/pairing", {
          method: "POST",
          json: { batch_id: this.activeBatchId },
        });
        this.pairing = pair;
        this.setQrUrls(pair);
        if (!silent) this.notify("Novo QR Code / Token gerado para o lote ativo.", "success");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.qrBusy = false;
      }
    },

    async revokePairing() {
      this.qrBusy = true;
      try {
        await AM.apiFetch("/api/mobile/pairing", { method: "DELETE" });
        this.pairing = null;
        this.setQrUrls(null);
        this.notify("Pareamento revogado e celulares desconectados.", "info");
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.qrBusy = false;
      }
    },

    async copyText(text) {
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        this.notify("Link copiado para a área de transferência.", "success", 2200);
      } catch {
        this.notify("Não foi possível copiar automaticamente.", "warning");
      }
    },

    pairedBatchName() {
      if (!this.pairing) return "—";
      const b = this.batches.find((x) => x.id === this.pairing.batch_id);
      return b ? b.name : `Lote #${this.pairing.batch_id}`;
    },

    formatExpiry(iso) {
      return AM.formatTime(iso);
    },

    // =========================================================================
    // Exportação por Perfil de ILS
    // =========================================================================
    openExportModal() {
      this.exportOpts = {
        profile: this.settings.export_profile || "neutral",
        format: "mrc",
        encoding: this.settings.pergamum_encoding || "utf-8",
        koha_branch: this.settings.koha_branch || "",
        koha_item_type: this.settings.koha_item_type || "",
        only_approved: false,
      };
      this.activeModal = "export";
    },

    get exportEligibleItems() {
      return this.items.filter((i) =>
        this.exportOpts.only_approved
          ? i.status === "approved"
          : i.status === "approved" || i.status === "exported"
      );
    },

    async runExport() {
      if (!this.activeBatchId) return;
      const eligible = this.exportEligibleItems;
      if (!eligible.length) {
        this.notify("Nenhum registro aprovado disponível para exportação neste lote.", "warning");
        return;
      }
      this.exportBusy = true;
      try {
        const body = {
          format: this.exportOpts.format,
          profile: this.exportOpts.profile,
        };
        if (this.exportOpts.profile === "pergamum" && this.exportOpts.format === "mrc") {
          body.encoding = this.exportOpts.encoding || "utf-8";
        }
        if (this.exportOpts.profile === "koha") {
          if (this.exportOpts.koha_branch.trim()) body.koha_branch = this.exportOpts.koha_branch.trim();
          if (this.exportOpts.koha_item_type.trim()) body.koha_item_type = this.exportOpts.koha_item_type.trim();
        }
        if (this.exportOpts.only_approved) {
          body.item_ids = eligible.map((i) => i.id);
        }
        const resp = await fetch(`/api/batches/${this.activeBatchId}/export`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!resp.ok) {
          let payload = null;
          try {
            payload = await resp.json();
          } catch {
            payload = null;
          }
          throw new Error(AM.extractError(payload, `Erro na exportação (HTTP ${resp.status})`));
        }
        const blob = await resp.blob();
        const fallback = `automarc-${this.activeBatchId}-${body.profile}.${body.format}`;
        const filename = AM.parseFilename(resp.headers.get("content-disposition"), fallback);
        const count = resp.headers.get("x-record-count") || eligible.length;
        const saveResult = await AM.triggerDownload(blob, filename);
        if (saveResult && saveResult.cancelled) {
          this.notify("Exportação cancelada pelo usuário.", "info", 3000);
        } else {
          const destino = (saveResult && saveResult.path) || filename;
          this.notify(`Exportação concluída: ${count} registro(s) salvo(s) em ${destino}.`, "success", 5000);
          this.closeModal();
        }
        await this.loadItems(this.activeBatchId, true);
      } catch (err) {
        this.notify(err.message, "danger");
      } finally {
        this.exportBusy = false;
      }
    },

    closeModal() {
      this.activeModal = null;
    },
  };
}
