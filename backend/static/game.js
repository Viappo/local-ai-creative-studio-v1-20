// Game Studio (P7): GDD, NPC/oggetti/nemici, ritratti, dialoghi ramificati, missioni, editor di livelli, build e QA.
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
const opt = (list, cur, empty) => (empty !== undefined ? `<option value="">${esc(empty)}</option>` : "") + list.map(([v, l]) => `<option value="${esc(v)}" ${v === cur ? "selected" : ""}>${esc(l)}</option>`).join("");
const ST = { passed: ["ok-pill", "ok"], warning: ["warn-pill", "da vedere"], failed: ["bad-pill", "bloccante"] };
const pill = (s) => `<span class="pill ${(ST[s] || ["", s])[0]}">${esc((ST[s] || ["", s])[1])}</span>`;
const FAM = { topdown_rpg: "topdown", adventure: "topdown", platformer: "platformer", puzzle: "puzzle", point_click: "point_click", visual_novel: "point_click" };
let C = null,
  S = { gdd: null, npc: [], item: [], enemy: [], quest: [], dialogue: [], level: [], chars: [], dsel: null, qsel: null, lsel: null, tool: "#", ref: "" };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?project=${encodeURIComponent(pid)}&tab=${t}`);
  ({ gdd: loadGdd, world: loadWorld, dlg: loadDlg, quests: loadQuests, levels: loadLevels, build: loadBuild })[t]?.();
}
async function init() {
  let p = await api(`/api/projects/${pid}`);
  q("#ptitle").textContent = "Game Studio · " + p.project.title;
  C = await api("/api/game/catalog");
  let tpls = Object.entries(C.templates).map(([k, v]) => [k, v.label]);
  ["#gtpl", "#btpl"].forEach((s) => (q(s).innerHTML = opt(tpls)));
  q("#lgtpl").innerHTML = opt(tpls.filter(([k]) => k !== "visual_novel"));
  tab(qs.get("tab") || "gdd");
}
async function loadAll(...kinds) {
  let r = await Promise.all(kinds.map((k) => api(P(`/game/${k}`))));
  kinds.forEach((k, i) => (S[k] = r[i]));
}
const nameOf = (kind, id) => (S[kind].find((x) => x.id === id) || {}).name || (id ? "?" : "—");

// ================================================================== GDD
const GF = ["title", "genre", "pitch", "core_loop", "controls", "art_style", "audience", "scope", "win_condition", "lose_condition", "notes"];
const loadGdd = guard(async () => {
  let g = (S.gdd = await api(P("/game/design")));
  q("#gtpl").value = g.template;
  GF.forEach((f) => (q("#g_" + f).value = g[f] || ""));
  q("#g_pillars").value = (g.pillars || []).join("\n");
  say("#gver", `versione ${g.version}`);
}, "#gout");
const saveGdd = guard(async () => {
  let b = { template: q("#gtpl").value, pillars: q("#g_pillars").value.split("\n").map((s) => s.trim()).filter(Boolean) };
  GF.forEach((f) => (b[f] = q("#g_" + f).value));
  await put("/game/design", b);
  say("#gout", "<p class='ok'>Salvato.</p>");
  await loadGdd();
}, "#gout");
const gddFromStory = guard(async () => {
  busy("#gout", "L'LLM locale scrive il GDD dalla storia...");
  await post(`/game/design/from-story?template=${q("#gtpl").value}`);
  say("#gout", "<p class='ok'>GDD proposto: rivedilo e salvalo.</p>");
  await loadGdd();
}, "#gout");
const contentFromStory = guard(async () => {
  busy("#gout", "Proposta di oggetti, nemici e missioni...");
  let r = await post("/game/content/from-story");
  say("#gout", `<p class="ok">Creati: ${esc(r.items)} oggetti, ${esc(r.enemies)} nemici, ${esc(r.quests)} missioni.</p>`);
}, "#gout");

// ================================================================== mondo
const loadWorld = guard(async () => {
  let r = await Promise.all([loadAll("npc", "item", "enemy", "dialogue"), api(P("/story-bible")), api(P("/game/portraits"))]);
  S.chars = r[1].characters;
  let portraits = r[2];
  let dl = S.dialogue.map((d) => [d.id, d.name]);
  q("#npcs").innerHTML = table(S.npc, ["Nome", "Personaggio", "Dialogo", "Comportamento", "Battuta", "Colore", ""], (n) => `
    <td><input data-f="name" value="${esc(n.name)}" /></td>
    <td><select data-f="character_id">${opt(S.chars.map((c) => [c.id, c.name]), n.character_id, "—")}</select></td>
    <td><select data-f="dialogue">${opt(dl, n.dialogue, "—")}</select></td>
    <td><select data-f="behaviour">${opt(C.behaviours.map((b) => [b, b]), n.behaviour)}</select></td>
    <td><input data-f="line" value="${esc(n.line || "")}" placeholder="frase senza dialogo" /></td>
    <td><input data-f="color" type="color" value="${esc(n.color || "#4f8cff")}" /></td>`, "npc");
  q("#items").innerHTML = table(S.item, ["Icona", "Nome", "Tipo", "Descrizione", "Valore", "Effetto PV", ""], (it) => `
    <td>${it.icon_asset_id ? `<img class="ico" src="${asset(it.icon_asset_id)}" alt="" />` : `<button onclick="genIcon('${esc(it.id)}')">GENERA</button>`}</td>
    <td><input data-f="name" value="${esc(it.name)}" /></td>
    <td><select data-f="type">${opt(C.item_types.map((t) => [t, t]), it.type)}</select></td>
    <td><input data-f="description" value="${esc(it.description || "")}" /></td>
    <td><input data-f="value" type="number" value="${esc(it.value || 0)}" /></td>
    <td><input data-f="effect.hp" type="number" value="${esc((it.effect || {}).hp || 0)}" /></td>`, "item");
  let items = S.item.map((i) => [i.id, i.name]);
  q("#enemies").innerHTML = table(S.enemy, ["Nome", "PV", "Danno", "Velocita", "Comportamento", "XP", "Bottino", ""], (en) => `
    <td><input data-f="name" value="${esc(en.name)}" /></td>
    <td><input data-f="hp" type="number" min="1" value="${esc(en.hp)}" /></td>
    <td><input data-f="damage" type="number" min="0" value="${esc(en.damage)}" /></td>
    <td><input data-f="speed" type="number" min="0" value="${esc(en.speed)}" /></td>
    <td><select data-f="behaviour">${opt(C.behaviours.map((b) => [b, b]), en.behaviour)}</select></td>
    <td><input data-f="xp" type="number" min="0" value="${esc(en.xp)}" /></td>
    <td><select data-f="loot">${opt(items, (en.loot[0] || {}).item, "—")}</select></td>`, "enemy");
  let ex = Object.entries(C.expressions);
  q("#portraits").innerHTML = S.chars.length
    ? `<div class="pgrid">${S.chars.map((c) => `<div class="pcard"><b>${esc(c.name)}</b><div class="prow">${portraits.filter((p) => p.character_id === c.id).map((p) => `<figure>${p.asset_id ? `<img src="${asset(p.asset_id)}" alt="" />` : `<div class="ph muted">${esc(p.status)}</div>`}<figcaption>${esc(C.expressions[p.expression] || p.expression)}${p.status === "stale" ? " · da rifare" : ""}</figcaption></figure>`).join("") || "<span class='muted'>nessun ritratto</span>"}</div>
      <div class="row"><select id="pex-${esc(c.id)}">${opt(ex)}</select><button onclick="genPortrait('${esc(c.id)}')">GENERA RITRATTO</button></div></div>`).join("")}</div>`
    : "<p class='muted'>Nessun personaggio nella Story Bible.</p>";
}, "#wout");
function table(rows, heads, cells, kind) {
  return `<table class="t et"><tr>${heads.map((h) => `<th>${esc(h)}</th>`).join("")}</tr>${rows.map((r) => `<tr id="row-${esc(r.id)}">${cells(r)}<td class="act"><button onclick="saveRow('${kind}','${esc(r.id)}')">SALVA</button><button class="danger" onclick="delEnt('${kind}','${esc(r.id)}')">✕</button></td></tr>`).join("") || `<tr><td colspan="${heads.length}" class="muted">Nessun elemento.</td></tr>`}</table>`;
}
function readRow(kind, id) {
  let cur = S[kind].find((x) => x.id === id),
    b = { ...cur };
  q(`#row-${CSS.escape(id)}`).querySelectorAll("[data-f]").forEach((el) => {
    let f = el.dataset.f,
      v = el.type === "number" ? +el.value : el.value;
    if (f === "effect.hp") b.effect = { hp: v };
    else if (f === "loot") b.loot = v ? [{ item: v, chance: 1 }] : [];
    else b[f] = v;
  });
  return b;
}
const saveRow = guard(async (kind, id) => {
  await put(`/game/${kind}/${id}`, readRow(kind, id));
  say("#wout", "<p class='ok'>Salvato.</p>");
  await loadWorld();
}, "#wout");
const delEnt = guard(async (kind, id) => {
  if (!confirm("Eliminare?")) return;
  await api(P(`/game/${kind}/${id}`), { method: "DELETE" });
  await ({ npc: loadWorld, item: loadWorld, enemy: loadWorld, dialogue: loadDlg, quest: loadQuests, level: loadLevels }[kind])();
}, "#wout");
const newEnt = guard(async (kind) => {
  let name = prompt("Nome");
  if (!name) return;
  await post(`/game/${kind}`, { name });
  await loadWorld();
}, "#wout");
const npcsFromChars = guard(async () => {
  let r = await post("/game/npcs/from-characters");
  say("#wout", `<p class="ok">${esc(r.created)} NPC creati dai personaggi.</p>`);
  await loadWorld();
}, "#wout");
const genIcon = guard(async (id) => {
  busy("#wout", "Disegno dell'icona...");
  await post(`/game/items/${id}/icon`);
  say("#wout", "");
  await loadWorld();
}, "#wout");
const genPortrait = guard(async (cid) => {
  busy("#wout", "Disegno del ritratto (identita del personaggio, fondo trasparente)...");
  await post(`/game/portraits/${cid}?expression=${q("#pex-" + CSS.escape(cid)).value}`);
  say("#wout", "");
  await loadWorld();
}, "#wout");

