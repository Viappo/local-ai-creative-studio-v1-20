const pid = new URLSearchParams(location.search).get("project");
const $ = (s) => document.querySelector(s);
async function api(u, o = {}) {
  if (o.json !== undefined) {
    o = { ...o, method: o.method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(o.json) };
  }
  const r = await fetch(u, o);
  const ct = r.headers.get("content-type") || "";
  const j = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw Error(errMsg(j));
  return j;
}
const P = (path) => `/api/projects/${pid}${path}`;
const audioTag = (id) => (id ? `<audio controls preload="none" src="/api/assets/${esc(id)}/download"></audio>` : "");
async function busy(btnLabel, fn) {
  const el = document.activeElement;
  const old = el && el.textContent;
  if (el && el.tagName === "BUTTON") { el.disabled = true; el.textContent = "IN CORSO..."; }
  try { return await fn(); } finally { if (el && el.tagName === "BUTTON") { el.disabled = false; el.textContent = old; } }
}

function tab(t) {
  document.querySelectorAll(".tab").forEach((x) => x.classList.add("hidden"));
  $("#" + t).classList.remove("hidden");
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  ({ music: loadMusic, voice: loadVoice, video: loadVideo })[t]();
}

// ------------------------------------------------------------------ musica
function mmode() {
  $("#mcustom").classList.toggle("hidden", document.querySelector('input[name="mmode"]:checked').value !== "custom");
}
async function genLyrics() {
  const x = await busy("", () => api(P("/music/lyrics"), { json: { prompt: $("#mprompt").value, style: $("#mstyle").value } }));
  $("#mlyrics").value = x.lyrics;
}
async function createMusic() {
  const mode = document.querySelector('input[name="mmode"]:checked').value;
  const adv = {};
  if ($("#msteps").value) adv.steps = +$("#msteps").value;
  if ($("#mcfg").value) adv.cfg = +$("#mcfg").value;
  if ($("#mseed").value) adv.seed = +$("#mseed").value;
  await busy("", () => api(P("/music/create"), { json: {
    mode, prompt: $("#mprompt").value, title: $("#mtitle").value || null, style: $("#mstyle").value,
    lyrics: $("#mlyrics").value, instrumental: $("#minstr").checked, duration: +$("#mdur").value,
    variants: +$("#mvar").value, advanced: adv } }));
  loadMusic();
}
async function mop(id, op, extra = {}) {
  await busy("", () => api(P(`/music/tracks/${id}/${op}`), { json: extra }));
  loadMusic();
}
function askOp(id, op) {
  if (op === "crop") return mop(id, op, { start: +prompt("Inizio (s)", "0"), end: +prompt("Fine (s)", "30") || null });
  if (op === "fade") return mop(id, op, { fade_in: +prompt("Fade in (s)", "2"), fade_out: +prompt("Fade out (s)", "4") });
  if (op === "split") return mop(id, op, { at: +prompt("Dividi al secondo", "30") });
  if (op === "master") return mop(id, op, { lufs: +prompt("Loudness obiettivo LUFS (streaming -14)", "-14") });
  if (op === "stems") return mop(id, op, {});
  return mop(id, op, {});
}
async function loadMusic() {
  const t = await api(P("/music/tracks"));
  const ops = ["regenerate", "crop", "fade", "split", "master", "stems", "qc", "export-mp3", "export-wav"];
  $("#mlib").innerHTML = t.length ? t.map((x) => {
    const qc = JSON.parse(x.qc_json || "{}");
    return `<div class="node"><b>${esc(x.title)}</b> <span class="pill">${esc(x.operation)}</span> <span class="pill">${esc(x.duration)} s</span>
      ${qc.integrated_lufs != null ? `<span class="pill ${qc.clipping_risk ? "bad-pill" : "ok-pill"}">${esc(qc.integrated_lufs)} LUFS · TP ${esc(qc.true_peak_dbtp)}</span>` : ""}
      ${audioTag(x.asset_id)}
      <div class="row"><button onclick="location.href='/static/music.html?project=${encodeURIComponent(pid)}&track=${esc(x.id)}'">TIMELINE · REPLACE · EXTEND</button>${ops.map((o) => `<button onclick="askOp('${esc(x.id)}','${o}')">${o.toUpperCase()}</button>`).join("")}</div></div>`;
  }).join("") : "<i>Nessun brano</i>";
}

