// Modelli e hardware (P9): Model Manager, profili e collaudo, compatibilita dei workflow, coda GPU e limiti.
const qs = new URLSearchParams(location.search),
  q = (s) => document.querySelector(s);
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = Error(errMsg(j));
    e.payload = j;
    e.status = r.status;
    throw e;
  }
  return j;
};
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const say = (el, html) => q(el) && (q(el).innerHTML = html);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el && q(el)) say(el, `<p class="bad">${esc(e.message)}</p>`);
    else showError(e.message);
  }
};
const LV = { ok: "Compatibile", limite: "Al limite", insufficiente: "Insufficiente", "non supportato": "Non supportato" };
const lv = (l) => `<span class="lv lv-${esc(String(l).split(" ")[0])}">${esc(LV[l] || l)}</span>`;
const dot = (l) => `<span class="dot ${esc(String(l).split(" ")[0])}" title="${esc(LV[l] || l)}"></span>`;
const ST = { installato: "ok-pill", "non installato": "", "da aggiornare": "warn-pill", corrotto: "bad-pill", "in corso": "warn-pill", "Ollama spento": "warn-pill" };
const TYPE = { hf: "Pesi", ollama: "LLM", pip: "Motore" };
const gb = (v) => (v === null || v === undefined ? "–" : `${v} GB`);
let S = { models: [], compat: null, timer: null };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?tab=${t}`);
  ({ models: loadModels, hw: () => loadHW(false), compat: loadCompat, res: loadRes })[t]?.();
}

// ------------------------------------------------------------------------------------------- modelli
const loadModels = guard(async () => {
  const d = await api("/api/system/models");
  S.models = d.models;
  say("#disk", `Modelli: ${d.disk.used_gb} GB · libero ${d.disk.free_gb} GB su ${d.disk.total_gb} GB (${esc(d.disk.path)})`);
  drawModels();
  drawTasks(d.tasks);
  clearTimeout(S.timer);
  if (S.models.some((m) => m.task)) S.timer = setTimeout(loadModels, 2500);
}, "#mlist");

function drawModels() {
  const f = (q("#mq").value || "").toLowerCase(),
    st = q("#mstate").value,
    ty = q("#mtype").value;
  const rows = S.models.filter(
    (m) => (!f || (m.name + " " + m.engine + " " + (m.model || "")).toLowerCase().includes(f)) && (!st || m.status === st) && (!ty || m.type === ty)
  );
  if (!rows.length) return say("#mlist", `<p class="muted">Nessun modello con questi filtri.</p>`);
  say(
    "#mlist",
    rows
      .map((m) => {
        const used = (m.used_by || []).map((u) => `${esc(u.workflow)}${u.default ? " ★" : ""}`).join(", ");
        const acts = [];
        if (m.managed_in_app) {
          if (!m.installed) acts.push(`<button class="primary" onclick="act('install','${m.id}')">INSTALLA</button>`);
          if (m.status === "da aggiornare" || m.status === "corrotto") acts.push(`<button class="primary" onclick="act('update','${m.id}')">AGGIORNA</button>`);
          if (m.installed) acts.push(`<button class="ghost" onclick="act('verify','${m.id}')">VERIFICA</button>`);
          if (m.installed) acts.push(`<button class="danger" onclick="removeModel('${m.id}')">RIMUOVI</button>`);
        } else acts.push(`<span class="muted small">si aggiorna con AGGIORNA.bat</span>`);
        return `<div class="mrow" id="m-${esc(m.id)}">
          <div><h3>${esc(m.name)} <span class="pill">${esc(TYPE[m.type] || m.type)}</span></h3>
            <div class="meta">Motore <b>${esc(m.engine)}</b>${m.model ? ` · modello <b>${esc(m.model)}</b>` : ""} · licenza <b>${esc(m.license || "–")}</b>${
              m.profiles.length ? ` · profili ${m.profiles.map((p) => `<span class="pill">${esc(p)}</span>`).join("")}` : ""
            }</div>
            ${used ? `<div class="meta">Usato da: ${used}</div>` : ""}
            ${m.path ? `<div class="mono">${esc(m.path)}</div>` : ""}
          </div>
          <div class="meta">
            <span class="pill ${ST[m.status] || ""}">${esc(m.status)}</span>${m.optional ? ' <span class="pill">opzionale</span>' : ""}<br />
            Versione <b>${esc(m.version || m.manifest_version || "–")}</b><br />
            Dimensione <b>${m.size_mb ? (m.size_mb >= 1024 ? (m.size_mb / 1024).toFixed(1) + " GB" : m.size_mb + " MB") : "–"}</b> · VRAM <b>${gb(m.vram_gb)}</b>${
              m.vram_rec_gb && m.vram_rec_gb !== m.vram_gb ? ` (cons. ${m.vram_rec_gb} GB)` : ""
            } · RAM <b>${gb(m.ram_gb)}</b><br />
            ${m.checksum ? `SHA-256 <span class="mono">${esc(m.checksum.slice(0, 16))}…</span>${m.verified_at ? " · verificato " + esc(m.verified_at.slice(0, 16).replace("T", " ")) : ""}` : ""}
            ${m.task ? `<div class="bar"><i id="bar-${esc(m.id)}" style="width:5%"></i></div>` : ""}
          </div>
          <div class="acts">${acts.join("")}</div></div>`;
      })
      .join("")
  );
  S.models.filter((m) => m.task).forEach((m) => progress(m));
}

async function progress(m) {
  try {
    const t = await api(`/api/system/models/tasks/${m.task}`);
    const el = q(`#bar-${CSS.escape(m.id)}`);
    if (el) el.style.width = Math.max(5, Math.round((t.progress || 0) * 100)) + "%";
  } catch (e) {}
}

