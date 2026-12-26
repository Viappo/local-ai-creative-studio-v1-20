// Music Create Studio (P4): Simple/Custom, libreria, timeline per sezioni, Replace, Extend, editor, stems e mix,
// versioni e confronto A/B a loudness pareggiata.
const qs = new URLSearchParams(location.search),
  pid = qs.get("project"),
  q = (s) => document.querySelector(s);
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
const P = (u) => `/api/projects/${pid}${u}`;
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const src = (aid) => `/api/assets/${encodeURIComponent(aid)}/download`;
const KINDS = { intro: "Intro", verse: "Strofa", pre_chorus: "Pre-ritornello", chorus: "Ritornello", bridge: "Bridge", instrumental: "Strumentale", outro: "Outro", other: "Sezione" };
const OPS = { create: "creato", replace: "replace", extend: "extend", mix: "mix stems", master: "master", crop: "crop", fade: "fade", split_a: "parte A", split_b: "parte B" };
let S = { mode: "simple", tracks: [], t: null, wave: null, sel: null, range: null, raf: 0, mix: null };

const say = (el, html) => (q(el).innerHTML = html);
const busyMsg = (el, m) => say(el, `<p class="muted">${esc(m)}</p>`);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el && q(el)) say(el, `<p class="bad">${esc(e.message)}</p>`);
    else showError(e.message);
  }
};
const fmt = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

// ------------------------------------------------------------------ crea e libreria
function mode(m) {
  S.mode = m;
  q("#bsimple").classList.toggle("on", m === "simple");
  q("#bcustom").classList.toggle("on", m === "custom");
  q("#custom").classList.toggle("hidden", m !== "custom");
}
const genLyrics = guard(async () => {
  busyMsg("#cout", "Scrittura del testo con l'LLM locale...");
  let r = await api(P("/music/lyrics"), json("POST", { prompt: q("#cprompt").value, style: q("#cstyle").value }));
  q("#clyrics").value = r.lyrics;
  say("#cout", "");
}, "#cout");
const create = guard(async () => {
  let adv = {};
  for (let [id, k] of [["#csteps", "steps"], ["#ccfg", "cfg"], ["#cseed", "seed"], ["#cls", "lyrics_strength"]]) if (q(id).value) adv[k] = +q(id).value;
  busyMsg("#cout", "Generazione con ACE-Step in corso: qualche minuto per variante...");
  let out = await api(P("/music/create"), json("POST", {
    mode: S.mode, prompt: q("#cprompt").value, title: q("#ctitle").value || null, style: q("#cstyle").value, lyrics: q("#clyrics").value,
    instrumental: q("#cinstr").checked, duration: +q("#cdur").value, variants: +q("#cvar").value, advanced: adv,
  }));
  say("#cout", `<p class="ok">${out.length} varianti in libreria.</p>`);
  await loadLibrary();
  openTrack(out[0].id);
}, "#cout");
async function loadLibrary() {
  S.tracks = await api(P("/music/tracks"));
  drawLibrary();
}
function drawLibrary() {
  let f = q("#lq").value.toLowerCase(),
    fav = q("#lfav").checked;
  q("#lib").innerHTML =
    S.tracks
      .filter((t) => (!f || t.title.toLowerCase().includes(f) || t.style.toLowerCase().includes(f)) && (!fav || t.favorite))
      .map((t) => `<div class="litem ${S.t && S.t.id === t.id ? "sel" : ""}" onclick="openTrack('${esc(t.id)}')">
        <b>${t.favorite ? "★ " : ""}${esc(t.title)}</b><br><small class="muted">${esc(OPS[t.operation] || t.operation)} · ${esc(Math.round(t.duration))} s · ${esc(t.style.slice(0, 40))}</small></div>`)
      .join("") || "<p class='muted'>Nessun brano.</p>";
}

