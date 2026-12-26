const q = (s) => document.querySelector(s),
  pid = new URLSearchParams(location.search).get("project");
let sid = null;
const api = async (u, o) => {
  let r = await fetch(u, o),
    j = await r.json();
  if (!r.ok) throw Error(errMsg(j));
  return j;
};
async function init() {
  let a = await api("/api/agents");
  q("#agents").innerHTML = a.map((x) => `<div class="node"><b>${esc(x.name)}</b><br>${esc(x.role)}</div>`).join("");
  sessions();
}
async function sessions() {
  let a = await api(`/api/projects/${pid}/chat/sessions`);
  q("#sessions").innerHTML = a.map((x) => `<button onclick="openS('${esc(x.id)}')">${esc(x.title)}</button>`).join("");
  if (!sid && a[0]) openS(a[0].id);
}
async function newSession() {
  let x = await api(`/api/projects/${pid}/chat/sessions`, { method: "POST" });
  sid = x.id;
  sessions();
  render();
}
async function openS(id) {
  sid = id;
  render();
}
async function render() {
  if (!sid) return;
  let a = await api(`/api/chat/sessions/${sid}/messages`);
  q("#messages").innerHTML = a
    .map((x) => `<div class="msg ${esc(x.role)}"><b>${esc(x.agent_name || x.role)}</b><br>${esc(x.content)}</div>`)
    .join("");
  q("#messages").scrollTop = q("#messages").scrollHeight;
}
async function send() {
  let text = q("#input").value;
  if (!text.trim()) return q("#input").focus();
  if (!sid) await newSession();
  q("#input").value = "";
  q("#messages").innerHTML += `<div class="msg user">${esc(text)}</div>`;
  let x = await api(`/api/projects/${pid}/chat/sessions/${sid}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
  q("#messages").innerHTML +=
    `<div class="msg assistant"><b>${esc(x.agent)}</b><br>${esc(x.message)}<div class="actions">${x.actions.map((a) => `<button onclick="execAction('${esc(a.id)}')">Approva ${esc(a.tool_name)}</button>`).join("")}</div></div>`;
  render();
}
async function execAction(id) {
  await api(`/api/agent-actions/${id}/execute`, { method: "POST" });
  alert("Azione eseguita");
}
init();
