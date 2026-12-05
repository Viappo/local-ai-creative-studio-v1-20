// Audio Studio (P3): voci e take, casting, dialoghi a piu voci, effetti e ambienze, mixer multitraccia, QC.
const pid = new URLSearchParams(location.search).get("project"),
  q = (s) => document.querySelector(s);
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const player = (aid) => (aid ? `<audio controls preload="none" src="/api/assets/${esc(aid)}/download"></audio>` : "");
const busy = (el, msg) => (q(el).innerHTML = `<p class="muted">${esc(msg)}</p>`);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el) q(el).innerHTML = `<p class="bad">${esc(e.message)}</p>`;
    else showError(e.message);
  }
};
const QCST = { passed: "superato", warning: "superato con avvisi", failed: "non superato", skipped: "non valutato" };
const STATUS = { draft: "bozza", approved: "approvata", stale: "obsoleta", planned: "da generare", generated: "generato", skipped: "saltato" };
let state = { voices: [], chars: [], nodes: [], assets: [], presets: {}, models: [], session: null, sel: null };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  ({ voices: loadVoices, casting: loadCasting, dialogue: loadDialogueList, sounds: () => (loadLibrary(), loadCues()), mixer: loadSessions, qc: loadQC })[t]?.();
}

async function init() {
  let p = await api(`/api/projects/${pid}`);
  q("#ptitle").textContent = "Audio Studio · " + p.project.title;
  state.nodes = p.nodes.filter((n) => JSON.parse(n.content_json || "{}").text);
  state.chars = (await api(`/api/projects/${pid}/story-bible`)).characters;
  state.presets = await api("/api/audio/presets");
  state.models = await api("/api/voice/models");
  tab("voices");
}

