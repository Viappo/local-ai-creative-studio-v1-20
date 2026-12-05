// Board editor del fumetto (P2): gabbie poligonali dal backend, lettering in coordinate normalizzate,
// anteprima del render di stampa, QA visivo e uscite (PDF stampa, PDF digitale + CBZ, copertina).
const qs = new URLSearchParams(location.search),
  pid = qs.get("project"),
  q = (s) => document.querySelector(s),
  SVGNS = "http://www.w3.org/2000/svg";
let pageId = null,
  data = null,
  scale = 1,
  selected = null,
  placingTail = false,
  formats = [];
const BASE_W = 640;
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json();
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const TYPES = { speech: "Balloon", thought: "Pensiero", caption: "Didascalia", narration: "Narrazione", sfx: "SFX" };
const VARIANTS = { speech: ["normal", "shout", "whisper"], thought: ["normal"], caption: ["normal"], narration: ["normal"], sfx: ["normal"] };
const VARIANT_LABEL = { normal: "Normale", shout: "Urlo", whisper: "Sussurro" };

q("#back").onclick = () => (location.href = "/");
const say = (html) => (q("#report").innerHTML = html);
const guard = (fn) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    say(`<p class="bad">${esc(e.message)}</p>`);
  }
};

async function init() {
  formats = await api("/api/comic/formats");
  let ps = await api(`/api/projects/${pid}/comic/pages`);
  q("#pageList").innerHTML = ps
    .map((p) => `<button data-page="${esc(p.id)}" onclick="loadPage('${esc(p.id)}')">Tavola ${esc(p.page_no)}</button>`)
    .join("");
  if (ps[0]) await loadPage(ps[0].id);
  else say("Nessuna tavola: pianifica il fumetto dalla dashboard.");
}

// ------------------------------------------------------------------ unita
const units = () => data.geometry.elements_units || "norm";
function toNorm(e) {
  if (units() === "px800") return { x: e.x / 800, y: e.y / 1100, w: e.width / 800, h: e.height / 1100 };
  return { x: e.x, y: e.y, w: e.width, h: e.height };
}
function fromNorm(e, n) {
  if (units() === "px800") Object.assign(e, { x: n.x * 800, y: n.y * 1100, width: n.w * 800, height: n.h * 1100 });
  else Object.assign(e, { x: n.x, y: n.y, width: n.w, height: n.h });
}
const style = (e) => {
  try {
    return typeof e.style === "object" && e.style ? e.style : JSON.parse(e.style_json || "{}");
  } catch {
    return {};
  }
};
const dims = () => {
  let [wmm, hmm] = data.size_mm;
  return { W: BASE_W, H: Math.round((BASE_W * hmm) / wmm), wmm, hmm };
};

async function loadPage(id) {
  pageId = id;
  data = await api(`/api/projects/${pid}/comic/pages/${id}/editor`);
  data.elements.forEach((e) => (e.style = style(e)));
  document.querySelectorAll("#pageList button").forEach((b) => b.classList.toggle("on", b.dataset.page === id));
  q("#pageTitle").textContent = `Tavola ${data.page_no} · ${data.geometry.preset || ""}`;
  q("#spread").value = data.geometry.spread || "";
  renderMeta();
  await renderPresets();
  render();
  versions();
}

