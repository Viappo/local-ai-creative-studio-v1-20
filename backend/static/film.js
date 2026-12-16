// Film Studio (P5): sceneggiatura in formato standard, shot list con grammatica cinematografica, storyboard,
// timeline con proxy/filmstrip, rifilature, transizioni e cartelli, anteprima veloce, master per preset e QC.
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
const post = (u, body) => api(P(u), body === undefined ? { method: "POST" } : json("POST", body));
const asset = (aid) => `/api/assets/${encodeURIComponent(aid)}/download`;
const file = (path) => `/api/files?path=${encodeURIComponent(path)}`;
const deliv = (d) => `/api/deliverables/${encodeURIComponent(d.id)}/download`;
const say = (el, html) => (q(el).innerHTML = html);
const busy = (el, m) => say(el, `<p class="muted">${esc(m)}</p>`);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el && q(el)) say(el, `<p class="bad">${esc(e.message)}</p>`);
    else showError(e.message);
  }
};
const opts = (map, cur) => Object.entries(map).map(([k, v]) => `<option value="${esc(k)}" ${k === cur ? "selected" : ""}>${esc(v)}</option>`).join("");
const fmt = (s) => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, "0")}`;
const EL = { action: "Azione", character: "Personaggio", parenthetical: "Indicazione", dialogue: "Battuta", transition: "Transizione", shot: "Inquadratura" };
const STATUS = { draft: "bozza", generated: "generata", stale: "da rigenerare", failed: "errore", queued: "in coda" };
let G = null,
  S = { scenes: [], sel: null, shots: [], images: [], clips: [], clip: null };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?project=${encodeURIComponent(pid)}&tab=${t}`);
  ({ script: loadScript, shots: loadShots, board: loadBoard, timeline: loadTimeline, deliver: loadDeliver })[t]?.();
}

async function init() {
  let p = await api(`/api/projects/${pid}`);
  q("#ptitle").textContent = "Film Studio · " + p.project.title;
  G = await api("/api/video/grammar");
  q("#aspect").innerHTML = G.aspects.map((a) => `<option>${esc(a)}</option>`).join("");
  let pr = await api("/api/video/presets");
  q("#preset").innerHTML = Object.entries(pr).map(([k, v]) => `<option value="${esc(k)}">${esc(v.label)}</option>`).join("");
  tab(qs.get("tab") || "script");
}