// ------------------------------------------------------------------ voci e take
async function loadVoices() {
  state.voices = await api(`/api/projects/${pid}/voices`);
  q("#vlist").innerHTML =
    state.voices
      .map((v) => {
        let pr = v.profile || {},
          ch = state.chars.find((c) => c.id === v.character_id);
        return `<div class="item"><b>${esc(v.name)}</b> <span class="pill">${esc(v.engine)}</span><span class="pill">${esc(v.voice_model)}</span>
        ${v.reference_asset_id ? `<span class="pill ok">clonata · consenso ${v.consent?.granted ? "registrato" : "mancante"}</span>` : ""}
        ${ch ? `<span class="pill">personaggio: ${esc(ch.name)}</span>` : ""}
        <br><small class="muted">${pr.takes ? `profilo da ${pr.takes} take: ${pr.f0_median_hz ?? "?"} Hz, ${pr.words_per_s ?? "?"} parole/s` : "profilo non ancora definito: approva almeno una take"}</small>
        <button class="mini" onclick="editVoice('${esc(v.id)}')">MODIFICA</button></div>`;
      })
      .join("") || "<p class='muted'>Nessuna voce: creane una (es. Narratore).</p>";
  q("#vchar").innerHTML = `<option value="">Nessun personaggio</option>` + state.chars.map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join("");
  q("#tvoice").innerHTML = state.voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("");
  q("#tnode").innerHTML = `<option value="">Testo libero</option>` + state.nodes.map((n) => `<option value="${esc(n.id)}">${esc(n.title)}</option>`).join("");
  q("#tnode").onchange = () => {
    let n = state.nodes.find((x) => x.id === q("#tnode").value);
    if (n) q("#ttext").value = JSON.parse(n.content_json).text;
  };
  fillModels();
  loadPron();
  loadTakes();
}
function fillModels() {
  let e = q("#vengine").value;
  q("#vmodel").innerHTML = state.models
    .filter((m) => m.engine === e)
    .map((m) => `<option value="${esc(m.id)}">${esc(m.label)}</option>`)
    .join("") || `<option value="">Nessuna voce installata (profilo AUDIO)</option>`;
}
function editVoice(id) {
  let v = state.voices.find((x) => x.id === id);
  q("#vname").value = v.name;
  q("#vengine").value = v.engine;
  fillModels();
  q("#vmodel").value = v.voice_model;
  q("#vchar").value = v.character_id || "";
  q("#vspeed").value = v.length_scale;
  q("#vexa").value = v.style?.exaggeration ?? 0.5;
  q("#vlang").value = v.language || "it";
}
async function uploadFile(input, license) {
  let f = q(input).files[0];
  if (!f) return null;
  let fd = new FormData();
  fd.append("files", f);
  fd.append("license_name", license || "user-provided");
  return (await api(`/api/projects/${pid}/assets`, { method: "POST", body: fd }))[0];
}
const saveVoice = guard(async () => {
  let body = {
    name: q("#vname").value.trim(),
    engine: q("#vengine").value,
    voice_model: q("#vmodel").value || null,
    character_id: q("#vchar").value || null,
    length_scale: +q("#vspeed").value,
    language: q("#vlang").value || "it",
  };
  if (body.engine === "chatterbox") body.exaggeration = +q("#vexa").value;
  let ref = await uploadFile("#vref", "voce di riferimento (consenso registrato)");
  if (ref) {
    body.reference_asset_id = ref.id;
    body.engine = "chatterbox";
    body.consent = { granted: q("#vconsent").checked, speaker: q("#vspeaker").value, statement: "Dichiarazione di autorizzazione all'uso della voce" };
  }
  await api(`/api/projects/${pid}/voices`, json("POST", body));
  q("#vref").value = "";
  loadVoices();
}, "#tout");
async function loadPron() {
  let p = await api(`/api/projects/${pid}/pronunciations`);
  q("#plist").innerHTML = p
    .map((x) => `<span class="pill">${esc(x.term)} → ${esc(x.spoken)} <a href="#" onclick="delPron('${esc(x.term)}');return false">×</a></span>`)
    .join("");
}
const savePron = guard(async () => {
  await api(`/api/projects/${pid}/pronunciations`, json("POST", { term: q("#pterm").value, spoken: q("#pspoken").value }));
  q("#pterm").value = q("#pspoken").value = "";
  loadPron();
});
const delPron = guard(async (t) => {
  await api(`/api/projects/${pid}/pronunciations/${encodeURIComponent(t)}`, { method: "DELETE" });
  loadPron();
});
function qcBadges(qc) {
  if (!qc || qc.error) return `<span class="pill bad">${esc(qc?.error || "QC non disponibile")}</span>`;
  let b = [];
  if (qc.integrated_lufs != null) b.push(`${qc.integrated_lufs} LUFS`);
  if (qc.true_peak_dbtp != null) b.push(`TP ${qc.true_peak_dbtp} dBTP`);
  if (qc.duration_s != null) b.push(`${qc.duration_s} s`);
  let out = b.map((x) => `<span class="pill">${esc(x)}</span>`).join("");
  if (qc.clipped_runs) out += `<span class="pill bad">clipping</span>`;
  let c = qc.consistency;
  if (c?.status === "warning") out += `<span class="pill warn" title="${esc(c.issues.join("; "))}">fuori profilo: ${esc(c.issues.join("; "))}</span>`;
  else if (c?.status === "passed") out += `<span class="pill ok">coerente</span>`;
  return out;
}
async function loadTakes() {
  let t = await api(`/api/projects/${pid}/voice/takes`);
  let vn = Object.fromEntries(state.voices.map((v) => [v.id, v.name]));
  q("#tlist").innerHTML = t
    .slice(0, 40)
    .map(
      (x) => `<div class="item"><b>${esc(vn[x.voice_id] || "?")} · take ${esc(x.take_no)}</b> <span class="pill ${x.status === "approved" ? "ok" : ""}">${esc(STATUS[x.status] || x.status)}</span>
      <small class="muted">${esc(x.text.slice(0, 90))}</small><br>${player(x.asset_id)} ${qcBadges(x.qc)}
      ${x.status !== "approved" ? `<button class="mini" onclick="approve('${esc(x.id)}')">APPROVA</button>` : ""}</div>`,
    )
    .join("");
}
const newTake = guard(async () => {
  busy("#tout", "Sintesi in corso...");
  await api(`/api/projects/${pid}/voice/takes`, json("POST", { voice_id: q("#tvoice").value, text: q("#ttext").value, node_id: q("#tnode").value || null }));
  q("#tout").innerHTML = "";
  loadTakes();
}, "#tout");
const narrate = guard(async () => {
  busy("#tout", "Narrazione delle scene in corso: puo richiedere tempo...");
  let r = await api(`/api/projects/${pid}/voice/narrate?voice_id=${encodeURIComponent(q("#tvoice").value)}`, { method: "POST" });
  q("#tout").innerHTML = `<p class="ok">${r.takes} take create.</p>`;
  loadTakes();
}, "#tout");
const approve = guard(async (id) => {
  await api(`/api/projects/${pid}/voice/takes/${id}/approve`, { method: "POST" });
  loadVoices();
});
const consistency = guard(async () => {
  let r = await api(`/api/projects/${pid}/voices/${q("#tvoice").value}/consistency`);
  q("#tout").innerHTML =
    r.status === "skipped"
      ? `<p class="muted">Approva almeno una take per definire il profilo della voce.</p>`
      : `<p class="${r.outliers ? "warn" : "ok"}">${r.voice}: ${r.takes.length} take, ${r.outliers} fuori profilo.</p>` +
        r.takes.filter((t) => t.status === "warning").map((t) => `<li>Take ${t.take_no}: ${esc(t.issues.join("; "))}</li>`).join("");
  loadTakes();
}, "#tout");

