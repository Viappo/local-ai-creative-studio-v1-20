// Collaudo P12: banco di prova, scenari automatici e guidati, giudizio, rapporto, matrice, importazione.
const $ = (s) => document.querySelector(s);
const S = { ov: null, run: null, view: null, poll: null, bench: null };
const LBL = {
  pending: "da eseguire", queued: "in coda", running: "in corso", passed: "superato", failed: "non superato",
  blocked: "bloccato", declared: "limite dichiarato", skipped: "saltato", approved: "approvato", rejected: "da rifare",
};

async function api(url, opt) {
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(errMsg(j));
  return j;
}
const post = (url, body) =>
  api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
const guard = (fn) => async (...a) => {
  try {
    return await fn(...a);
  } catch (e) {
    showError(e.message);
  }
};
const chip = (s) => `<span class="st ${esc(s)}">${esc(LBL[s] || s)}</span>`;
const chipT = (cls, text) => `<span class="st ${esc(cls)}">${esc(text)}</span>`;
const when = (s) => {
  try {
    return new Date(s).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch (e) {
    return s || "";
  }
};

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?tab=${t}` + (S.view ? `&run=${S.view}` : ""));
  ({ run: renderRun, matrix: renderMatrix, history: renderHistory })[t]?.();
}

const load = guard(async () => {
  S.ov = await api("/api/acceptance");
  const open = S.ov.runs.find((r) => r.origin === "local" && r.status === "open");
  if (!S.view && open) S.view = open.id;
  if (S.view) {
    try {
      S.run = await api(`/api/acceptance/runs/${S.view}`);
    } catch (e) {
      S.view = null;
      S.run = null;
    }
  } else S.run = null;
  const cur = document.querySelector("nav button.on")?.dataset.t || "run";
  ({ run: renderRun, matrix: renderMatrix, history: renderHistory })[cur]();
  clearTimeout(S.poll);
  if (S.run && S.run.results.some((x) => x.status === "queued" || x.status === "running")) S.poll = setTimeout(load, 4000);
});

// ------------------------------------------------------------------------------------------- prontezza
const READY = { ready: ["ok", "pronto"], blocked: ["blocked", "manca qualcosa"], declared: ["declared", "limite dichiarato"] };
const readyCache = {};
async function loadReadiness(bench, target, open, useCache) {
  const el = $(target);
  if (!el) return;
  const key = target + bench;
  if (useCache && readyCache[key]) {
    el.innerHTML = readyCache[key];
    return;
  }
  el.innerHTML = '<p class="muted"><i class="spin"></i> Controllo motori e modelli...</p>';
  try {
    const r = await api(`/api/acceptance/readiness?bench=${encodeURIComponent(bench)}`);
    const rows = r.scenarios
      .map((x) => {
        const [cls, txt] = READY[x.state];
        const miss = x.items.filter((i) => i.status !== "ok");
        return `<li><span>${esc(x.label)}${x.required ? "" : ' <span class="opt">(facoltativo)</span>'}</span>${chipT(cls, txt)}${miss.length ? `<small>${miss.map((i) => esc(i.message) + (i.status === "blocked" ? ` → profilo ${esc(i.profile)}` : "")).join("<br>")}</small>` : ""}</li>`;
      })
      .join("");
    el.innerHTML = `<details class="ready" ${open ? "open" : ""}><summary>Motori e modelli: ${r.ready} scenari su ${r.total} pronti${r.profiles_to_install.length ? " · da installare: " + esc(r.profiles_to_install.join(", ")) : ""}</summary>
      <p class="${r.profiles_to_install.length ? "warnline" : "muted"}">${esc(r.advice)}</p><ul>${rows}</ul></details>`;
    readyCache[key] = el.innerHTML;
  } catch (e) {
    el.innerHTML = `<p class="muted">Controllo non riuscito: ${esc(e.message)}</p>`;
  }
}

// ------------------------------------------------------------------------------------------- avvio
function renderStart() {
  const sug = S.ov.suggested_bench;
  S.bench = S.bench || sug;
  $("#benches").innerHTML = S.ov.benches
    .map(
      (b) => `<label class="bench ${b.id === S.bench ? "sel" : ""}"><input type="radio" name="bench" value="${esc(b.id)}" ${b.id === S.bench ? "checked" : ""} onchange="S.bench=this.value;renderStart()" />
      <b>${esc(b.label)}</b>${b.id === sug ? '<span class="st ok tag">consigliato per questo PC</span>' : ""}<p>${esc(b.about)}</p>
      <p>${S.ov.scenarios.filter((s) => s.benches.includes(b.id)).length} scenari obbligatori</p></label>`,
    )
    .join("");
  if (S.readyFor !== S.bench) {
    S.readyFor = S.bench;
    loadReadiness(S.bench, "#ready-start", true);
  }
}

const createRun = guard(async () => {
  const r = await post("/api/acceptance/runs", { bench: S.bench, note: $("#note").value });
  S.view = r.id;
  await load();
});

// ------------------------------------------------------------------------------------------- collaudo corrente
function outputHtml(rid, x, o, i) {
  const url = `/api/acceptance/runs/${rid}/scenarios/${x.scenario}/outputs/${i}`;
  const ck = Object.entries(o.checks || {})
    .map(([k, v]) => `${k} ${typeof v === "object" ? JSON.stringify(v) : v}`)
    .join(" · ");
  let media = "";
  if (S.run.origin === "local") {
    if (o.kind === "image") media = `<a href="${url}" target="_blank"><img src="${url}" alt="${esc(o.label)}" loading="lazy" /></a>`;
    else if (o.kind === "audio") media = `<audio controls preload="none" src="${url}"></audio>`;
    else if (o.kind === "video") media = `<video controls preload="metadata" src="${url}"></video>`;
    else media = `<a href="${url}" target="_blank">Apri ${esc(o.kind.toUpperCase())}</a>`;
  }
  return `<div class="out">${media}<div><b>${esc(o.label)}</b></div><div class="k">${Math.max(1, Math.round(o.bytes / 1024))} KB${ck ? " · " + esc(ck) : ""}</div></div>`;
}

function stepHtml(rid, x, st, ro) {
  const msg = st.message ? `<div class="m ${st.status === "failed" ? "bad" : ""}">${esc(st.message)}</div>` : "";
  let btn = "";
  if (!ro) {
    const nid = `n_${x.scenario}_${st.id}`;
    if (st.id === "worker_restarted" && st.status !== "running")
      btn += `<button onclick="stepAct('${x.scenario}','${st.id}','start')">INIZIA</button>`;
    btn += st.auto_check
      ? `<button class="primary" onclick="stepAct('${x.scenario}','${st.id}','check')">VERIFICA</button>`
      : `<button class="primary" onclick="stepAct('${x.scenario}','${st.id}','pass')">FATTO</button><button onclick="stepAct('${x.scenario}','${st.id}','fail')">NON RIUSCITO</button>`;
    return `<li><div><div class="t">${esc(st.text)}</div>${msg}<input id="${nid}" placeholder="nota (facoltativa)" value="${esc(st.note || "")}" aria-label="Nota sul passo" /></div><div class="b">${chip(st.status)}${btn}</div></li>`;
  }
  return `<li><div><div class="t">${esc(st.text || st.id)}</div>${msg}${st.note ? `<div class="m">Nota: ${esc(st.note)}</div>` : ""}</div><div class="b">${chip(st.status)}</div></li>`;
}

function scenarioHtml(r, x) {
  const ro = r.origin !== "local" || r.status === "closed";
  const busy = x.status === "queued" || x.status === "running";
  const met = x.metrics || {};
  const meta = [];
  if (x.seconds) meta.push(`${Math.round(x.seconds)} s`);
  if (met.vram_peak_gb) meta.push(`picco VRAM ${met.vram_peak_gb} GB`);
  const acts = [];
  if (!ro && x.has_auto && !busy && x.steps.every((s) => s.status === "passed"))
    acts.push(`<button onclick="runOne('${x.scenario}')">${x.status === "pending" ? "ESEGUI" : "RIESEGUI"}</button>`);
  if (!ro && !busy && x.status !== "passed" && x.status !== "skipped") acts.push(`<button class="ghost" onclick="skipSc('${x.scenario}')">SALTA</button>`);
  let review = "";
  if (x.needs_review && x.status === "passed") {
    if (ro || x.review)
      review = `<div class="review"><p>Giudizio: ${x.review ? chip(x.review) : "non dato"} ${esc(x.review_note || "")}</p>${!ro && x.review ? `<button class="ghost" onclick="reviewSc('${x.scenario}',null)">CAMBIA</button>` : ""}</div>`;
    else
      review = `<div class="review"><p><b>Il tuo giudizio:</b> apri i file e valuta se il risultato è utilizzabile (testo, immagini, suono, movimento). Serve per accettare lo scenario.</p>
        <input id="rv_${x.scenario}" placeholder="cosa va bene o cosa non va" aria-label="Nota sul giudizio" />
        <div class="row"><button class="primary" onclick="reviewSc('${x.scenario}','approved')">APPROVA</button><button onclick="reviewSc('${x.scenario}','rejected')">DA RIFARE</button></div></div>`;
  }
  return `<div class="sc st-${esc(x.status)}" id="sc-${esc(x.scenario)}">
    <div class="sc-top"><h3>${esc(x.label)}</h3>${x.phases.map((p) => `<span class="ph">${esc(p)}</span>`).join("")}
      <span class="opt">${x.required ? "obbligatorio" : "facoltativo"} · ${esc(x.kind)}</span>${busy ? '<i class="spin"></i>' : ""}${chip(x.status)}</div>
    <p class="about">${esc(x.about)}</p>
    ${x.message ? `<p class="msg ${["failed", "blocked"].includes(x.status) ? "bad" : ""}">${esc(x.message)}</p>` : ""}
    ${meta.length ? `<div class="meta">${esc(meta.join(" · "))}</div>` : ""}
    ${x.steps.length ? `<ol class="steps">${x.steps.map((s) => stepHtml(r.id, x, s, ro)).join("")}</ol>` : ""}
    ${x.outputs && x.outputs.length ? `<div class="outs">${x.outputs.map((o, i) => outputHtml(r.id, x, o, i)).join("")}</div>` : ""}
    ${review}${acts.length ? `<div class="acts">${acts.join("")}</div>` : ""}</div>`;
}

function renderRun() {
  const r = S.run;
  $("#start").classList.toggle("hidden", !!r);
  if (!r) {
    $("#current").innerHTML = "";
    renderStart();
    return;
  }
  const ro = r.origin !== "local" || r.status === "closed";
  const m = r.machine || {};
  const pct = r.required_total ? Math.round((r.required_ok / r.required_total) * 100) : 0;
  const autos = r.results.filter((x) => x.has_auto && ["pending", "failed", "blocked"].includes(x.status) && x.steps.every((s) => s.status === "passed"));
  const busy = r.results.some((x) => x.status === "queued" || x.status === "running");
  const acts = [];
  if (!ro && autos.length && !busy) acts.push(`<button class="primary" onclick="runAll()">ESEGUI GLI SCENARI AUTOMATICI (${autos.length})</button>`);
  if (r.origin === "local") acts.push(`<button onclick="report()">GENERA IL RAPPORTO</button>`);
  if (r.last_report) acts.push(`<button onclick="location.href='/api/acceptance/runs/${r.id}/report'">SCARICA LO ZIP</button>`);
  if (!ro) acts.push(`<button class="ghost" onclick="closeRun()">CHIUDI IL COLLAUDO</button>`);
  if (r.origin === "local") acts.push(`<button class="ghost" onclick="delProjects()">ELIMINA I PROGETTI DI PROVA</button>`);
  if (ro && r.origin === "local") acts.push(`<button onclick="S.view=null;S.run=null;S.bench=null;renderRun()">NUOVO COLLAUDO</button>`);
  $("#current").innerHTML = `<div class="card"><div class="head"><div>
      <h2>${esc(r.bench_label)} ${r.origin === "imported" ? '<span class="st">importato</span>' : ""} ${r.status === "closed" ? '<span class="st">chiuso</span>' : ""}</h2>
      <div class="muted">Versione ${esc(r.version)} · GPU ${esc(m.gpu || "nessuna dedicata")}${m.vram_gb ? `, ${esc(m.vram_gb)} GB VRAM` : ""} · RAM ${esc(m.ram_gb)} GB · iniziato ${esc(when(r.started_at))}${r.note ? " · " + esc(r.note) : ""}</div>
      <div class="prog" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><i style="width:${pct}%"></i></div>
      <div class="muted">${r.accepted ? "<b>Accettato</b>: tutti gli scenari obbligatori superati e giudicati" : `Scenari obbligatori accettati: <b>${r.required_ok} su ${r.required_total}</b>`}${busy ? ' · <i class="spin"></i> scenari in esecuzione' : ""}</div>
    </div><div class="acts">${acts.join("")}</div></div>
    ${r.origin === "local" && !ro ? `<p class="muted">Ordine consigliato: scenari automatici, giudizio dei risultati, poi i passi guidati (rete staccata, disco esterno, app desktop, installazione) e infine il rapporto. ${esc(S.ov.release.label)}.</p>` : ""}
    ${ro && r.origin === "imported" ? '<p class="ro">Rapporto importato da un altro PC: si consulta, non si modifica.</p>' : ""}
    ${!ro ? '<div id="ready-run"></div>' : ""}</div>
    ${r.results.map((x) => scenarioHtml(r, x)).join("")}`;
  if (!ro) loadReadiness(r.bench, "#ready-run", false, true);
}

const runAll = guard(async () => {
  const q = await post(`/api/acceptance/runs/${S.run.id}/run`, {});
  showError(`In coda: ${q.queued.length} scenari. Puoi lasciare la pagina: il lavoro continua.`);
  await load();
});
const runOne = guard(async (sid) => {
  await post(`/api/acceptance/runs/${S.run.id}/run`, { scenarios: [sid] });
  await load();
});
const stepAct = guard(async (sid, step, action) => {
  const note = ($(`#n_${sid}_${step}`) || {}).value || "";
  S.run = await post(`/api/acceptance/runs/${S.run.id}/scenarios/${sid}/steps/${step}`, { action, note });
  renderRun();
  document.getElementById(`sc-${sid}`)?.scrollIntoView({ block: "nearest" });
});
const skipSc = guard(async (sid) => {
  const note = prompt("Perché salti questo scenario? (finisce nel rapporto)");
  if (!note) return;
  S.run = await post(`/api/acceptance/runs/${S.run.id}/scenarios/${sid}/skip`, { note });
  renderRun();
});
const reviewSc = guard(async (sid, verdict) => {
  if (!verdict) {
    const x = S.run.results.find((y) => y.scenario === sid);
    x.review = null;
    renderRun();
    return;
  }
  const note = ($(`#rv_${sid}`) || {}).value || "";
  S.run = await post(`/api/acceptance/runs/${S.run.id}/scenarios/${sid}/review`, { verdict, note });
  renderRun();
});
const report = guard(async () => {
  showError("Preparo il rapporto con i campioni ridotti dei risultati...");
  const r = await post(`/api/acceptance/runs/${S.run.id}/report`);
  showError(`Rapporto pronto: ${r.name} (${Math.round(r.bytes / 1024 / 1024 * 10) / 10} MB). Si trova anche in ${r.path}`);
  await load();
});
const closeRun = guard(async () => {
  if (!confirm("Chiudere il collaudo? Non potrai più eseguire scenari o cambiare i giudizi (puoi sempre generare il rapporto).")) return;
  S.run = await post(`/api/acceptance/runs/${S.run.id}/close`);
  await load();
});
const delProjects = guard(async () => {
  if (!confirm("Eliminare i progetti [Collaudo] e i loro file? Il rapporto resta, ma non potrai più aprire i risultati da qui.")) return;
  const r = await post(`/api/acceptance/runs/${S.run.id}/delete-projects`);
  showError(`${r.deleted} progetti di prova eliminati.`);
  await load();
});

