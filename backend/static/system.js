const $ = (s) => document.querySelector(s);
async function api(u, o = {}) {
  if (o.json !== undefined) o = { ...o, method: o.method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(o.json) };
  const r = await fetch(u, o);
  const ct = r.headers.get("content-type") || "";
  const j = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw Error(errMsg(j));
  return j;
}
const pill = (ok, txt) => `<span class="pill ${ok === true ? "ok-pill" : ok === false ? "bad-pill" : "warn-pill"}">${esc(txt)}</span>`;
const PATHS = ["assets", "exports", "models", "cache", "backups", "logs", "tools"];

function tab(t) {
  document.querySelectorAll(".tab").forEach((x) => x.classList.add("hidden"));
  $("#" + t).classList.remove("hidden");
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  ({ hw: loadHw, comp: loadComp, prov: loadProv, set: loadSet, bk: loadBk, diag: loadDiag })[t]();
}

async function loadHw() {
  $("#hw").innerHTML = "Rilevamento in corso...";
  const h = await api("/api/system/hardware");
  $("#hw").innerHTML = `<h2>Hardware rilevato</h2>
    <table class="t"><tr><th>Sistema</th><td>${esc(h.os)}</td></tr>
    <tr><th>CPU</th><td>${esc(h.cpu.name)} · ${esc(h.cpu.cores)} core / ${esc(h.cpu.threads)} thread</td></tr>
    <tr><th>RAM</th><td>${esc(h.ram.total_gb)} GB totali · ${esc(h.ram.available_gb)} GB disponibili</td></tr>
    <tr><th>Backend</th><td>${h.backends.map((b) => pill(true, b)).join("")}</td></tr>
    <tr><th>Profilo suggerito</th><td>${pill(null, h.suggested_profile)} ${esc(h.profile_details.note)} ${h.profile_tested ? "" : pill(null, "non ancora certificato")}</td></tr></table>
    <h3>GPU</h3><table class="t"><tr><th>Nome</th><th>Tipo</th><th>VRAM</th><th>Libera</th><th>Driver</th><th>Fonte</th></tr>
    ${h.gpus.map((g) => `<tr><td>${esc(g.name)}</td><td>${g.dedicated ? "dedicata" : "integrata (memoria condivisa, non sommata)"}</td>
      <td>${esc(g.vram_total_gb ?? "?")} GB</td><td>${esc(g.vram_free_gb ?? "-")}</td><td>${esc(g.driver || "")}</td><td>${esc(g.source)}</td></tr>`).join("") || "<tr><td colspan=6>Nessuna GPU rilevata: funzionamento solo CPU</td></tr>"}</table>
    <h3>Spazio su disco</h3><table class="t">${Object.entries(h.storage).map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v.path)}</td><td>${esc(v.free_gb ?? "?")} GB liberi su ${esc(v.total_gb ?? "?")}</td></tr>`).join("")}</table>
    <p class="muted">${h.notes.map(esc).join("<br>")}</p>`;
}

async function loadComp() {
  $("#comp").innerHTML = "Lettura stato componenti...";
  const c = await api("/api/system/components");
  $("#comp").innerHTML = `<h2>Componenti e modelli · release ${esc(c.release)}</h2>
    <p>Profilo hardware: ${pill(null, c.hardware_profile)} · Profili installati: ${c.installed_profiles.map((p) => pill(true, p)).join("") || pill(false, "nessuno")}</p>
    <p class="muted">Installazione e aggiornamento: <b>INSTALLA.bat</b> / <b>AGGIORNA.bat</b> (es. <code>AGGIORNA.bat -Profili COMIC,MUSIC</code>). I modelli Ollama si possono installare anche da qui.</p>
    <h3>Profili</h3><table class="t"><tr><th>Profilo</th><th>Contenuto</th><th>Stato</th><th>Spazio</th></tr>
    ${c.profiles.map((p) => `<tr><td><b>${esc(p.name)}</b></td><td>${esc(p.label)}</td><td>${esc(p.installed)}/${esc(p.total)}</td><td>${esc(p.size_gb)} GB</td></tr>`).join("")}</table>
    <h3>Componenti</h3><table class="t"><tr><th>Componente</th><th>Versione</th><th>Licenza</th><th>Stato</th><th></th></tr>
    ${c.components.map((x) => `<tr><td>${esc(x.label)}</td><td>${esc(x.version || "")}</td><td>${esc(x.license || "")}</td>
      <td>${pill(x.state === "installato" ? true : x.optional ? null : false, x.state)}</td>
      <td>${x.type === "ollama" && x.state !== "installato" ? `<button onclick="pull('${esc(x.id)}')">INSTALLA</button>` : ""}</td></tr>`).join("")}</table>
    <button onclick="verify()">VERIFICA INTEGRITA (SHA-256)</button><div id="verout"></div>`;
}
async function pull(id) { showError("Download del modello avviato: puo richiedere diversi minuti"); await api(`/api/system/components/${id}/install`, { method: "POST" }); loadComp(); }
async function verify() {
  const v = await api("/api/system/components/verify");
  $("#verout").innerHTML = v.failed.length ? v.failed.map((f) => `<div>${pill(false, f.component)} ${esc(f.file)} ${esc(f.error || "hash diverso")}</div>`).join("") : pill(true, `${v.checked} file verificati`);
}

async function loadProv() {
  $("#prov").innerHTML = `<div id="comfyDoc" class="card"><h2>ComfyUI</h2><p class="muted">Controllo in corso...</p></div><div id="provList"></div>`;
  loadComfyDoc().catch((e) => ($("#comfyDoc").innerHTML = `<h2>ComfyUI</h2><p>${esc(e.message)}</p>`));
  const p = await api("/api/system/providers");
  const wf = await api("/api/system/workflows");
  $("#provList").innerHTML = `<h2>Motori (Provider Layer)</h2><table class="t"><tr><th>Motore</th><th>Stato</th><th>Capacita</th><th>Licenza</th><th>Dettagli</th></tr>
    ${Object.entries(p).map(([k, v]) => `<tr><td><b>${esc(v.engine)}</b></td><td>${pill(!!v.ok, v.ok ? "attivo" : "non attivo")}</td>
      <td>${v.capabilities.map((c) => `<span class="pill">${esc(c)}</span>`).join("")}</td><td>${esc(v.license)}</td>
      <td class="muted">${esc(v.version || v.error || "")} ${v.models ? esc(v.models.join(", ")) : ""}</td></tr>`).join("")}</table>
    <h3>Workflow di libreria</h3><table class="t">${wf.map((w) => `<tr><td><b>${esc(w.name)}</b> v${esc(w.version)}</td><td>${esc(w.description)}</td><td>${esc(w.license)}</td></tr>`).join("")}</table>`;
}

// Diagnosi di ComfyUI: causa, cosa fare, pulsanti e log, senza cercare file sul disco
async function loadComfyDoc() {
  const d = await api("/api/system/comfyui/diagnosis");
  const i = d.install || {};
  const btns = d.ok ? `<button onclick="comfyRestart()">RIAVVIA COMFYUI</button>` :
    `<button onclick="comfyRestart()">RIAVVIA COMFYUI</button>` +
    (d.can_repair ? `<button onclick="comfyRepair(false)">RIPARA COMFYUI</button><button onclick="comfyRepair(true)">RIPARA COMFYUI (CPU)</button>` : "");
  const gpuBtn = d.livello > 0 && d.gpu_disponibile ? `<button onclick="comfyRetryGpu()">RIPROVA LA GPU</button>` : "";
  $("#comfyDoc").innerHTML = `<h2>ComfyUI ${pill(d.ok, d.ok ? "attivo" : "non attivo")}</h2>
    <p><b>Causa:</b> ${esc(d.cause || "-")}</p>
    ${d.action ? `<p><b>Cosa fare:</b> ${esc(d.action)}</p>` : ""}
    <p class="muted">PyTorch ${esc(i.pytorch || "-")} (${esc(i.backend || "-")}) · argomenti: ${esc((i.argomenti || []).join(" "))}
      · nello Studio: ${esc(d.launcher ? d.launcher.state + (d.launcher.last_error ? " - " + d.launcher.last_error : "") : "-")}</p>
    ${d.livello > 0 ? `<p><b>Modalita:</b> ${esc(d.modalita)} (passata da sola dopo un blocco della GPU: ${esc(d.ripiego || "-")})</p>` : ""}
    <div class="row" style="flex:0 0 auto">${btns}${gpuBtn}<button onclick="comfyCopy()">COPIA DIAGNOSI</button></div>
    <details><summary>Log dell'ultimo avvio (${d.log_comfyui.length} righe)</summary><pre style="max-height:300px;overflow:auto">${esc(d.log_comfyui.join("\n"))}</pre></details>
    ${d.log_riparazione.length ? `<details><summary>Log della riparazione</summary><pre style="max-height:300px;overflow:auto">${esc(d.log_riparazione.join("\n"))}</pre></details>` : ""}`;
}
async function comfyRestart() { const r = await api("/api/system/comfyui/restart", { method: "POST" }); showError(r.message); setTimeout(loadComfyDoc, 5000); }
async function comfyRetryGpu() { const r = await api("/api/system/comfyui/retry-gpu", { method: "POST" }); showError(r.message); setTimeout(loadComfyDoc, 5000); }
async function comfyRepair(cpu) {
  if (!confirm(cpu ? "Rifare l'ambiente di ComfyUI per la CPU (lento ma stabile)?" : "Rifare l'ambiente di ComfyUI (10-15 minuti)?")) return;
  const r = await api("/api/system/comfyui/repair", { json: { cpu } });
  showError(r.message);
  setTimeout(loadComfyDoc, 3000);
}
async function comfyCopy() {
  const t = await api("/api/system/comfyui/report");
  try { await navigator.clipboard.writeText(t); showError("Diagnosi copiata: incollala nella chat con Ctrl+V"); }
  catch (e) { const w = window.open("", "_blank"); if (w) w.document.body.innerText = t; else showError(t.slice(0, 1500)); }
}

let current = null;
async function loadSet() {
  current = await api("/api/system/settings");
  $("#setinfo").innerHTML = `<p class="muted">Versione ${esc(current.version)} · configurazione in ${esc(current.home)}</p>`;
  $("#s_ollama").value = current.services.ollama_url;
  $("#s_comfy").value = current.services.comfyui_url;
  $("#s_llm").value = current.models.llm;
  $("#s_emb").value = current.models.embedding;
  $("#s_voice").value = current.models.piper_voice;
  $("#s_prof").value = current.profile;
  $("#s_author").value = current.author || "";
  const off = current.offline_paths || {};
  $("#s_paths").innerHTML = `<table class="t">${PATHS.map((k) => `<tr><td><b>${esc(k)}</b></td><td class="mono">${esc(current.resolved_paths[k])}</td><td>${off[k] ? `<span class="pill bad-pill">scollegato</span>` : ""}</td></tr>`).join("")}</table>
    <p class="muted">Per spostare una categoria su un altro disco (con verifica SHA-256) o ricollegare un disco: <a href="/static/storage.html">Dischi e offline</a>.</p>`;
}
async function saveSettings() {
  await api("/api/system/settings", { method: "PUT", json: {
    services: { ollama_url: $("#s_ollama").value, comfyui_url: $("#s_comfy").value },
    models: { llm: $("#s_llm").value, embedding: $("#s_emb").value, piper_voice: $("#s_voice").value },
    profile: $("#s_prof").value, author: $("#s_author").value } });
  showError("Impostazioni salvate");
  loadSet();
}

async function loadBk() {
  const b = await api("/api/system/backups");
  $("#bk").innerHTML = `<h2>Backup e ripristino</h2>
    <p class="muted">Ogni backup contiene database, asset e un manifest con SHA-256 di ogni file. Il ripristino verifica gli hash, crea prima un backup di sicurezza e sposta (non cancella) gli asset attuali.</p>
    <button onclick="newBackup()">CREA BACKUP COMPLETO</button>
    <table class="t"><tr><th>Backup</th><th>Tipo</th><th>Versione</th><th>File</th><th>Dimensione</th><th></th></tr>
    ${b.map((x) => `<tr><td>${esc(x.id)}</td><td>${esc(x.kind || "")}${x.project_id ? " (progetto)" : ""}</td><td>${esc(x.app_version || "")} / schema ${esc(x.schema_version ?? "")}</td>
      <td>${esc(x.file_count ?? "")}</td><td>${esc((x.size / 1048576).toFixed(1))} MB</td>
      <td><button onclick="verifyBk('${esc(x.id)}')">VERIFICA</button><button onclick="restoreBk('${esc(x.id)}', ${x.project_id ? "true" : "false"})">RIPRISTINA</button></td></tr>`).join("") || "<tr><td colspan=6>Nessun backup</td></tr>"}</table>`;
}
async function newBackup() { const r = await api("/api/system/backups", { method: "POST" }); showError(`Backup creato: ${r.id} (${r.files} file)`); loadBk(); }
async function verifyBk(id) { const v = await api(`/api/system/backups/${encodeURIComponent(id)}/verify`); showError(v.ok ? `Backup integro (${v.files} file)` : "Problemi: " + v.problems.join("; ")); }
async function restoreBk(id, isProject) {
  if (!confirm("Ripristinare questo backup? I dati attuali verranno sostituiti (un backup di sicurezza viene creato prima).")) return;
  let full = false;
  if (isProject) full = confirm("E un backup di progetto ma contiene l'intero database: anche gli altri progetti torneranno a quella data. Continuare?");
  if (isProject && !full) return;
  const r = await api(`/api/system/backups/${encodeURIComponent(id)}/restore`, { json: { confirm: true, accept_full_db: full } });
  showError(`Ripristino completato. Backup di sicurezza: ${r.safety_backup}`);
  loadBk();
}

async function loadDiag() {
  $("#diag").innerHTML = "Raccolta diagnostica...";
  const d = await api("/api/system/diagnostics");
  const blob = new Blob([JSON.stringify(d, null, 2)], { type: "application/json" });
  $("#diag").innerHTML = `<h2>Diagnostica</h2><p>Database: integrity ${esc(d.database.integrity)}, violazioni FK ${esc(d.database.foreign_key_violations)}, schema ${esc(d.database.schema_version)}</p>
    <p class="muted">Il file esportato non contiene token, password, nomi utente nei percorsi o contenuti dei progetti.</p>
    <a download="diagnostica_creative_studio.json" href="${URL.createObjectURL(blob)}"><button>ESPORTA DIAGNOSTICA</button></a>
    ${Object.entries(d.logs).map(([k, v]) => `<h3>${esc(k)}</h3><pre style="max-height:240px;overflow:auto">${esc(v.slice(-60).join("\n"))}</pre>`).join("")}`;
}

tab(new URLSearchParams(location.search).get("tab") || "hw");