// ================================================================== sceneggiatura
const loadScript = guard(async () => {
  let r = await api(P("/screenplay"));
  S.scenes = r.scenes;
  say("#est", `${r.scenes.length} scene · circa ${esc(r.estimate.pages)} pagine ≈ ${esc(r.estimate.minutes)} min di film`);
  drawScenes();
  let cur = S.sel && S.scenes.find((s) => s.id === S.sel.id);
  if (cur) openScene(cur.id);
}, "#sout");
function drawScenes() {
  q("#scenes").innerHTML =
    S.scenes
      .map((s, i) => `<div class="litem ${S.sel && S.sel.id === s.id ? "sel" : ""}" onclick="openScene('${esc(s.id)}')">
        <b>${i + 1}. ${esc(s.heading)}</b><br><small class="muted">${esc((s.synopsis || "").slice(0, 90))}</small></div>`)
      .join("") || "<p class='muted'>Nessuna scena: creane una, generala dalla storia o importa un file Fountain.</p>";
}
function openScene(id) {
  S.sel = JSON.parse(JSON.stringify(S.scenes.find((s) => s.id === id)));
  drawScenes();
  drawSceneEditor();
}
function newScene() {
  S.sel = { id: null, int_ext: "INT.", location: "", time_of_day: "GIORNO", synopsis: "", elements: [{ type: "action", text: "" }] };
  drawScenes();
  drawSceneEditor();
}
function drawSceneEditor() {
  let s = S.sel,
    li = (arr, cur) => arr.map((v) => `<option ${v === cur ? "selected" : ""}>${esc(v)}</option>`).join("");
  q("#seditor").innerHTML = `
    <div class="ehead"><h2>${s.id ? "Scena " + (S.scenes.findIndex((x) => x.id === s.id) + 1) : "Nuova scena"}</h2>
      ${s.id ? `<button onclick="moveScene(-1)">▲</button><button onclick="moveScene(1)">▼</button>` : ""}</div>
    <div class="row slug">
      <select id="sie">${li(G.int_ext, s.int_ext)}</select>
      <input id="sloc" value="${esc(s.location)}" placeholder="Luogo (es. CUCINA DI MARTA)" />
      <select id="stime">${li(G.times, s.time_of_day)}</select>
    </div>
    <input id="ssyn" value="${esc(s.synopsis || "")}" placeholder="Sinossi della scena (non stampata)" />
    <div class="page-sp">${s.elements.map((e, i) => `
      <div class="el el-${esc(e.type)}">
        <select onchange="S.sel.elements[${i}].type=this.value;drawSceneEditor()">${opts(EL, e.type)}</select>
        <textarea rows="${e.type === "action" || e.type === "dialogue" ? 3 : 1}" oninput="S.sel.elements[${i}].text=this.value">${esc(e.text)}</textarea>
        <span class="elbtn"><button title="Su" onclick="moveEl(${i},-1)">▲</button><button title="Giu" onclick="moveEl(${i},1)">▼</button><button title="Elimina" onclick="S.sel.elements.splice(${i},1);drawSceneEditor()">✕</button></span>
      </div>`).join("")}
    </div>
    <div class="row addel">${Object.entries(EL).map(([k, v]) => `<button onclick="addEl('${k}')">+ ${esc(v)}</button>`).join("")}</div>
    <div class="row"><button class="primary" onclick="saveScene()">SALVA SCENA</button>${s.id ? `<button class="danger" onclick="deleteScene()">ELIMINA</button>` : ""}</div>
    <div id="seout" class="report"></div>`;
}
function addEl(type) {
  readSlug();
  S.sel.elements.push({ type, text: type === "transition" ? "STACCO SU:" : "" });
  drawSceneEditor();
}
function moveEl(i, d) {
  let e = S.sel.elements,
    j = i + d;
  if (j < 0 || j >= e.length) return;
  [e[i], e[j]] = [e[j], e[i]];
  drawSceneEditor();
}
function readSlug() {
  Object.assign(S.sel, { int_ext: q("#sie").value, location: q("#sloc").value, time_of_day: q("#stime").value, synopsis: q("#ssyn").value });
}
const saveScene = guard(async () => {
  readSlug();
  let body = { int_ext: S.sel.int_ext, location: S.sel.location, time_of_day: S.sel.time_of_day, synopsis: S.sel.synopsis, elements: S.sel.elements.filter((e) => e.text.trim()) };
  let r = S.sel.id ? await api(P(`/screenplay/${S.sel.id}`), json("PUT", body)) : await post("/screenplay", body);
  S.sel = r;
  await loadScript();
  say("#seout", `<p class="ok">Salvata: ${esc(r.heading)}</p>`);
}, "#seout");
const deleteScene = guard(async () => {
  if (!confirm("Eliminare la scena?")) return;
  await api(P(`/screenplay/${S.sel.id}`), { method: "DELETE" });
  S.sel = null;
  say("#seditor", "<p class='muted'>Scena eliminata.</p>");
  await loadScript();
}, "#seout");
const moveScene = guard(async (d) => {
  let ids = S.scenes.map((s) => s.id),
    i = ids.indexOf(S.sel.id),
    j = i + d;
  if (j < 0 || j >= ids.length) return;
  [ids[i], ids[j]] = [ids[j], ids[i]];
  await post("/screenplay/reorder", { ids });
  await loadScript();
}, "#seout");
const fromStory = guard(async () => {
  let replace = S.scenes.length ? confirm("Sostituire le scene esistenti? (Annulla = aggiungi in coda)") : false;
  busy("#sout", "L'LLM locale sta trasformando le scene scritte in sceneggiatura...");
  let r = await post(`/screenplay/from-story?replace=${replace}`);
  say("#sout", `<p class="ok">${r.length} scene create.</p>`);
  await loadScript();
}, "#sout");
const importFountain = guard(async () => {
  let r = await post("/screenplay/import", { text: q("#fountain").value, replace: q("#freplace").checked });
  say("#sout", `<p class="ok">${r.length} scene importate.</p>`);
  await loadScript();
}, "#sout");
const loadFountain = guard(async () => {
  q("#fountain").value = (await api(P("/screenplay/fountain"))).text;
}, "#sout");
const exportScript = guard(async (fmt) => {
  busy("#sout", "Esportazione...");
  let d = await post(`/screenplay/export?fmt=${fmt}`);
  let m = d.metadata_json ? JSON.parse(d.metadata_json) : {};
  say("#sout", `<p class="ok"><a href="${deliv(d)}" target="_blank">Scarica ${esc(d.title)}</a>${m.pdf_pages ? ` · ${esc(m.pdf_pages)} pagine` : ""}</p>`);
}, "#sout");

