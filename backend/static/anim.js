// Animation Studio (P6): model sheet, stile e palette, background bible, scene a livelli con chiavi e lip sync,
// keyframe e in-betweening, animatic, render e QC.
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
const put = (u, body) => api(P(u), json("PUT", body));
const asset = (aid) => `/api/assets/${encodeURIComponent(aid)}/download`;
const deliv = (d) => `/api/deliverables/${encodeURIComponent(d.id)}/download`;
const say = (el, html) => q(el) && (q(el).innerHTML = html);
const busy = (el, m) => say(el, `<p class="muted">${esc(m)}</p>`);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el && q(el)) say(el, `<p class="bad">${esc(e.message)}</p>`);
    else showError(e.message);
  }
};
const STATUS = { draft: "bozza", running: "in corso", generated: "da approvare", approved: "approvato", stale: "da rigenerare", failed: "errore" };
const pill = (s) => `<span class="pill ${s === "approved" || s === "generated" ? "ok-pill" : s === "failed" ? "bad-pill" : s === "stale" ? "warn-pill" : ""}">${esc(STATUS[s] || s)}</span>`;
let C = null,
  S = { chars: [], char: null, style: null, bgs: [], shots: [], shot: null, layers: [], keyframes: [], layer: null, t: 0, audio: [], anchorFor: null };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?project=${encodeURIComponent(pid)}&tab=${t}`);
  ({ chars: loadChars, style: loadStyle, bgs: loadBgs, scenes: loadScenes, out: loadOut })[t]?.();
}

async function init() {
  let p = await api(`/api/projects/${pid}`);
  q("#ptitle").textContent = "Animation Studio · " + p.project.title;
  C = await api("/api/animation/catalog");
  tab(qs.get("tab") || "chars");
}

// ================================================================== personaggi
const loadChars = guard(async () => {
  S.chars = await api(P("/animation/characters"));
  q("#clist").innerHTML =
    S.chars
      .map((c) => `<div class="litem ${S.char === c.id ? "sel" : ""}" onclick="openChar('${esc(c.id)}')">
        <b>${esc(c.name)}</b> ${c.front_approved ? '<span class="pill ok-pill">vista frontale ok</span>' : ""}<br>
        <small class="muted">${esc(c.sheets.length)} disegni · ${esc((c.description || "").slice(0, 60))}</small></div>`)
      .join("") || "<p class='muted'>Nessun personaggio: aggiungili nella Story Bible del progetto.</p>";
  if (S.char) drawSheet();
}, "#csheet");
function openChar(id) {
  S.char = id;
  S.anchorFor = null;
  loadChars();
}
const GROUPS = [
  ["view", "Model sheet · viste", "views"],
  ["expression", "Espressioni", "expressions"],
  ["pose", "Pose", "poses"],
  ["mouth", "Bocche per il lip sync", "mouths"],
];
function drawSheet() {
  let c = S.chars.find((x) => x.id === S.char);
  if (!c) return;
  let by = {};
  c.sheets.forEach((s) => (by[s.kind + ":" + s.item] = s));
  q("#csheet").innerHTML =
    `<div class="ehead"><h2>${esc(c.name)}</h2><span class="grow"></span><button onclick="sheetPdf()">MODEL SHEET PDF</button></div>
     <p class="muted">${esc(c.description || "")}</p><div id="shout" class="report"></div>` +
    GROUPS.map(([kind, title, cat]) => {
      let items = Object.entries(C[cat]);
      return `<h3 class="ghead">${esc(title)} <button onclick="genSet('${kind}')">${kind === "mouth" ? "CREA LE BOCCHE" : "DISEGNA TUTTE"}</button></h3>
      <div class="sgrid ${kind}">${items
        .map(([item, label]) => {
          let s = by[kind + ":" + item];
          let img = s && s.cutout_asset_id ? `<img src="${asset(s.cutout_asset_id)}" alt="${esc(label)}" onclick="anchorClick(event,'${esc(s.id)}')" />` : `<div class="ph muted">da disegnare</div>`;
          let mouth = s && s.meta && s.meta.mouth && kind !== "mouth" ? `<span class="manchor" style="left:${s.meta.mouth.x * 100}%;top:${s.meta.mouth.y * 100}%;width:${s.meta.mouth.w * 100}%"></span>` : "";
          let adh = s && s.meta && s.meta.palette && s.meta.palette.score != null ? `<small class="muted">palette ${Math.round(s.meta.palette.score * 100)}%</small>` : "";
          return `<div class="scard ${s && S.anchorFor === s.id ? "anch" : ""}"><div class="checker">${img}${mouth}</div>
            <b>${esc(kind === "mouth" ? item + " · " + label : label)}</b> ${s ? pill(s.status) : ""} ${adh}
            <div class="row">
              <button onclick="genItem('${kind}','${item}')">${s && s.asset_id ? "RIDISEGNA" : "DISEGNA"}</button>
              ${s && s.status !== "running" && kind !== "mouth" ? `<button onclick="approve('${esc(s.id)}',${s.approved ? "false" : "true"})">${s.approved ? "REVOCA" : "APPROVA"}</button>` : ""}
              ${s && kind !== "mouth" && s.meta && s.meta.mouth !== undefined ? `<button title="Clicca poi sul disegno nel punto della bocca" onclick="S.anchorFor='${esc(s.id)}';drawSheet()">BOCCA</button>` : ""}
            </div></div>`;
        })
        .join("")}</div>`;
    }).join("");
}
const genItem = guard(async (kind, item) => {
  busy("#shout", "Disegno con SDXL + ControlNet OpenPose" + (kind === "view" && item === "front" ? "" : " + IP-Adapter") + "...");
  await post(`/animation/characters/${S.char}/${kind}/${item}`);
  await loadChars();
}, "#shout");
const genSet = guard(async (kind) => {
  busy("#shout", "Disegno della serie: qualche minuto...");
  let r = await post(`/animation/characters/${S.char}/generate`, { kind });
  await loadChars();
  say("#shout", r.errors.length ? `<p class="bad">${r.errors.map((e) => esc(e.item + ": " + e.error)).join("<br>")}</p>` : `<p class="ok">${esc(r.generated)} disegni pronti.</p>`);
}, "#shout");
const approve = guard(async (sid, ok) => {
  await post(`/animation/sheets/${sid}/approve?approved=${ok}`);
  await loadChars();
}, "#shout");
const anchorClick = guard(async (ev, sid) => {
  if (S.anchorFor !== sid) return;
  let r = ev.target.getBoundingClientRect(),
    c = S.chars.find((x) => x.id === S.char),
    s = c.sheets.find((x) => x.id === sid),
    w = (s.meta.mouth && s.meta.mouth.w) || 0.16;
  await put(`/animation/sheets/${sid}/mouth`, { x: (ev.clientX - r.left) / r.width, y: (ev.clientY - r.top) / r.height, w });
  S.anchorFor = null;
  await loadChars();
}, "#shout");
const sheetPdf = guard(async () => {
  let d = await post(`/animation/characters/${S.char}/sheet-pdf`);
  say("#shout", `<p class="ok"><a href="${deliv(d)}" target="_blank">Scarica ${esc(d.title)}</a></p>`);
}, "#shout");

// ================================================================== stile e palette
const loadStyle = guard(async () => {
  S.style = await api(P("/animation/style"));
  let st = S.style;
  q("#sprompt").value = st.style_prompt || "";
  q("#sneg").value = st.negative_prompt || "";
  q("#sseed").value = st.seed ?? "";
  q("#slock").checked = !!st.style_locked;
  q("#plock").checked = !!st.palette_locked;
  q("#sstrength").value = st.palette_strength;
  q("#sstrv").textContent = Math.round(st.palette_strength * 100) + "%";
  q("#sstrength").oninput = () => (q("#sstrv").textContent = Math.round(q("#sstrength").value * 100) + "%");
  drawPalette(st.palette);
  let chars = await api(P("/animation/characters")),
    src = chars.flatMap((c) => c.sheets.filter((s) => s.cutout_asset_id && s.kind !== "mouth").map((s) => [s.cutout_asset_id, c.name + " · " + s.kind + "/" + s.item]));
  q("#palsrc").innerHTML = src.map(([a, l]) => `<option value="${esc(a)}">${esc(l)}</option>`).join("") || "<option value=''>nessun disegno</option>";
}, "#stout");
function drawPalette(pal) {
  q("#palette").innerHTML = pal.map((c, i) => `<span class="sw"><input type="color" value="${esc(c)}" data-i="${i}" /><button title="Togli" onclick="delColor(${i})">✕</button></span>`).join("") || "<p class='muted'>Nessun colore.</p>";
}
const readPalette = () => [...document.querySelectorAll("#palette input[type=color]")].map((i) => i.value);
function addColor() {
  drawPalette([...readPalette(), "#888888"]);
}
function delColor(i) {
  let p = readPalette();
  p.splice(i, 1);
  drawPalette(p);
}
const paletteFrom = guard(async () => {
  if (!q("#palsrc").value) return;
  let r = await post(`/animation/palette-from/${q("#palsrc").value}?n=8`);
  drawPalette(r.map((c) => c.hex));
}, "#stout");
const saveStyle = guard(async () => {
  let body = {
    style_prompt: q("#sprompt").value,
    negative_prompt: q("#sneg").value,
    style_locked: q("#slock").checked,
    palette: readPalette(),
    palette_locked: q("#plock").checked,
    palette_strength: +q("#sstrength").value,
  };
  if (q("#sseed").value) body.seed = +q("#sseed").value;
  let r = await put("/animation/style", body);
  say("#stout", `<p class="ok">Salvato.${r.invalidated && r.invalidated.length ? ` ${esc(r.invalidated.length)} disegni e sfondi fatti con lo stile precedente sono ora da rigenerare.` : ""}</p>`);
  await loadStyle();
}, "#stout");

// ================================================================== sfondi
const loadBgs = guard(async () => {
  S.bgs = await api(P("/animation/backgrounds"));
  q("#bglist").innerHTML =
    S.bgs
      .map((b) => `<div class="card bgcard" id="bg-${esc(b.id)}">
      ${b.asset_id ? `<img src="${asset(b.asset_id)}" alt="${esc(b.name)}" />` : `<div class="ph muted">da generare</div>`}
      <div class="ehead"><b>${esc(b.name)}</b> ${pill(b.status)}
        ${b.meta && b.meta.palette && b.meta.palette.score != null ? `<small class="muted">palette ${Math.round(b.meta.palette.score * 100)}%</small>` : ""}</div>
      <div class="row"><input data-k="location" value="${esc(b.location)}" placeholder="Luogo" /><input data-k="time_of_day" value="${esc(b.time_of_day)}" placeholder="Momento (NOTTE...)" /></div>
      <textarea data-k="description" rows="2" placeholder="Descrizione">${esc(b.description)}</textarea>
      <input data-k="prompt" value="${esc(b.prompt)}" placeholder="Note visive in inglese (facoltative)" />
      <div class="row">
        <button onclick="bgSave('${esc(b.id)}')">SALVA</button>
        <button class="primary" onclick="bgGen('${esc(b.id)}')">${b.asset_id ? "RIGENERA" : "GENERA"}</button>
        ${b.asset_id ? `<button onclick="bgApprove('${esc(b.id)}',${b.approved ? "false" : "true"})">${b.approved ? "REVOCA" : "APPROVA"}</button>` : ""}
        <button class="danger" onclick="bgDel('${esc(b.id)}')">ELIMINA</button>
      </div><div class="report" id="bo-${esc(b.id)}"></div></div>`)
      .join("") || "<div class='card'><p class='muted'>Nessuno sfondo: ricavali dalla sceneggiatura o creane uno.</p></div>";
}, "#bgout");
const bgRead = (id) => Object.fromEntries([...q(`#bg-${CSS.escape(id)}`).querySelectorAll("[data-k]")].map((e) => [e.dataset.k, e.value]));
const bgSave = (id) => guard(async () => {
  let b = S.bgs.find((x) => x.id === id);
  await put(`/animation/backgrounds/${id}`, { ...bgRead(id), name: b.name });
  await loadBgs();
}, `#bo-${CSS.escape(id)}`)();
const bgGen = (id) => guard(async () => {
  busy(`#bo-${CSS.escape(id)}`, "Generazione dello sfondo con SDXL...");
  await post(`/animation/backgrounds/${id}/generate`);
  await loadBgs();
}, `#bo-${CSS.escape(id)}`)();
const bgApprove = guard(async (id, ok) => {
  await post(`/animation/backgrounds/${id}/approve?approved=${ok}`);
  await loadBgs();
}, "#bgout");
const bgDel = guard(async (id) => {
  if (!confirm("Eliminare lo sfondo?")) return;
  await api(P(`/animation/backgrounds/${id}`), { method: "DELETE" });
  await loadBgs();
}, "#bgout");
const bgFromStory = guard(async () => {
  let r = await post("/animation/backgrounds/from-story");
  say("#bgout", `<p class="ok">${esc(r.created)} ambienti aggiunti.</p>`);
  await loadBgs();
}, "#bgout");
const bgNew = guard(async () => {
  let name = prompt("Nome dello sfondo (es. CUCINA - NOTTE)");
  if (!name) return;
  await post("/animation/backgrounds", { name, location: name.split(" - ")[0], time_of_day: name.split(" - ")[1] || "" });
  await loadBgs();
}, "#bgout");
const bgBible = guard(async () => {
  let d = await post("/animation/background-bible");
  say("#bgout", `<p class="ok"><a href="${deliv(d)}" target="_blank">Scarica ${esc(d.title)}</a></p>`);
}, "#bgout");