// ------------------------------------------------------------------ editor
async function openTrack(id) {
  cancelAnimationFrame(S.raf);
  S.t = await api(P(`/music/tracks/${id}`));
  S.sel = null;
  S.range = null;
  S.mix = null;
  history.replaceState(null, "", `?project=${encodeURIComponent(pid)}&track=${encodeURIComponent(id)}`);
  drawLibrary();
  renderEditor();
  S.wave = await api(P(`/audio/waveform/${S.t.asset_id}?buckets=1200`)).catch(() => null);
  drawWave();
  loop();
  loadLineage();
  if (Object.keys(S.t.stems || {}).length) openMix();
}
function badges() {
  let a = S.t.analysis || {},
    qc = JSON.parse(S.t.qc_json || "{}");
  return [
    a.bpm ? `${a.bpm} BPM` : null,
    a.key ? a.key : null,
    S.wave ? fmt(S.wave.duration_s) : null,
    OPS[S.t.operation] || S.t.operation,
    qc.integrated_lufs != null ? `${qc.integrated_lufs} LUFS` : null,
  ]
    .filter(Boolean)
    .map((b) => `<span class="pill">${esc(b)}</span>`)
    .join("");
}
function renderEditor() {
  let t = S.t;
  say("#editor", `
  <div class="ehead"><h2>${esc(t.title)}</h2><button class="star ${t.favorite ? "on" : ""}" title="Preferito" onclick="fav()">★</button><span id="badges">${badges()}</span></div>
  <audio id="aud" controls src="${src(t.asset_id)}"></audio>
  <div class="row"><button onclick="analyze(false)">ANALIZZA (BPM, TONALITA, SEZIONI)</button><button onclick="analyze(true)">RISTIMA LE SEZIONI</button>
    <span class="muted">Clic sulla forma d'onda: vai al punto. Maiusc + trascina: seleziona un intervallo. Trascina i bordi tra le sezioni per spostarli.</span></div>
  <div id="tl" class="timeline"><canvas id="wave"></canvas><div id="secs"></div><div id="rangebox"></div><div id="playhead"></div></div>
  <div id="tlinfo" class="muted"></div>
  <div class="grid3">
    <div class="card inner"><h3>Sezione</h3><div id="secinsp" class="muted">Seleziona una sezione.</div></div>
    <div class="card inner"><h3>Replace</h3><div id="repl"></div></div>
    <div class="card inner"><h3>Extend</h3>
      <div class="row"><select id="xwhere"><option value="end">Dopo (continua)</option><option value="start">Prima (apertura)</option></select>
        <label>Secondi <input id="xsec" type="number" value="30" min="5" max="120"></label></div>
      <div class="row"><select id="xkind">${Object.entries(KINDS).map(([k, v]) => `<option value="${k}" ${k === "outro" ? "selected" : ""}>${v}</option>`).join("")}</select>
        <label>Varianti <input id="xvar" type="number" value="2" min="1" max="4"></label></div>
      <textarea id="xlyrics" rows="3" placeholder="Testo della parte nuova (facoltativo)"></textarea>
      <input id="xstyle" placeholder="Stile aggiuntivo (es. fade out, solo di chitarra)">
      <button onclick="extend()">EXTEND</button><div id="xout" class="report"></div></div>
  </div>
  <div class="grid3">
    <div class="card inner"><h3>Modifica</h3>
      <div class="row"><button onclick="op('crop')">CROP SELEZIONE</button><button onclick="op('split')">DIVIDI AL CURSORE</button></div>
      <div class="row"><label>Fade in <input id="efi" type="number" value="2" step="0.5"></label><label>Fade out <input id="efo" type="number" value="4" step="0.5"></label><button onclick="op('fade')">FADE</button></div>
      <div class="row"><label>LUFS <input id="elufs" type="number" value="-14" step="1"></label><button onclick="op('master')">MASTER</button><button onclick="op('regenerate')">RIGENERA</button></div>
      <div class="row"><button onclick="exp('mp3')">MP3</button><button onclick="exp('wav')">WAV</button></div><div class="row"><button onclick="exp('flac')">FLAC</button><button onclick="qc()">QC</button></div>
      <div id="eout" class="report"></div></div>
    <div class="card inner"><h3>Video musicale</h3><p class="muted">Scene disegnate dal testo, tagli a tempo di musica, titolo e testo in karaoke. Senza motore immagini: visualizzatore audio con lo stesso karaoke.</p>
      <div class="row"><button onclick="mvideo()">CREA IL VIDEO MUSICALE</button></div><div id="mvout" class="report"></div></div>
    <div class="card inner"><h3>Stems e mix</h3><div id="mixbox"><button onclick="stems()">SEPARA GLI STEMS (DEMUCS)</button><p class="muted">Voce, batteria, basso e resto, poi volume, pan e muto/solo per ciascuno.</p></div></div>
    <div class="card inner"><h3>Versioni e A/B</h3><div id="lineage"></div><div id="ab"></div></div>
  </div>`);
  replPanel();
  bindTimeline();
}
const dur = () => (S.wave ? S.wave.duration_s : S.t.duration);
function drawWave() {
  let cv = q("#wave");
  if (!cv) return;
  let w = cv.parentElement.clientWidth,
    h = 140;
  cv.width = w;
  cv.height = h;
  let g = cv.getContext("2d");
  g.clearRect(0, 0, w, h);
  if (S.wave && S.wave.peaks.length) {
    g.fillStyle = "rgba(220,235,255,.75)";
    let p = S.wave.peaks;
    for (let x = 0; x < w; x++) {
      let v = p[Math.floor((x / w) * p.length)] || 0;
      g.fillRect(x, h / 2 - (v * h) / 2.1, 1, Math.max(1, (v * h) / 1.05));
    }
  }
  drawSections();
}
function drawSections() {
  let box = q("#secs"),
    D = dur();
  if (!box) return;
  box.innerHTML = (S.t.sections || [])
    .map((s, i) => `<div class="sec k-${esc(s.kind)} ${S.sel === i ? "sel" : ""}" style="left:${(s.start_s / D) * 100}%;width:${((s.end_s - s.start_s) / D) * 100}%" onclick="selSec(${i},event)">
      <span>${esc(s.label)}${s.estimated ? " ~" : ""}</span>${i > 0 ? `<i class="edge" data-i="${i}"></i>` : ""}</div>`)
    .join("");
  box.querySelectorAll(".edge").forEach(dragEdge);
  let a = S.t.analysis || {};
  q("#tlinfo").textContent = (S.t.sections || []).length
    ? `${S.t.sections.length} sezioni${S.t.sections.some((s) => s.estimated) ? " (~ = stimata: verifica i confini all'ascolto)" : ""}${a.bpm_confidence != null && a.bpm_confidence < 0.3 ? " · BPM poco affidabile" : ""}`
    : "Nessuna sezione: premi ANALIZZA.";
  drawRange();
}
function drawRange() {
  let r = q("#rangebox"),
    D = dur();
  if (!r) return;
  if (!S.range) {
    r.style.display = "none";
    return;
  }
  r.style.display = "block";
  r.style.left = (S.range[0] / D) * 100 + "%";
  r.style.width = ((S.range[1] - S.range[0]) / D) * 100 + "%";
  replPanel();
}
function bindTimeline() {
  let tl = q("#tl");
  tl.onpointerdown = (ev) => {
    if (ev.target.classList.contains("edge")) return;
    let r = tl.getBoundingClientRect(),
      t0 = ((ev.clientX - r.left) / r.width) * dur();
    if (!ev.shiftKey) {
      q("#aud").currentTime = t0;
      return;
    }
    tl.setPointerCapture(ev.pointerId);
    tl.onpointermove = (m) => {
      let t1 = Math.min(dur(), Math.max(0, ((m.clientX - r.left) / r.width) * dur()));
      S.range = [Math.min(t0, t1), Math.max(t0, t1)].map((v) => Math.round(v * 10) / 10);
      S.sel = null;
      drawRange();
    };
    tl.onpointerup = () => (tl.onpointermove = tl.onpointerup = null);
  };
  window.onresize = drawWave;
}
function dragEdge(el) {
  el.onpointerdown = (ev) => {
    ev.stopPropagation();
    let i = +el.dataset.i,
      tl = q("#tl"),
      r = tl.getBoundingClientRect(),
      secs = S.t.sections;
    el.setPointerCapture(ev.pointerId);
    el.onpointermove = (m) => {
      let t = ((m.clientX - r.left) / r.width) * dur();
      t = Math.max(secs[i - 1].start_s + 1, Math.min(secs[i].end_s - 1, Math.round(t * 10) / 10));
      secs[i - 1].end_s = secs[i].start_s = t;
      secs[i - 1].estimated = secs[i].estimated = 0;
      drawSections();
    };
    el.onpointerup = () => {
      el.onpointermove = el.onpointerup = null;
      saveTimeline();
    };
  };
}
function loop() {
  let a = q("#aud"),
    ph = q("#playhead");
  if (a && ph) ph.style.left = (a.currentTime / dur()) * 100 + "%";
  S.raf = requestAnimationFrame(loop);
}
function selSec(i, ev) {
  if (ev.shiftKey) return;
  S.sel = i;
  S.range = null;
  let s = S.t.sections[i];
  drawSections();
  say("#secinsp", `
    <div class="row"><input id="slabel" value="${esc(s.label)}"><select id="skind">${Object.entries(KINDS).map(([k, v]) => `<option value="${k}" ${k === s.kind ? "selected" : ""}>${v}</option>`).join("")}</select></div>
    <small class="muted">${fmt(s.start_s)} – ${fmt(s.end_s)} (${(s.end_s - s.start_s).toFixed(1)} s)</small>
    <textarea id="slyrics" rows="3" placeholder="Testo della sezione">${esc(s.lyrics)}</textarea>
    <input id="sstyle" placeholder="Note di stile" value="${esc(s.style)}">
    <div class="row"><button onclick="playSec()">ASCOLTA</button><button onclick="applySec()">APPLICA</button></div>
    <div class="row"><button onclick="splitSec()">DIVIDI AL CURSORE</button>${i < S.t.sections.length - 1 ? `<button onclick="mergeSec()">UNISCI ALLA SUCCESSIVA</button>` : ""}</div>`);
  replPanel();
}
function playSec() {
  let s = S.t.sections[S.sel],
    a = q("#aud");
  a.currentTime = s.start_s;
  a.play();
  let stop = () => {
    if (a.currentTime >= s.end_s) {
      a.pause();
      a.removeEventListener("timeupdate", stop);
    }
  };
  a.addEventListener("timeupdate", stop);
}
function applySec() {
  Object.assign(S.t.sections[S.sel], { label: q("#slabel").value, kind: q("#skind").value, lyrics: q("#slyrics").value, style: q("#sstyle").value, estimated: 0 });
  saveTimeline();
}
function splitSec() {
  let t = Math.round(q("#aud").currentTime * 10) / 10,
    s = S.t.sections[S.sel];
  if (t <= s.start_s + 1 || t >= s.end_s - 1) return showError("Porta il cursore dentro la sezione (almeno 1 s dai bordi)");
  S.t.sections.splice(S.sel + 1, 0, { ...s, label: s.label + " (2)", start_s: t, lyrics: "" });
  s.end_s = t;
  saveTimeline();
}
function mergeSec() {
  let a = S.t.sections[S.sel],
    b = S.t.sections[S.sel + 1];
  a.end_s = b.end_s;
  a.lyrics = [a.lyrics, b.lyrics].filter(Boolean).join("\n");
  S.t.sections.splice(S.sel + 1, 1);
  saveTimeline();
}
const saveTimeline = guard(async () => {
  S.t.sections = await api(P(`/music/tracks/${S.t.id}/sections`), json("PUT", { sections: S.t.sections.map(({ kind, label, start_s, end_s, lyrics, style }) => ({ kind, label, start_s, end_s, lyrics, style })) }));
  drawSections();
  if (S.sel != null) selSec(S.sel, {});
});
const analyze = guard(async (reset) => {
  q("#tlinfo").textContent = "Analisi in corso...";
  let a = await api(P(`/music/tracks/${S.t.id}/analyze?reset_sections=${reset}`), { method: "POST" });
  S.t.analysis = a;
  S.t.sections = a.sections;
  q("#badges").innerHTML = badges();
  drawSections();
});

