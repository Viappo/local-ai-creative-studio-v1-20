const q = (s) => document.querySelector(s),
  pid = new URLSearchParams(location.search).get("project");
let currentAsset = null;
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json();
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
function tab(id) {
  document.querySelectorAll(".pane").forEach((x) => x.classList.add("hidden"));
  q("#" + id).classList.remove("hidden");
  if (id === "assets") loadAssets();
  if (id === "story") loadStory();
  if (id === "agents") loadAgents();
}
async function init() {
  let p = await api("/api/projects/" + pid);
  q("#project").textContent = p.project.title;
  loadMemory();
}
async function loadMemory() {
  let s = await api(`/api/projects/${pid}/memory/stats`);
  q("#mstats").innerHTML =
    `<p>${esc(s.chunks)} chunk · ${esc(s.embeddings)} embedding</p>${s.sources.map((x) => `<span class="pill">${esc(x.source_type)}: ${esc(x.n)}</span>`).join("")}`;
  let c = await api(`/api/projects/${pid}/memory/conflicts`);
  q("#conflicts").innerHTML =
    c
      .map((x) => `<div class="source">${esc(x.a.fact_key)}: ${esc(x.a.fact_value)} ↔ ${esc(x.b.fact_value)}</div>`)
      .join("") || "Nessun conflitto rilevato.";
}
async function rebuildMemory() {
  await api(`/api/projects/${pid}/memory/rebuild`, { method: "POST" });
  loadMemory();
}
async function vectorize() {
  try {
    let x = await api(`/api/projects/${pid}/memory/vectorize`, { method: "POST" });
    alert(`Embedding creati: ${x.embedded}`);
    loadMemory();
  } catch (e) {
    alert("Embedding locale non disponibile: verifica Ollama e il modello embedding.");
  }
}
async function msearch() {
  let a = await api(`/api/projects/${pid}/memory/hybrid?q=${encodeURIComponent(q("#mq").value)}`);
  q("#mresults").innerHTML = a
    .map(
      (x) =>
        `<div class="source"><b>${esc(x.source_type)}</b> · score ${esc(x.score.toFixed(3))}<br>${esc(x.content)}</div>`,
    )
    .join("");
}
async function loadAssets() {
  let u = new URLSearchParams();
  if (q("#aq").value) u.set("q", q("#aq").value);
  if (q("#atype").value) u.set("type", q("#atype").value);
  if (q("#atag").value) u.set("tag", q("#atag").value);
  let a = await api(`/api/projects/${pid}/assets/search?${u}`);
  q("#assetgrid").innerHTML = a
    .map(
      (x) =>
        `<div class="assetcard" onclick="assetDetail('${esc(x.id)}')">${x.type === "image" ? `<img src="/api/assets/${esc(x.id)}/download">` : ""}<b>${esc(x.name)}</b><br><small>${esc(x.type)} · ${esc(x.size)} B</small></div>`,
    )
    .join("");
  let t = await api(`/api/projects/${pid}/asset-tags`);
  q("#tags").innerHTML = t.map((x) => `<span class="pill">${esc(x.tag)} (${esc(x.count)})</span>`).join("");
  let c = await api(`/api/projects/${pid}/asset-collections`);
  q("#collections").innerHTML = c.map((x) => `<div class="node">${esc(x.name)} · ${esc(x.item_count)}</div>`).join("");
}
async function assetDetail(id) {
  currentAsset = id;
  let l = await api(`/api/assets/${id}/lineage`);
  q("#assetdetail").innerHTML =
    `<input id="newtag" placeholder="Tag"><button onclick="tagAsset()">+ TAG</button><h3>Lineage</h3><div>${l.parents.map((x) => "← " + esc(x.parent_name) + " (" + esc(x.relation) + ")").join("<br>") || "Nessun parent"}</div><div>${l.children.map((x) => "→ " + esc(x.child_name) + " (" + esc(x.relation) + ")").join("<br>") || "Nessun derivato"}</div>`;
}
async function tagAsset() {
  await api(`/api/assets/${currentAsset}/tags`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tag: q("#newtag").value }),
  });
  loadAssets();
}
async function createCollection() {
  await api(`/api/projects/${pid}/asset-collections`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: q("#cname").value }),
  });
  loadAssets();
}
async function loadStory() {
  let s = await api(`/api/projects/${pid}/story-advanced`);
  q("#objects").innerHTML = s.objects
    .map((x) => `<div class="node"><b>${esc(x.name)}</b> · V${esc(x.version)}<br>${esc(x.description)}</div>`)
    .join("");
  q("#timeline").innerHTML = s.timeline
    .map(
      (x) =>
        `<div class="timelineRow"><b>${esc(x.ordinal)}. ${esc(x.title)}</b> · ${esc(x.time_label)}<br>${esc(x.description)}</div>`,
    )
    .join("");
  q("#relations").innerHTML = s.relationships
    .map(
      (x) =>
        `<span class="pill">${esc(x.source_type)}:${esc(x.source_id.slice(0, 6))} ${esc(x.relation)} ${esc(x.target_type)}:${esc(x.target_id.slice(0, 6))}</span>`,
    )
    .join("");
}
async function saveObject() {
  await api(`/api/projects/${pid}/story-objects`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: q("#oname").value, description: q("#odesc").value }),
  });
  loadStory();
}
async function saveTimeline() {
  await api(`/api/projects/${pid}/story-timeline`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ordinal: +q("#tord").value,
      title: q("#ttitle").value,
      time_label: q("#tlabel").value,
      description: q("#tdesc").value,
    }),
  });
  loadStory();
}
async function loadAgents() {
  let a = await api("/api/agents");
  q("#agentlist").innerHTML = a
    .map(
      (x) =>
        `<div class="agentrow"><span><b>${esc(x.name)}</b><br>${esc(x.role)}</span><label>Attivo <input type="checkbox" ${esc(x.enabled ? "checked" : "")} onchange="agentCfg('${esc(x.id)}',this.checked,document.querySelector('#auto_${esc(x.id)}').checked)"></label><label>Auto <input id="auto_${esc(x.id)}" type="checkbox" ${esc(x.auto_execute ? "checked" : "")} onchange="agentCfg('${esc(x.id)}',true,this.checked)"></label></div>`,
    )
    .join("");
}
async function agentCfg(id, en, auto) {
  await api(`/api/agents/${id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled: en, auto_execute: auto, permissions: {} }),
  });
}
init();