// ================================================================== scene animate
const loadScenes = guard(async () => {
  [S.shots, S.chars, S.bgs, S.audio] = await Promise.all([api(P("/video/shots")), api(P("/animation/characters")), api(P("/animation/backgrounds")), api(P("/assets?type=audio"))]);
  q("#shlist").innerHTML =
    S.shots
      .map((s) => `<div class="litem ${S.shot === s.id ? "sel" : ""}" onclick="openShot('${esc(s.id)}')">
        <b>${esc(s.ordinal)}.</b> ${esc((s.description || s.prompt).slice(0, 50))}<br>
        <small class="muted">${esc(s.mode)} · ${esc((+s.duration_s).toFixed(1))} s</small> ${pill(s.status)}</div>`)
      .join("") || "<p class='muted'>Nessuna inquadratura.</p>";
  if (S.shot) await openShot(S.shot, true);
}, "#stage");
async function openShot(id, keep) {
  if (!keep) {
    S.shot = id;
    S.layer = null;
    S.t = 0;
    return loadScenes();
  }
  let r = await api(P(`/animation/shots/${id}/layers`));
  S.layers = r.layers;
  S.keyframes = r.keyframes;
  drawStage();
}
const shotNow = () => S.shots.find((s) => s.id === S.shot);
function previewUrl() {
  return P(`/animation/shots/${S.shot}/preview.png?t=${S.t.toFixed(2)}&width=960&_=${Date.now()}`);
}
function drawStage() {
  let s = shotNow(),
    dur = +s.duration_s || 3,
    charOpts = S.chars.filter((c) => c.sheets.some((x) => x.cutout_asset_id && x.kind !== "mouth")).map((c) => `<option value="${esc(c.id)}">${esc(c.name)}</option>`).join(""),
    bgOpts = S.bgs.filter((b) => b.asset_id).map((b) => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join("");
  q("#stage").innerHTML = `
    <div class="card">
      <div class="ehead"><h2>Inquadratura ${esc(s.ordinal)}</h2> ${pill(s.status)} <span class="muted">${esc(s.description || s.prompt)}</span></div>
      ${s.dialogue ? `<p class="dlg">“${esc(s.dialogue)}”</p>` : ""}
      <div class="viewer">${S.layers.length ? `<img id="pv" src="${previewUrl()}" alt="anteprima" />` : `<div class="ph muted">Nessun livello: usa COMPONI AUTOMATICAMENTE o aggiungi sfondo e personaggi.</div>`}</div>
      <div class="row"><label>Tempo <input id="tt" type="range" min="0" max="${dur}" step="0.04" value="${S.t}" oninput="scrub(this.value)" /></label><span id="ttv" class="mono">${S.t.toFixed(2)} / ${dur.toFixed(2)} s</span></div>
      <div class="row">
        <button onclick="autoLayout()">COMPONI AUTOMATICAMENTE</button>
        <select id="addbg">${bgOpts || "<option value=''>nessuno sfondo</option>"}</select><button onclick="addLayer('background')">+ SFONDO</button>
        <select id="addch">${charOpts || "<option value=''>nessun personaggio disegnato</option>"}</select><button onclick="addLayer('character')">+ PERSONAGGIO</button>
        <button onclick="addLayer('text')">+ TESTO</button>
      </div>
      <div id="sgout" class="report"></div>
    </div>
    <div class="grid">
      <div class="card"><h2>Livelli</h2><div id="llist"></div></div>
      <div class="card" id="linsp"><p class="muted">Seleziona un livello per posizione, animazione e lip sync.</p></div>
    </div>
    <div class="card">
      <h2>Keyframe e movimento</h2>
      <div class="kgrid">${["start", "end"].map((p) => { let k = S.keyframes.find((x) => x.position === p); return `<div><b>${p === "start" ? "Inizio" : "Fine"}</b>${k && k.asset_id ? `<img src="${asset(k.asset_id)}" alt="keyframe ${p}" />` : `<div class="ph muted">—</div>`}<button onclick="keyframe('${p}')">KEYFRAME ${p === "start" ? "INIZIALE" : "FINALE"}</button></div>`; }).join("")}
        <div><b>Ripresa</b>${s.asset_id && s.status === "generated" ? `<video src="${asset(s.asset_id)}" controls preload="metadata"></video>` : `<div class="ph muted">non ancora renderizzata</div>`}</div>
      </div>
      <div class="row">
        <button class="primary" onclick="renderShot()">RENDER ANIMAZIONE A LIVELLI</button>
        <button onclick="inbetween()">IN-BETWEENING AI TRA I KEYFRAME</button>
        <button onclick="i2v()">IMMAGINE → VIDEO DAL KEYFRAME</button>
      </div>
      <p class="muted small">A livelli: deterministico, con lip sync e palette fedele. In-betweening (Wan 2.1 VACE) e immagine → video (Wan 2.2) aggiungono movimento generato.</p>
      <div id="mout" class="report"></div>
    </div>`;
  drawLayers();
  if (S.layer) drawInspector();
}
let scrubT = 0;
function scrub(v) {
  S.t = +v;
  q("#ttv").textContent = `${S.t.toFixed(2)} / ${(+shotNow().duration_s).toFixed(2)} s`;
  clearTimeout(scrubT);
  scrubT = setTimeout(() => q("#pv") && (q("#pv").src = previewUrl()), 120);
}
function drawLayers() {
  q("#llist").innerHTML =
    [...S.layers]
      .reverse()
      .map((l) => `<div class="litem ${S.layer === l.id ? "sel" : ""}" onclick="S.layer='${esc(l.id)}';drawLayers();drawInspector()">
        <b>${esc(l.name)}</b> <small class="muted">${esc(l.type)}${l.keys.length ? ` · ${l.keys.length} chiavi` : ""}${l.lipsync && l.lipsync.cues ? " · lip sync" : ""}</small>
        <span class="lbtn"><button title="Su" onclick="event.stopPropagation();moveLayer('${esc(l.id)}',1)">▲</button><button title="Giu" onclick="event.stopPropagation();moveLayer('${esc(l.id)}',-1)">▼</button></span></div>`)
      .join("") || "<p class='muted'>Nessun livello.</p>";
}
const num = (id, d = 0) => (q(id) && q(id).value !== "" ? +q(id).value : d);
function drawInspector() {
  let l = S.layers.find((x) => x.id === S.layer);
  if (!l) return say("#linsp", "<p class='muted'>Seleziona un livello.</p>");
  let p = l.params,
    c = l.character_id && S.chars.find((x) => x.id === l.character_id),
    drawings = c ? c.sheets.filter((s) => s.cutout_asset_id && s.kind !== "mouth") : [],
    ls = l.lipsync || {};
  q("#linsp").innerHTML = `<h2>${esc(l.name)}</h2>
    ${l.type === "text" ? `<label>Testo <input id="ltext" value="${esc(p.text || "")}" /></label>` : ""}
    ${drawings.length ? `<label>Disegno <select id="lasset">${drawings.map((s) => `<option value="${esc(s.cutout_asset_id)}" ${s.cutout_asset_id === l.asset_id ? "selected" : ""}>${esc(s.kind)} · ${esc(s.item)}</option>`).join("")}</select></label>` : ""}
    <div class="row">
      <label>X <input id="lx" type="number" step="0.01" value="${esc(p.x)}" /></label><label>Y <input id="ly" type="number" step="0.01" value="${esc(p.y)}" /></label>
      <label>Scala <input id="ls" type="number" step="0.01" value="${esc(p.scale)}" /></label><label>Rotazione <input id="lr" type="number" step="1" value="${esc(p.rotation || 0)}" /></label>
      <label>Opacita <input id="lo" type="number" step="0.05" min="0" max="1" value="${esc(p.opacity ?? 1)}" /></label>
      ${l.type !== "background" ? `<label class="chk"><input type="checkbox" id="lf" ${p.flip ? "checked" : ""} /> Specchia</label>` : ""}
    </div>
    <p class="muted small">${l.type === "background" ? "Sfondo: scala > 1 = zoom; X/Y spostano l'inquadratura sull'immagine (panoramica)." : "X/Y = posizione nel fotogramma (0-1); per i personaggi Y e la linea dei piedi; scala = altezza rispetto al fotogramma."}</p>
    <div class="row"><button onclick="saveLayer()">APPLICA</button><button onclick="addKey()">+ CHIAVE A ${S.t.toFixed(2)} s</button><button class="danger" onclick="delLayer()">ELIMINA</button></div>
    <table class="t keys"><tr><th>t</th><th>x</th><th>y</th><th>scala</th><th>rot.</th><th>opac.</th><th>disegno</th><th>curva</th><th></th></tr>
      ${l.keys.map((k, i) => `<tr><td>${esc(k.t)}</td><td>${esc(k.x ?? "")}</td><td>${esc(k.y ?? "")}</td><td>${esc(k.scale ?? "")}</td><td>${esc(k.rotation ?? "")}</td><td>${esc(k.opacity ?? "")}</td><td>${k.asset_id ? "cambio" : ""}</td><td>${esc(k.ease || "linear")}</td><td><button onclick="delKey(${i})">✕</button></td></tr>`).join("") || "<tr><td colspan='9' class='muted'>Nessuna chiave: il livello resta fermo.</td></tr>"}
    </table>
    <label>Curva della prossima chiave <select id="lease"><option value="linear">lineare</option><option value="ease">morbida</option><option value="hold">a scatto</option></select></label>
    ${l.type === "character" ? `<h3>Lip sync</h3>
      ${ls.cues ? `<p class="ok">${esc(ls.cues.length)} forme di bocca · motore ${esc(ls.engine)} · ${esc(ls.duration)} s dalla posizione ${esc(ls.offset)} s</p>` : ""}
      <div class="row">
        <select id="laudio">${S.audio.map((a) => `<option value="${esc(a.id)}" ${a.id === ls.audio_asset_id ? "selected" : ""}>${esc(a.name)}</option>`).join("") || "<option value=''>nessun audio nel progetto</option>"}</select>
        <label>Da s <input id="loff" type="number" step="0.05" min="0" value="${esc(ls.offset ?? 0)}" /></label>
        <select id="leng"><option value="auto">automatico</option><option value="rhubarb">Rhubarb</option><option value="energy">energia della voce</option></select>
      </div>
      <input id="ldlg" placeholder="Testo della battuta (aiuta Rhubarb)" value="${esc(shotNow().dialogue || "")}" />
      <div class="row"><button class="primary" onclick="lipsync()">SINCRONIZZA LA BOCCA</button>${ls.cues ? `<button onclick="clearLip()">TOGLI</button>` : ""}</div>` : ""}
    <div id="lout" class="report"></div>`;
}
function readLayer() {
  let params = { x: num("#lx"), y: num("#ly"), scale: num("#ls", 1), rotation: num("#lr"), opacity: num("#lo", 1) };
  if (q("#lf")) params.flip = q("#lf").checked;
  if (q("#ltext")) params.text = q("#ltext").value;
  let body = { params };
  if (q("#lasset")) body.asset_id = q("#lasset").value;
  return body;
}
async function refreshShot() {
  S.shots = await api(P("/video/shots"));
  await openShot(S.shot, true);
}
const saveLayer = guard(async () => {
  await put(`/animation/layers/${S.layer}`, readLayer());
  await refreshShot();
}, "#lout");
const addKey = guard(async () => {
  let l = S.layers.find((x) => x.id === S.layer),
    b = readLayer(),
    k = { t: +S.t.toFixed(2), ...b.params, ease: q("#lease").value };
  delete k.flip;
  delete k.text;
  if (b.asset_id && b.asset_id !== l.asset_id) k.asset_id = b.asset_id;
  let keys = l.keys.filter((x) => Math.abs(x.t - k.t) > 0.001).concat([k]);
  await put(`/animation/layers/${S.layer}`, { keys });
  await refreshShot();
}, "#lout");
const delKey = guard(async (i) => {
  let l = S.layers.find((x) => x.id === S.layer),
    keys = l.keys.slice();
  keys.splice(i, 1);
  await put(`/animation/layers/${S.layer}`, { keys });
  await refreshShot();
}, "#lout");
const delLayer = guard(async () => {
  await api(P(`/animation/layers/${S.layer}`), { method: "DELETE" });
  S.layer = null;
  await refreshShot();
}, "#lout");
const moveLayer = guard(async (id, d) => {
  let ids = S.layers.map((l) => l.id),
    i = ids.indexOf(id),
    j = i + d;
  if (j < 0 || j >= ids.length) return;
  [ids[i], ids[j]] = [ids[j], ids[i]];
  await post(`/animation/shots/${S.shot}/layers/reorder`, { ids });
  await refreshShot();
}, "#sgout");
const addLayer = guard(async (type) => {
  let body = { type };
  if (type === "background") body.background_id = q("#addbg").value;
  if (type === "character") body.character_id = q("#addch").value;
  if (type === "text") body.params = { text: "Testo" };
  let l = await post(`/animation/shots/${S.shot}/layers`, body);
  S.layer = l.id;
  await refreshShot();
}, "#sgout");
const autoLayout = guard(async () => {
  let replace = S.layers.length ? confirm("Sostituire i livelli esistenti?") : false;
  if (S.layers.length && !replace) return;
  await post(`/animation/shots/${S.shot}/auto-layout?replace=${replace}`);
  await refreshShot();
}, "#sgout");
const lipsync = guard(async () => {
  busy("#lout", "Analisi della voce e forme di bocca...");
  await post(`/animation/layers/${S.layer}/lipsync`, { audio_asset_id: q("#laudio").value, offset: num("#loff"), engine: q("#leng").value, dialog: q("#ldlg").value || null });
  await refreshShot();
}, "#lout");
const clearLip = guard(async () => {
  await api(P(`/animation/layers/${S.layer}/lipsync`), { method: "DELETE" });
  await refreshShot();
}, "#lout");
const keyframe = guard(async (pos) => {
  await post(`/animation/shots/${S.shot}/keyframe?position=${pos}`);
  await refreshShot();
}, "#mout");
const renderShot = guard(async () => {
  busy("#mout", "Render dei fotogrammi e codifica...");
  await put(`/video/shots/${S.shot}`, { mode: "anim" });
  await post(`/animation/shots/${S.shot}/render`);
  await refreshShot();
}, "#mout");
const inbetween = guard(async () => {
  busy("#mout", "In-betweening con Wan 2.1 VACE: alcuni minuti...");
  await post(`/animation/shots/${S.shot}/inbetween`);
  await refreshShot();
}, "#mout");
const i2v = guard(async () => {
  let k = S.keyframes.find((x) => x.position === "start");
  if (!k) throw Error("Crea prima il keyframe iniziale");
  busy("#mout", "Immagine → video con Wan 2.2: alcuni minuti...");
  await put(`/video/shots/${S.shot}`, { mode: "i2v", keyframe_asset_id: k.asset_id });
  await post(`/video/shots/${S.shot}/generate`);
  await refreshShot();
}, "#mout");

// ================================================================== animatic, render, QC
const loadOut = guard(async () => {
  let o = await api(P("/animation"));
  let rows = [
    ["Stile bloccato", o.style_locked ? "sì" : "no"],
    ["Palette bloccata", o.palette_locked ? "sì" : "no"],
    ["Personaggi con vista frontale approvata", `${o.characters_with_front} / ${o.characters}`],
    ["Disegni del model sheet", o.sheet_items],
    ["Sfondi approvati", `${o.backgrounds_approved} / ${o.backgrounds}`],
    ["Inquadrature composte", `${o.shots_composed} / ${o.shots}`],
    ["Inquadrature renderizzate", `${o.shots_rendered} / ${o.shots}`],
    ["Livelli con lip sync", o.lipsync_layers],
    ["Animatic", o.animatic ? "creato" : "da creare"],
  ];
  q("#ov").innerHTML = `<table class="t">${rows.map(([a, b]) => `<tr><td>${esc(a)}</td><td><b>${esc(b)}</b></td></tr>`).join("")}</table>`;
}, "#rout");
const makeAnimatic = guard(async () => {
  busy("#aout", "Composizione dell'animatic...");
  let d = await post(`/animation/animatic?fps=${q("#afps").value}&audio=${q("#aaudio").checked}`),
    m = JSON.parse(d.metadata_json || "{}");
  say("#aout", `<p class="ok"><a href="${deliv(d)}" target="_blank">Scarica l'animatic</a> · ${esc(m.shots)} inquadrature · ${esc(m.duration_s)} s</p><video src="${deliv(d)}" controls></video>`);
  loadOut();
}, "#aout");
const renderAll = guard(async () => {
  busy("#rout", "Render delle inquadrature da fare...");
  let r = await post("/video/generate-all");
  say("#rout", `<p class="ok">Renderizzate: ${esc(r.generated)}${r.errors.length ? ` · errori: ${r.errors.map((e) => esc(e.shot + ": " + e.error)).join("; ")}` : ""}</p>`);
  loadOut();
}, "#rout");
const runQC = guard(async () => {
  let r = await post("/quality"),
    checks = r.checks.filter((c) => c.type.startsWith("anim_") || c.type.startsWith("video_"));
  const L = { anim_model_sheets: "Model sheet", anim_style_lock: "Stile e palette bloccati", anim_palette: "Aderenza alla palette", anim_backgrounds: "Sfondi approvati", anim_lipsync: "Lip sync delle battute", anim_animatic: "Animatic", video_shots: "Riprese", video_master_qc: "QC del master video", video_shots_pending: "Inquadrature da generare" };
  q("#qc").innerHTML = `<table class="t">${checks.map((c) => `<tr><td>${esc(L[c.type] || c.type)}</td><td>${pill(c.status === "passed" ? "approved" : c.status === "failed" ? "failed" : "stale").replace(/approvato|da rigenerare|errore/, c.status === "passed" ? "ok" : c.status === "failed" ? "bloccante" : "da vedere")}</td><td><small class="muted">${fmtDetails(c.details)}</small></td></tr>`).join("")}</table>`;
}, "#qc");

function fmtDetails(d) {
  return Object.entries(d || {})
    .map(([k, v]) => `${esc(k.replace(/_/g, " "))}: <b>${esc(Array.isArray(v) ? (v.length ? v.map((x) => (typeof x === "object" ? Object.values(x).join(" ") : x)).join(", ") : "nessuno") : typeof v === "boolean" ? (v ? "sì" : "no") : v)}</b>`)
    .join(" · ");
}

init().catch((e) => showError(e.message));