// ------------------------------------------------------------------ Replace / Extend
function replPanel() {
  let tgt = S.range ? `intervallo ${fmt(S.range[0])} – ${fmt(S.range[1])}` : S.sel != null ? `sezione «${S.t.sections[S.sel].label}»` : null;
  say("#repl", tgt
    ? `<p>Rigenera ${esc(tgt)}, il resto resta identico.</p>
    ${S.sel != null && !S.range ? `<textarea id="rlyrics" rows="3" placeholder="Nuovo testo della sezione (vuoto = stesso testo)"></textarea>` : ""}
    <input id="rstyle" placeholder="Stile aggiuntivo (es. piu energico, batteria piena)">
    <label>Intensita <input id="rstr" type="range" min="0.3" max="1" step="0.05" value="0.9" oninput="q('#rstrv').textContent=this.value"><span id="rstrv">0.9</span></label>
    <small class="muted">0,3 = variazione leggera · 1 = parte completamente nuova</small>
    <div class="row"><label>Varianti <input id="rvar" type="number" value="2" min="1" max="4"></label><button onclick="replace()">REPLACE</button></div><div id="rout" class="report"></div>`
    : `<p class="muted">Seleziona una sezione o un intervallo (Maiusc + trascina sulla forma d'onda).</p>`);
}
const replace = guard(async () => {
  let body = { style: q("#rstyle").value || null, strength: +q("#rstr").value, variants: +q("#rvar").value };
  if (S.range) Object.assign(body, { start: S.range[0], end: S.range[1] });
  else Object.assign(body, { section_id: S.t.sections[S.sel].id, lyrics: q("#rlyrics")?.value || null });
  busyMsg("#rout", "Replace in corso con ACE-Step...");
  let out = await api(P(`/music/tracks/${S.t.id}/replace`), json("POST", body));
  await loadLibrary();
  say("#rout", `<p class="ok">${out.length} varianti create.</p>` + out.map((x) => `<button onclick="abWith('${esc(x.id)}')">CONFRONTA ${esc(x.title.slice(-4))} CON L'ORIGINALE</button>`).join(""));
  loadLineage();
}, "#rout");
const extend = guard(async () => {
  busyMsg("#xout", "Extend in corso con ACE-Step...");
  let out = await api(P(`/music/tracks/${S.t.id}/extend`), json("POST", {
    where: q("#xwhere").value, seconds: +q("#xsec").value, kind: q("#xkind").value, lyrics: q("#xlyrics").value || null,
    style: q("#xstyle").value || null, variants: +q("#xvar").value,
  }));
  await loadLibrary();
  say("#xout", `<p class="ok">${out.length} varianti create.</p>` + out.map((x) => `<button onclick="openTrack('${esc(x.id)}')">APRI ${esc(x.title.slice(-4))}</button>`).join(""));
  loadLineage();
}, "#xout");