// ================================================================== shot list
async function loadImages() {
  S.images = await api(P("/assets?type=image"));
}
const loadShots = guard(async () => {
  [S.shots] = await Promise.all([api(P("/video/shots")), loadImages()]);
  drawShots();
  loadEngine();
}, "#shout");
function drawEngine(ve, st) {
  q("#vengtxt").textContent = `Motore video di questo PC: ${ve.label}` + (ve.reason ? ` · ${ve.reason}` : "");
  // si puo riprovare LTX quando e stato escluso per lentezza o errori (non se manca o e spento)
  q("#vretry").classList.toggle("hidden", !(ve.reason && /lento|due volte/.test(ve.reason)));
  if (st) q("#vtitles").checked = ((st.video || {}).titles || "on") !== "off";
}
const loadEngine = guard(async () => {
  let [ve, st] = await Promise.all([api("/api/system/video-engine"), api("/api/system/settings")]);
  drawEngine(ve, st);
}, "#shout");
const retryLtx = guard(async () => {
  drawEngine(await api("/api/system/video-engine/retry-ltx", { method: "POST" }));
  say("#shout", "LTX-Video verra riprovato alla prossima inquadratura.");
}, "#shout");
const saveVideo = guard(async () => {
  await api("/api/system/settings", json("PUT", { video: { titles: q("#vtitles").checked ? "on" : "off" } }));
  say("#shout", q("#vtitles").checked ? "Il film avra titoli di testa e di coda." : "Il film uscira senza titoli.");
}, "#shout");
function imgOpts(cur) {
  return `<option value="">—</option>` + S.images.map((a) => `<option value="${esc(a.id)}" ${a.id === cur ? "selected" : ""}>${esc(a.name)}</option>`).join("");
}
const ENGINE = { wan: "Video AI Wan", "ltx-video": "Video AI LTX", keyframes: "Fotogrammi chiave", motion: "Immagine animata", anim: "Animazione 2D", inbetween: "Intercalazione" };
function drawShots() {
  let lab = (m) => Object.fromEntries(Object.entries(m).map(([k, v]) => [k, `${k} · ${v}`]));
  q("#shotlist").innerHTML =
    S.shots
      .map((s, i) => `<div class="card shot" id="shot-${esc(s.id)}">
      <div class="ehead"><h2>${i + 1}</h2>
        <span class="pill ${s.status === "generated" ? "ok-pill" : s.status === "failed" ? "bad-pill" : s.status === "stale" ? "warn-pill" : ""}">${esc(STATUS[s.status] || s.status)}</span>
        <span class="muted">${esc(s.width)}x${esc(s.height)} · ${esc(s.fps)} fps · ${esc((s.frames / Math.max(1, s.fps)).toFixed(1))} s</span>
        ${s.engine ? `<span class="pill" title="Motore usato per questa ripresa">${esc(ENGINE[s.engine] || s.engine)}</span>` : ""}
        <span class="grow"></span>
        <button onclick="moveShot(${i},-1)">▲</button><button onclick="moveShot(${i},1)">▼</button>
      </div>
      <div class="shotgrid">
        <div>
          <div class="row">
            <label>Campo <select data-k="shot_size"><option value="">—</option>${opts(lab(G.sizes), s.shot_size)}</select></label>
            <label>Angolo <select data-k="angle"><option value="">—</option>${opts(G.angles, s.angle)}</select></label>
            <label>Movimento <select data-k="movement"><option value="">—</option>${opts(G.movements, s.movement)}</select></label>
          </div>
          <div class="row">
            <label>Obiettivo <input data-k="lens" value="${esc(s.lens || "")}" placeholder="35mm" /></label>
            <label>Durata s <input data-k="duration_s" type="number" step="0.5" min="1" max="5" value="${esc(s.duration_s ? +(+s.duration_s).toFixed(2) : "")}" /></label>
            <label>Modalita <select data-k="mode">${opts(G.modes, s.mode || "t2v")}</select></label>
            <label>Transizione in uscita <select data-k="transition">${opts(G.transitions, s.transition || "cut")}</select></label>
          </div>
          <label>Descrizione (decoupage) <input data-k="description" value="${esc(s.description || "")}" /></label>
          <label>Prompt visivo <textarea data-k="prompt" rows="3">${esc(s.prompt)}</textarea></label>
          <label>Dialogo / note audio <input data-k="dialogue" value="${esc(s.dialogue || "")}" /></label>
          ${s.narration ? `<p class="muted"><b>Voce narrante:</b> ${esc(s.narration)}${s.narration_asset_id ? ` <audio controls preload="none" src="/api/assets/${esc(s.narration_asset_id)}/download" style="height:28px;vertical-align:middle"></audio>` : ""}</p>` : ""}
          <div class="row">
            <label>Fotogramma iniziale (i2v) <select data-k="keyframe_asset_id">${imgOpts(s.keyframe_asset_id)}</select></label>
            <label>Riferimento personaggio (ref) <select data-k="reference_asset_id">${imgOpts(s.reference_asset_id)}</select></label>
          </div>
          <div class="row">
            <button onclick="saveShot('${esc(s.id)}')">SALVA</button>
            <button class="primary" onclick="genShot('${esc(s.id)}')">${s.asset_id ? "RIFAI" : "GENERA"}</button>
            <button class="danger" onclick="delShot('${esc(s.id)}')">ELIMINA</button>
          </div>
          <div class="report" id="so-${esc(s.id)}"></div>
        </div>
        <div class="shotmedia">
          ${s.asset_id ? `<video src="${asset(s.asset_id)}" controls preload="metadata"></video>` : s.storyboard_asset_id ? `<img src="${asset(s.storyboard_asset_id)}" alt="storyboard" />` : `<div class="ph muted">Nessuna ripresa</div>`}
        </div>
      </div></div>`)
      .join("") || "<div class='card'><p class='muted'>Shot list vuota: pianificala dalla sceneggiatura o aggiungi un'inquadratura.</p></div>";
}
function readShot(id) {
  let out = {};
  q(`#shot-${CSS.escape(id)}`)
    .querySelectorAll("[data-k]")
    .forEach((el) => {
      let k = el.dataset.k,
        v = el.value;
      if (k === "duration_s") v = v ? +v : null;
      else if ((k === "shot_size" || k === "angle" || k === "movement" || k.endsWith("_asset_id")) && !v) v = k.endsWith("_asset_id") ? "" : null;
      if (v !== null) out[k] = v;
    });
  return out;
}
const saveShot = async (id) =>
  guard(async () => {
    await api(P(`/video/shots/${id}`), json("PUT", readShot(id)));
    await loadShots();
    say(`#so-${CSS.escape(id)}`, "<p class='ok'>Salvata.</p>");
  }, `#so-${CSS.escape(id)}`)();
