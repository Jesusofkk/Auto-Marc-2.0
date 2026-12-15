/* Utilitários compartilhados entre Desktop e Mobile (AutoMARC 2.0) */
window.AutoMARC = (() => {
  const SOURCE_LABELS = {
    bn_brasil: "BN Brasil",
    bn_portugal: "BN Portugal",
    loc: "LoC",
    brasilapi: "BrasilAPI",
    google_books: "Google Books",
    openlibrary: "Open Library",
    manual: "Manual",
    "vision:barcode": "Código de barras",
    "vision:ocr": "OCR local",
    "vision:vlm": "Visão IA",
    "automarc:rda": "AutoMARC (RDA)",
    "automarc:aacr2": "AutoMARC (AACR2)",
    "automarc:cutter": "AutoMARC (Cutter)",
    "automarc:ai": "IA",
  };

  const STATUS_META = {
    pending: { label: "Processando", cls: "badge-info" },
    review: { label: "Em revisão", cls: "badge-warning" },
    approved: { label: "Aprovado", cls: "badge-success" },
    exported: { label: "Exportado", cls: "badge-accent" },
    error: { label: "Erro", cls: "badge-danger" },
  };

  const KIND_LABELS = {
    unknown: "Automático",
    cover: "Capa",
    back_cover: "Contracapa",
    cip: "Ficha Catalográfica (CIP)",
  };

  const ILS_PROFILES = [
    {
      id: "koha",
      name: "Koha",
      desc: "UTF-8 com campo 952 ($a/$b biblioteca, $y tipo, $o chamada).",
    },
    {
      id: "biblivre",
      name: "Biblivre 5",
      desc: "Bibliográfico UTF-8 limpo (remove 952 e 999).",
    },
    {
      id: "pergamum",
      name: "Pergamum",
      desc: "Bibliográfico sem 952/999; suporta UTF-8, MARC-8 ou Latin-1 em .mrc.",
    },
    {
      id: "sophia",
      name: "Sophia Biblioteca",
      desc: "Bibliográfico UTF-8 sem 952 e 999.",
    },
    {
      id: "neutral",
      name: "Padrão Neutro",
      desc: "Preserva todos os campos locais em UTF-8.",
    },
  ];

  function sourceLabel(src) {
    if (!src) return "AutoMARC";
    if (SOURCE_LABELS[src]) return SOURCE_LABELS[src];
    if (src.startsWith("ai:") || src.startsWith("automarc:ai")) return "IA";
    if (src.startsWith("automarc")) return "AutoMARC";
    return src;
  }

  function extractError(payload, fallback = "Erro inesperado na operação") {
    if (!payload) return fallback;
    if (typeof payload === "string") return payload;
    const detail = payload.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return detail
        .map((e) => {
          const loc = Array.isArray(e.loc) ? e.loc.filter((x) => x !== "body").join(".") : "";
          return loc ? `${loc}: ${e.msg}` : e.msg;
        })
        .join("; ");
    }
    return fallback;
  }

  async function apiFetch(url, options = {}) {
    const opts = { ...options };
    opts.headers = { ...(options.headers || {}) };
    if (opts.json !== undefined) {
      opts.body = JSON.stringify(opts.json);
      opts.headers["Content-Type"] = "application/json";
      delete opts.json;
    }
    const resp = await fetch(url, opts);
    if (resp.status === 204) return null;
    const ct = resp.headers.get("content-type") || "";
    let data = null;
    if (ct.includes("application/json")) {
      try {
        data = await resp.json();
      } catch {
        data = null;
      }
    }
    if (!resp.ok) {
      const err = new Error(extractError(data, `Erro HTTP ${resp.status}`));
      err.status = resp.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function cleanIsbnDigits(raw) {
    return String(raw || "")
      .replace(/[^0-9Xx]/g, "")
      .toUpperCase();
  }

  function isValidIsbn13(code) {
    const digits = cleanIsbnDigits(code);
    if (!/^(978|979)\d{10}$/.test(digits)) return false;
    let sum = 0;
    for (let i = 0; i < 12; i++) {
      sum += Number(digits[i]) * (i % 2 === 0 ? 1 : 3);
    }
    const check = (10 - (sum % 10)) % 10;
    return check === Number(digits[12]);
  }

  function formatTime(iso) {
    if (!iso) return "";
    try {
      const d = new Date(iso);
      return d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch {
      return "";
    }
  }

  function svgToBlobUrl(svgString) {
    if (!svgString) return "";
    const blob = new Blob([svgString], { type: "image/svg+xml;charset=utf-8" });
    return URL.createObjectURL(blob);
  }

  function playScanBeep(success = true) {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = new Ctx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = success ? "sine" : "sawtooth";
      const now = ctx.currentTime;
      if (success) {
        osc.frequency.setValueAtTime(880, now);
        osc.frequency.setValueAtTime(1320, now + 0.065);
        gain.gain.setValueAtTime(0.14, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.17);
      } else {
        osc.frequency.setValueAtTime(260, now);
        gain.gain.setValueAtTime(0.12, now);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.22);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);
        osc.stop(now + 0.23);
      }
      setTimeout(() => ctx.close().catch(() => {}), 350);
    } catch {
      // Áudio indisponível no dispositivo
    }
  }

  function parseFilename(disposition, fallback) {
    if (!disposition) return fallback;
    const match = /filename\*?=(?:UTF-8''|")?([^";\r\n"]+)/i.exec(disposition);
    return match ? decodeURIComponent(match[1].replace(/"/g, "")) : fallback;
  }

  function blobToBase64(blob) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onloadend = () => {
        const result = String(reader.result || "");
        const idx = result.indexOf(",");
        resolve(idx >= 0 ? result.slice(idx + 1) : result);
      };
      reader.onerror = () => reject(reader.error || new Error("Falha ao ler arquivo exportado"));
      reader.readAsDataURL(blob);
    });
  }

  async function triggerDownload(blob, filename) {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_export === "function") {
      const b64 = await blobToBase64(blob);
      const res = await window.pywebview.api.save_export(filename, b64);
      if (res && res.error) throw new Error(res.error);
      return res || { saved: false };
    }
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return { saved: true, filename };
  }

  return {
    SOURCE_LABELS,
    STATUS_META,
    KIND_LABELS,
    ILS_PROFILES,
    sourceLabel,
    extractError,
    apiFetch,
    cleanIsbnDigits,
    isValidIsbn13,
    formatTime,
    svgToBlobUrl,
    playScanBeep,
    parseFilename,
    triggerDownload,
  };
})();
