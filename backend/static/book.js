const pid = new URLSearchParams(location.search).get("project");
const $ = (s) => document.querySelector(s);
async function api(u, o = {}) {
  if (o.json !== undefined) o = { ...o, method: o.method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(o.json) };
  const r = await fetch(u, o);
  const ct = r.headers.get("content-type") || "";
  const j = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw Error(errMsg(j));
  return j;
}
const P = (p) => `/api/projects/${pid}/book${p}`;
let B = null, cur = null;
const META = ["logline", "premise", "synopsis", "structure", "pov_mode", "tense", "target_words", "genre", "audience", "author", "subtitle",
  "publisher", "isbn", "edition", "dedication", "copyright_text", "trim_size", "body_font_size", "paper"];

async function busy(fn) {
  const el = document.activeElement, old = el && el.textContent;
  if (el && el.tagName === "BUTTON") { el.disabled = true; el.textContent = "IN CORSO..."; }
  try { return await fn(); } finally { if (el && el.tagName === "BUTTON") { el.disabled = false; el.textContent = old; } }
}
function tab(t) {
  document.querySelectorAll(".tab").forEach((x) => x.classList.add("hidden"));
  $("#" + t).classList.remove("hidden");
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  if (t === "cover") loadArt();
}

async function load() {
  B = await api(P(""));
  const s = B.stats;
  $("#stats").textContent = `${s.written}/${s.chapters} capitoli · ${s.words.toLocaleString("it")} / ${Number(s.target_words).toLocaleString("it")} parole (${Math.round(s.progress * 100)}%) · ~${s.pages_estimate} pagine · ${s.open_review_notes} note aperte`;
  $("#m_structure").innerHTML = Object.entries(B.structures).map(([k, v]) => `<option value="${esc(k)}" title="${esc(v)}">${esc(k.replace("_", " "))}</option>`).join("");
  $("#m_pov_mode").innerHTML = Object.entries(B.pov_modes).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
  $("#m_trim_size").innerHTML = B.trim_sizes.map((k) => `<option>${esc(k)}</option>`).join("");
  for (const k of META) { const el = $("#m_" + k); if (el) el.value = B.meta[k] ?? ""; }
  renderTree();
  renderArcs();
}

function renderTree() {
  let html = "", lastPart = null;
  for (const c of B.chapters) {
    if (c.part_id !== lastPart) { html += `<div class="part">${esc(c.part_title || "Senza parte")}</div>`; lastPart = c.part_id; }
    const pct = c.target_words ? Math.min(100, Math.round((c.words / c.target_words) * 100)) : c.words ? 100 : 0;
    html += `<div class="ch ${cur === c.id ? "sel" : ""}" onclick="openCh('${esc(c.id)}')"><span>${esc(c.number)}. ${esc(c.title)}<div class="bar"><i style="width:${pct}%"></i></div></span>
      <span class="mini muted">${esc(c.words)}<br><a onclick="event.stopPropagation();move('${esc(c.id)}',-1)">▲</a> <a onclick="event.stopPropagation();move('${esc(c.id)}',1)">▼</a></span></div>`;
  }
  $("#tree").innerHTML = html || "<i>Nessun capitolo: usa lo Story Architect</i>";
}