// ------------------------------------------------------------------------------------------- matrice
function renderMatrix() {
  const mx = S.ov.matrix;
  const bs = Object.entries(mx.benches);
  const cell = (c) => {
    if (c.state === "n/a") return '<span class="muted">—</span>';
    if (c.state === "missing") return chipT("missing", "da collaudare");
    if (c.state === "ok") return chipT("ok", "superato") + (c.declared.length ? "<small>con limiti dichiarati</small>" : "");
    return `${chipT("open", `${c.ok} di ${c.total}`)}<small>da completare: ${esc(c.open.join(", "))}</small>`;
  };
  $("#mx").innerHTML = `<div class="verdict ${mx.p12_complete ? "ok" : "no"}">${mx.p12_complete ? "P12 completa: i tre banchi di prova sono accettati." : `P12 in corso: banchi accettati ${bs.filter(([, b]) => b.accepted).length} su ${bs.length}. Fasi con il gradino E2E superato: ${mx.beta_finale.length ? esc(mx.beta_finale.join(", ")) : "nessuna"}.`}</div>
    <table class="mxt"><thead><tr><th>Fase</th>${bs.map(([, b]) => `<th>${esc(b.label)}${b.version ? `<small>versione ${esc(b.version)}</small>` : ""}</th>`).join("")}<th>E2E</th></tr></thead>
    <tbody>${mx.phases.map((p) => `<tr><td><b>${esc(p.phase)}</b> ${esc(p.label)}</td>${bs.map(([k]) => `<td>${cell(p.cells[k])}</td>`).join("")}<td>${p.e2e ? chipT("ok", "superato") : chipT("open", "aperto")}</td></tr>`).join("")}</tbody></table>`;
}