const genShot = async (id) =>
  guard(async () => {
    await api(P(`/video/shots/${id}`), json("PUT", readShot(id)));
    busy(`#so-${CSS.escape(id)}`, "Ripresa in corso con il motore video di questo PC: alcuni minuti...");
    let r = await post(`/video/shots/${id}/generate`);
    await loadShots();
    say(`#so-${CSS.escape(id)}`, `<p class="ok">Fatta con ${esc(ENGINE[r.engine] || r.engine)}. Il film si rimonta con AVVIA PIPELINE o GENERA DELIVERABLE.</p>${r.note ? `<p class="muted">${esc(r.note)}</p>` : ""}`);
  }, `#so-${CSS.escape(id)}`)();
const delShot = guard(async (id) => {
  if (!confirm("Eliminare l'inquadratura?")) return;
  await api(P(`/video/shots/${id}`), { method: "DELETE" });
  await loadShots();
}, "#shout");
const moveShot = guard(async (i, d) => {
  let ids = S.shots.map((s) => s.id),
    j = i + d;
  if (j < 0 || j >= ids.length) return;
  [ids[i], ids[j]] = [ids[j], ids[i]];
  await post("/video/shots/reorder", { ids });
  await loadShots();
}, "#shout");
const planFromScript = guard(async () => {
  busy("#shout", "L'LLM locale sta scomponendo le scene in inquadrature...");
  let r = await post(`/video/plan-from-screenplay?max_shots=${+q("#maxshots").value || 8}`);
  say("#shout", `<p class="ok">${esc(r.created)} inquadrature pianificate.</p>`);
  await loadShots();
}, "#shout");
const addShot = guard(async () => {
  await post("/video/shots", { prompt: "cinematic shot, describe the subject and the action" });
  await loadShots();
}, "#shout");
const generateAll = guard(async () => {
  busy("#shout", "Generazione di tutte le inquadrature da fare: puo richiedere molto tempo...");
  let r = await post("/video/generate-all");
  say("#shout", `<p class="ok">Generate: ${esc(r.generated)}${r.errors && r.errors.length ? ` · errori: ${esc(r.errors.length)}` : ""}</p>`);
  await loadShots();
}, "#shout");
const toTimeline = guard(async () => {
  let r = await post("/video/to-timeline");
  say("#shout", `<p class="ok">${esc(r.added)} riprese aggiunte alla timeline.</p>`);
}, "#shout");