async function openCh(id) {
  cur = id;
  const c = await api(P(`/chapters/${id}`));
  renderTree();
  $("#editor").innerHTML = `
    <div class="row"><input id="c_title" value="${esc(c.title)}" /><input id="c_pov" value="${esc(c.pov)}" placeholder="POV" /><input id="c_time" value="${esc(c.time_label)}" placeholder="Quando" /></div>
    <div class="row"><input id="c_goal" value="${esc(c.goal)}" placeholder="Obiettivo" /><input id="c_conflict" value="${esc(c.conflict)}" placeholder="Conflitto" /><input id="c_outcome" value="${esc(c.outcome)}" placeholder="Esito" /></div>
    <textarea id="c_beats" placeholder="Beat, uno per riga" style="min-height:80px">${esc((c.beats || []).join("\n"))}</textarea>
    <div class="row"><span class="muted" id="wc">${esc(c.words)} parole / obiettivo ${esc(c.target_words || "-")}</span>
      <button onclick="writeCh()">SCRIVI CON IA</button><button onclick="saveCh()">SALVA (NUOVA VERSIONE)</button>
      <button onclick="splitCh()">DIVIDI</button><button onclick="mergeCh()">UNISCI AL SUCCESSIVO</button><button onclick="archiveCh()">ARCHIVIA</button></div>
    <textarea id="ctext" oninput="$('#wc').textContent=(this.value.match(/\\S+/g)||[]).length+' parole'">${esc(c.text)}</textarea>
    <p class="muted mini">Riassunto: ${esc(c.summary || "-")}</p>`;
  $("#versions").innerHTML = c.versions.map((v, i) => `<div class="node">v${esc(v.version)} · ${esc(v.source)} · ${esc(v.words)} parole<br><span class="muted">${esc(v.created_at.slice(0, 16).replace("T", " "))} ${esc(v.note)}</span>
     <br>${i < c.versions.length - 1 ? `<button onclick="showDiff(${v.version - 1},${v.version})">DIFF CON v${v.version - 1}</button>` : ""}<button onclick="restore(${v.version})">RIPRISTINA</button></div>`).join("") || "<i>Nessuna versione</i>";
  $("#passout").innerHTML = "";
  loadNotes();
}
function fields() {
  return { title: $("#c_title").value, pov: $("#c_pov").value, time_label: $("#c_time").value, goal: $("#c_goal").value,
    conflict: $("#c_conflict").value, outcome: $("#c_outcome").value, beats: $("#c_beats").value.split("\n").map((s) => s.trim()).filter(Boolean) };
}
async function saveCh() { await api(P(`/chapters/${cur}`), { method: "PUT", json: { ...fields(), text: $("#ctext").value, note: "Modifica manuale" } }); await load(); openCh(cur); }
async function writeCh() {
  await api(P(`/chapters/${cur}`), { method: "PUT", json: fields() });
  showError("Scrittura in corso con il modello locale: puo richiedere alcuni minuti.");
  const r = await busy(() => api(P(`/chapters/${cur}/write`), { method: "POST" }));
  showError(`Capitolo scritto: ${r.words} parole (obiettivo ${r.target_words}), ${r.facts} fatti registrati nel canone.`);
  await load(); openCh(cur);
}
async function writeMissing() { const r = await busy(() => api(P("/write-missing"), { json: { limit: 1 } })); showError(`Scritti ${r.written} capitoli (premi di nuovo per il successivo; la pipeline li scrive tutti).`); load(); }
async function addChapter() { const c = await api(P("/chapters"), { json: { after_id: cur, title: "Nuovo capitolo" } }); await load(); openCh(c.id); }
async function archiveCh() { if (!confirm("Archiviare il capitolo? Resta recuperabile dalle versioni e dai backup.")) return; await api(P(`/chapters/${cur}`), { method: "DELETE" }); cur = null; load(); $("#editor").innerHTML = ""; }
async function splitCh() { const at = +prompt("Dividi prima del paragrafo numero:", "5"); if (!at) return; await api(P(`/chapters/${cur}/split`), { json: { at_paragraph: at } }); await load(); openCh(cur); }
async function mergeCh() { if (!confirm("Unire questo capitolo con il successivo?")) return; await api(P(`/chapters/${cur}/merge-next`), { method: "POST" }); await load(); openCh(cur); }
async function restore(v) { await api(P(`/chapters/${cur}/versions/${v}/restore`), { method: "POST" }); await load(); openCh(cur); }
function renderDiff(d) {
  return `<p class="muted">${esc(d.changes)} modifiche · ${esc(Math.round(d.changed_ratio * 100))}% del testo · ${esc(d.words_before)} → ${esc(d.words_after)} parole</p><div class="diff">` +
    d.chunks.map((c) => `<p><span class="muted">…${esc(c.context)}</span> ${c.before ? `<del>${esc(c.before)}</del>` : ""} ${c.after ? `<ins>${esc(c.after)}</ins>` : ""}</p>`).join("") + "</div>";
}
async function showDiff(a, b) { $("#passout").innerHTML = renderDiff(await api(P(`/chapters/${cur}/diff?v1=${a}&v2=${b}`))); }
async function move(id, dir) {
  const layout = [];
  for (const c of B.chapters) {
    let p = layout.find((x) => x.part_id === c.part_id);
    if (!p) layout.push((p = { part_id: c.part_id, chapters: [] }));
    p.chapters.push(c.id);
  }
  const p = layout.find((x) => x.chapters.includes(id)), i = p.chapters.indexOf(id), j = i + dir;
  if (j < 0 || j >= p.chapters.length) return showError("Per spostare tra parti, usa i capitoli all'inizio o alla fine della parte");
  [p.chapters[i], p.chapters[j]] = [p.chapters[j], p.chapters[i]];
  await api(P("/order"), { method: "PUT", json: { layout } });
  load();
}