// ------------------------------------------------------------------ voce
async function loadVoice() {
  const [voices, models, takes, prons] = await Promise.all([api(P("/voices")), api("/api/voice/models"), api(P("/voice/takes")), api(P("/pronunciations"))]);
  $("#vmodel").innerHTML = models.length ? models.map((m) => `<option value="${esc(m.id)}">${esc(m.id)}</option>`).join("") : "<option value=''>Nessuna voce installata (profilo AUDIO)</option>";
  $("#vlist").innerHTML = voices.map((v) => `<div class="node"><b>${esc(v.name)}</b> · ${esc(v.voice_model)} · vel. ${esc(v.length_scale)}</div>`).join("") || "<i>Nessuna voce</i>";
  $("#tvoice").innerHTML = voices.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("");
  $("#plist").innerHTML = prons.map((p) => `<span class="pill">${esc(p.term)} → ${esc(p.spoken)}</span>`).join("");
  $("#tlist").innerHTML = takes.map((t) => {
    const qc = JSON.parse(t.qc_json || "{}");
    return `<div class="node">Take ${esc(t.take_no)} · <span class="pill ${t.status === "approved" ? "ok-pill" : ""}">${esc(t.status)}</span>
      ${qc.integrated_lufs != null ? `<span class="pill">${esc(qc.integrated_lufs)} LUFS</span>` : ""}
      <div class="muted">${esc(t.text.slice(0, 160))}</div>${audioTag(t.asset_id)}
      <button onclick="approve('${esc(t.id)}')">APPROVA</button></div>`;
  }).join("") || "<i>Nessuna take</i>";
}
async function saveVoice() {
  await api(P("/voices"), { json: { name: $("#vname").value || "Narratore", voice_model: $("#vmodel").value || null,
    length_scale: +$("#vspeed").value, sentence_silence: +$("#vsil").value } });
  loadVoice();
}
async function savePron() {
  await api(P("/pronunciations"), { json: { term: $("#pterm").value, spoken: $("#pspoken").value } });
  loadVoice();
}
async function newTake() {
  await busy("", () => api(P("/voice/takes"), { json: { voice_id: $("#tvoice").value, text: $("#ttext").value } }));
  loadVoice();
}
async function approve(id) { await api(P(`/voice/takes/${id}/approve`), { method: "POST" }); loadVoice(); }
async function narrate() { const x = await busy("", () => api(P("/voice/narrate"), { method: "POST" })); showError(`Take create: ${x.takes}`); loadVoice(); }
async function exportVoice() { const d = await busy("", () => api(P("/voice/export"), { method: "POST" })); showError("Master creato: " + d.title); }

// ------------------------------------------------------------------ video
async function loadVideo() {
  const [shots, clips, assets] = await Promise.all([api(P("/video/shots")), api(P("/timeline/clips")), api(P("/assets?type=audio"))]);
  $("#slist").innerHTML = shots.map((s) => `<div class="node"><b>#${esc(s.ordinal)}</b> <span class="pill">${esc(s.status)}</span>
     <div class="muted">${esc(s.prompt)}</div>${s.error ? `<small>${esc(s.error)}</small>` : ""}
     ${s.asset_id ? `<video controls preload="none" src="/api/assets/${esc(s.asset_id)}/download"></video>` : ""}
     <button onclick="genShot('${esc(s.id)}')">GENERA</button></div>`).join("") || "<i>Nessuna inquadratura</i>";
  $("#clist").innerHTML = clips.map((c) => `<div class="node">${esc(c.track)} #${esc(c.ordinal)} · ${esc(c.asset_name || "")} · ${esc(c.duration_seconds)} s
     <button onclick="delClip('${esc(c.id)}')">RIMUOVI</button></div>`).join("") || "<i>Timeline vuota</i>";
  $("#caudio").innerHTML = assets.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("");
}
async function planShots() { await busy("", () => api(P("/video/plan"), { method: "POST" })); loadVideo(); }
async function addShot() {
  if ($("#sprompt").value.trim().length < 3) return showError("Scrivi prima cosa si vede nell'inquadratura (almeno 3 lettere).");
  await api(P("/video/shots"), { json: { prompt: $("#sprompt").value, width: +$("#sw").value, height: +$("#sh").value, frames: +$("#sf").value, fps: +$("#sfps").value } });
  loadVideo();
}
async function genShot(id) { await busy("", () => api(P(`/video/shots/${id}/generate`), { method: "POST" })); loadVideo(); }
async function toTimeline() { await api(P("/video/to-timeline"), { method: "POST" }); loadVideo(); }
async function addAudio() {
  if (!$("#caudio").value) return showError("Nessun audio nel progetto: genera prima musica, voce o effetti.");
  // durata non indicata: lo Studio usa quella del file (prima mandava 0 e il pulsante non funzionava mai)
  await api(P("/timeline/clips"), { json: { asset_id: $("#caudio").value, track: $("#ctrack").value } });
  loadVideo();
}
async function delClip(id) { await api(P(`/timeline/clips/${id}`), { method: "DELETE" }); loadVideo(); }
async function render() {
  const d = await busy("", () => api(P("/timeline/render"), { method: "POST" }));
  const m = JSON.parse(d.metadata_json || "{}");
  $("#rout").innerHTML = `<div class="node">Master pronto: ${esc(m.duration_s)} s · ${esc(m.resolution)} · <a href="/api/deliverables/${esc(d.id)}/download">scarica</a></div>`;
}

(async () => {
  if (!pid) { showError("Nessun progetto selezionato"); return; }
  const p = await api(P(""));
  $("#ptitle").textContent = "Studio · " + p.project.title;
  const start = { music: "music", audio: "voice", film: "video", animation: "video" }[p.project.kind] || "music";
  tab(start);
})();
