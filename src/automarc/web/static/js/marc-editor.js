/* Conversão e metadados do Editor Dual (Formulário Bibliográfico <-> Tabela MARC21) */
window.AutoMARCEditor = (() => {
  function emptyToNull(v) {
    if (v === null || v === undefined) return null;
    const s = String(v).trim();
    return s.length > 0 ? s : null;
  }

  function linesToList(text) {
    return String(text || "")
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
  }

  function tokensToList(text) {
    return String(text || "")
      .split(/[\r\n,;]+/)
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function bookToForm(book) {
    const b = book || {};
    return {
      title: b.title || "",
      subtitle: b.subtitle || "",
      responsibility: b.responsibility || "",
      authorsText: Array.isArray(b.authors) ? b.authors.join("\n") : "",
      isbnsText: Array.isArray(b.isbns) ? b.isbns.join("\n") : "",
      control_number: b.control_number || "",
      language: b.language || "",
      country: b.country || "",
      edition: b.edition || "",
      place: b.place || "",
      publisher: b.publisher || "",
      year: b.year !== null && b.year !== undefined ? String(b.year) : "",
      extent: b.extent || "",
      illustrations: b.illustrations || "",
      dimensions: b.dimensions || "",
      series: b.series || "",
      ddc: b.ddc || "",
      udc: b.udc || "",
      call_number: b.call_number || "",
      subjectsText: Array.isArray(b.subjects) ? b.subjects.join("\n") : "",
      summary: b.summary || "",
      notesText: Array.isArray(b.notes) ? b.notes.join("\n") : "",
    };
  }

  function formToBook(form) {
    const title = emptyToNull(form.title);
    if (!title) {
      throw new Error("O título (245 $a) é obrigatório.");
    }
    let year = null;
    const yearStr = emptyToNull(form.year);
    if (yearStr !== null) {
      const parsed = Number.parseInt(yearStr, 10);
      if (!Number.isInteger(parsed) || parsed < 1 || parsed > 9999) {
        throw new Error("Ano deve ser um número entre 1 e 9999.");
      }
      year = parsed;
    }
    const language = emptyToNull(form.language);
    if (language && !/^[a-z]{3}$/.test(language)) {
      throw new Error("Idioma (008) deve ter exatamente 3 letras minúsculas (ex.: por, eng).");
    }
    const country = emptyToNull(form.country);
    if (country && !/^[a-z]{2,3}$/.test(country)) {
      throw new Error("País (008) deve ter 2 ou 3 letras minúsculas (ex.: bl, po, xxu).");
    }
    return {
      title,
      subtitle: emptyToNull(form.subtitle),
      responsibility: emptyToNull(form.responsibility),
      authors: linesToList(form.authorsText),
      isbns: tokensToList(form.isbnsText),
      control_number: emptyToNull(form.control_number),
      language,
      country,
      edition: emptyToNull(form.edition),
      place: emptyToNull(form.place),
      publisher: emptyToNull(form.publisher),
      year,
      extent: emptyToNull(form.extent),
      illustrations: emptyToNull(form.illustrations),
      dimensions: emptyToNull(form.dimensions),
      series: emptyToNull(form.series),
      notes: linesToList(form.notesText),
      summary: emptyToNull(form.summary),
      subjects: linesToList(form.subjectsText),
      ddc: emptyToNull(form.ddc),
      udc: emptyToNull(form.udc),
      call_number: emptyToNull(form.call_number),
    };
  }

  function isControlTag(tag) {
    return /^00[1-9]$/.test(String(tag || "").trim());
  }

  function recordToEditor(record) {
    const rec = record || { leader: "00000nam a22000007c 4500", fields: [] };
    const rows = [];
    const seen = {};
    (rec.fields || []).forEach((entry, idx) => {
      const tag = Object.keys(entry)[0];
      if (!tag) return;
      const val = entry[tag];
      const occ = seen[tag] || 0;
      seen[tag] = occ + 1;
      if (typeof val === "string") {
        rows.push({
          uid: `r-${idx}-${tag}-${occ}`,
          tag,
          occurrence: occ,
          isControl: true,
          controlValue: val,
          ind1: " ",
          ind2: " ",
          subfields: [],
        });
      } else {
        const subfields = (val.subfields || []).map((sf, sIdx) => {
          const code = Object.keys(sf)[0] || "a";
          return { uid: `sf-${idx}-${sIdx}`, code, value: sf[code] ?? "" };
        });
        rows.push({
          uid: `r-${idx}-${tag}-${occ}`,
          tag,
          occurrence: occ,
          isControl: false,
          controlValue: "",
          ind1: val.ind1 ?? " ",
          ind2: val.ind2 ?? " ",
          subfields,
        });
      }
    });
    return {
      leader: rec.leader || "00000nam a22000007c 4500",
      rows,
    };
  }

  function editorToRecord(leader, rows) {
    const rawLeader = String(leader || "");
    if (rawLeader.length !== 24) {
      throw new Error(`O Leader deve ter exatamente 24 posições (atual: ${rawLeader.length}).`);
    }
    const fields = [];
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      const tag = String(row.tag || "").trim();
      if (!/^[0-9]{3}$/.test(tag) || tag === "000") {
        throw new Error(`Etiqueta MARC inválida na linha ${i + 1}: "${tag}" (use 3 dígitos de 001 a 999).`);
      }
      if (isControlTag(tag)) {
        fields.push({ [tag]: String(row.controlValue ?? "") });
      } else {
        const ind1 = row.ind1 === "" || row.ind1 === undefined ? " " : String(row.ind1)[0];
        const ind2 = row.ind2 === "" || row.ind2 === undefined ? " " : String(row.ind2)[0];
        if (!/^[ 0-9a-z]$/.test(ind1) || !/^[ 0-9a-z]$/.test(ind2)) {
          throw new Error(`Indicadores inválidos no campo ${tag} (use espaço, 0-9 ou a-z).`);
        }
        const subfields = [];
        for (const sf of row.subfields || []) {
          const code = String(sf.code || "").trim().toLowerCase();
          if (!/^[a-z0-9]$/.test(code)) {
            throw new Error(`Código de subcampo inválido em ${tag}: "$${code}".`);
          }
          subfields.push({ [code]: String(sf.value ?? "") });
        }
        if (subfields.length === 0) {
          throw new Error(`O campo ${tag} precisa de pelo menos um subcampo.`);
        }
        fields.push({ [tag]: { ind1, ind2, subfields } });
      }
    }
    return { leader: rawLeader, fields };
  }

  function detectStandard(record) {
    const leader = record && record.leader ? record.leader : "";
    return leader.length >= 19 && leader[18] === "a" ? "aacr2" : "rda";
  }

  function extractCutter(record) {
    if (!record || !Array.isArray(record.fields)) return "";
    for (const f of record.fields) {
      if (f["090"] && Array.isArray(f["090"].subfields)) {
        const b = f["090"].subfields.find((s) => Object.prototype.hasOwnProperty.call(s, "b"));
        if (b) return b.b;
      }
    }
    return "";
  }

  function provenanceForTags(result, tags, subfield = null) {
    if (!result || !Array.isArray(result.provenance)) return [];
    const tagSet = new Set(Array.isArray(tags) ? tags : [tags]);
    const list = result.provenance.filter((p) => {
      if (!tagSet.has(p.tag)) return false;
      if (subfield && p.subfield && p.subfield !== subfield) return false;
      return true;
    });
    // Deduplica por (source, ai_generated, needs_review)
    const map = new Map();
    for (const p of list) {
      const key = `${p.source}|${p.ai_generated ? 1 : 0}|${p.needs_review ? 1 : 0}`;
      if (!map.has(key)) map.set(key, p);
    }
    return Array.from(map.values());
  }

  function provenanceForRow(result, tag, occurrence) {
    if (!result || !Array.isArray(result.provenance)) return [];
    return result.provenance.filter((p) => p.tag === tag && p.occurrence === occurrence);
  }

  function hasAiReview(result, tags, subfield = null) {
    return provenanceForTags(result, tags, subfield).some((p) => p.ai_generated && p.needs_review);
  }

  function rowHasAiReview(result, tag, occurrence) {
    return provenanceForRow(result, tag, occurrence).some((p) => p.ai_generated && p.needs_review);
  }

  function countValidation(result) {
    const issues = (result && result.validation && result.validation.issues) || [];
    let errors = 0;
    let warnings = 0;
    for (const issue of issues) {
      if (issue.severity === "error") errors++;
      else warnings++;
    }
    return { errors, warnings, issues };
  }

  function countPendingAi(result) {
    if (!result || !Array.isArray(result.provenance)) return 0;
    const tags = new Set();
    for (const p of result.provenance) {
      if (p.ai_generated && p.needs_review) tags.add(`${p.tag}#${p.occurrence}`);
    }
    return tags.size;
  }

  return {
    bookToForm,
    formToBook,
    isControlTag,
    recordToEditor,
    editorToRecord,
    detectStandard,
    extractCutter,
    provenanceForTags,
    provenanceForRow,
    hasAiReview,
    rowHasAiReview,
    countValidation,
    countPendingAi,
  };
})();