// ================================================================== dialoghi
const loadDlg = guard(async () => {
  await loadAll("dialogue", "npc", "item", "quest");
  q("#dgnpc").innerHTML = opt(S.npc.map((n) => [n.id, n.name]));
  q("#dlist").innerHTML = S.dialogue.map((d) => `<div class="litem ${S.dsel && S.dsel.id === d.id ? "sel" : ""}" onclick="openDlg('${esc(d.id)}')"><b>${esc(d.name)}</b><br><small class="muted">${Object.keys(d.nodes).length} battute</small></div>`).join("") || "<p class='muted'>Nessun dialogo.</p>";
  if (S.dsel) openDlg(S.dsel.id);
}, "#deditor");
function openDlg(id) {
  S.dsel = JSON.parse(JSON.stringify(S.dialogue.find((d) => d.id === id)));
  drawDlg();
}
function drawDlg() {
  let d = S.dsel,
    ids = Object.keys(d.nodes),
    io = ids.map((i) => [i, i]),
    acts = C.actions.map((a) => [a, a]);
  q("#deditor").innerHTML = `<div class="ehead"><input id="dname" value="${esc(d.name)}" /><label>Inizio <select id="dstart">${opt(io, d.start)}</select></label><span class="grow"></span>
    <button class="primary" onclick="saveDlg()">SALVA</button><button class="danger" onclick="delEnt('dialogue','${esc(d.id)}')">ELIMINA</button></div>
    <div id="dgraph"></div>
    ${ids.map((nid) => { let n = d.nodes[nid]; return `<div class="dnode" data-n="${esc(nid)}">
      <div class="row"><b class="nid">${esc(nid)}</b><input data-k="speaker" value="${esc(n.speaker)}" placeholder="Chi parla" /><select data-k="expression">${opt(Object.entries(C.expressions), n.expression)}</select><label>Poi <select data-k="next">${opt(io, n.next, "— fine —")}</select></label><button class="danger" onclick="delNode('${esc(nid)}')">✕</button></div>
      <textarea data-k="text" rows="2">${esc(n.text)}</textarea>
      <div class="choices">${n.choices.map((c, i) => `<div class="row ch"><span class="muted">scelta</span><input data-c="${i}" data-ck="text" value="${esc(c.text)}" /><select data-c="${i}" data-ck="target">${opt(io, c.target, "— fine —")}</select><select data-c="${i}" data-ck="require_item">${opt(S.item.map((x) => [x.id, x.name]), c.require_item, "nessun requisito")}</select><button onclick="delChoice('${esc(nid)}',${i})">✕</button></div>`).join("")}
        <button onclick="addChoice('${esc(nid)}')">+ SCELTA</button></div>
      <div class="acts">${(n.actions || []).map((a, i) => `<div class="row ch"><span class="muted">azione</span><select data-a="${i}" data-ak="type">${opt(acts, a.type)}</select>
        <input data-a="${i}" data-ak="flag" value="${esc(a.flag || "")}" placeholder="flag" />
        <select data-a="${i}" data-ak="item">${opt(S.item.map((x) => [x.id, x.name]), a.item, "oggetto")}</select>
        <select data-a="${i}" data-ak="quest">${opt(S.quest.map((x) => [x.id, x.name]), a.quest, "missione")}</select><button onclick="delAct('${esc(nid)}',${i})">✕</button></div>`).join("")}
        <button onclick="addAct('${esc(nid)}')">+ AZIONE</button></div></div>`; }).join("")}
    <button onclick="addNode()">+ BATTUTA</button><div id="dout" class="report"></div>`;
  drawGraph();
}
function readDlg() {
  let d = S.dsel;
  d.name = q("#dname").value;
  d.start = q("#dstart").value;
  document.querySelectorAll(".dnode").forEach((el) => {
    let n = d.nodes[el.dataset.n];
    el.querySelectorAll("[data-k]").forEach((x) => (n[x.dataset.k] = x.value));
    el.querySelectorAll("[data-c]").forEach((x) => (n.choices[+x.dataset.c][x.dataset.ck] = x.value));
    el.querySelectorAll("[data-a]").forEach((x) => (n.actions[+x.dataset.a][x.dataset.ak] = x.value));
  });
}
function addNode() {
  readDlg();
  let i = Object.keys(S.dsel.nodes).length + 1;
  while (S.dsel.nodes["n" + i]) i++;
  S.dsel.nodes["n" + i] = { speaker: "", text: "", expression: "neutral", next: "", choices: [], actions: [] };
  drawDlg();
}
function delNode(nid) {
  readDlg();
  delete S.dsel.nodes[nid];
  drawDlg();
}
function addChoice(nid) {
  readDlg();
  S.dsel.nodes[nid].choices.push({ text: "...", target: "" });
  drawDlg();
}
function delChoice(nid, i) {
  readDlg();
  S.dsel.nodes[nid].choices.splice(i, 1);
  drawDlg();
}
function addAct(nid) {
  readDlg();
  (S.dsel.nodes[nid].actions = S.dsel.nodes[nid].actions || []).push({ type: "set_flag", flag: "" });
  drawDlg();
}
function delAct(nid, i) {
  readDlg();
  S.dsel.nodes[nid].actions.splice(i, 1);
  drawDlg();
}
function drawGraph() {
  let d = S.dsel,
    ids = Object.keys(d.nodes),
    depth = { [d.start]: 0 },
    order = [d.start];
  for (let i = 0; i < order.length; i++) {
    let n = d.nodes[order[i]];
    if (!n) continue;
    [...n.choices.map((c) => c.target), n.next].filter((t) => t && d.nodes[t] && !(t in depth)).forEach((t) => {
      depth[t] = depth[order[i]] + 1;
      order.push(t);
    });
  }
  ids.filter((i) => !(i in depth)).forEach((i) => (depth[i] = -1));
  let cols = {};
  ids.forEach((i) => (cols[depth[i]] = cols[depth[i]] || []).push(i));
  let pos = {};
  Object.entries(cols).forEach(([dd, list]) => list.forEach((i, k) => (pos[i] = [dd < 0 ? 40 : 60 + dd * 150, 30 + k * 50])));
  let H = Math.max(...Object.values(cols).map((l) => l.length)) * 50 + 20,
    edges = [];
  ids.forEach((i) => {
    let n = d.nodes[i];
    n.choices.forEach((c) => c.target && pos[c.target] && edges.push([i, c.target, true]));
    if (n.next && pos[n.next]) edges.push([i, n.next, false]);
  });
  q("#dgraph").innerHTML = `<svg viewBox="0 0 ${Math.max(600, (Math.max(...Object.values(depth)) + 1) * 150 + 120)} ${H}" class="graph" role="img" aria-label="Grafo del dialogo">
    ${edges.map(([a, b, ch]) => `<line x1="${pos[a][0] + 40}" y1="${pos[a][1]}" x2="${pos[b][0] - 40}" y2="${pos[b][1]}" stroke="${ch ? "#38d9ff" : "#7d8fa6"}" stroke-width="2" />`).join("")}
    ${ids.map((i) => `<g><rect x="${pos[i][0] - 40}" y="${pos[i][1] - 15}" width="80" height="30" rx="6" fill="${depth[i] < 0 ? "#4a1b1b" : i === d.start ? "#1b5a3a" : "#12233a"}" stroke="#2f5c8a" /><text x="${pos[i][0]}" y="${pos[i][1] + 5}" text-anchor="middle" fill="#dce6f3" font-size="12">${esc(i)}</text></g>`).join("")}</svg>
    <p class="muted small">In blu le scelte, in grigio il seguito; in rosso le battute irraggiungibili.</p>`;
}
const saveDlg = guard(async () => {
  readDlg();
  let d = S.dsel;
  let r = await put(`/game/dialogue/${d.id}`, { name: d.name, start: d.start, npc: d.npc, nodes: d.nodes });
  S.dsel = r;
  say("#dout", "<p class='ok'>Salvato.</p>");
  await loadDlg();
}, "#dout");
const newDialogue = guard(async () => {
  let name = prompt("Nome del dialogo");
  if (!name) return;
  let d = await post("/game/dialogue", { name, start: "n1", nodes: { n1: { speaker: "", text: "..." } } });
  S.dsel = d;
  await loadDlg();
}, "#deditor");
const genDialogue = guard(async () => {
  busy("#deditor", "L'LLM scrive il dialogo e ne controlla i collegamenti...");
  let d = await post("/game/dialogues/generate", { npc_id: q("#dgnpc").value, brief: q("#dgbrief").value });
  S.dsel = d;
  await loadDlg();
}, "#deditor");

// ================================================================== missioni
const loadQuests = guard(async () => {
  await loadAll("quest", "npc", "item", "enemy", "level");
  q("#qlist").innerHTML = S.quest.map((x) => `<div class="litem ${S.qsel && S.qsel.id === x.id ? "sel" : ""}" onclick="openQuest('${esc(x.id)}')"><b>${esc(x.name)}</b><br><small class="muted">${x.objectives.length} obiettivi</small></div>`).join("") || "<p class='muted'>Nessuna missione.</p>";
  if (S.qsel) openQuest(S.qsel.id);
}, "#qeditor");
function targets(type) {
  return { talk: S.npc, collect: S.item, defeat: S.enemy, reach: S.level }[type].map((x) => [x.id, x.name]);
}
function openQuest(id) {
  S.qsel = JSON.parse(JSON.stringify(S.quest.find((x) => x.id === id)));
  drawQuest();
}
function drawQuest() {
  let x = S.qsel,
    OT = { talk: "parla con", collect: "raccogli", reach: "raggiungi", defeat: "sconfiggi" };
  q("#qeditor").innerHTML = `<div class="ehead"><input id="qname" value="${esc(x.name)}" /><span class="grow"></span><button class="primary" onclick="saveQuest()">SALVA</button><button class="danger" onclick="delEnt('quest','${esc(x.id)}')">ELIMINA</button></div>
    <label>Descrizione <textarea id="qdesc" rows="2">${esc(x.description || "")}</textarea></label>
    <label>Chi la assegna <select id="qgiver">${opt(S.npc.map((n) => [n.id, n.name]), x.giver, "nessuno (si avvia da un dialogo)")}</select></label>
    <h3>Obiettivi</h3>${x.objectives.map((o, i) => `<div class="row ob" data-i="${i}"><select data-k="type" onchange="S.qsel.objectives[${i}].type=this.value;S.qsel.objectives[${i}].target='';drawQuest()">${opt(Object.entries(OT), o.type)}</select>
      <select data-k="target">${opt(targets(o.type), o.target, "—")}</select><input data-k="count" type="number" min="1" value="${esc(o.count)}" /><input data-k="text" value="${esc(o.text || "")}" placeholder="testo per il giocatore" /><button onclick="readQuest();S.qsel.objectives.splice(${i},1);drawQuest()">✕</button></div>`).join("")}
    <button onclick="readQuest();S.qsel.objectives.push({type:'talk',target:'',count:1,text:''});drawQuest()">+ OBIETTIVO</button>
    <h3>Ricompensa</h3><select id="qreward">${opt(S.item.map((i) => [i.id, i.name]), (x.rewards[0] || {}).item, "nessuna")}</select>
    <div id="qout" class="report"></div>`;
}
function readQuest() {
  let x = S.qsel;
  x.name = q("#qname").value;
  x.description = q("#qdesc").value;
  x.giver = q("#qgiver").value;
  document.querySelectorAll(".ob").forEach((el) => {
    let o = x.objectives[+el.dataset.i];
    el.querySelectorAll("[data-k]").forEach((f) => (o[f.dataset.k] = f.type === "number" ? +f.value : f.value));
  });
  x.rewards = q("#qreward").value ? [{ item: q("#qreward").value, count: 1 }] : [];
}
const saveQuest = guard(async () => {
  readQuest();
  S.qsel = await put(`/game/quest/${S.qsel.id}`, S.qsel);
  say("#qout", "<p class='ok'>Salvata.</p>");
  await loadQuests();
}, "#qout");
const newQuest = guard(async () => {
  let name = prompt("Nome della missione");
  if (!name) return;
  await loadAll("npc");
  if (!S.npc.length) throw Error("Crea prima almeno un NPC");
  S.qsel = await post("/game/quest", { name, objectives: [{ type: "talk", target: S.npc[0].id }] });
  await loadQuests();
}, "#qeditor");

// ================================================================== livelli
const loadLevels = guard(async () => {
  await loadAll("level", "npc", "item", "enemy", "dialogue");
  if (!S.lsel) {
    let g = await api(P("/game/design"));
    if (g.template !== "visual_novel") q("#lgtpl").value = g.template;
  }
  q("#llist").innerHTML = S.level.map((l) => `<div class="litem ${S.lsel && S.lsel.id === l.id ? "sel" : ""}" onclick="openLevel('${esc(l.id)}')"><b>${esc(l.name)}</b><br><small class="muted">${esc(C.templates[l.template].label)} · ${l.width}x${l.height}</small></div>`).join("") || "<p class='muted'>Nessun livello.</p>";
  if (S.lsel) openLevel(S.lsel.id);
}, "#leditor");
function openLevel(id) {
  S.lsel = JSON.parse(JSON.stringify(S.level.find((x) => x.id === id)));
  let fam = FAM[S.lsel.template];
  if (!(S.tool in C.legend[fam]) && !S.tool.startsWith("e:")) S.tool = Object.keys(C.legend[fam])[0];
  drawLevel();
}
const ECOL = { player: "#f7c531", npc: "#4f8cff", item: "#ffd400", enemy: "#e0525e", door: "#9a6a3a", exit: "#3fd47a", goal: "#3fd47a", hotspot: "#b18cff", sign: "#c9b68a" };
function drawLevel() {
  let l = S.lsel,
    fam = FAM[l.template],
    legend = C.legend[fam],
    ents = fam === "puzzle" ? [] : fam === "point_click" ? ["hotspot"] : ["player", "npc", "item", "enemy", "door", "exit", "goal", "sign"];
  q("#leditor").innerHTML = `<div class="ehead"><input id="lname" value="${esc(l.name)}" /><span class="muted">${esc(C.templates[l.template].label)}</span><span class="grow"></span>
      <label>L <input id="lw" type="number" min="4" max="256" value="${l.width}" /></label><label>A <input id="lh" type="number" min="4" max="128" value="${l.height}" /></label>
      <button class="primary" onclick="saveLevel()">SALVA</button><button onclick="checkLevel()">CONTROLLA</button><button onclick="genBg()">SFONDO AI</button><button class="danger" onclick="delEnt('level','${esc(l.id)}')">ELIMINA</button></div>
    <div class="tools">${Object.entries(legend).map(([c, d]) => `<button class="tool ${S.tool === c ? "on" : ""}" onclick="S.tool='${c === "'" ? "\\'" : c}';drawLevel()"><code>${esc(c === " " ? "␣" : c)}</code> ${esc(d)}</button>`).join("")}
      ${ents.map((e) => `<button class="tool ${S.tool === "e:" + e ? "on" : ""}" style="border-color:${ECOL[e]}" onclick="S.tool='e:${e}';drawLevel()">${esc(e)}</button>`).join("")}
      ${["npc", "item", "enemy"].includes(S.tool.slice(2)) ? `<select id="lref" onchange="S.ref=this.value">${opt(S[S.tool.slice(2)].map((x) => [x.id, x.name]), S.ref)}</select>` : ""}
      ${l.par_moves ? `<span class="muted">record: ${l.par_moves} spinte</span>` : ""}</div>
    <div class="mapwrap"><canvas id="map"></canvas></div>
    <p class="muted small">Clic: disegna il tile o metti l'entita scelta · clic destro: togli l'entita · tieni premuto per disegnare.</p>
    <div id="eprops"></div><div id="lout" class="report"></div>`;
  if (q("#lref") && !S.ref) S.ref = q("#lref").value;
  paint();
  let cv = q("#map"),
    down = false;
  const cell = (ev) => {
    let r = cv.getBoundingClientRect(),
      cs = cv.width / l.width;
    return [Math.floor(((ev.clientX - r.left) * (cv.width / r.width)) / cs), Math.floor(((ev.clientY - r.top) * (cv.height / r.height)) / cs)];
  };
  cv.onmousedown = (ev) => {
    ev.preventDefault();
    down = ev.button === 0;
    applyTool(...cell(ev), ev.button === 2);
  };
  cv.onmousemove = (ev) => down && !S.tool.startsWith("e:") && applyTool(...cell(ev), false);
  cv.onmouseup = () => (down = false);
  cv.oncontextmenu = (ev) => ev.preventDefault();
}
function applyTool(x, y, remove) {
  let l = S.lsel;
  if (x < 0 || y < 0 || x >= l.width || y >= l.height) return;
  let at = l.entities.findIndex((e) => x >= e.x && x < e.x + (e.w || 1) && y >= e.y && y < e.y + (e.h || 1));
  if (remove) {
    if (at >= 0) l.entities.splice(at, 1);
  } else if (S.tool.startsWith("e:")) {
    let t = S.tool.slice(2);
    if (at >= 0) {
      editEntity(at);
      return;
    }
    if (t === "player") l.entities = l.entities.filter((e) => e.type !== "player");
    let e = { type: t, x, y, w: t === "hotspot" ? 2 : 1, h: t === "hotspot" ? 3 : 1, ref: ["npc", "item", "enemy"].includes(t) ? S.ref : "", props: {} };
    if (t === "hotspot") e.props = { label: "Punto", look: "..." };
    l.entities.push(e);
    editEntity(l.entities.length - 1);
  } else {
    let row = l.tiles[y].split("");
    row[x] = S.tool;
    l.tiles[y] = row.join("");
  }
  paint();
}
function editEntity(i) {
  let e = S.lsel.entities[i],
    p = e.props || {},
    lv = S.level.filter((x) => x.id !== S.lsel.id).map((x) => [x.id, x.name]),
    items = S.item.map((x) => [x.id, x.name]),
    field = (k, label, html) => `<label>${esc(label)} ${html}</label>`;
  let f = "";
  if (["door", "exit", "goal"].includes(e.type) || e.type === "hotspot") f += field("to_level", "Porta a", `<select data-p="to_level">${opt(lv, p.to_level, e.type === "hotspot" ? "nessun livello" : "livello successivo")}</select>`);
  if (e.type === "door" || e.type === "hotspot") f += field("require_item", "Serve", `<select data-p="require_item">${opt(items, p.require_item, "niente")}</select>`);
  if (e.type === "sign") f += field("text", "Testo", `<input data-p="text" value="${esc(p.text || "")}" />`);
  if (e.type === "hotspot")
    f += field("label", "Etichetta", `<input data-p="label" value="${esc(p.label || "")}" />`) + field("look", "Osserva", `<input data-p="look" value="${esc(p.look || "")}" />`) +
      field("gives_item", "Dà l'oggetto", `<select data-p="gives_item">${opt(items, p.gives_item, "niente")}</select>`) +
      field("use_item", "Si usa con", `<select data-p="use_item">${opt(items, p.use_item, "niente")}</select>`) +
      field("on_use_give", "Usandolo dà", `<select data-p="on_use_give">${opt(items, p.on_use_give, "niente")}</select>`) +
      field("dialogue", "Dialogo", `<select data-p="dialogue">${opt((S.dialogue || []).map((d) => [d.id, d.name]), p.dialogue, "nessuno")}</select>`);
  q("#eprops").innerHTML = f ? `<div class="card sub"><b>${esc(e.type)} in (${e.x},${e.y})</b><div class="row">${f}</div><button onclick="readProps(${i})">APPLICA</button></div>` : "";
}
function readProps(i) {
  let e = S.lsel.entities[i];
  e.props = e.props || {};
  document.querySelectorAll("#eprops [data-p]").forEach((x) => {
    if (x.value) e.props[x.dataset.p] = x.value;
    else delete e.props[x.dataset.p];
  });
  if (e.type === "hotspot" && !("to_level" in e.props) && q("#eprops [data-p=to_level]") && q("#eprops [data-p=to_level]").value === "") delete e.props.to_level;
  q("#eprops").innerHTML = "<p class='ok small'>Applicato: ricorda di salvare il livello.</p>";
}
function paint() {
  let l = S.lsel,
    cv = q("#map"),
    cs = Math.max(8, Math.min(32, Math.floor((q(".mapwrap").clientWidth - 14) / l.width)));
  cv.width = l.width * cs;
  cv.height = l.height * cs;
  let g = cv.getContext("2d"),
    TC = { "#": "#3d4554", ".": "#5b6b4f", "~": "#33669e", " ": "#0b0e14", "=": "#9b7a4c", "^": "#d24c4c", $: "#c98a40", "*": "#4fbf6a", "@": "#0b0e14", "+": "#0b0e14" };
  for (let y = 0; y < l.height; y++)
    for (let x = 0; x < l.width; x++) {
      let c = l.tiles[y][x];
      g.fillStyle = FAM[l.template] === "point_click" ? "#1d2633" : TC[c] || "#222";
      g.fillRect(x * cs, y * cs, cs, cs);
      if (c === "." && FAM[l.template] === "puzzle") {
        g.fillStyle = "#3fd47a";
        g.beginPath();
        g.arc((x + 0.5) * cs, (y + 0.5) * cs, cs * 0.18, 0, 7);
        g.fill();
      }
      if ("@+".includes(c)) {
        g.fillStyle = "#f7c531";
        g.beginPath();
        g.arc((x + 0.5) * cs, (y + 0.5) * cs, cs * 0.35, 0, 7);
        g.fill();
      }
      g.strokeStyle = "rgba(255,255,255,0.05)";
      g.strokeRect(x * cs, y * cs, cs, cs);
    }
  l.entities.forEach((e) => {
    g.fillStyle = ECOL[e.type] || "#fff";
    g.globalAlpha = e.type === "hotspot" ? 0.35 : 0.95;
    g.fillRect(e.x * cs + 2, e.y * cs + 2, (e.w || 1) * cs - 4, (e.h || 1) * cs - 4);
    g.globalAlpha = 1;
    g.fillStyle = "#000";
    g.font = `${Math.max(9, cs * 0.45)}px sans-serif`;
    const SYM = { player: "★", npc: "N", item: "O", enemy: "✖", door: "▮", exit: "U", goal: "⚑", sign: "S" };
    g.fillText(e.type === "hotspot" ? (e.props.label || "").slice(0, 10) : SYM[e.type] || "?", e.x * cs + 4, e.y * cs + cs * 0.7);
  });
}
const saveLevel = guard(async () => {
  let l = S.lsel,
    w = +q("#lw").value,
    h = +q("#lh").value,
    fill = ["platformer", "puzzle"].includes(FAM[l.template]) ? " " : ".";
  l.tiles = Array.from({ length: h }, (_, y) => (l.tiles[y] || "").padEnd(w, fill).slice(0, w));
  l.entities = l.entities.filter((e) => e.x < w && e.y < h);
  Object.assign(l, { width: w, height: h, name: q("#lname").value });
  S.lsel = await put(`/game/level/${l.id}`, l);
  say("#lout", "<p class='ok'>Salvato.</p>");
  await loadLevels();
}, "#lout");
const checkLevel = guard(async () => {
  await saveLevel();
  let r = await post(`/game/levels/${S.lsel.id}/check`);
  say("#lout", r.checks.map((c) => `<p>${pill(c.status)} ${esc(c.type === "game_collision" ? "Collisioni" : "Raggiungibilita e risolvibilita")}: ${[...(c.details.problemi || []), ...(c.details.avvisi || [])].map(esc).join("; ") || "nessun problema"}${c.details.puzzle ? " · " + c.details.puzzle.map((p) => (p.solvable ? `risolvibile in ${p.moves} spinte` : esc(p.reason || ""))).join(", ") : ""}</p>`).join(""));
}, "#lout");
const genBg = guard(async () => {
  busy("#lout", "Disegno dello sfondo del livello...");
  await post(`/game/levels/${S.lsel.id}/background`);
  say("#lout", "<p class='ok'>Sfondo pronto: verra usato nel gioco.</p>");
}, "#lout");
const genLevel = guard(async () => {
  busy("#leditor", "Generazione del livello (i puzzle vengono verificati risolvibili)...");
  S.lsel = await post("/game/levels/generate", { template: q("#lgtpl").value });
  await loadLevels();
}, "#leditor");
const newLevel = guard(async () => {
  let tpl = q("#lgtpl").value,
    fam = FAM[tpl],
    w = fam === "puzzle" ? 9 : fam === "platformer" ? 40 : 20,
    h = fam === "puzzle" ? 8 : fam === "platformer" ? 12 : 11,
    fill = fam === "platformer" || fam === "puzzle" ? " " : ".";
  S.lsel = await post("/game/level", { name: "Nuovo livello", template: tpl, width: w, height: h, tiles: Array.from({ length: h }, () => fill.repeat(w)) });
  await loadLevels();
}, "#leditor");

// ================================================================== build
const loadBuild = guard(async () => {
  let o = await api(P("/game"));
  q("#btpl").value = o.template;
  q("#bhelp").textContent = C.help[FAM[o.template]] || "";
  if (o.deliverable) say("#bout", `<p class="muted">Ultimo progetto: ${esc(o.deliverable.created_at.slice(0, 16).replace("T", " "))} · <a href="/api/deliverables/${encodeURIComponent(o.deliverable.id)}/download">scarica</a></p>`);
}, "#bout");
const build = guard(async () => {
  busy("#bout", "Costruzione del progetto Godot e controlli (statici e, se Godot e installato, in esecuzione)...");
  let r = await post(`/game/build?template=${q("#btpl").value}`),
    m = JSON.parse(r.metadata_json || "{}");
  say("#bout", `<p class="ok"><a href="/api/deliverables/${encodeURIComponent(r.id)}/download">Scarica il progetto Godot</a> · ${esc(m.levels ?? "")} livelli · ${esc(m.dialogues ?? "")} dialoghi · ${esc(m.quests ?? "")} missioni</p><p class="muted">Apri lo zip in Godot 4 (Importa) e premi F5.</p>`);
  let checks = (r.qa && r.qa.checks) || [];
  q("#bqa").innerHTML = checks.length ? `<table class="t">${checks.map((c) => `<tr><td>${esc(c.label)}</td><td>${pill(c.status)}</td><td class="small">${details(c.details)}</td></tr>`).join("")}</table>` : "<p class='muted'>Visual novel: controlli nel QC del progetto.</p>";
}, "#bout");
function details(d) {
  let out = [];
  if ("metric" in d) out.push(`${esc(d.metric)}: <b>${esc(d.value ?? "—")}</b>`);
  ["problemi", "avvisi", "missing", "mancanti", "conflitti", "errors"].forEach((k) => d[k] && d[k].length && out.push(`<span class="${k === "avvisi" ? "wc" : "fc"}">${d[k].slice(0, 6).map((x) => esc(typeof x === "object" ? Object.values(x).join(" ") : x)).join("; ")}</span>`));
  if (d.puzzle) out.push(d.puzzle.map((p) => `${esc(p.livello)}: ${p.solvable ? "risolvibile in " + p.moves + " spinte" : esc(p.reason || "")}`).join(" · "));
  if (d.note) out.push(esc(d.note));
  return out.join("<br>");
}

init().catch((e) => showError(e.message));