// ================================================================== storyboard
const loadBoard = guard(async () => {
  S.shots = await api(P("/video/shots"));
  q("#boardgrid").innerHTML =
    S.shots
      .map((s, i) => `<div class="card bframe">
      ${s.storyboard_asset_id ? `<img src="${asset(s.storyboard_asset_id)}" alt="Inquadratura ${i + 1}" />` : `<div class="ph muted">Da disegnare</div>`}
      <b>${i + 1}. ${esc(s.shot_size || "")} ${esc(G.angles[s.angle] || "")} ${esc(G.movements[s.movement] || "")}</b>
      <small class="muted">${esc(s.description || s.prompt.slice(0, 120))}</small>
      <div class="row">
        <button onclick="boardOne('${esc(s.id)}')">${s.storyboard_asset_id ? "RIDISEGNA" : "DISEGNA"}</button>
        ${s.storyboard_asset_id ? `<button onclick="useKeyframe('${esc(s.id)}','${esc(s.storyboard_asset_id)}')">USA COME KEYFRAME</button>` : ""}
      </div></div>`)
      .join("") || "<p class='muted'>Nessuna inquadratura: crea prima la shot list.</p>";
}, "#bout");
const boardOne = guard(async (id) => {
  busy("#bout", "Disegno del fotogramma con SDXL...");
  await post(`/storyboard/${id}?aspect=${encodeURIComponent(q("#aspect").value)}`);
  say("#bout", "");
  await loadBoard();
}, "#bout");
const boardAll = guard(async (only) => {
  busy("#bout", "Disegno dello storyboard...");
  let r = await post(`/storyboard?only_missing=${only}&aspect=${encodeURIComponent(q("#aspect").value)}`);
  say("#bout", `<p class="ok">Fotogrammi disegnati: ${esc(r.generated)}${r.errors && r.errors.length ? ` · errori: ${esc(r.errors.length)}` : ""}</p>`);
  await loadBoard();
}, "#bout");
const boardPdf = guard(async () => {
  let d = await post("/storyboard-pdf");
  say("#bout", `<p class="ok"><a href="${deliv(d)}" target="_blank">Scarica ${esc(d.title)}</a></p>`);
}, "#bout");
const useKeyframe = guard(async (id, aid) => {
  await api(P(`/video/shots/${id}`), json("PUT", { keyframe_asset_id: aid, mode: "i2v" }));
  say("#bout", "<p class='ok'>Fotogramma impostato come keyframe: l'inquadratura passa in modalita immagine → video.</p>");
}, "#bout");

