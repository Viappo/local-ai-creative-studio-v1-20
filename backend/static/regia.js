// Regia unica: chat in italiano -> piano con anteprima -> conferma -> stato per azione -> annullamento.
const pid = new URLSearchParams(location.search).get("project") || sessionStorage.getItem("lacs-pid");
const $ = (s) => document.querySelector(s);
const STATUS = {
  proposed: "da confermare", question: "domanda", queued: "in coda", running: "in corso", applied: "applicato",
  partial: "applicato in parte", failed: "non riuscito", discarded: "scartato", undone: "annullato",
  pending: "in attesa", done: "fatto", skipped: "escluso",
};
const EXAMPLES = [
  "Nel film allunga la scena del faro e fai la musica più triste",
  "Accorcia di 2 secondi la scena della scogliera",
  "Riscrivi il capitolo 3 con un ritmo più teso",
  "Aggiorna tutto ciò che è da rigenerare",
];
let state = { messages: [], plans: [] }, poll = null, busy = false;

async function api(url, opt) {
  const r = await fetch(url, opt);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(errMsg(j));
  return j;
}
const post = (url, body) =>
  api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

function time(s) {
  try {
    return new Date(s).toLocaleString("it-IT", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  } catch (e) {
    return "";
  }
}

function impactText(imp) {
  if (!imp || !imp.total) return "";
  return `${imp.total} elementi diventano da aggiornare: ` + imp.by_type.map((b) => `${b.count} ${b.label}`).join(", ");
}

function planCard(p) {
  const editable = p.status === "proposed";
  const acts = p.actions
    .map((a, i) => {
      const res = a.result ? `<div class="r${a.status === "failed" ? " bad" : ""}">${esc(a.result)}</div>` : "";
      const imp = impactText(a.impact);
      return `<div class="act ${esc(a.status)}">
        ${editable ? `<input type="checkbox" data-i="${i}" ${a.status === "skipped" ? "" : "checked"} aria-label="Includi: ${esc(a.label)}" />` : `<span>${a.status === "done" ? "✓" : a.status === "failed" ? "✗" : a.status === "running" ? '<i class="spin"></i>' : "·"}</span>`}
        <div><div class="t">${esc(a.label)}${a.auto ? ' <span class="muted">(automatica)</span>' : ""}</div>
        <div class="d">${esc(a.description || "")}</div>${imp ? `<div class="imp">${esc(imp)}</div>` : ""}${res}</div>
        <span class="st ${esc(a.status)}">${esc(STATUS[a.status] || a.status)}</span></div>`;
    })
    .join("");
  const notes = p.notes && p.notes.length ? `<ul class="notes">${p.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>` : "";
  let foot = "";
  if (editable)
    foot = `<span class="grow">≈ ${p.gpu_minutes} min di GPU${p.planner === "regole" ? " · piano a regole" : ""}</span>
      <button class="ghost" onclick="discard('${p.id}')">SCARTA</button>
      <button class="primary" onclick="applyPlan('${p.id}')">CONFERMA E APPLICA</button>`;
  else if (p.status === "queued" || p.status === "running")
    foot = `<span class="grow"><i class="spin"></i> Lavoro in corso: puoi continuare a scrivere</span>`;
  else if (p.status === "applied" || p.status === "partial")
    foot = `<span class="grow">Applicato ${esc(time(p.applied_at))}</span>
      <button class="danger" onclick="undo('${p.id}')">ANNULLA LE MODIFICHE</button>`;
  if (!p.actions.length && !notes) return "";
  return `<div class="plan st-${esc(p.status)}" id="plan-${esc(p.id)}">
    <div class="plan-head"><h3>Piano</h3><span class="st ${esc(p.status)}">${esc(STATUS[p.status] || p.status)}</span></div>
    ${acts}${notes}${foot ? `<div class="plan-foot">${foot}</div>` : ""}</div>`;
}

function render() {
  const t = $("#thread");
  if (!state.messages.length) {
    t.innerHTML = `<div class="empty">Nessuna richiesta ancora.<br>Descrivi una modifica: la regia sceglie gli studi giusti e ti mostra il piano prima di toccare qualcosa.</div>`;
    return;
  }
  const plans = Object.fromEntries(state.plans.map((p) => [p.id, p]));
  const last = {}; // il piano compare sotto l'ultimo messaggio che lo riguarda (stato sempre aggiornato in vista)
  state.messages.forEach((m, i) => m.plan_id && (last[m.plan_id] = i));
  t.innerHTML = state.messages
    .map((m, i) => {
      let h = `<div class="bubble ${esc(m.role)}">${esc(m.content)}<span class="when">${esc(time(m.created_at))}</span></div>`;
      if (m.plan_id && plans[m.plan_id] && last[m.plan_id] === i) h += planCard(plans[m.plan_id]);
      return h;
    })
    .join("");
  t.scrollTop = t.scrollHeight;
}

async function load() {
  state = await api(`/api/projects/${pid}/director`);
  render();
  const live = state.plans.some((p) => p.status === "queued" || p.status === "running");
  clearTimeout(poll);
  if (live) poll = setTimeout(load, 2500);
}

async function send() {
  const box = $("#input"), text = box.value.trim();
  if (!text || busy) return;
  busy = true;
  $("#send").disabled = true;
  $("#send").innerHTML = '<i class="spin"></i> PREPARO IL PIANO…';
  state.messages.push({ role: "user", content: text, created_at: new Date().toISOString() });
  render();
  try {
    await post(`/api/projects/${pid}/director/plan`, { text });
    box.value = "";
  } catch (e) {
    showError(e.message);
  } finally {
    busy = false;
    $("#send").disabled = false;
    $("#send").textContent = "PREPARA IL PIANO";
    await load();
  }
}

async function applyPlan(id) {
  const skip = [...document.querySelectorAll(`#plan-${id} input[type=checkbox]`)]
    .filter((c) => !c.checked)
    .map((c) => +c.dataset.i);
  try {
    await post(`/api/projects/${pid}/director/plans/${id}/apply`, { skip });
  } catch (e) {
    showError(e.message);
  }
  load();
}
async function discard(id) {
  try {
    await post(`/api/projects/${pid}/director/plans/${id}/discard`);
  } catch (e) {
    showError(e.message);
  }
  load();
}
async function undo(id) {
  if (!confirm("Ripristinare testi, inquadrature e montaggio com'erano prima di questo piano? I file generati restano in libreria.")) return;
  try {
    const r = await post(`/api/projects/${pid}/director/plans/${id}/undo`);
    if (r.problems && r.problems.length) showError(r.problems.join("\n"));
  } catch (e) {
    showError(e.message);
  }
  load();
}

async function init() {
  if (!pid) {
    $("#thread").innerHTML = `<div class="empty">Apri un progetto dalla <a href="/">dashboard</a> per usare la regia.</div>`;
    $("#send").disabled = true;
    return;
  }
  $("#examples").innerHTML = EXAMPLES.map((e) => `<button type="button">${esc(e)}</button>`).join("");
  $("#examples").onclick = (ev) => {
    if (ev.target.tagName === "BUTTON") {
      $("#input").value = ev.target.textContent;
      $("#input").focus();
    }
  };
  $("#input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send();
  });
  try {
    const p = await api(`/api/projects/${pid}`);
    $("#ptitle").textContent = `${p.project.title} · scrivi in italiano cosa vuoi cambiare: preparo il piano, tu confermi.`;
  } catch (e) {}
  await load();
  $("#tools").innerHTML = state.tools.map((t) => `<li>${esc(t.label)}<span>${esc(t.help)}</span></li>`).join("");
}
init();