// ------------------------------------------------------------------ casting
function loadCasting() {
  q("#cchar").innerHTML = state.chars.map((c) => `<option value="${esc(c.id)}">${esc(c.name)} · ${esc(c.role || "")}</option>`).join("") ||
    `<option value="">Nessun personaggio nella Story Bible</option>`;
  loadAuditions();
}
let lastCands = [];
const suggest = guard(async () => {
  busy("#ccands", "Il modello locale valuta le voci disponibili...");
  let r = await api(`/api/projects/${pid}/casting/suggest/${q("#cchar").value}`);
  lastCands = r.candidates;
  q("#ccands").innerHTML =
    r.candidates.map((c) => `<div class="item"><b>${esc(c.label)}</b><br><small>${esc(c.reason)}</small></div>`).join("") +
    `<button onclick="auditionCands()">PROVINO CON QUESTI CANDIDATI</button>`;
}, "#ccands");
const auditionCands = guard(async () => {
  busy("#caud", "Provini in corso...");
  await api(`/api/projects/${pid}/casting/auditions`, json("POST", { character_id: q("#cchar").value || null, text: q("#cline").value, candidates: lastCands }));
  loadAuditions();
}, "#caud");
const auditionAll = guard(async () => {
  busy("#caud", "Provini in corso con tutte le voci...");
  await api(`/api/projects/${pid}/casting/auditions`, json("POST", { character_id: q("#cchar").value || null, text: q("#cline").value }));
  loadAuditions();
}, "#caud");
async function loadAuditions() {
  let cid = q("#cchar").value;
  let a = await api(`/api/projects/${pid}/casting/auditions` + (cid ? `?character_id=${encodeURIComponent(cid)}` : ""));
  q("#caud").innerHTML =
    `<table class="t"><tr><th>Candidato</th><th>Ascolto</th><th>Hz</th><th>st</th><th>parole/s</th><th>timbro</th><th></th></tr>` +
    a
      .map((x) => {
        let m = x.analysis || {};
        return `<tr class="${x.chosen ? "chosen" : ""}"><td>${esc(x.label)}</td><td>${player(x.asset_id)}</td><td>${m.f0_median_hz ?? "–"}</td><td>${m.f0_iqr_semitones ?? "–"}</td>
        <td>${m.words_per_s ?? "–"}</td><td>${m.centroid_hz ?? "–"}</td><td>${x.chosen ? "<b>scelto</b>" : `<button class="mini" onclick="choose('${esc(x.id)}')">SCEGLI</button>`}</td></tr>`;
      })
      .join("") +
    `</table>`;
}
const choose = guard(async (id) => {
  await api(`/api/projects/${pid}/casting/auditions/${id}/choose`, { method: "POST" });
  loadAuditions();
});

