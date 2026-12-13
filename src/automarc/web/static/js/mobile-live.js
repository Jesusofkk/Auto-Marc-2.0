/* Modo 2 — Scanner Contínuo ao Vivo HTTPS (/mobile/live) */
function automarcMobileLive() {
  const AM = window.AutoMARC;

  return {
    token: "",
    batchId: null,
    connected: false,
    expired: false,
    ws: null,
    wsPing: null,
    wsRetryMs: 1200,

    // Câmera e Scanner ZXing
    cameraReady: false,
    fallbackReason: "",
    stream: null,
    videoTrack: null,
    readerControls: null,
    torchSupported: false,
    torchOn: false,
    soundOn: true,
    scannedFlash: false,
    lastScans: {}, // isbn -> timestamp ms (debounce 4s)

    // Captura de foto de capa/ficha
    kind: "cover",
    capturingPhoto: false,
    pcRequestKind: null,

    // Toast & Histórico
    banner: null, // { text, isError }
    showHistory: false,
    history: [],

    kinds: [
      { id: "unknown", label: "Automático" },
      { id: "cover", label: "Capa" },
      { id: "cip", label: "Ficha CIP" },
      { id: "back_cover", label: "Contracapa" },
    ],

    async init() {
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
      await this.startLiveCamera();
    },

    get nativeFallbackHref() {
      if (!this.token) return "/mobile";
      const qs = new URLSearchParams({ token: this.token });
      if (this.batchId) qs.set("batch_id", String(this.batchId));
      return `/mobile#${qs.toString()}`;
    },

    kindLabel(k) {
      return AM.KIND_LABELS[k] || "Automático";
    },

    showBanner(text, isError = false) {
      this.banner = { text, isError };
      setTimeout(() => {
        if (this.banner && this.banner.text === text) {
          this.banner = null;
        }
      }, 3600);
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
          this.kind = msg.kind || "cover";
          this.pcRequestKind = this.kind;
          if (navigator.vibrate) navigator.vibrate([50, 40, 50]);
          this.showBanner(`PC solicitou foto: ${this.kindLabel(this.kind)}`);
        } else if (msg.type === "capture.accepted" && msg.item_id) {
          const entry = this.history.find((h) => h.itemId === msg.item_id);
          if (entry) entry.status = "Aceito (#" + msg.item_id + ")";
        }
      });

      ws.addEventListener("close", (evt) => {
        this.connected = false;
        clearInterval(this.wsPing);
        if (evt.code === 4001) {
          this.expired = true;
          this.stopCamera();
          return;
        }
        if (!this.expired) {
          const wait = this.wsRetryMs;
          this.wsRetryMs = Math.min(this.wsRetryMs * 1.5, 8000);
          setTimeout(() => this.connectWs(), wait);
        }
      });
    },

    async startLiveCamera() {
      if (!window.isSecureContext) {
        this.fallbackReason =
          "O Scanner Contínuo exige HTTPS (contexto seguro). Use o QR Code HTTPS no PC ou abra o Modo Câmera Nativa.";
        return;
      }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        this.fallbackReason =
          "Este navegador não disponibilizou acesso direto à câmera ao vivo. Use o Modo Câmera Nativa.";
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: {
            facingMode: { ideal: "environment" },
            width: { ideal: 1280 },
            height: { ideal: 720 },
          },
          audio: false,
        });
        this.stream = stream;
        this.videoTrack = stream.getVideoTracks()[0] || null;
        if (this.videoTrack && typeof this.videoTrack.getCapabilities === "function") {
          const caps = this.videoTrack.getCapabilities();
          this.torchSupported = Boolean(caps && caps.torch);
        }

        const video = this.$refs.liveVideo;
        video.srcObject = stream;
        await video.play();
        this.cameraReady = true;

        if (window.ZXingBrowser) {
          const reader = new window.ZXingBrowser.BrowserMultiFormatOneDReader();
          this.readerControls = await reader.decodeFromStream(stream, video, (result) => {
            if (!result) return;
            this.onBarcodeDecoded(result.getText());
          });
        }
      } catch (err) {
        this.fallbackReason = `Permissão de câmera negada ou indisponível (${err.message || err.name}).`;
      }
    },

    stopCamera() {
      if (this.readerControls) {
        try {
          this.readerControls.stop();
        } catch {
          // ignore
        }
        this.readerControls = null;
      }
      if (this.stream) {
        this.stream.getTracks().forEach((t) => t.stop());
        this.stream = null;
      }
      this.videoTrack = null;
      this.cameraReady = false;
    },

    async toggleTorch() {
      if (!this.videoTrack || !this.torchSupported) return;
      try {
        const next = !this.torchOn;
        await this.videoTrack.applyConstraints({ advanced: [{ torch: next }] });
        this.torchOn = next;
      } catch {
        this.showBanner("Lanterna não suportada neste modo.", true);
      }
    },

    async onBarcodeDecoded(rawText) {
      if (this.expired) return;
      const isbn = AM.cleanIsbnDigits(rawText);
      if (!AM.isValidIsbn13(isbn)) return;

      const now = Date.now();
      if (this.lastScans[isbn] && now - this.lastScans[isbn] < 4000) return;
      this.lastScans[isbn] = now;

      this.scannedFlash = true;
      setTimeout(() => (this.scannedFlash = false), 550);
      if (this.soundOn) AM.playScanBeep(true);
      if (navigator.vibrate) navigator.vibrate(80);

      const entry = {
        uid: now,
        label: `ISBN ${isbn}`,
        itemId: null,
        status: "Enviando...",
        time: new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      };
      this.history.unshift(entry);
      if (this.history.length > 25) this.history.pop();

      try {
        const receipt = await AM.apiFetch("/api/mobile/isbn", {
          method: "POST",
          headers: { Authorization: `Bearer ${this.token}` },
          json: { isbn },
        });
        entry.itemId = receipt.item_id;
        entry.status = `Enviado (#${receipt.item_id})`;
        this.showBanner(`ISBN ${isbn} enviado para o PC (#${receipt.item_id})`);
      } catch (err) {
        entry.status = err.message;
        if (this.soundOn) AM.playScanBeep(false);
        if (err.status === 401) {
          this.expired = true;
          this.stopCamera();
        }
        this.showBanner(err.message, true);
      }
    },

    async snapPhoto() {
      const video = this.$refs.liveVideo;
      if (!video || !video.videoWidth || this.capturingPhoto || this.expired) return;

      this.capturingPhoto = true;
      this.pcRequestKind = null;
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);

      const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
      if (!blob) {
        this.capturingPhoto = false;
        return;
      }

      const entry = {
        uid: Date.now(),
        label: `Foto (${this.kindLabel(this.kind)})`,
        itemId: null,
        status: "Enviando...",
        time: new Date().toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
      };
      this.history.unshift(entry);
      if (this.history.length > 25) this.history.pop();

      try {
        const fd = new FormData();
        fd.append("file", new File([blob], `live-${Date.now()}.jpg`, { type: "image/jpeg" }));
        fd.append("kind", this.kind);
        const receipt = await AM.apiFetch("/api/mobile/capture", {
          method: "POST",
          headers: { Authorization: `Bearer ${this.token}` },
          body: fd,
        });
        entry.itemId = receipt.item_id;
        entry.status = `Enviado (#${receipt.item_id})`;
        if (this.soundOn) AM.playScanBeep(true);
        if (navigator.vibrate) navigator.vibrate(70);
        this.showBanner(`Foto (${this.kindLabel(this.kind)}) enviada (#${receipt.item_id})`);
      } catch (err) {
        entry.status = err.message;
        if (err.status === 401) {
          this.expired = true;
          this.stopCamera();
        }
        this.showBanner(err.message, true);
      } finally {
        this.capturingPhoto = false;
      }
    },
  };
}