// ================================================================== timeline
const PX = 60; // pixel per secondo
const loadTimeline = guard(async () => {
  let [clips, all] = await Promise.all([api(P("/timeline/clips")), api(P("/assets"))]);
  S.clips = clips;
  q("#addasset").innerHTML = all
    .filter((a) => ["video", "image", "audio"].includes(a.type))
    .map((a) => `<option value="${esc(a.id)}">${esc(a.type)} · ${esc(a.name)}</option>`)
    .join("");
  drawTracks();
  if (S.clip) {
    let c = S.clips.find((x) => x.id === S.clip);
    c ? drawInspector(c) : say("#inspector", "<p class='muted'>Seleziona una clip.</p>");
  }
}, "#tout");
function drawTracks() {
  let names = { video: "Video", voice: "Voce", music: "Musica", audio: "Effetti" },
    total = 0;
  let html = Object.entries(names)
    .map(([tr, label]) => {
      let cs = S.clips.filter((c) => c.track === tr);
      if (!cs.length && tr !== "video") return "";
      let x = 0;
      let blocks = cs
        .map((c, i) => {
          let d = c.duration_seconds,
            m = c.meta || {},
            t = tr === "video" && i > 0 && m.transition && m.transition !== "cut" ? m.transition_s || 0.5 : 0;
          if (tr !== "video") x = c.start_seconds || x;
          else x -= t;
          let left = x * PX,
            w = Math.max(24, d * PX);
          x += d;
          let bg = c.filmstrip_path ? `background-image:url('${file(c.filmstrip_path)}')` : "";
          return `<div class="clip ${tr} ${S.clip === c.id ? "sel" : ""}" style="left:${left}px;width:${w}px;${bg}" onclick="selectClip('${esc(c.id)}')" title="${esc(c.asset_name || "")}">
            ${t ? `<span class="tr">${esc(m.transition)}</span>` : ""}<span class="cn">${esc(c.asset_name || "clip")} · ${d.toFixed(1)} s</span></div>`;
        })
        .join("");
      if (tr === "video") total = x;
      return `<div class="track"><div class="tlabel">${esc(label)}</div><div class="tlane" style="width:${Math.max(600, (x + 2) * PX)}px">${blocks}</div></div>`;
    })
    .join("");
  q("#tracks").innerHTML = `<div class="tscroll"><div class="ruler">${Array.from({ length: Math.ceil(total) + 2 }, (_, i) => `<span style="left:${i * PX + 90}px">${i}s</span>`).join("")}</div>${html}</div>`;
  say("#tlen", `durata video ${fmt(total)} · ${S.clips.filter((c) => c.track === "video").length} clip`);
}
function selectClip(id) {
  S.clip = id;
  drawTracks();
  drawInspector(S.clips.find((c) => c.id === id));
}
function drawInspector(c) {
  let m = c.meta || {},
    vid = c.track === "video",
    trOpts = opts(G.transitions, m.transition || "cut");
  let pv = c.asset_type === "video" ? `<video src="${c.proxy_path ? file(c.proxy_path) : asset(c.asset_id)}" controls preload="metadata"></video>` : c.asset_type === "image" ? `<img src="${asset(c.asset_id)}" alt="" />` : c.asset_type === "audio" ? `<audio src="${asset(c.asset_id)}" controls></audio>` : "";
  q("#inspector").innerHTML = `<h2>${esc(c.asset_name || "Clip")}</h2>${pv}
    <div class="row">
      <label>Durata s <input id="idur" type="number" step="0.1" min="0.1" value="${esc(c.duration_seconds)}" /></label>
      ${vid ? `<label>Entrata s <input id="iin" type="number" step="0.1" min="0" value="${esc(m.trim_in ?? 0)}" /></label>` : `<label>Inizio s <input id="istart" type="number" step="0.1" min="0" value="${esc(c.start_seconds || 0)}" /></label>`}
      <label>Fade in <input id="ifi" type="number" step="0.1" min="0" value="${esc(m.fade_in ?? 0)}" /></label>
      <label>Fade out <input id="ifo" type="number" step="0.1" min="0" value="${esc(m.fade_out ?? 0)}" /></label>
    </div>
    ${vid ? `<div class="row"><label>Transizione in entrata <select id="itr">${trOpts}</select></label><label>Durata transizione <input id="its" type="number" step="0.1" min="0.05" max="3" value="${esc(m.transition_s ?? 0.5)}" /></label></div>` : `<label>Volume <input id="ivol" type="number" step="0.05" min="0" max="4" value="${esc(m.volume ?? 1)}" /></label>`}
    <div class="row"><button class="primary" onclick="saveClip()">APPLICA</button><button class="danger" onclick="removeClip()">RIMUOVI</button></div>
    ${vid ? `<div class="row"><label>Dividi al secondo <input id="isplit" type="number" step="0.1" min="0.1" value="${esc((c.duration_seconds / 2).toFixed(1))}" /></label><button onclick="splitClip()">DIVIDI</button>
      <button onclick="moveClip(-1)">◀ SPOSTA</button><button onclick="moveClip(1)">SPOSTA ▶</button></div>` : ""}
    <div id="iout" class="report"></div>`;
}
const num = (id) => (q(id) && q(id).value !== "" ? +q(id).value : null);
const saveClip = guard(async () => {
  let c = S.clips.find((x) => x.id === S.clip),
    body = { duration: num("#idur"), fade_in: num("#ifi"), fade_out: num("#ifo") };
  if (c.track === "video") Object.assign(body, { trim_in: num("#iin"), transition: q("#itr").value, transition_s: num("#its") });
  else Object.assign(body, { start: num("#istart"), volume: num("#ivol") });
  await api(P(`/timeline/clips/${S.clip}`), json("PUT", body));
  await loadTimeline();
}, "#iout");
const removeClip = guard(async () => {
  await api(P(`/timeline/clips/${S.clip}`), { method: "DELETE" });
  S.clip = null;
  say("#inspector", "<p class='muted'>Clip rimossa.</p>");
  await loadTimeline();
}, "#iout");
const splitClip = guard(async () => {
  await post(`/timeline/clips/${S.clip}/split?at=${num("#isplit")}`);
  await loadTimeline();
}, "#iout");
const moveClip = guard(async (d) => {
  let c = S.clips.find((x) => x.id === S.clip);
  await post(`/timeline/clips/${S.clip}/move?position=${Math.max(0, c.ordinal + d)}`);
  await loadTimeline();
}, "#iout");
const addAsset = guard(async () => {
  await post("/timeline/clips", { asset_id: q("#addasset").value, track: q("#addtrack").value });
  await loadTimeline();
}, "#tout");
const titleCard = guard(async () => {
  await post("/timeline/title-card", { text: q("#ttext").value, subtitle: q("#tsub").value, duration: +q("#tdur").value || 3 });
  await loadTimeline();
}, "#tout");
const roughCut = guard(async () => {
  busy("#tout", "Montaggio grezzo dalla shot list...");
  let r = await post("/timeline/rough-cut");
  say("#tout", `<p class="ok">Montaggio grezzo: ${esc(r.clips)} clip.</p>`);
  await loadTimeline();
}, "#tout");
const makeProxies = guard(async () => {
  busy("#tout", "Creazione proxy 360p e filmstrip...");
  let r = await post("/timeline/proxies");
  say("#tout", `<p class="ok">Proxy pronti: ${esc(r.proxies)}${r.failed.length ? ` · errori: ${esc(r.failed.length)}` : ""}</p>`);
  await loadTimeline();
}, "#tout");
const preview = guard(async () => {
  busy("#pvideo", "Render dell'anteprima a 360p...");
  let d = await post("/timeline/render?mode=preview");
  say("#pvideo", `<video src="${deliv(d)}" controls autoplay></video>`);
}, "#pvideo");