function drawTasks(tasks) {
  if (!tasks.length) return say("#tasks", `<p class="muted">Nessuna operazione.</p>`);
  const A = { install: "installazione", update: "aggiornamento", verify: "verifica", remove: "rimozione" };
  say(
    "#tasks",
    `<table class="t"><tr><th>Quando</th><th>Modello</th><th>Operazione</th><th>Esito</th><th>Dettagli</th></tr>${tasks
      .map(
        (t) => `<tr><td>${esc((t.created_at || "").slice(0, 16).replace("T", " "))}</td><td>${esc(t.component)}</td><td>${esc(A[t.action] || t.action)}</td>
        <td><span class="pill ${t.status === "done" ? "ok-pill" : t.status === "failed" ? "bad-pill" : "warn-pill"}">${esc(
          { done: "completata", failed: "non riuscita", running: "in corso" }[t.status] || t.status
        )}</span></td><td>${esc(t.error || t.message || "")}</td></tr>`
      )
      .join("")}</table>`
  );
}

const act = guard(async (what, id) => {
  const r = await api(`/api/system/models/${id}/${what}`, { method: "POST" });
  if (what === "verify") showError(r.ok ? "Verifica superata: " + (r.status || "ok") : "Verifica non superata: " + (r.task?.error || r.status));
  loadModels();
});

const removeModel = guard(async (id) => {
  const m = S.models.find((x) => x.id === id);
  if (!confirm(`Rimuovere ${m.name}? Il file verra eliminato dal disco.`)) return;
  try {
    await api(`/api/system/models/${id}/remove`, json("POST", { force: false }));
  } catch (e) {
    if (e.status !== 409 || !confirm(e.message + "\n\nRimuoverlo comunque?")) throw e;
    await api(`/api/system/models/${id}/remove`, json("POST", { force: true }));
  }
  loadModels();
});

