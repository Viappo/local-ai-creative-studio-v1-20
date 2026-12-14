const q = (s) => document.querySelector(s),
  pid = new URLSearchParams(location.search).get("project");
let bid = null;
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json();
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
async function init() {
  let w = await api(`/api/projects/${pid}/visual-workflows`);
  // solo workflow che disegnano vignette (i workflow video/musica/animazione qui non servono e su AMD non girano)
  const panels = w.filter((x) => x.kind === "comic_panel");
  let def = "";
  try { def = ((await api("/api/system/settings")).workflows || {}).comic_panel || ""; } catch (e) {}
  panels.sort((a, b) => (b.name === def) - (a.name === def));
  q("#workflow").innerHTML = panels.map((x) => `<option value="${esc(x.id)}">${esc(x.name)}${x.name === def ? " (predefinito)" : ""}</option>`).join("");
  refresh();
}
async function start() {
  let x = await api(`/api/projects/${pid}/comic/batches`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      workflow_id: q("#workflow").value,
      skip_generated: q("#skip").checked,
      timeout: +q("#timeout").value,
      priority: +q("#priority").value,
    }),
  });
  bid = x.id;
  render(x);
  refresh();
}
async function runs() {
  let a = await api(`/api/projects/${pid}/comic/batches`);
  // si apre da solo il batch piu recente del progetto (quello avviato dalla pipeline)
  if (!bid && a.length) bid = [...a].sort((x, y) => String(y.created_at).localeCompare(String(x.created_at)))[0].id;
  q("#runs").innerHTML = a
    .map(
      (x) =>
        `<button onclick="openRun('${esc(x.id)}')">P${esc(x.priority)} · ${esc(x.status)} · ${esc(x.completed_panels)}/${esc(x.total_panels)}</button>`,
    )
    .join("");
}
async function queue() {
  let a = await api("/api/comic/queue");
  q("#queue").innerHTML = a
    .map(
      (x) =>
        `<div class="queueRow"><button onclick="openRun('${esc(x.id)}')">${esc(x.status)} ${esc(x.completed_panels)}/${esc(x.total_panels)}</button><input type="number" value="${esc(x.priority)}" onchange="priority('${esc(x.id)}',this.value)"></div>`,
    )
    .join("");
}
async function priority(id, v) {
  await api(`/api/comic/batches/${id}/priority`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ priority: +v }),
  });
  refresh();
}
async function itemPriority(id, v) {
  await api(`/api/comic/batches/${bid}/items/${id}/priority`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ priority: +v }),
  });
}
async function openRun(id) {
  bid = id;
  render(await api("/api/comic/batches/" + id));
}
function render(x) {
  let pct = x.total_panels
    ? Math.round(((x.completed_panels + x.failed_panels) / x.total_panels) * 100)
    : 100;
  q("#summary").innerHTML =
    `<h2>${esc(x.status)} · priorità ${esc(x.priority)}</h2><div class="bar"><i style="width:${esc(pct)}%"></i></div><p>${esc(x.completed_panels)} completati · ${esc(x.failed_panels)} falliti · ${esc(x.total_panels)} totali</p>${x.error ? `<p class="${x.status === "paused" ? "bad" : "muted"}"><b>${x.status === "paused" ? "In pausa" : "Nota"}:</b> ${esc(x.error)}</p>` : ""}<div class="toolbar"><button onclick="action('pause')">PAUSA</button><button onclick="action('resume')">RIPRENDI</button><button onclick="action('retry-failed')">RIPROVA FALLITI</button><button onclick="action('cancel')">ANNULLA</button></div>`;
  q("#items").innerHTML = x.items
    .map(
      (i) =>
        `<div class="card ${esc(i.status === "completed" ? "done" : i.status === "failed" ? "fail" : "")}">${i.preview_asset_id ? `<img class="preview" src="/api/assets/${esc(i.preview_asset_id)}/download?x=${esc(Date.now())}">` : '<div class="preview"></div>'}<b>Tavola ${esc(i.page_no)} · Vignetta ${esc(i.panel_no)}</b><p>${esc(i.status)}</p><label>Priorità <input type="number" value="${esc(i.priority)}" onchange="itemPriority('${esc(i.id)}',this.value)"></label><small>${esc(i.last_error || "")}</small></div>`,
    )
    .join("");
}
async function action(a) {
  render(await api(`/api/comic/batches/${bid}/${a}`, { method: "POST" }));
  refresh();
}
async function exportComic() {
  let x = await api(`/api/projects/${pid}/comic/export`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dpi: 150 }),
  });
  alert("PDF e CBZ generati. Disponibili nei deliverable.");
}
async function refresh() {
  await Promise.all([runs(), queue()]);
  if (bid) openRun(bid);
}
setInterval(refresh, 3000);
init();

async function saveWatermark() {
  await api(`/api/projects/${pid}/watermarks`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: q("#wmname").value,
      text_value: q("#wmtext").value,
      position: q("#wmpos").value,
      opacity: +q("#wmopacity").value,
      apply_preview: q("#wmpreview").checked,
      apply_pdf: q("#wmpdf").checked,
      apply_cbz: q("#wmcbz").checked,
    }),
  });
  alert("Watermark salvato");
}
async function addReviewNote() {
  let subject_type = bid ? "comic_batch" : "project",
    subject_id = bid || pid;
  await api(`/api/projects/${pid}/review-notes`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      subject_type,
      subject_id,
      note: q("#reviewnote").value,
      category: q("#notecategory").value,
      priority: +q("#notepriority").value,
    }),
  });
  q("#reviewnote").value = "";
  loadNotes();
}
async function loadNotes() {
  let p = new URLSearchParams();
  if (q("#fstatus")?.value) p.set("status", q("#fstatus").value);
  if (q("#fcategory")?.value) p.set("category", q("#fcategory").value);
  if (q("#fpriority")?.value) p.set("priority_max", q("#fpriority").value);
  if (q("#fquery")?.value) p.set("q", q("#fquery").value);
  let a = await api(`/api/projects/${pid}/review-notes?${p}`);
  q("#notes").innerHTML = a
    .slice(0, 50)
    .map(
      (x) =>
        `<div class="node"><b>${esc(x.status)}</b> · P${esc(x.priority)} · ${esc(x.category)}<br>${esc(x.note)}${x.status === "open" ? ` <button onclick="resolveNote('${esc(x.id)}')">✓ Risolvi</button>` : ` <button onclick="reopenNote('${esc(x.id)}')">↺ Riapri</button>`}</div>`,
    )
    .join("");
}
async function resolveNote(id) {
  await api(`/api/review-notes/${id}/resolve`, { method: "POST" });
  loadNotes();
}
async function reopenNote(id) {
  await api(`/api/review-notes/${id}/reopen`, { method: "POST" });
  loadNotes();
}
setInterval(loadNotes, 5000);
loadNotes();