// ------------------------------------------------------------------ modifica, export, QC
const op = guard(async (o) => {
  let body = {};
  if (o === "crop") {
    if (!S.range && S.sel == null) throw Error("Seleziona l'intervallo o la sezione da tenere");
    let r = S.range || [S.t.sections[S.sel].start_s, S.t.sections[S.sel].end_s];
    body = { start: r[0], end: r[1] };
  }
  if (o === "split") body = { at: Math.round(q("#aud").currentTime * 100) / 100 };
  if (o === "fade") body = { fade_in: +q("#efi").value, fade_out: +q("#efo").value };
  if (o === "master") body = { lufs: +q("#elufs").value };
  busyMsg("#eout", "Elaborazione...");
  let r = await api(P(`/music/tracks/${S.t.id}/${o}`), json("POST", body));
  await loadLibrary();
  let first = Array.isArray(r) ? r[0] : r;
  say("#eout", `<p class="ok">Nuova versione creata.</p><button onclick="openTrack('${esc(first.id)}')">APRI</button>`);
  loadLineage();
}, "#eout");
const exp = guard(async (f) => {
  let d = await api(P(`/music/tracks/${S.t.id}/export-${f}`), json("POST", {}));
  say("#eout", `<p><a href="/api/deliverables/${esc(d.id)}/download">Scarica ${f.toUpperCase()}</a></p>`);
}, "#eout");
const mvideo = guard(async () => {
  say("#mvout", `<p class="muted">Video in lavorazione: con le immagini puo richiedere da qualche minuto a un'ora (CPU)...</p>`);
  let j = await api(P(`/music/tracks/${S.t.id}/video`), json("POST", {}));
  let job = j;
  for (;;) {  // il video si fa nel lavoratore: la pagina segue l'avanzamento
    await new Promise((ok) => setTimeout(ok, 4000));
    job = await api(`/api/jobs/${encodeURIComponent(j.job_id)}`);
    if (["completed", "failed", "blocked", "canceled"].includes(job.status)) break;
    say("#mvout", `<p class="muted">Video in lavorazione${job.progress_note ? ": " + esc(job.progress_note) : "..."}</p>`);
  }
  if (job.status !== "completed") throw new Error(job.error || "Video musicale non riuscito");
  let r = job.result;
  say("#mvout", `<p class="ok">Video pronto: ${r.shots} inquadrature, ${r.lyric_lines} righe di testo${r.note ? ` · ${esc(r.note)}` : ""}</p>
    <video controls src="/api/assets/${esc(r.asset.id)}/download" style="width:100%;max-height:360px"></video>
    <p><a href="/api/assets/${esc(r.asset.id)}/download">Scarica il video</a></p>`);
}, "#mvout");
const qc = guard(async () => {
  let r = await api(P(`/music/tracks/${S.t.id}/qc`), json("POST", {}));
  say("#eout", `<p>${r.integrated_lufs} LUFS · true peak ${r.true_peak_dbtp} dBTP · LRA ${r.lra} LU ${r.clipping_risk ? "<span class='bad'>rischio clipping</span>" : ""}</p>`);
  S.t.qc_json = JSON.stringify(r);
  q("#badges").innerHTML = badges();
}, "#eout");
const fav = guard(async () => {
  let t = await api(P(`/music/tracks/${S.t.id}/favorite?value=${!S.t.favorite}`), { method: "POST" });
  S.t.favorite = t.favorite;
  q(".star").classList.toggle("on", !!t.favorite);
  loadLibrary();
});