// ------------------------------------------------------------------ dialoghi
function loadDialogueList() {
  q("#dnode").innerHTML = state.nodes.map((n) => `<option value="${esc(n.id)}">${esc(n.title)}</option>`).join("") || `<option value="">Nessuna scena scritta</option>`;
  loadDialogue();
}
const loadDialogue = guard(async () => {
  if (!q("#dnode").value) return;
  let d = await api(`/api/projects/${pid}/dialogue/${q("#dnode").value}`);
  let takes = Object.fromEntries(d.takes.map((t) => [t.qc.line_no, t]));
  q("#dout").innerHTML = d.fallback_to_narrator.length
    ? `<p class="warn">Senza voce propria (leggera il Narratore): ${esc(d.fallback_to_narrator.join(", "))}. Fai il casting per assegnarla.</p>`
    : "";
  q("#dlines").innerHTML = d.lines
    .map((l, i) => `<div class="line"><b>${esc(l.speaker)}</b> <span class="pill">${esc(d.cast[l.speaker] || "?")}</span><p>${esc(l.text)}</p>${takes[i] ? player(takes[i].asset_id) + qcBadges(takes[i].qc) : ""}</div>`)
    .join("");
}, "#dout");
const renderDialogue = guard(async () => {
  busy("#dout", "Sintesi delle battute in corso...");
  await api(`/api/projects/${pid}/dialogue/${q("#dnode").value}/render`, { method: "POST" });
  loadDialogue();
}, "#dout");

// ------------------------------------------------------------------ effetti e ambienze
const CAT = { sfx: "Effetto", foley: "Foley", ambience: "Ambienza", music_bed: "Tappeto", voice: "Voce", other: "Altro" };
async function loadLibrary() {
  let cat = q("#lcat").value,
    s = await api(`/api/projects/${pid}/sounds?` + new URLSearchParams({ ...(cat ? { category: cat } : {}), ...(q("#lq").value ? { q: q("#lq").value } : {}) }));
  q("#lib").innerHTML =
    s
      .map(
        (x) => `<div class="item"><b>${esc(x.name)}</b> <span class="pill">${esc(CAT[x.category])}</span>${x.loop ? `<span class="pill ok">loop</span>` : ""}
      <span class="pill">${esc(x.source === "imported" ? "importato · " + x.license : "generato")}</span><small class="muted">${esc(x.prompt)}</small><br>${player(x.asset_id)}
      ${x.category === "ambience" && !x.loop ? `<button class="mini" onclick="loopSound('${esc(x.id)}')">RENDI LOOP</button>` : ""}
      <button class="mini danger" onclick="delSound('${esc(x.id)}')">ELIMINA</button></div>`,
      )
      .join("") || "<p class='muted'>Libreria vuota.</p>";
}
const genSound = guard(async () => {
  busy("#lib", "Generazione in corso con Stable Audio 3...");
  await api(`/api/projects/${pid}/sounds/generate`, json("POST", { category: q("#scat").value, prompt: q("#sprompt").value, duration: +q("#sdur").value, variants: +q("#svar").value, name: q("#sname").value || null }));
  loadLibrary();
}, "#lib");
const importSound = guard(async () => {
  let a = await uploadFile("#sfile", q("#ilic").value);
  if (!a) throw Error("Scegli un file audio");
  await api(`/api/projects/${pid}/sounds/import`, json("POST", { asset_id: a.id, category: q("#icat").value, license: q("#ilic").value }));
  q("#sfile").value = "";
  loadLibrary();
}, "#lib");
const loopSound = guard(async (id) => {
  await api(`/api/projects/${pid}/sounds/${id}/loop`, { method: "POST" });
  loadLibrary();
});
const delSound = guard(async (id) => {
  await api(`/api/projects/${pid}/sounds/${id}`, { method: "DELETE" });
  loadLibrary();
});
async function loadCues() {
  let c = await api(`/api/projects/${pid}/sounds/cues`);
  q("#cues").innerHTML =
    c
      .map((x) => `<div class="item"><span class="pill">${esc(CAT[x.category])}</span> <b>${esc(x.description)}</b> <span class="pill ${x.status === "generated" ? "ok" : ""}">${esc(STATUS[x.status] || x.status)}</span>
      <br><small class="muted">${esc(x.node_title || "")} · "${esc(x.anchor_text.slice(0, 60))}" · ${esc(x.prompt_en)}</small></div>`)
      .join("") || "<p class='muted'>Nessun cue: proponili dalle scene scritte.</p>";
}
const makeCues = guard(async () => {
  busy("#cues", "Il modello locale legge le scene...");
  await api(`/api/projects/${pid}/sounds/cues`, { method: "POST" });
  loadCues();
}, "#cues");
const genCues = guard(async () => {
  busy("#cues", "Generazione dei suoni dei cue...");
  let r = await api(`/api/projects/${pid}/sounds/cues/generate`, { method: "POST" });
  await loadCues();
  if (r.failed.length) q("#cues").insertAdjacentHTML("afterbegin", `<p class="bad">${esc(r.failed[0].error)}</p>`);
  loadLibrary();
}, "#cues");