// ------------------------------------------------------------------ formato
function renderMeta() {
  let m = data.meta;
  q("#metaForm").innerHTML = `
  <label>Formato<select id="mFormat">${formats
    .map((f) => `<option value="${esc(f.id)}" ${f.id === m.format ? "selected" : ""}>${esc(f.label)}</option>`)
    .join("")}</select></label>
  <label class="row">Lettura <select id="mDir"><option value="ltr">Occidentale</option><option value="rtl" ${
    m.reading_direction === "rtl" ? "selected" : ""
  }>Manga (destra → sinistra)</option></select></label>
  <div class="row3"><label>Abbond. mm<input id="mBleed" type="number" step="0.5" value="${m.bleed_mm}"></label>
  <label>Sicurezza mm<input id="mSafe" type="number" step="0.5" value="${m.safe_mm}"></label>
  <label>Canalino mm<input id="mGutter" type="number" step="0.5" value="${m.gutter_mm}"></label></div>
  <label class="row">Font<select id="mFont">${["ComicNeue", "Bangers", "Montserrat", "Garamond"]
    .map((f) => `<option ${f === m.lettering_font ? "selected" : ""}>${f}</option>`)
    .join("")}</select></label>
  <label class="row">Colore<select id="mColor">${["rgb", "cmyk", "grayscale"]
    .map((c) => `<option ${c === m.color_mode ? "selected" : ""}>${c}</option>`)
    .join("")}</select></label>
  <label class="chk"><input type="checkbox" id="mUpper" ${m.uppercase ? "checked" : ""}> Maiuscolo</label>
  <label class="chk"><input type="checkbox" id="mNum" ${m.page_numbers ? "checked" : ""}> Numeri di pagina</label>
  <button onclick="saveMeta()">SALVA FORMATO</button>`;
}
const saveMeta = guard(async () => {
  let body = {
    format: q("#mFormat").value,
    reading_direction: q("#mDir").value,
    bleed_mm: +q("#mBleed").value,
    safe_mm: +q("#mSafe").value,
    gutter_mm: +q("#mGutter").value,
    lettering_font: q("#mFont").value,
    color_mode: q("#mColor").value,
    uppercase: q("#mUpper").checked,
    page_numbers: q("#mNum").checked,
  };
  await api(`/api/projects/${pid}/comic/meta`, json("PUT", body));
  // la gabbia segue il nuovo formato/verso: si ricalcola con lo stesso preset
  await api(`/api/projects/${pid}/comic/pages/${pageId}/preset`, json("POST", presetBody(data.geometry.preset || "grid_2x2")));
  await loadPage(pageId);
  say("Formato salvato e gabbia ricalcolata.");
});

// ------------------------------------------------------------------ preset
function presetBody(id) {
  let s = q("#spread").value;
  return { preset: id, margin_mm: data.geometry.margin_mm ?? null, spread: s || null };
}
async function renderPresets() {
  let ps = await api(`/api/projects/${pid}/comic/presets`);
  let ratio = data.size_mm[1] / data.size_mm[0];
  q("#presets").innerHTML = ps
    .map(
      (p) => `<button class="preset ${p.id === data.geometry.preset ? "on" : ""}" title="${esc(p.label)}" onclick="applyPreset('${esc(p.id)}')">
      <svg viewBox="0 0 40 ${40 * ratio}">${p.panels
        .map((g) => `<polygon points="${g.poly.map(([x, y]) => `${x * 40},${y * 40 * ratio}`).join(" ")}"/>`)
        .join("")}</svg><span>${esc(p.label)}</span></button>`,
    )
    .join("");
}
const applyPreset = guard(async (id) => {
  await api(`/api/projects/${pid}/comic/pages/${pageId}/preset`, json("POST", presetBody(id)));
  await loadPage(pageId);
});
q("#spread").onchange = () => applyPreset(data.geometry.preset || "splash");