const importReport = guard(async () => {
  const f = $("#imp").files[0];
  if (!f) throw new Error("Scegli lo zip del rapporto");
  const fd = new FormData();
  fd.append("file", f);
  const r = await api("/api/acceptance/import", { method: "POST", body: fd });
  showError(`Importato: ${r.bench_label}, ${r.required_ok}/${r.required_total} scenari obbligatori accettati.`);
  $("#imp").value = "";
  await load();
});

// ------------------------------------------------------------------------------------------- storico
function renderHistory() {
  const rs = S.ov.runs;
  $("#runs").innerHTML = rs.length
    ? rs
        .map(
          (r) => `<div class="runrow"><div><b>${esc(r.bench_label)}</b> ${r.origin === "imported" ? '<span class="st">importato</span>' : ""} ${r.accepted ? chipT("passed", "accettato") : chipT("open", `${r.required_ok} di ${r.required_total}`)}
          <div class="muted">versione ${esc(r.version)} · ${esc(when(r.started_at))} · ${esc((r.machine || {}).gpu || "nessuna GPU dedicata")}${r.note ? " · " + esc(r.note) : ""}</div></div>
          <div class="acts"><button onclick="openRun('${r.id}')">APRI</button><button class="ghost" onclick="delRun('${r.id}')">ELIMINA</button></div></div>`,
        )
        .join("")
    : '<p class="muted">Nessun collaudo ancora.</p>';
}
const openRun = guard(async (id) => {
  S.view = id;
  await load();
  tab("run");
});
const delRun = guard(async (id) => {
  if (!confirm("Eliminare questo collaudo, il suo rapporto nella matrice e i progetti di prova?")) return;
  await api(`/api/acceptance/runs/${id}`, { method: "DELETE" });
  if (S.view === id) S.view = null;
  await load();
});

(async function init() {
  const q = new URLSearchParams(location.search);
  S.view = q.get("run");
  await load();
  tab(["run", "matrix", "history"].includes(q.get("tab")) ? q.get("tab") : "run");
})();