// ------------------------------------------------------------------ mixer
async function loadSessions() {
  let s = await api(`/api/projects/${pid}/mix/sessions`);
  state.assets = (await api(`/api/projects/${pid}/assets`)).filter((a) => a.type === "audio");
  q("#msess").innerHTML = s.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("") || `<option value="">Nessuna sessione</option>`;
  q("#mmusic").innerHTML = `<option value="">Senza tappeto musicale</option>` + state.assets.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("");
  if (state.session && s.some((x) => x.id === state.session.id)) q("#msess").value = state.session.id;
  loadSession();
}
const newSession = guard(async () => {
  let name = prompt("Nome della sessione", "Mix") || "Mix";
  let s = await api(`/api/projects/${pid}/mix/sessions`, json("POST", { name, preset: "podcast" }));
  state.session = s;
  loadSessions();
});
const autoSession = guard(async () => {
  busy("#mrender", "Montaggio automatico: voce, ambienze, effetti, musica...");
  state.session = await api(`/api/projects/${pid}/mix/auto`, json("POST", { music_asset_id: q("#mmusic").value || null }));
  q("#mrender").innerHTML = "";
  loadSessions();
}, "#mrender");
async function loadSession() {
  let id = q("#msess").value;
  if (!id) {
    q("#mtracks").innerHTML = "";
    q("#mhead").innerHTML = "";
    return;
  }
  state.session = await api(`/api/projects/${pid}/mix/sessions/${id}`);
  let s = state.session;
  q("#mhead").innerHTML = `<label>Preset <select id="mpreset" onchange="editSession()">${Object.entries(state.presets)
    .map(([k, v]) => `<option value="${k}" ${k === s.preset ? "selected" : ""}>${esc(v.label)}</option>`)
    .join("")}</select></label>
    <label>Master dB <input id="mgain" type="number" step="0.5" value="${s.master_gain_db}" onchange="editSession()"></label>
    <label>Ducking dB <input id="mduck" type="number" step="1" value="${s.duck_db}" onchange="editSession()"></label>
    <span class="muted">Durata ${s.duration_s} s</span><button class="mini danger" onclick="delSession()">ELIMINA SESSIONE</button>`;
  drawSession();
  showRender(s.last_render);
}
const editSession = guard(async () => {
  await api(`/api/projects/${pid}/mix/sessions/${state.session.id}`, json("PUT", { preset: q("#mpreset").value, master_gain_db: +q("#mgain").value, duck_db: +q("#mduck").value }));
  loadSession();
});
const delSession = guard(async () => {
  if (!confirm("Eliminare la sessione di mix?")) return;
  await api(`/api/projects/${pid}/mix/sessions/${state.session.id}`, { method: "DELETE" });
  state.session = null;
  loadSessions();
});
const pps = () => +q("#mzoom").value; // pixel per secondo
const KIND = { voice: "Voce", music: "Musica", sfx: "Effetti", foley: "Foley", ambience: "Ambienze", other: "Altro" };
const waveCache = {};
function drawSession() {
  let s = state.session;
  if (!s) return;
  let total = Math.max(10, s.duration_s + 5),
    W = Math.ceil(total * pps());
  q("#ruler").innerHTML = `<div class="lane" style="width:${W}px">${Array.from({ length: Math.ceil(total / 5) }, (_, i) => `<span style="left:${i * 5 * pps()}px">${i * 5}s</span>`).join("")}</div>`;
  q("#mtracks").innerHTML = s.tracks
    .map(
      (t) => `<div class="track k-${esc(t.kind)}">
      <div class="thead"><b>${esc(t.name)}</b> <small class="muted">${KIND[t.kind]}</small>
        <label>Gain <input type="range" min="-40" max="12" step="0.5" value="${t.gain_db}" onchange="editTrack('${esc(t.id)}',{gain_db:+this.value})"><span>${t.gain_db} dB</span></label>
        <label>Pan <input type="range" min="-1" max="1" step="0.1" value="${t.pan}" onchange="editTrack('${esc(t.id)}',{pan:+this.value})"></label>
        <div class="tbtn"><button class="${t.mute ? "on" : ""}" title="Muto" onclick="editTrack('${esc(t.id)}',{mute:${!t.mute}})">M</button><button class="${t.solo ? "on" : ""}" title="Solo" onclick="editTrack('${esc(t.id)}',{solo:${!t.solo}})">S</button>${
          t.kind !== "voice" ? `<button class="${t.duck ? "on" : ""}" title="Abbassa sotto la voce (ducking)" onclick="editTrack('${esc(t.id)}',{duck:${!t.duck}})">D</button>` : ""
        }<button title="Elimina traccia" onclick="delTrack('${esc(t.id)}')">×</button></div>
        <select onchange="addClip('${esc(t.id)}',this.value);this.value=''"><option value="">+ clip...</option>${state.assets.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("")}</select>
      </div>
      <div class="lane" style="width:${W}px">${t.clips
        .map(
          (c) => `<div class="clip ${state.sel === c.id ? "sel" : ""}" data-id="${esc(c.id)}" style="left:${c.start_s * pps()}px;width:${Math.max(4, c.duration_s * pps())}px" title="${esc(c.label)}">
          <canvas data-asset="${esc(c.asset_id)}" data-off="${c.offset_s}" data-dur="${c.duration_s}" data-loop="${c.loop}"></canvas><span>${esc(c.label)}${c.loop ? " ⟲" : ""}</span></div>`,
        )
        .join("")}</div></div>`,
    )
    .join("");
  document.querySelectorAll(".clip").forEach(dragClip);
  document.querySelectorAll(".clip canvas").forEach(drawWave);
}
async function drawWave(cv) {
  let aid = cv.dataset.asset,
    w = cv.parentElement.clientWidth,
    h = cv.parentElement.clientHeight;
  cv.width = w;
  cv.height = h;
  if (!waveCache[aid]) waveCache[aid] = api(`/api/projects/${pid}/audio/waveform/${aid}?buckets=800`).catch(() => null);
  let wf = await waveCache[aid];
  if (!wf || !wf.peaks.length) return;
  let g = cv.getContext("2d"),
    off = +cv.dataset.off,
    dur = +cv.dataset.dur,
    full = wf.duration_s,
    loop = cv.dataset.loop === "1";
  g.fillStyle = "rgba(255,255,255,.55)";
  for (let x = 0; x < w; x++) {
    let t = off + (x / w) * dur;
    if (loop) t = t % full;
    if (t > full) break;
    let v = wf.peaks[Math.min(wf.peaks.length - 1, Math.floor((t / full) * wf.peaks.length))] || 0;
    g.fillRect(x, h / 2 - (v * h) / 2, 1, Math.max(1, v * h));
  }
}
function dragClip(el) {
  el.onpointerdown = (ev) => {
    let id = el.dataset.id,
      c = state.session.tracks.flatMap((t) => t.clips).find((x) => x.id === id),
      sx = ev.clientX,
      s0 = c.start_s,
      moved = false;
    el.setPointerCapture(ev.pointerId);
    el.onpointermove = (m) => {
      moved = true;
      c.start_s = Math.max(0, Math.round((s0 + (m.clientX - sx) / pps()) * 100) / 100);
      el.style.left = c.start_s * pps() + "px";
    };
    el.onpointerup = async () => {
      el.onpointermove = el.onpointerup = null;
      state.sel = id;
      if (moved) await api(`/api/projects/${pid}/mix/clips/${id}`, json("PUT", { start_s: c.start_s })).catch((e) => showError(e.message));
      inspect(c);
      loadSession();
    };
  };
}
function inspect(c) {
  q("#minsp").innerHTML = `<b>${esc(c.label)}</b>${player(c.asset_id)}
  <div class="row"><label>Inizio s<input id="cs" type="number" step="0.05" value="${c.start_s}"></label><label>Durata s<input id="cd" type="number" step="0.05" value="${c.duration_s}"></label>
  <label>Offset s<input id="co" type="number" step="0.05" value="${c.offset_s}"></label></div>
  <div class="row"><label>Gain dB<input id="cg" type="number" step="0.5" value="${c.gain_db}"></label><label>Fade in s<input id="cfi" type="number" step="0.1" value="${c.fade_in_s}"></label>
  <label>Fade out s<input id="cfo" type="number" step="0.1" value="${c.fade_out_s}"></label></div>
  <label class="chk"><input type="checkbox" id="cl" ${c.loop ? "checked" : ""}> Ripeti in loop fino alla durata</label>
  <button onclick="saveClip('${esc(c.id)}')">SALVA CLIP</button><button class="danger" onclick="delClip('${esc(c.id)}')">ELIMINA</button>`;
}
const saveClip = guard(async (id) => {
  await api(`/api/projects/${pid}/mix/clips/${id}`, json("PUT", { start_s: +q("#cs").value, duration_s: +q("#cd").value, offset_s: +q("#co").value, gain_db: +q("#cg").value, fade_in_s: +q("#cfi").value, fade_out_s: +q("#cfo").value, loop: q("#cl").checked }));
  loadSession();
}, "#minsp");
const delClip = guard(async (id) => {
  await api(`/api/projects/${pid}/mix/clips/${id}`, { method: "DELETE" });
  q("#minsp").innerHTML = "";
  loadSession();
});
const editTrack = guard(async (id, x) => {
  await api(`/api/projects/${pid}/mix/tracks/${id}`, json("PUT", x));
  loadSession();
});
const delTrack = guard(async (id) => {
  if (!confirm("Eliminare la traccia e le sue clip?")) return;
  await api(`/api/projects/${pid}/mix/tracks/${id}`, { method: "DELETE" });
  loadSession();
});
const addTrack = guard(async () => {
  if (!state.session) throw Error("Crea prima una sessione");
  await api(`/api/projects/${pid}/mix/sessions/${state.session.id}/tracks`, json("POST", { name: q("#ntname").value || KIND[q("#ntkind").value], kind: q("#ntkind").value }));
  q("#ntname").value = "";
  loadSession();
});
const addClip = guard(async (tid, aid) => {
  if (!aid) return;
  let t = state.session.tracks.find((x) => x.id === tid),
    end = Math.max(0, ...t.clips.map((c) => c.start_s + c.duration_s));
  await api(`/api/projects/${pid}/mix/tracks/${tid}/clips`, json("POST", { asset_id: aid, start_s: end }));
  loadSession();
});
function showRender(r) {
  if (!r || !r.wav) {
    q("#mrender").innerHTML = "<p class='muted'>Non ancora renderizzata.</p>";
    return;
  }
  let a = r.analysis || {},
    c = r.check || {};
  q("#mrender").innerHTML = `<audio controls src="/api/files?path=${encodeURIComponent(r.wav)}"></audio>
  <p class="${c.status === "passed" ? "ok" : c.status === "warning" ? "warn" : "bad"}">QC ${esc(state.presets[c.preset]?.label || c.preset)}: ${esc(QCST[c.status] || c.status)} · ${a.integrated_lufs} LUFS · TP ${a.true_peak_dbtp} dBTP · ${a.duration_s} s</p>
  ${(c.problems || []).map((p) => `<li class="bad">${esc(p)}</li>`).join("")}${(c.warnings || []).map((p) => `<li class="warn">${esc(p)}</li>`).join("")}
  <p><a href="/api/files?path=${encodeURIComponent(r.wav)}">Master WAV 24 bit</a> · <a href="/api/files?path=${encodeURIComponent(r.mp3)}">MP3</a>
  ${(r.stems || []).map((s) => ` · <a href="/api/files?path=${encodeURIComponent(s)}">${esc(s.split("stem_")[1])}</a>`).join("")}</p>`;
}
const renderMix = guard(async () => {
  busy("#mrender", "Render del mix: grafo FFmpeg, mastering a due passaggi, stems...");
  let r = await api(`/api/projects/${pid}/mix/sessions/${state.session.id}/render`, { method: "POST" });
  showRender(r);
}, "#mrender");

