const qs = new URLSearchParams(location.search),
  pid = qs.get("project"),
  q = (s) => document.querySelector(s);
let pageId = null,
  data = null,
  scale = 1,
  selected = null;
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json();
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
q("#back").onclick = () => (location.href = "/");
async function init() {
  let ps = await api(`/api/projects/${pid}/comic/pages`);
  q("#pageList").innerHTML = ps
    .map((p) => `<button onclick="loadPage('${esc(p.id)}')">Tavola ${esc(p.page_no)}</button>`)
    .join("");
  if (ps[0]) loadPage(ps[0].id);
}
function rects(layout, n) {
  let m = 25,
    g = 18,
    W = 800,
    H = 1100;
  if (layout.grid === "hero3" && n >= 4)
    return [
      { x: m, y: m, w: W - 2 * m, h: 500 },
      { x: m, y: 518, w: 238, h: 557 },
      { x: 281, y: 518, w: 238, h: 557 },
      { x: 537, y: 518, w: 238, h: 557 },
    ];
  let cw = (W - 2 * m - g) / 2,
    ch = (H - 2 * m - g) / 2;
  return Array.from({ length: n }, (_, i) => ({
    x: m + (i % 2) * (cw + g),
    y: m + Math.floor(i / 2) * (ch + g),
    w: cw,
    h: ch,
  }));
}
async function loadPage(id) {
  pageId = id;
  data = await api(`/api/projects/${pid}/comic/pages/${id}/editor`);
  q("#pageTitle").textContent = "Tavola " + data.page_no;
  render();
  versions();
}
function render() {
  let b = q("#board");
  b.innerHTML = "";
  let rs = rects(data.layout, data.panels.length);
  data.panels.forEach((p, i) => {
    let r = rs[i] || rs[rs.length - 1],
      e = document.createElement("div");
    e.className = "panelBox";
    e.style.cssText = `left:${r.x}px;top:${r.y}px;width:${r.w}px;height:${r.h}px`;
    e.dataset.id = p.id;
    e.onclick = (ev) => {
      ev.stopPropagation();
      selectEl(e, "panel", p);
    };
    if (p.asset_id) e.innerHTML = `<img src="/api/assets/${esc(p.asset_id)}/download">`;
    e.innerHTML += `<div class="panelCaption">${esc(p.caption || p.prompt)}</div>`;
    b.appendChild(e);
  });
  data.elements.forEach((x) => drawElement(x));
  b.onclick = () => clearSel();
}
function drawElement(x) {
  let e = document.createElement("div");
  e.className = "el " + (x.element_type === "caption" ? "caption" : "");
  e.dataset.id = x.id;
  e.style.cssText = `left:${x.x}px;top:${x.y}px;width:${x.width}px;height:${x.height}px;z-index:${x.z_index}`;
  e.textContent = x.content || x.element_type;
  let h = document.createElement("span");
  h.className = "handle";
  e.appendChild(h);
  drag(e, x);
  h.onpointerdown = (ev) => resizeStart(ev, e, x);
  e.onclick = (ev) => {
    ev.stopPropagation();
    selectEl(e, "element", x);
  };
  q("#board").appendChild(e);
}
function drag(e, x) {
  e.onpointerdown = (ev) => {
    if (ev.target.classList.contains("handle")) return;
    let sx = ev.clientX,
      sy = ev.clientY,
      ox = x.x,
      oy = x.y;
    e.setPointerCapture(ev.pointerId);
    e.onpointermove = (m) => {
      x.x = Math.max(0, ox + (m.clientX - sx) / scale);
      x.y = Math.max(0, oy + (m.clientY - sy) / scale);
      e.style.left = x.x + "px";
      e.style.top = x.y + "px";
    };
    e.onpointerup = () => {
      e.onpointermove = null;
      e.onpointerup = null;
      saveElement(x);
    };
  };
}
function resizeStart(ev, e, x) {
  ev.stopPropagation();
  let sx = ev.clientX,
    sy = ev.clientY,
    ow = x.width,
    oh = x.height;
  e.setPointerCapture(ev.pointerId);
  e.onpointermove = (m) => {
    x.width = Math.max(50, ow + (m.clientX - sx) / scale);
    x.height = Math.max(30, oh + (m.clientY - sy) / scale);
    e.style.width = x.width + "px";
    e.style.height = x.height + "px";
  };
  e.onpointerup = () => {
    e.onpointermove = null;
    saveElement(x);
  };
}
function selectEl(e, type, x) {
  clearSel();
  e.classList.add("selected");
  selected = { e, type, x };
  if (type === "panel")
    q("#inspector").innerHTML =
      `<label>Prompt<textarea id="iprompt">${esc(x.prompt)}</textarea></label><label>Caption<textarea id="icaption">${esc(x.caption)}</textarea></label><button onclick="savePanel()">SALVA PANNELLO</button>`;
  else
    q("#inspector").innerHTML =
      `<label>Tipo<select id="itype"><option>${esc(x.element_type)}</option><option>speech</option><option>thought</option><option>caption</option><option>sfx</option></select></label><label>Testo<textarea id="icontent">${esc(x.content)}</textarea></label><button onclick="saveInspectorElement()">SALVA</button><button onclick="deleteSelected()">ELIMINA</button>`;
}
function clearSel() {
  document.querySelectorAll(".selected").forEach((x) => x.classList.remove("selected"));
  selected = null;
  q("#inspector").textContent = "Seleziona un elemento.";
}
async function savePanel() {
  let x = selected.x;
  x.prompt = q("#iprompt").value;
  x.caption = q("#icaption").value;
  await api(`/api/projects/${pid}/comic/panels/${x.id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ prompt: x.prompt, caption: x.caption }),
  });
  loadPage(pageId);
}
async function addText(t) {
  let x = {
    element_type: t,
    content: t === "speech" ? "Dialogo..." : "Didascalia...",
    x: 120,
    y: 120,
    width: 180,
    height: 90,
    z_index: 20,
    style: {},
  };
  await api(`/api/projects/${pid}/comic/pages/${pageId}/elements`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(x),
  });
  loadPage(pageId);
}
async function saveElement(x) {
  await api(`/api/projects/${pid}/comic/pages/${pageId}/elements`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...x, style: JSON.parse(x.style_json || "{}") }),
  });
}
async function saveInspectorElement() {
  let x = selected.x;
  x.element_type = q("#itype").value;
  x.content = q("#icontent").value;
  await saveElement(x);
  loadPage(pageId);
}
async function deleteSelected() {
  await api(`/api/projects/${pid}/comic/elements/${selected.x.id}`, { method: "DELETE" });
  loadPage(pageId);
}
async function layoutGrid(v) {
  data.layout.grid = v;
  await saveAll();
  render();
}
async function saveAll() {
  await api(`/api/projects/${pid}/comic/pages/${pageId}/layout`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ layout: data.layout }),
  });
  versions();
}
async function versions() {
  let a = await api(`/api/projects/${pid}/comic/pages/${pageId}/revisions`);
  q("#versions").innerHTML = a
    .slice(0, 12)
    .map((x) => `<button onclick="restore('${esc(x.id)}')">V${esc(x.revision)} · ${esc(x.reason)}</button>`)
    .join("");
}
async function restore(id) {
  await api(`/api/projects/${pid}/comic/pages/${pageId}/revisions/${id}/restore`, { method: "POST" });
  loadPage(pageId);
}
async function compose() {
  let x = await api(`/api/projects/${pid}/comic/pages/${pageId}/compose`, { method: "POST" });
  alert("Render: " + x.path);
}
function zoom(d) {
  scale = Math.max(0.4, Math.min(1.5, scale + d));
  q("#board").style.transform = `scale(${scale})`;
}
init();
