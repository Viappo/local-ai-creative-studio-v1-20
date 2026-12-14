let pid = null,
  change = null,
  cur = null,
  lastHealth = {};
const q = (x) => document.querySelector(x),
  api = async (u, o) => {
    let r = await fetch(u, o),
      ct = r.headers.get("content-type") || "",
      j = ct.includes("json") ? await r.json() : await r.text();
    if (!r.ok) throw Error(errMsg(j));
    return j;
  };
let versionNote = null;
async function health() {
  let h = await api("/api/health");
  lastHealth = h;
  if (versionNote === null) {
    versionNote = "";
    try {
      let v = await api("/api/system/versions");
      if (v.newer_available) versionNote = v.message;
    } catch (e) {}
  }
  q("#health").innerHTML = (versionNote ? `<div class="bad" style="white-space:normal">⚠ ${esc(versionNote)}</div>` : "") + Object.entries(h)
    .map(([k, v]) => `<div class="${esc(v.ok ? "ok" : "bad")}" title="${esc(v.error || v.message || v.version || "")}"${!v.ok && k === "comfyui" ? ` style="cursor:pointer" onclick="location.href='/static/system.html?tab=prov'"` : ""}>● ${esc(k)}: ${esc(v.ok ? "OK" : "NON ATTIVO")}${!v.ok && k === "comfyui" ? " <u>perché?</u>" : ""}</div>`)
    .join("");
}
async function list() {
  let p = await api("/api/projects");
  q("#projects").innerHTML = p.map((x) => `<button onclick="openP('${esc(x.id)}')">${esc(x.title)}</button>`).join("");
}
function showNew() {
  q("#new").classList.remove("hidden");
  q("#studio").classList.add("hidden");
}
function tab(id) {
  document.querySelectorAll(".tab").forEach((x) => x.classList.add("hidden"));
  q("#" + id).classList.remove("hidden");
  if (id === "assets") loadAssets();
  if (id === "bible") loadBible();
}
async function createProject() {
  let x = {
    kind: q("#kind").value,
    title: q("#title").value,
    concept: q("#concept").value,
    style: q("#style").value || "Professionale",
    target_length: q("#length").value || "Da definire",
  };
  let p = await api("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(x),
  });
  if (q("#autostart") && q("#autostart").checked) {
    await api(`/api/projects/${p.id}/pipeline/start`, { method: "POST" });
  }
  openP(p.id);
}
async function openP(id) {
  pid = id;
  let x = await api("/api/projects/" + id);
  q("#new").classList.add("hidden");
  q("#studio").classList.remove("hidden");
  q("#ptitle").textContent = x.project.title;
  q("#meta").textContent =
    x.project.kind + " · " + x.project.style + " · " + x.project.target_length + " · V" + x.project.version;
  q("#concept_text").textContent = x.project.concept || "";
  cur = x.project;
  nextStep().catch(() => {});
  loadProduction().catch(() => {});
  const NODE_STATI = { draft: "da scrivere", written: "scritto", approved: "approvato", locked: "bloccato" };
  const TIPI = { sequence: "sequenza", scene: "scena", chapter: "capitolo", act: "atto", page: "pagina", panel: "vignetta", track: "traccia", episode: "episodio", level: "livello" };
  const written = new Set(x.nodes.filter((n) => n.status !== "draft").map((n) => n.parent_id));
  q("#nodes").innerHTML = x.nodes
    .map((n) => `<div class="node"><b>${esc(n.title)}</b> · ${esc(TIPI[n.type] || n.type)} · ${esc(n.status === "draft" && written.has(n.id) ? "scritto" : NODE_STATI[n.status] || n.status)}</div>`)
    .join("");
  tab("overview");
  jobs();
  list();
}
async function productionPlan() {
  let p = await api(`/api/projects/${pid}/plan`, { method: "POST" });
  q("#change").textContent = p.summary + "\n" + JSON.stringify(p.deliverables, null, 2);
  jobs();
}
async function revisionPlan() {
  let x = await api(`/api/projects/${pid}/revision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: q("#revision").value }),
  });
  change = x;
  q("#change").textContent = JSON.stringify(JSON.parse(x.plan_json), null, 2);
  q("#apply").classList.remove("hidden");
  q("#apply").onclick = async () => {
    await api("/api/change-sets/" + change.id + "/apply", { method: "POST" });
    openP(pid);
  };
}
const CODE = { "text-high": "Testi", "image-gpu": "Disegni", "video-gpu": "Inquadrature", "audio-gpu": "Voce, musica e copertina",
  "render-cpu": "Montaggio e impaginazione", "quality-control": "Controllo qualita", export: "Consegna", director: "Regia", acceptance: "Collaudo" };
const STATI = { pending: "in coda", retrying: "nuovo tentativo", running: "in esecuzione", completed: "completato",
  blocked: "bloccato", failed: "fallito", canceled: "annullato", planned: "pianificato" };
async function jobs() {
  let j = await api("/api/jobs" + (pid ? "?project_id=" + encodeURIComponent(pid) : ""));
  let w = null;
  try { w = await api("/api/system/worker"); } catch (e) {}
  let head = "";
  if (w) {
    let mins = Math.floor((w.busy_s || 0) / 60);
    let idle = !w.doing || w.doing.startsWith("in attesa") || w.doing === "avvio";
    head = w.ok && idle
      ? `<div class="node"><b>Lo Studio e pronto:</b> nessun lavoro in corso.</div>`
      : w.ok
      ? `<div class="node"><b>Lo Studio sta lavorando:</b> ${esc(w.doing || "")}${mins ? ` <small>(da ${mins} min)</small>` : ""}` +
        (w.project_id && pid && w.project_id !== pid && j.some((x) => x.status === "pending")
          ? `<br><small>I lavori di questo progetto partono appena finisce il passo in corso di un altro progetto: fumetti, film e libri si alternano.</small>` : "") +
        `</div>`
      : `<div class="node job-failed"><b>Il motore dei lavori non risponde.</b> ${esc(w.error || "")}${w.hint ? `<br><small>${esc(w.hint)}</small>` : ""}</div>`;
  }
  q("#jobs").innerHTML = head + j
    .map(
      (x) =>
        `<div class="node job-${esc(x.status)}"><b>${esc(CODE[x.queue] || x.queue)}</b> · ${esc(STATI[x.status] || x.status)}` +
        (x.error ? `<br><small>${esc(x.error)}</small>` : "") +
        (["failed", "blocked", "canceled"].includes(x.status) ? ` <button onclick="retryJob('${esc(x.id)}')">RIPROVA</button>` : "") +
        `</div>`,
    )
    .join("") || head || "<i>Nessun lavoro</i>";
}
async function retryJob(id) {
  await api(`/api/jobs/${id}/retry`, { method: "POST" });
  jobs();
}
async function writeUnits() {
  q("#change").textContent = "Scrittura in corso con il modello locale: puo richiedere diversi minuti...";
  let x = await api(`/api/projects/${pid}/write`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ only_missing: true, limit: 1 }) });
  q("#change").textContent = `Scritte ${x.written} unita (premi di nuovo per la successiva; la pipeline le scrive tutte).`;
  openP(pid);
}
function openBook() {
  if (pid) location.href = "/static/book.html?project=" + encodeURIComponent(pid);
}
function openMusic() {
  if (pid) location.href = "/static/music.html?project=" + encodeURIComponent(pid);
}
function openGame() {
  if (pid) location.href = "/static/game.html?project=" + encodeURIComponent(pid);
}
function openQC() {
  if (pid) location.href = "/static/qc.html?project=" + encodeURIComponent(pid);
}
function openAnim() {
  if (pid) location.href = "/static/anim.html?project=" + encodeURIComponent(pid);
}
function openFilm() {
  if (pid) location.href = "/static/film.html?project=" + encodeURIComponent(pid);
}
function openAudio() {
  if (pid) location.href = "/static/audio.html?project=" + encodeURIComponent(pid);
}
function openMedia() {
  if (pid) location.href = "/static/media.html?project=" + encodeURIComponent(pid);
}
setInterval(() => pid && jobs().catch(() => {}), 5000);
api("/api/system/info").then((i) => (q("#appver").textContent = "LOCAL · OPEN SOURCE · v" + i.version)).catch(() => {});
async function backupProject() {
  let x = await api(`/api/projects/${pid}/backup`, { method: "POST" });
  alert("Backup creato: " + x.id + " (" + x.files + " file, SHA-256 " + x.sha256.slice(0, 12) + "...)");
}
async function uploadAssets() {
  let fd = new FormData();
  for (let f of q("#assetFiles").files) fd.append("files", f);
  fd.append("license_name", q("#assetLicense").value);
  await api(`/api/projects/${pid}/assets`, { method: "POST", body: fd });
  loadAssets();
}
async function loadAssets() {
  let a = await api(`/api/projects/${pid}/assets`);
  q("#assetList").innerHTML =
    a
      .map(
        (x) =>
          `<div class="asset"><span><b>${esc(x.name)}</b><br><span class="pill">${esc(x.type)}</span><small>${esc(x.sha256.slice(0, 12))} · ${esc(x.size)} byte · ${esc(x.license)}</small></span><a href="/api/assets/${esc(x.id)}/download">Scarica</a><button onclick="deleteAsset('${esc(x.id)}')">Elimina</button></div>`,
      )
      .join("") || "<p>Nessun asset.</p>";
}
async function deleteAsset(id) {
  await api("/api/assets/" + id, { method: "DELETE" });
  loadAssets();
}
const csv = (x) =>
  x
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
async function saveBible() {
  let rules = {};
  try {
    rules = JSON.parse(q("#rules").value || "{}");
  } catch (e) {
    alert("Regole JSON non valide");
    return;
  }
  await api(`/api/projects/${pid}/story-bible`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title: q("#btitle").value || "Story Bible",
      canon_summary: q("#canon").value,
      themes: csv(q("#themes").value),
      tone: q("#tone").value,
      genres: csv(q("#genres").value),
      rules,
    }),
  });
  loadBible();
}
async function saveCharacter() {
  await api(`/api/projects/${pid}/characters`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: q("#cname").value,
      role: q("#crole").value,
      description: q("#cdesc").value,
      motivation: q("#cmotivation").value,
    }),
  });
  loadBible();
}
async function saveLocation() {
  await api(`/api/projects/${pid}/locations`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: q("#lname").value, description: q("#ldesc").value }),
  });
  loadBible();
}
async function saveFact() {
  await api(`/api/projects/${pid}/facts`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      category: q("#fcategory").value,
      key: q("#fkey").value,
      value: q("#fvalue").value,
    }),
  });
  loadBible();
}
async function loadBible() {
  let s = await api(`/api/projects/${pid}/story-bible`);
  if (s.bible) {
    q("#btitle").value = s.bible.title;
    q("#canon").value = s.bible.canon_summary;
    q("#themes").value = JSON.parse(s.bible.themes_json).join(", ");
    q("#tone").value = s.bible.tone;
    q("#genres").value = JSON.parse(s.bible.genres_json).join(", ");
    q("#rules").value = JSON.stringify(JSON.parse(s.bible.rules_json), null, 2);
    q("#bstatus").innerHTML = `<span class="pill">Versione ${esc(s.bible.version)}</span> ${esc(s.bible.status)}`;
  }
  q("#characters").innerHTML = s.characters
    .map((x) => `<div class="node"><b>${esc(x.name)}</b> · ${esc(x.role)} · V${esc(x.version)}<br>${esc(x.description)}</div>`)
    .join("");
  q("#locations").innerHTML = s.locations
    .map((x) => `<div class="node"><b>${esc(x.name)}</b> · V${esc(x.version)}<br>${esc(x.description)}</div>`)
    .join("");
  q("#facts").innerHTML = s.facts
    .map((x) => `<div class="node"><b>${esc(x.category)}/${esc(x.fact_key)}</b>: ${esc(x.fact_value)}</div>`)
    .join("");
}
health();
list();
{
  const wanted = new URLSearchParams(location.search).get("project");
  if (wanted) openP(wanted).catch(() => {});
}
setInterval(health, 10000);
setInterval(jobs, 5000);

async function startPipeline() {
  let x = await api(`/api/projects/${pid}/pipeline/start`, { method: "POST" });
  alert("Pipeline avviata: " + x.run_id);
  loadProduction();
  nextStep().catch(() => {});
}
async function runQuality() {
  let x = await api(`/api/projects/${pid}/quality`, { method: "POST" });
  alert(x.passed ? "Quality gate superato" : "Quality gate con errori");
  loadProduction();
}
async function finalizeProject() {
  let x = await api(`/api/projects/${pid}/finalize`, { method: "POST" });
  await loadProduction();
  alert("Deliverable generati: " + x.length);
}
async function loadProduction() {
  if (!pid) return;
  let x = await api(`/api/projects/${pid}/pipeline`);
  if (!x.runs.length && !x.gates.length && !x.deliverables.length) {
    q("#production").innerHTML = "<p class=\"muted\">Produzione non ancora avviata: premi <b>AVVIA PIPELINE</b>.</p>";
    return;
  }
  const play = (d) => {
    let u = `/api/deliverables/${esc(d.id)}/download`;
    if (d.type === "video_master") return `<video controls preload="metadata" src="${u}" style="width:100%;max-height:360px;border-radius:8px;margin-top:6px"></video>`;
    if (/^(audio_master_mp3|music_mp3|audiobook)/.test(d.type)) return `<audio controls preload="none" src="${u}" style="width:100%;margin-top:6px"></audio>`;
    return "";
  };
  let run = x.runs[0];
  q("#production").innerHTML =
    (run ? `<div class="node"><b>Pipeline:</b> ${esc(STATI[run.status] || run.status)} · ${Math.round((run.progress || 0) * 100)}%${run.error ? `<br><small>${esc(run.error)}</small>` : ""}</div>` : "") +
    "<h4>Prodotto finito</h4>" +
    (x.deliverables
      .map(
        (d) =>
          `<div class="node"><b>${esc(d.title)}</b> · <a href="/api/deliverables/${esc(d.id)}/download">Scarica</a>${play(d)}</div>`,
      )
      .join("") || "<p class=\"muted\">ancora nessuno: compare qui quando la pipeline arriva alla consegna</p>") +
    "<h4>Fasi di revisione</h4>" +
    (x.gates.map((g) => `<div class="node">${esc(g.name)} · ${esc({ pending: "da approvare", approved: "approvata", rejected: "da rifare" }[g.status] || g.status)}</div>`).join("") || "<p class=\"muted\">nessuna</p>");
}
// tipi di progetto che hanno bisogno di ComfyUI per immagini, video o musica
const NEEDS_COMFY = { comic: "le tavole", film: "storyboard e video", animation: "i disegni e le animazioni", music: "la musica", videogame: "ritratti e sfondi" };
async function nextStep() {
  if (!cur) return;
  let x = await api(`/api/projects/${pid}/pipeline`);
  let parts = [];
  let comfyDown = lastHealth.comfyui && !lastHealth.comfyui.ok;
  if (comfyDown && NEEDS_COMFY[cur.kind])
    parts.push(
      `<div class="warn">ComfyUI non e attivo: ${esc(NEEDS_COMFY[cur.kind])} non si possono generare (i lavori resterebbero "bloccati"). ` +
        `Motivo e soluzione in <a href="/static/system.html">Sistema &gt; Motori</a>.</div>`,
    );
  if (!x.runs.length) parts.push("<div><b>Prossimo passo:</b> premi <b>AVVIA PIPELINE</b>: lo Studio scrive testi e sceneggiatura e mette in coda la generazione. L'avanzamento compare in <i>Coda lavori</i>.</div>");
  q("#nextStep").innerHTML = parts.join("");
}
function copyConcept() {
  navigator.clipboard?.writeText(cur?.concept || "");
}
function reuseConcept() {
  if (!cur) return;
  showNew();
  q("#kind").value = cur.kind;
  q("#title").value = cur.title + " (nuova versione)";
  q("#concept").value = cur.concept || "";
  q("#style").value = cur.style || "";
  q("#length").value = cur.target_length || "";
}
async function deleteProject() {
  if (!cur) return;
  let t = prompt(
    `Eliminare "${cur.title}" con capitoli, tavole, asset e lavori?\nPrima viene creato un backup completo (ripristinabile da Sistema > Backup).\n\nPer confermare scrivi il titolo esatto:`,
  );
  if (t === null) return;
  let x = await api(`/api/projects/${pid}/delete`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirm_title: t }),
  });
  alert(`Progetto eliminato. Backup: ${x.backup}`);
  pid = null;
  cur = null;
  q("#studio").classList.add("hidden");
  list();
}
setInterval(loadProduction, 8000);
function openBoardEditor() {
  if (!pid) return;
  window.location = "/static/board.html?project=" + encodeURIComponent(pid);
}

function openBatch() {
  if (!pid) return;
  window.location = "/static/batch.html?project=" + encodeURIComponent(pid);
}

function openRegia() {
  if (pid) location.href = "/static/regia.html?project=" + encodeURIComponent(pid);
}

function openChat() {
  if (pid) location.href = "/static/chat.html?project=" + encodeURIComponent(pid);
}

function openAdvanced() {
  if (pid) location.href = "/static/advanced.html?project=" + encodeURIComponent(pid);
}