// ------------------------------------------------------------------ disegno
function render() {
  let { W, H, wmm, hmm } = dims(),
    b = q("#board"),
    m = data.meta;
  b.innerHTML = "";
  b.style.width = W + "px";
  b.style.height = H + "px";
  let svg = document.createElementNS(SVGNS, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("class", "panels");
  let defs = document.createElementNS(SVGNS, "defs");
  svg.appendChild(defs);
  data.geometry.panels.forEach((g, i) => {
    let p = data.panels[i],
      pts = g.poly.map(([x, y]) => `${x * W},${y * H}`).join(" "),
      cid = "clip" + i;
    let cp = document.createElementNS(SVGNS, "clipPath");
    cp.id = cid;
    cp.innerHTML = `<polygon points="${pts}"/>`;
    defs.appendChild(cp);
    let xs = g.poly.map((v) => v[0] * W),
      ys = g.poly.map((v) => v[1] * H),
      bx = Math.min(...xs),
      by = Math.min(...ys),
      bw = Math.max(...xs) - bx,
      bh = Math.max(...ys) - by;
    let grp = document.createElementNS(SVGNS, "g");
    grp.setAttribute("class", "panel");
    grp.innerHTML =
      `<polygon points="${pts}" class="pfill"/>` +
      (p && p.asset_id
        ? `<image href="/api/assets/${esc(p.asset_id)}/download" x="${bx}" y="${by}" width="${bw}" height="${bh}" preserveAspectRatio="xMidYMid slice" clip-path="url(#${cid})"/>`
        : `<text x="${bx + 8}" y="${by + 18}" class="ptext">${i + 1}. ${esc(((p && (p.caption || p.prompt)) || "").slice(0, 60))}</text>`) +
      (g.bleed && !g.inset ? "" : `<polygon points="${pts}" class="pborder"/>`) +
      `<text x="${bx + bw - 6}" y="${by + bh - 6}" class="pnum">${i + 1}</text>`;
    grp.onclick = (ev) => {
      ev.stopPropagation();
      if (placingTail) return;
      selectPanel(grp, p);
    };
    svg.appendChild(grp);
  });
  if (q("#guides").checked) {
    let sx = (m.safe_mm / wmm) * W,
      sy = (m.safe_mm / hmm) * H;
    svg.insertAdjacentHTML(
      "beforeend",
      `<rect x="${sx}" y="${sy}" width="${W - 2 * sx}" height="${H - 2 * sy}" class="safe"/><rect x="0" y="0" width="${W}" height="${H}" class="trim"/>`,
    );
  }
  let tails = document.createElementNS(SVGNS, "g");
  tails.setAttribute("class", "tails");
  svg.appendChild(tails);
  b.appendChild(svg);
  data.elements.forEach((x) => drawElement(x, tails));
  b.onclick = (ev) => {
    if (placingTail && selected && selected.type === "element") {
      let r = b.getBoundingClientRect();
      let tx = (ev.clientX - r.left) / r.width,
        ty = (ev.clientY - r.top) / r.height;
      selected.x.style.tail = units() === "px800" ? [tx * 800, ty * 1100] : [tx, ty];
      placingTail = false;
      b.classList.remove("placing");
      saveElement(selected.x).then(() => loadPage(pageId));
      return;
    }
    clearSel();
  };
}
function drawElement(x, tails) {
  let { W, H } = dims(),
    n = toNorm(x),
    st = x.style || {};
  let e = document.createElement("div");
  e.className = `el t-${x.element_type} v-${st.variant || "normal"}`;
  e.dataset.id = x.id;
  e.style.cssText = `left:${n.x * W}px;top:${n.y * H}px;width:${n.w * W}px;height:${n.h * H}px;z-index:${x.z_index}`;
  if (st.fill && x.element_type !== "sfx") e.style.background = st.fill;
  let t = document.createElement("span");
  t.className = "txt";
  t.textContent = data.meta.uppercase && x.element_type !== "sfx" ? (x.content || "").toUpperCase() : x.content || "";
  e.appendChild(t);
  let h = document.createElement("span");
  h.className = "handle";
  e.appendChild(h);
  drag(e, x);
  h.onpointerdown = (ev) => resizeStart(ev, e, x);
  e.onclick = (ev) => {
    ev.stopPropagation();
    if (!placingTail) selectElement(e, x);
  };
  q("#board").appendChild(e);
  if (st.tail && ["speech", "thought"].includes(x.element_type)) {
    let [tx, ty] = units() === "px800" ? [st.tail[0] / 800, st.tail[1] / 1100] : st.tail;
    let cx = (n.x + n.w / 2) * W,
      cy = (n.y + n.h / 2) * H;
    tails.insertAdjacentHTML(
      "beforeend",
      `<line x1="${cx}" y1="${cy}" x2="${tx * W}" y2="${ty * H}" class="tail ${x.element_type}"/><circle cx="${tx * W}" cy="${ty * H}" r="3" class="tailpt"/>`,
    );
  }
}
function drag(e, x) {
  e.onpointerdown = (ev) => {
    if (ev.target.classList.contains("handle") || placingTail) return;
    let { W, H } = dims(),
      sx = ev.clientX,
      sy = ev.clientY,
      n0 = toNorm(x),
      moved = false;
    e.setPointerCapture(ev.pointerId);
    e.onpointermove = (mv) => {
      moved = true;
      let n = { ...n0 };
      n.x = Math.min(1 - n.w, Math.max(0, n0.x + (mv.clientX - sx) / scale / W));
      n.y = Math.min(1 - n.h, Math.max(0, n0.y + (mv.clientY - sy) / scale / H));
      fromNorm(x, n);
      e.style.left = n.x * W + "px";
      e.style.top = n.y * H + "px";
    };
    e.onpointerup = () => {
      e.onpointermove = e.onpointerup = null;
      if (moved) saveElement(x).then(() => render());
    };
  };
}
function resizeStart(ev, e, x) {
  ev.stopPropagation();
  let { W, H } = dims(),
    sx = ev.clientX,
    sy = ev.clientY,
    n0 = toNorm(x);
  e.setPointerCapture(ev.pointerId);
  e.onpointermove = (mv) => {
    let n = { ...n0 };
    n.w = Math.max(0.04, n0.w + (mv.clientX - sx) / scale / W);
    n.h = Math.max(0.025, n0.h + (mv.clientY - sy) / scale / H);
    fromNorm(x, n);
    e.style.width = n.w * W + "px";
    e.style.height = n.h * H + "px";
  };
  e.onpointerup = () => {
    e.onpointermove = e.onpointerup = null;
    saveElement(x).then(() => render());
  };
}

// ------------------------------------------------------------------ inspector
function clearSel() {
  document.querySelectorAll(".selected").forEach((x) => x.classList.remove("selected"));
  selected = null;
  q("#inspector").textContent = "Seleziona una vignetta o un elemento.";
}
function selectPanel(g, p) {
  clearSel();
  if (!p) return;
  g.classList.add("selected");
  selected = { type: "panel", x: p };
  let dlg = JSON.parse(p.dialogue_json || "[]")
    .map((d) => (typeof d === "object" ? `${d.speaker || ""}: ${d.text || ""}` : d))
    .join("\n");
  q("#inspector").innerHTML = `<p class="muted">Vignetta ${esc(p.panel_no)} · ${esc(p.status)}</p>
  <label>Prompt immagine<textarea id="iprompt" rows="4">${esc(p.prompt)}</textarea></label>
  <label>Didascalia<textarea id="icaption" rows="2">${esc(p.caption)}</textarea></label>
  <label>Dialoghi (una riga per battuta, "Nome: testo")<textarea id="idialog" rows="4">${esc(dlg)}</textarea></label>
  <button onclick="savePanel()">SALVA VIGNETTA</button>`;
}
function selectElement(e, x) {
  clearSel();
  e.classList.add("selected");
  selected = { type: "element", x };
  let st = x.style || {};
  q("#inspector").innerHTML = `
  <label class="row">Tipo<select id="itype">${Object.entries(TYPES)
    .map(([k, v]) => `<option value="${k}" ${k === x.element_type ? "selected" : ""}>${v}</option>`)
    .join("")}</select></label>
  <label class="row">Variante<select id="ivariant">${(VARIANTS[x.element_type] || ["normal"])
    .map((v) => `<option value="${v}" ${v === (st.variant || "normal") ? "selected" : ""}>${VARIANT_LABEL[v]}</option>`)
    .join("")}</select></label>
  <label>Testo<textarea id="icontent" rows="4">${esc(x.content)}</textarea></label>
  <div class="row3"><label>Corpo min pt<input id="imin" type="number" step="0.5" value="${st.font_min ?? ""}" placeholder="auto"></label>
  <label>Corpo max pt<input id="imax" type="number" step="0.5" value="${st.font_max ?? ""}" placeholder="auto"></label>
  <label>Livello<input id="iz" type="number" value="${x.z_index}"></label></div>
  <label class="row">Sfondo<input id="ifill" type="color" value="${st.fill || (x.element_type === "caption" ? "#FFF3C4" : "#FFFFFF")}"></label>
  ${["speech", "thought"].includes(x.element_type) ? `<button onclick="startTail()">POSIZIONA CODA</button><button onclick="removeTail()">TOGLI CODA</button>` : ""}
  <button onclick="saveInspectorElement()">SALVA</button><button class="danger" onclick="deleteSelected()">ELIMINA</button>`;
}
const savePanel = guard(async () => {
  let p = selected.x;
  let dialogue = q("#idialog")
    .value.split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .map((l) => {
      let k = l.indexOf(":");
      return k > 0 && k < 30 ? { speaker: l.slice(0, k).trim(), text: l.slice(k + 1).trim() } : { speaker: "", text: l };
    });
  await api(`/api/projects/${pid}/comic/panels/${p.id}`, json("PUT", { prompt: q("#iprompt").value, caption: q("#icaption").value, dialogue }));
  await loadPage(pageId);
  say("Vignetta salvata. Usa «Auto-lettering» per rigenerare i balloon dai dialoghi.");
});
function startTail() {
  placingTail = true;
  q("#board").classList.add("placing");
  say("Clicca sulla tavola nel punto in cui deve arrivare la coda (verso chi parla).");
}
const removeTail = guard(async () => {
  delete selected.x.style.tail;
  await saveElement(selected.x);
  await loadPage(pageId);
});
const saveInspectorElement = guard(async () => {
  let x = selected.x,
    st = { ...(x.style || {}) };
  x.element_type = q("#itype").value;
  x.content = q("#icontent").value;
  x.z_index = +q("#iz").value || 20;
  st.variant = q("#ivariant").value;
  if (st.variant === "normal") delete st.variant;
  st.fill = q("#ifill").value;
  for (let [id, k] of [["#imin", "font_min"], ["#imax", "font_max"]]) {
    let v = q(id).value;
    if (v === "") delete st[k];
    else st[k] = +v;
  }
  x.style = st;
  await saveElement(x);
  await loadPage(pageId);
});
async function saveElement(x) {
  let body = { id: x.id, panel_id: x.panel_id, element_type: x.element_type, content: x.content, x: x.x, y: x.y, width: x.width, height: x.height, z_index: x.z_index, style: x.style || {} };
  return api(`/api/projects/${pid}/comic/pages/${pageId}/elements`, json("POST", body));
}
const deleteSelected = guard(async () => {
  await api(`/api/projects/${pid}/comic/elements/${selected.x.id}`, { method: "DELETE" });
  await loadPage(pageId);
});
const addText = guard(async (t) => {
  let n = { x: 0.12, y: 0.1, w: t === "sfx" ? 0.3 : 0.28, h: t === "sfx" ? 0.08 : 0.08 },
    x = {
      element_type: t,
      content: { speech: "Dialogo...", thought: "Pensiero...", caption: "Didascalia...", narration: "Intanto...", sfx: "BOOM!" }[t],
      z_index: 20,
      style: t === "speech" ? { tail: units() === "px800" ? [0.3 * 800, 0.25 * 1100] : [0.3, 0.25] } : {},
    };
  fromNorm(x, n);
  await saveElement(x);
  await loadPage(pageId);
});
const autoLetter = guard(async () => {
  let r = await api(`/api/projects/${pid}/comic/pages/${pageId}/auto-letter`, { method: "POST" });
  await loadPage(pageId);
  say(`Auto-lettering: ${r.created} elementi creati dalla sceneggiatura.`);
});

// ------------------------------------------------------------------ versioni
async function versions() {
  let a = await api(`/api/projects/${pid}/comic/pages/${pageId}/revisions`);
  q("#versions").innerHTML = a
    .slice(0, 12)
    .map((x) => `<button onclick="restore('${esc(x.id)}')">V${esc(x.revision)} · ${esc(x.reason)}</button>`)
    .join("");
}
const restore = guard(async (id) => {
  await api(`/api/projects/${pid}/comic/pages/${pageId}/revisions/${id}/restore`, { method: "POST" });
  await loadPage(pageId);
});

// ------------------------------------------------------------------ render, QA, uscite
const fileUrl = (p) => `/api/files?path=${encodeURIComponent(p)}&t=${Date.now()}`;
const list = (items) => (items.length ? `<ul>${items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>` : "");
const preview = guard(async () => {
  say("Render in corso…");
  let r = await api(`/api/projects/${pid}/comic/pages/${pageId}/compose?mode=screen&preview=true`, { method: "POST" });
  q("#modalImg").src = fileUrl(r.path);
  q("#modal").hidden = false;
  let probs = [];
  r.panels.forEach((p) => {
    if (!p.has_art) probs.push(`Vignetta ${p.panel_no}: immagine da generare`);
    else if (p.crop_loss > 0.45) probs.push(`Vignetta ${p.panel_no}: ritaglio del ${Math.round(p.crop_loss * 100)}%`);
  });
  r.elements.forEach((e) => {
    if (e.overflow) probs.push(`${TYPES[e.type] || e.type}: il testo non entra (${e.pt} pt)`);
    if (e.outside_safe) probs.push(`${TYPES[e.type] || e.type}: fuori dall'area di sicurezza`);
  });
  say(`<p>Render ${r.size_px.join("×")} px a ${r.dpi} dpi.</p>${list(probs) || "<p class='ok'>Nessun problema di impaginazione.</p>"}`);
});
const QA_LABEL = {
  missing_art: "Immagine mancante",
  resolution: "Risoluzione",
  crop: "Ritaglio",
  flat_image: "Immagine piatta/vuota",
  near_duplicate: "Vignetta quasi identica",
  lettering_overflow: "Testo che non entra",
  outside_safe_area: "Fuori area di sicurezza",
  balloon_overlap: "Balloon sovrapposti",
  identity: "Identità personaggi",
};
const runQA = guard(async () => {
  say("QA in corso…");
  let r = await api(`/api/projects/${pid}/comic/qa`, json("POST", { page_id: pageId, identity: false }));
  let bad = r.results.filter((x) => x.status !== "passed");
  say(
    `<p>QA: ${r.summary.passed} ok · ${r.summary.warning} avvisi · ${r.summary.failed} errori</p>` +
      (bad.length
        ? `<ul>${bad
            .map((x) => `<li class="${x.status === "failed" ? "bad" : "warn"}">${esc(QA_LABEL[x.check] || x.check)} ${x.details.vignetta ? "· vignetta " + esc(x.details.vignetta) : ""}</li>`)
            .join("")}</ul>`
        : "<p class='ok'>Tavola pronta.</p>"),
  );
});
const exportPrint = guard(async () => {
  say("PDF di stampa in corso (300 dpi, abbondanza, crocini)…");
  let d = await api(`/api/projects/${pid}/comic/export/print`, json("POST", { crop_marks: true }));
  let p = d.preflight;
  say(`<p class="${p.ok ? "ok" : "bad"}">PDF di stampa ${p.ok ? "pronto" : "con problemi"} · ${p.pages} tavole</p>${list(p.problems)}${list(p.warnings)}
  <p><a href="/api/deliverables/${esc(d.id)}/download">Scarica il PDF</a></p>`);
});
const exportDigital = guard(async () => {
  say("PDF digitale e CBZ in corso…");
  let d = await api(`/api/projects/${pid}/comic/export/digital`, { method: "POST" });
  say(`<p class="ok">Pronti.</p><p><a href="/api/deliverables/${esc(d.pdf.id)}/download">PDF digitale</a> · <a href="/api/deliverables/${esc(d.cbz.id)}/download">CBZ</a></p>`);
});
const makeCover = guard(async () => {
  say("Copertina ebook in corso…");
  let c = await api(`/api/projects/${pid}/comic/cover`, json("POST", { kind: "ebook" }));
  q("#modalImg").src = fileUrl(c.path);
  q("#modal").hidden = false;
  say(`<p class="ok">Copertina creata dalla prima vignetta.</p>${list(c.warnings || [])}`);
});
function zoom(d) {
  scale = Math.max(0.4, Math.min(2, scale + d));
  q("#board").style.transform = `scale(${scale})`;
}
init().catch((e) => say(`<p class="bad">${esc(e.message)}</p>`));
