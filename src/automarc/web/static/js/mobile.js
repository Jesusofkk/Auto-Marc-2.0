/* Modo 1 — Câmera Nativa HTTP (/mobile) */
function automarcMobile() {
  const AM = window.AutoMARC;

  return {
    token: "",
    batchId: null,
    connected: false,
    expired: false,
    ws: null,
    wsPing: null,
    wsRetryMs: 1200,

    kind: "unknown",
    uploading: false,
    isbnInput: "",
    isbnBusy: false,
    pcRequestKind: null,
    feedback: null, // { tone: 'success'|'danger'|'warning', text: '' }
    history: [],

    kinds: [
      { id: "unknown", label: "Automático" },
      { id: "cover", label: "Capa" },
      { id: "cip", label: "Ficha CIP" },
      { id: "back_cover", label: "Contracapa" },
    ],

    init() {
      const hashParams = new URLSearchParams((location.hash || "").replace(/^#/, ""));
      const searchParams = new URLSearchParams(location.search || "");
      this.token = hashParams.get("token") || searchParams.get("token") || "";
      const b = hashParams.get("batch_id") || searchParams.get("batch_id");
      this.batchId = b ? Number(b) : null;

      if (location.hash || location.search) {
        try {
          history.replaceState(null, "", location.pathname);
        } catch {
          // ignore
        }
      }

      if (!this.token) {
        this.expired = true;
        return;
      }
      this.connectWs();
    },

    kindLabel(k) {
      return AM.KIND_LABELS[k] || "Automático";
    },

    showFeedback(text, tone = "success") {
      this.feedback = { text, tone };
      setTimeout(() => {
        if (this.feedback && this.feedback.text === text) {
          this.feedback = null;
        }
      }, 4500);
    },

    connectWs() {
      if (this.expired || !this.token) return;
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${location.host}/ws/mobile`);
      this.ws = ws;

      ws.addEventListener("open", () => {
        ws.send(JSON.stringify({ token: this.token }));
      });

      ws.addEventListener("message", (evt) => {
        let msg;
        try {
          msg = JSON.parse(evt.data);
        } catch {
          return;
        }
        if (msg.type === "connected") {
          this.connected = true;
          this.wsRetryMs = 1200;
          if (msg.batch_id) this.batchId = msg.batch_id;
          clearInterval(this.wsPing);
          this.wsPing = setInterval(() => {
            if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping" }));
          }, 25000);
        } else if (msg.type === "capture.request") {
          this.kind = msg.kind || "unknown";
          this.pcRequestKind = this.kind;
          if (navigator.vibrate) navigator.vibrate([40, 40, 40]);
          this.showFeedback(`PC solicitou captura: ${this.kindLabel(this.kind)}`, "warning");
        } else if (msg.type === "capture.accepted" && msg.item_id) {
          const entry = this.history.find((h) => h.itemId === msg.item_id);
          if (entry) entry.status = "Aceito pelo PC";
        }
      });

      ws.addEventListener("close", (evt) => {
        this.connected = false;
        clearInterval(this.wsPing);
        if (evt.code === 4001) {
          this.expired = true;
          return;
        }
        if (!this.expired) {
          const wait = this.wsRetryMs;
          this.wsRetryMs = Math.min(this.wsRetryMs * 1.5, 8000);
          setTimeout(() => this.connectWs(), wait);
        }
      });
    },

    async onFileSelected(evt) {
      const file = evt.target.files && evt.target.files[0];
      evt.target.value = "";
      if (!file || this.expired) return;

      this.uploading = true;
      this.pcRequestKind = null;
      const entry = {
        uid: Date.now(),
        label: `Foto (${this.kindLabel(this.kind)})`,
        itemId: null,
        status: "Enviando...",
        tone: "badge-info",
        time: new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      };
      this.history.unshift(entry);
      if (this.history.length > 20) this.history.pop();

      try {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("kind", this.kind);
        const receipt = await AM.apiFetch("/api/mobile/capture", {
          method: "POST",
          headers: { Authorization: `Bearer ${this.token}` },
          body: fd,
        });
        entry.itemId = receipt.item_id;
        entry.status = `Enviado (#${receipt.item_id})`;
        entry.tone = "badge-success";
        if (navigator.vibrate) navigator.vibrate(60);
        this.showFeedback(`Foto enviada para o PC (#${receipt.item_id}).`, "success");
      } catch (err) {
        entry.status = err.message;
        entry.tone = "badge-danger";
        if (err.status === 401) this.expired = true;
        this.showFeedback(err.message, "danger");
      } finally {
        this.uploading = false;
      }
    },

    async submitIsbn() {
      const raw = this.isbnInput.trim();
      if (!raw || this.expired) return;
      this.isbnBusy = true;
      const entry = {
        uid: Date.now(),
        label: `ISBN ${raw}`,
        itemId: null,
        status: "Enviando...",
        tone: "badge-info",
        time: new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      };
      this.history.unshift(entry);
      if (this.history.length > 20) this.history.pop();

      try {
        const receipt = await AM.apiFetch("/api/mobile/isbn", {
          method: "POST",
          headers: { Authorization: `Bearer ${this.token}` },
          json: { isbn: raw },
        });
        this.isbnInput = "";
        entry.itemId = receipt.item_id;
        entry.status = `Enviado (#${receipt.item_id})`;
        entry.tone = "badge-success";
        if (navigator.vibrate) navigator.vibrate(60);
        this.showFeedback(`ISBN ${raw} enviado (#${receipt.item_id}).`, "success");
      } catch (err) {
        entry.status = err.message;
        entry.tone = "badge-danger";
        if (err.status === 401) this.expired = true;
        this.showFeedback(err.message, "danger");
      } finally {
        this.isbnBusy = false;
      }
    },
  };
}