// ================================================================== consegna
const loadDeliver = guard(async () => {
  let ms = await api(P("/mix/sessions")).catch(() => []);
  q("#mixsession").innerHTML = `<option value="">Tracce audio della timeline</option>` + ms.map((m) => `<option value="${esc(m.id)}">${esc(m.name || m.id)}</option>`).join("");
  drawQC(await api(P("/video/qc")));
}, "#dout");
const renderMaster = guard(async () => {
  busy("#dout", "Render del master e controllo qualita...");
  let mix = q("#mixsession").value,
    d = await post(`/timeline/render?mode=final&preset=${encodeURIComponent(q("#preset").value)}${mix ? "&mix_session_id=" + encodeURIComponent(mix) : ""}`);
  say("#dout", `<p class="ok"><a href="${deliv(d)}" target="_blank">Scarica ${esc(d.title)}</a></p><video src="${deliv(d)}" controls></video>`);
  drawQC(await api(P("/video/qc")));
}, "#dout");
function drawQC(r) {
  if (!r) return say("#qc", "<p class='muted'>Nessun controllo ancora: fai il render del master.</p>");
  let d = r.details || {},
    st = r.status || d.status,
    ln = d.loudness || {},
    LAB = { passed: "superato", warning: "con avvisi", failed: "non superato" };
  let li = (arr, cls) => (arr || []).map((x) => `<li class="${cls}">${esc(x)}</li>`).join("");
  q("#qc").innerHTML = `<p><span class="pill ${st === "passed" ? "ok-pill" : st === "failed" ? "bad-pill" : "warn-pill"}">QC ${esc(LAB[st] || st)}</span>
      <span class="muted">${esc(d.preset || "")} · ${esc((r.created_at || "").slice(0, 16).replace("T", " "))}</span></p>
    <ul>${li(d.problems, "bad")}${li(d.warnings, "warn")}</ul>
    ${!(d.problems || []).length && !(d.warnings || []).length ? "<p class='ok'>Nessun problema: risoluzione, neri, fermi immagine, sincronia e loudness in regola.</p>" : ""}
    ${ln.integrated_lufs != null ? `<p class="muted">Loudness ${esc(ln.integrated_lufs)} LUFS · true peak ${esc(ln.true_peak_dbtp)} dBTP</p>` : ""}`;
}

init().catch((e) => showError(e.message));