async function pass(kind) {
  if (!cur) return showError("Seleziona un capitolo");
  if (kind === "continuity") {
    const r = await busy(() => api(P(`/chapters/${cur}/continuity`), { method: "POST" }));
    $("#passout").innerHTML = r.issues.length ? r.issues.map((i) => `<div class="node"><span class="pill ${i.severity === "alta" ? "bad-pill" : "warn-pill"}">${esc(i.severity)}</span> ${esc(i.type)}: ${esc(i.explanation)}<br><i>"${esc(i.quote)}"</i><br>→ ${esc(i.suggestion)}</div>`).join("") : '<span class="pill ok-pill">Nessuna incongruenza trovata</span>';
    return loadNotes();
  }
  const r = await busy(() => api(P(`/chapters/${cur}/edit/${kind}`), { method: "POST" }));
  $("#passout").innerHTML = (r.warning ? `<p class="pill warn-pill">${esc(r.warning)}</p>` : "") + renderDiff(r.diff) +
    `<button onclick="decide('${esc(r.pass_id)}','accept')">ACCETTA (NUOVA VERSIONE)</button><button onclick="decide('${esc(r.pass_id)}','reject')">RIFIUTA</button>`;
}
async function decide(id, d) { await api(P(`/passes/${id}/${d}`), { method: "POST" }); $("#passout").innerHTML = d === "accept" ? "Modifiche accettate." : "Proposta rifiutata."; await load(); openCh(cur); }
async function mechanical() {
  const r = await api(P(`/chapters/${cur}/mechanical`));
  $("#passout").innerHTML = r.length ? r.map((x) => `<div class="node">§${esc(x.paragraph)} ${esc(x.issue)}: <i>${esc(x.excerpt)}</i></div>`).join("") : '<span class="pill ok-pill">Nessun problema meccanico</span>';
}
async function loadNotes() {
  const n = await api(`/api/projects/${pid}/review-notes?status=open` + (cur ? `&subject_id=${cur}` : ""));
  $("#notes").innerHTML = n.map((x) => `<div class="node"><span class="pill">${esc(x.category)}</span> ${esc(x.note)} <button onclick="resolveNote('${esc(x.id)}')">RISOLTA</button></div>`).join("") || "<i>Nessuna nota aperta</i>";
}
async function resolveNote(id) { await api(`/api/review-notes/${id}/resolve`, { method: "POST" }); loadNotes(); }