// ------------------------------------------------------------------ QC e consegna
async function loadQC() {
  let a = (await api(`/api/projects/${pid}/assets`)).filter((x) => x.type === "audio");
  q("#qasset").innerHTML = a.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join("");
  let opts = Object.entries(state.presets).map(([k, v]) => `<option value="${k}">${esc(v.label)}</option>`).join("");
  q("#qpreset").innerHTML = opts;
  q("#ppreset").innerHTML = opts;
}
const qcAsset = guard(async () => {
  let r = await api(`/api/projects/${pid}/audio/qc`, json("POST", { asset_id: q("#qasset").value, preset: q("#qpreset").value }));
  q("#qout").innerHTML = `<p class="${r.status === "passed" ? "ok" : r.status === "warning" ? "warn" : "bad"}">QC ${esc(state.presets[r.preset]?.label || r.preset)}: ${esc(QCST[r.status])}</p>
  <table class="t">${[
    ["Durata", r.duration_s + " s"],
    ["Loudness integrata", r.integrated_lufs + " LUFS"],
    ["True peak", r.true_peak_dbtp + " dBTP"],
    ["Picco campione", r.peak_dbfs + " dBFS"],
    ["RMS", r.rms_dbfs + " dBFS"],
    ["Rumore di fondo", r.noise_floor_dbfs == null ? "non misurabile (nessuna pausa)" : r.noise_floor_dbfs + " dBFS"],
    ["Clipping", r.clipped_runs ? r.clipped_runs + " punti" : "no"],
    ["Silenzio iniziale / finale", r.head_silence_s + " / " + r.tail_silence_s + " s"],
    ["Silenzi interni >= 2 s", r.internal_silences.length],
  ]
    .map(([k, v]) => `<tr><td>${k}</td><td>${esc(v)}</td></tr>`)
    .join("")}</table>${r.problems.map((p) => `<li class="bad">${esc(p)}</li>`).join("")}${r.warnings.map((p) => `<li class="warn">${esc(p)}</li>`).join("")}`;
}, "#qout");
const exportProgram = guard(async () => {
  busy("#pout", "Esportazione in corso...");
  let d = await api(`/api/projects/${pid}/voice/export`, json("POST", { preset: q("#ppreset").value }));
  let c = JSON.parse(d.metadata_json || "{}").qc?.check;
  q("#pout").innerHTML = `<p class="ok">Programma esportato (${JSON.parse(d.metadata_json).takes} take).</p><p><a href="/api/deliverables/${esc(d.id)}/download">Scarica MP3</a></p>` +
    (c ? `<p class="${c.status === "passed" ? "ok" : "warn"}">QC ${esc(state.presets[c.preset]?.label || c.preset)}: ${esc(QCST[c.status] || c.status)}</p>${c.problems.concat(c.warnings).map((p) => `<li>${esc(p)}</li>`).join("")}` : "");
}, "#pout");

init().catch((e) => showError(e.message));