// ------------------------------------------------------------------ stems e mix
const stems = guard(async () => {
  busyMsg("#mixbox", "Separazione degli stems con Demucs (qualche minuto)...");
  await api(P(`/music/tracks/${S.t.id}/stems`), json("POST", {}));
  S.t = await api(P(`/music/tracks/${S.t.id}`));
  openMix();
}, "#mixbox");
const openMix = guard(async () => {
  S.mix = await api(P(`/music/tracks/${S.t.id}/mix`), { method: "POST" });
  drawMix();
}, "#mixbox");
function drawMix() {
  let s = S.mix;
  say("#mixbox", s.tracks
    .map((t) => `<div class="stem"><b>${esc(t.name)}</b>
      <label>Vol <input type="range" min="-30" max="6" step="0.5" value="${t.gain_db}" onchange="mixTrack('${esc(t.id)}',{gain_db:+this.value})"><span>${t.gain_db} dB</span></label>
      <label>Pan <input type="range" min="-1" max="1" step="0.1" value="${t.pan}" onchange="mixTrack('${esc(t.id)}',{pan:+this.value})"></label>
      <span class="tbtn"><button class="${t.mute ? "on" : ""}" onclick="mixTrack('${esc(t.id)}',{mute:${!t.mute}})">M</button><button class="${t.solo ? "on" : ""}" onclick="mixTrack('${esc(t.id)}',{solo:${!t.solo}})">S</button></span>
      ${t.clips[0] ? `<audio controls preload="none" src="${src(t.clips[0].asset_id)}"></audio>` : ""}</div>`)
    .join("") + `<button onclick="renderMix()">RICOMPONI IL BRANO DAL MIX</button><div id="mout" class="report"></div>`);
}
const mixTrack = guard(async (id, x) => {
  await api(P(`/mix/tracks/${id}`), json("PUT", x));
  S.mix = await api(P(`/mix/sessions/${S.mix.id}`));
  drawMix();
}, "#mixbox");
const renderMix = guard(async () => {
  busyMsg("#mout", "Render del mix e master (streaming -14 LUFS)...");
  let r = await api(P(`/music/tracks/${S.t.id}/mix/render`), { method: "POST" });
  await loadLibrary();
  let c = r.render.check;
  say("#mout", `<p class="${c.status === "failed" ? "bad" : "ok"}">Versione «${esc(r.track.title)}» creata · ${r.render.analysis.integrated_lufs} LUFS</p><button onclick="abWith('${esc(r.track.id)}')">CONFRONTA CON L'ORIGINALE</button>`);
  loadLineage();
}, "#mout");