async function saveMeta(fromExport) {
  const x = {};
  for (const k of META) { const el = $("#m_" + k); if (el && el.value !== "") x[k] = ["target_words"].includes(k) ? +el.value : k === "body_font_size" ? +el.value : el.value; }
  await api(P("/meta"), { method: "PUT", json: x });
  showError("Impostazioni salvate");
  load();
}
async function architect() {
  showError("Lo Story Architect sta progettando il libro con il modello locale...");
  const r = await busy(() => api(P("/architect"), { json: { chapters: +$("#a_ch").value || null, parts: +$("#a_parts").value || 3, force: $("#a_force").checked } }));
  showError(`Struttura creata: ${r.chapters.length} capitoli, ${r.subplots.length} sottotrame, ${r.arcs.length} archi.`);
  await load(); tab("write");
}
function renderArcs() {
  $("#arclist").innerHTML = B.arcs.map((a) => `<div class="node"><b>${esc(a.character_name)}</b>: ${esc(a.start_state)} → ${esc(a.end_state)}<br><span class="muted">${esc(a.arc)}</span> <span class="pill">${esc(JSON.parse(a.beats_json || "[]").length)} momenti</span></div>`).join("") || "<i>Nessun arco</i>";
  const names = Object.fromEntries(B.chapters.map((c) => [c.id, c.number + ". " + c.title]));
  $("#sublist").innerHTML = B.subplots.map((s) => `<div class="node"><b>${esc(s.name)}</b> <span class="pill ${s.status === "open" && !s.resolution_node_id ? "warn-pill" : "ok-pill"}">${esc(s.status)}</span><br><span class="muted">${esc(s.description)}</span><br>Risoluzione: ${esc(names[s.resolution_node_id] || "non pianificata")}</div>`).join("") || "<i>Nessuna sottotrama</i>";
  $("#sp_res").innerHTML = "<option value=''>Capitolo di risoluzione</option>" + B.chapters.map((c) => `<option value="${esc(c.id)}">${esc(c.number)}. ${esc(c.title)}</option>`).join("");
}
async function saveArc() { await api(P("/arcs"), { json: { character: $("#arc_char").value, start_state: $("#arc_start").value, end_state: $("#arc_end").value, arc: $("#arc_text").value } }); load(); }
async function saveSub() { await api(P("/subplots"), { json: { name: $("#sp_name").value, description: $("#sp_desc").value, status: $("#sp_status").value, resolution_node_id: $("#sp_res").value || null } }); load(); }
async function developmental() {
  const r = await busy(() => api(P("/developmental"), { method: "POST" }));
  $("#devout").innerHTML = `<p>${esc(r.assessment)}</p><h4>Punti di forza</h4><ul>${r.strengths.map((s) => `<li>${esc(s)}</li>`).join("")}</ul><h4>Problemi (${r.issues.length})</h4>` +
    r.issues.map((i) => `<div class="node">Cap. ${esc(i.chapter)} · <span class="pill">${esc(i.priority)}</span> ${esc(i.area)}: ${esc(i.problem)}<br>→ ${esc(i.suggestion)}</div>`).join("");
}
async function qc() {
  const r = await api(`/api/projects/${pid}/quality`, { method: "POST" });
  $("#qcout").innerHTML = `<table class="t">${r.checks.map((c) => `<tr><td>${esc(c.type)}</td><td><span class="pill ${c.status === "passed" ? "ok-pill" : c.status === "failed" ? "bad-pill" : "warn-pill"}">${esc(c.status)}</span></td><td class="mini">${esc(JSON.stringify(c.details))}</td></tr>`).join("")}</table>`;
}
async function loadArt() {
  const a = await api(`/api/projects/${pid}/assets?type=image`);
  $("#cv_art").innerHTML = "<option value=''>Nessuna illustrazione (sfumatura)</option>" + a.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("");
}
async function genArt() { showError("Generazione dell'illustrazione con ComfyUI..."); await busy(() => api(P("/cover/art"), { json: {} })); loadArt(); }
const fileLink = (path, label) => `<a href="/api/files?path=${encodeURIComponent(path)}" target="_blank">${esc(label)}</a>`;
async function makeCover() {
  const r = await busy(() => api(P("/cover"), { json: { art_asset_id: $("#cv_art").value || null, text_color: $("#cv_text").value, back_color: $("#cv_back").value } }));
  const pf = r.print.preflight;
  $("#cvout").innerHTML = `<img src="/api/files?path=${encodeURIComponent(r.ebook.path)}" style="max-height:360px;margin:10px 0" />
    <p>${fileLink(r.ebook.path, "Copertina ebook (JPEG)")} · ${fileLink(r.print.path, "Copertina di stampa (PDF)")} - dorso ${esc(r.print.spine_mm)} mm su ${esc(r.print.pages)} pagine, ${esc(r.print.size_mm.join(" x "))} mm con abbondanza</p>
    <p>Preflight: ${pf.ok ? '<span class="pill ok-pill">OK</span>' : pf.problems.map((x) => `<span class="pill bad-pill">${esc(x)}</span>`).join("")} ${[...r.ebook.warnings, ...pf.warnings].map((w) => `<span class="pill warn-pill">${esc(w)}</span>`).join("")}</p>`;
}
async function exportBook() {
  showError("Impaginazione in corso...");
  const r = await busy(() => api(P("/export"), { json: { cover_asset_id: $("#cv_art").value || null } }));
  $("#expout").innerHTML = r.deliverables.map((d) => {
    const m = JSON.parse(d.metadata_json || "{}"), pf = m.preflight;
    return `<div class="node"><a href="/api/deliverables/${esc(d.id)}/download">${esc(d.title)}</a> ${m.pages ? `· ${esc(m.pages)} pagine` : ""} ${m.words ? `· ${esc(m.words)} parole` : ""}
      ${pf ? (pf.ok ? '<span class="pill ok-pill">preflight OK</span>' : pf.problems.map((x) => `<span class="pill bad-pill">${esc(x)}</span>`).join("")) + pf.warnings.map((w) => `<span class="pill warn-pill">${esc(w)}</span>`).join("") : ""}</div>`;
  }).join("");
}

(async () => {
  if (!pid) return showError("Nessun progetto selezionato");
  const p = await api(`/api/projects/${pid}`);
  $("#ptitle").textContent = "Book Editor · " + p.project.title;
  await load();
  tab("write");
  if (B.chapters.length) openCh(B.chapters[0].id);
})();