// ------------------------------------------------------------------------------------------- hardware e profili
const loadHW = guard(async (refresh) => {
  const c = await api(`/api/system/compat${refresh ? "?refresh=true" : ""}`);
  S.compat = c;
  const m = c.machine;
  say(
    "#machine",
    `<div class="kv">
      <span>GPU dedicata</span><span>${esc(m.gpu || "nessuna")}${m.driver ? " · driver " + esc(m.driver) : ""}</span>
      <span>VRAM</span><span>${gb(m.vram_gb)}${m.vram_free_gb !== null ? " · libera ora " + gb(m.vram_free_gb) : ""}</span>
      <span>RAM</span><span>${gb(m.ram_gb)}</span>
      <span>Backend disponibili</span><span>${m.backends.map((b) => `<span class="pill">${esc(b.toUpperCase())}</span>`).join("")}</span>
      <span>Profilo suggerito</span><span><b>${esc(c.suggested_profile || "–")}</b> · attivo: <b>${esc(c.active_profile)}</b></span>
      <span>Impronta hardware</span><span class="mono">${esc(c.fingerprint)}</span>
    </div>`
  );
  say(
    "#profiles",
    c.profiles
      .map(
        (p) => `<div class="prof ${p.name === c.active_profile ? "active" : ""}">
        <h3>${esc(p.label)} ${lv(p.level)}</h3>
        <div class="meta">LLM <b>${esc(p.llm)}</b> · immagini <b>${esc(p.image || "–")}</b> · video <b>${esc(p.video || "no")}</b> · musica <b>${esc(p.music || "no")}</b></div>
        <p><span class="pill ${p.tested ? "ok-pill" : ""}">${esc(p.status)}</span>${p.tested && p.tested_at ? ` <span class="muted small">${esc(p.tested_at.slice(0, 16).replace("T", " "))}</span>` : ""}</p>
        ${!p.tested && p.missing_tests.length ? `<div class="muted small">Prove mancanti: ${p.missing_tests.map(esc).join(", ")}</div>` : ""}
        ${p.notes.length ? `<ul>${p.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : ""}
      </div>`
      )
      .join("")
  );
  loadBench();
}, "#machine");

const loadBench = guard(async () => {
  const rows = await api("/api/system/benchmarks?limit=60");
  if (!rows.length) return say("#bhist", `<p class="muted">Nessun collaudo eseguito su questa installazione.</p>`);
  say("#bhist", benchTable(rows));
}, "#bhist");

const TEST = { cpu: "CPU", disk: "Disco", ffmpeg: "FFmpeg", llm: "LLM", image: "Immagine SDXL" };
function benchTable(rows) {
  return `<table class="t"><tr><th>Quando</th><th>Prova</th><th>Esito</th><th>Valore</th><th>Note</th></tr>${rows
    .map(
      (r) => `<tr><td>${esc((r.created_at || "").slice(0, 16).replace("T", " "))}</td><td>${esc(TEST[r.test] || r.test)}</td>
      <td>${lv(r.status === "ok" ? "ok" : r.status === "limite" ? "limite" : "non supportato").replace(/>[^<]+</, ">" + esc(r.status) + "<")}</td>
      <td>${r.value === null ? "–" : esc(r.value) + " " + esc(r.unit)}</td><td class="muted">${esc(r.details?.error || r.details?.model || "")}</td></tr>`
    )
    .join("")}</table>`;
}

const bench = guard(async () => {
  const tests = [...document.querySelectorAll(".tests input:checked")].map((i) => i.value);
  say("#bout", `<p class="muted">Collaudo in corso (${tests.map((t) => TEST[t]).join(", ")})...</p>`);
  const r = await api("/api/system/benchmarks", json("POST", { tests }));
  const ok = r.results.filter((x) => x.status === "ok" || x.status === "limite").length;
  say("#bout", `<p class="${ok === r.results.length ? "ok" : "bad"}">${ok} prove su ${r.results.length} superate.</p>`);
  loadHW(false);
}, "#bout");

// ------------------------------------------------------------------------------------------- compatibilita
const loadCompat = guard(async () => {
  const [c, mx] = await Promise.all([api("/api/system/compat"), api("/api/system/compat/matrix")]);
  say(
    "#cwf",
    `<table class="t"><tr><th>Workflow</th><th>Tipo</th><th>Esito</th><th>VRAM min / cons.</th><th>RAM</th><th>Backend</th><th>Note</th></tr>${c.workflows
      .map(
        (w) => `<tr><td>${esc(w.name)}</td><td>${esc(w.kind)}</td><td>${lv(w.level)}</td><td>${gb(w.vram_gb)} / ${gb(w.vram_rec_gb)}</td><td>${gb(w.ram_gb)}</td>
        <td>${esc(w.backend || "–")}</td><td class="muted small">${w.notes.map(esc).join("<br>")}</td></tr>`
      )
      .join("")}</table>`
  );
  say(
    "#cmod",
    `<table class="t"><tr><th>Modello</th><th>Motore</th><th>Esito</th><th>VRAM min / cons.</th><th>RAM</th><th>Note</th></tr>${c.models
      .map(
        (m) => `<tr><td>${esc(m.name)}${m.model ? ` <span class="muted">(${esc(m.model)})</span>` : ""}</td><td>${esc(m.engine || "")}</td><td>${lv(m.level)}</td>
        <td>${gb(m.vram_gb)} / ${gb(m.vram_rec_gb)}</td><td>${gb(m.ram_gb)}</td><td class="muted small">${m.notes.map(esc).join("<br>")}</td></tr>`
      )
      .join("")}</table>`
  );
  const wfs = Object.keys(mx.hardware[0]?.workflows || {});
  say(
    "#matrix",
    `<table class="mx"><tr><th>Hardware</th><th>Basic</th><th>Balanced</th><th>Quality</th>${wfs
      .map((w) => `<th title="${esc(w)}">${esc(w.replace(/_/g, " ").slice(0, 18))}</th>`)
      .join("")}</tr>${mx.hardware
      .map(
        (h) => `<tr><td>${esc(h.label)}</td>${["basic", "balanced", "quality"].map((p) => `<td>${dot(h.profiles[p])}</td>`).join("")}${wfs
          .map((w) => `<td>${dot(h.workflows[w])}</td>`)
          .join("")}</tr>`
      )
      .join("")}</table>
      <p class="muted small">${dot("ok")} compatibile · ${dot("limite")} al limite · ${dot("insufficiente")} insufficiente · ${dot("non supportato")} non supportato</p>`
  );
}, "#cwf");

// ------------------------------------------------------------------------------------------- risorse
const loadRes = guard(async () => {
  const s = await api("/api/system/resources");
  q("#l_jobs").value = String(s.limits.gpu_jobs);
  q("#l_policy").value = s.limits.vram_policy;
  q("#l_wait").value = Math.round(s.limits.queue_timeout_s / 60);
  q("#l_free").checked = !!s.limits.free_after_job;
  const rows = [...s.active.map((a) => ({ ...a, st: "in corso" })), ...s.waiting.map((a) => ({ ...a, st: "in coda" }))];
  say(
    "#ractive",
    rows.length
      ? `<table class="t"><tr><th>Lavoro</th><th>Stato</th><th>Da</th></tr>${rows
          .map((r) => `<tr><td>${esc(r.label)}</td><td>${esc(r.st)}</td><td>${r.running_s !== undefined ? r.running_s + " s" : esc(r.since.slice(11, 19))}</td></tr>`)
          .join("")}</table>`
      : `<p class="muted">Nessun lavoro GPU in corso.</p>`
  );
  say(
    "#rpre",
    s.recent_preflight.length
      ? `<table class="t"><tr><th>Quando</th><th>Workflow</th><th>Esito</th><th>Stima VRAM</th><th>Avvisi</th></tr>${s.recent_preflight
          .map(
            (p) => `<tr><td>${esc(p.at.slice(11, 19))}</td><td>${esc(p.workflow)}</td><td>${lv(p.level)}</td><td>${gb(p.estimate.vram_gb)}</td>
            <td class="muted small">${p.warnings.map(esc).join("<br>")}</td></tr>`
          )
          .join("")}</table>`
      : `<p class="muted">Nessuna verifica dall'avvio dell'app.</p>`
  );
}, "#ractive");

const saveLimits = guard(async () => {
  await api(
    "/api/system/resources/limits",
    json("PUT", {
      gpu_jobs: +q("#l_jobs").value,
      vram_policy: q("#l_policy").value,
      queue_timeout_s: Math.max(1, +q("#l_wait").value || 60) * 60,
      free_after_job: q("#l_free").checked,
    })
  );
  say("#rout", `<p class="ok">Limiti salvati.</p>`);
}, "#rout");

const releaseVRAM = guard(async () => {
  const r = await api("/api/system/resources/release", { method: "POST" });
  const c = r.comfyui && r.comfyui.ok ? "ComfyUI ha scaricato i modelli" : "ComfyUI: " + (r.comfyui?.error || "non raggiungibile");
  const o = Array.isArray(r.ollama) ? (r.ollama.length ? "Ollama ha scaricato " + r.ollama.join(", ") : "Ollama: nessun modello in memoria") : "Ollama: " + (r.ollama?.error || "");
  say("#rout", `<p>${esc(c)}. ${esc(o)}.</p>`);
}, "#rout");

tab(qs.get("tab") || "models");