// ------------------------------------------------------------------ versioni e A/B
async function loadLineage() {
  let l = await api(P(`/music/tracks/${S.t.id}/lineage`));
  let row = (t, rel) => `<div class="litem"><small class="muted">${rel}</small> <a href="#" onclick="openTrack('${esc(t.id)}');return false">${esc(t.title)}</a>
     <button class="mini" onclick="abWith('${esc(t.id)}')">A/B</button></div>`;
  say("#lineage", [...l.ancestors.map((t) => row(t, "da")), ...l.children.map((t) => row(t, "derivato:"))].join("") || "<p class='muted'>Versione originale, nessuna derivata.</p>");
}
const abWith = guard(async (other) => {
  let c = await api(P(`/music/compare?a=${encodeURIComponent(S.t.id)}&b=${encodeURIComponent(other)}`));
  let vol = (db) => Math.min(1, Math.pow(10, (db || 0) / 20));
  say("#ab", `<p class="muted">Ascolto allo stesso volume percepito (${c.a.integrated_lufs} / ${c.b.integrated_lufs} LUFS). Premi A o B: la riproduzione resta allo stesso punto.</p>
    <audio id="abA" src="${src(S.t.asset_id)}" preload="auto"></audio><audio id="abB" src="${src(S.tracks.find((t) => t.id === other)?.asset_id || "")}" preload="auto"></audio>
    <div class="row"><button id="bA" class="on" onclick="abSwitch('A')">A · ${esc(c.a.title)}</button><button id="bB" onclick="abSwitch('B')">B · ${esc(c.b.title)}</button>
    <button onclick="abPlay()">▶ / ❚❚</button></div>`);
  q("#abA").volume = vol(c.a.match_gain_db);
  q("#abB").volume = vol(c.b.match_gain_db);
  q("#abB").muted = true;
}, "#ab");
function abPlay() {
  let a = q("#abA"),
    b = q("#abB");
  if (a.paused) {
    b.currentTime = a.currentTime;
    a.play();
    b.play();
  } else {
    a.pause();
    b.pause();
  }
}
function abSwitch(w) {
  let a = q("#abA"),
    b = q("#abB");
  b.currentTime = a.currentTime;
  a.muted = w !== "A";
  b.muted = w !== "B";
  q("#bA").classList.toggle("on", w === "A");
  q("#bB").classList.toggle("on", w === "B");
}

(async () => {
  let p = await api(`/api/projects/${pid}`);
  q("#ptitle").textContent = "Music Create Studio · " + p.project.title;
  await loadLibrary();
  let t = qs.get("track") || (S.tracks[0] && S.tracks[0].id);
  if (t) openTrack(t);
})().catch((e) => showError(e.message));
