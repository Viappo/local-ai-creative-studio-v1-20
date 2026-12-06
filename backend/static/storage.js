// Dischi e offline (P11): Storage Manager, modalita e verifica offline, backup automatici e prove di ripristino.
const qs = new URLSearchParams(location.search),
  q = (s) => document.querySelector(s);
const api = async (u, o) => {
  const r = await fetch(u, o),
    j = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = Error(errMsg(j));
    e.status = r.status;
    e.payload = j;
    throw e;
  }
  return j;
};
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const say = (el, html) => q(el) && (q(el).innerHTML = html);
const guard = (fn, el) => async (...a) => {
  try {
    await fn(...a);
  } catch (e) {
    if (el && q(el)) say(el, `<p class="bad">${esc(e.message)}</p>`);
    else showError(e.message);
  }
};
const gb = (v) => (v === null || v === undefined ? "–" : `${v} GB`);
const when = (t) => esc((t || "").slice(0, 16).replace("T", " "));
let S = { ov: null, timer: null };

function tab(t) {
  document.querySelectorAll(".tab").forEach((s) => s.classList.toggle("hidden", s.id !== t));
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("on", b.dataset.t === t));
  history.replaceState(null, "", `?tab=${t}`);
  ({ disks: loadDisks, offline: loadOffline, backup: loadBackup })[t]?.();
}

// ------------------------------------------------------------------------------------------- dischi
const loadDisks = guard(async () => {
  const ov = await api("/api/system/storage");
  S.ov = ov;
  say("#warnings", ov.warnings.map((w) => `<div class="warn-box">${esc(w)}</div>`).join(""));
  say(
    "#offline-banner",
    ov.offline.length
      ? `<div class="bad-box"><b>Disco scollegato:</b> ${ov.offline.map(esc).join(", ")}. I lavori che ne hanno bisogno aspettano e ripartono quando il disco torna; nessun dato e stato cancellato. Ricollega il disco o, se ora ha un'altra lettera, usa RICOLLEGA.</div>`
      : ""
  );
  say(
    "#cats",
    ov.categories
      .map((c) => {
        const v = c.volume;
        const cands = (ov.candidates[c.kind] || []).map(
          (x) => `<button class="primary" onclick="relink('${esc(c.kind)}','${esc(x.path.replace(/\\/g, "\\\\"))}')">RICOLLEGA A ${esc(x.path)}</button>`
        );
        return `<div class="cat"><div><h3>${esc(c.label)}</h3><span class="muted small">${esc(c.kind)}</span></div>
          <div class="meta"><span class="mono">${esc(c.path)}</span><br>${
            c.online
              ? `<span class="pill ok-pill">collegato</span> ${v ? `${esc(v.type)} · ${esc(v.label || v.root)} · libero ${gb(v.free_gb)}` : ""}${c.size_gb !== undefined ? ` · occupa ${gb(c.size_gb)}` : ""}`
              : `<span class="pill bad-pill">scollegato</span> ${esc(c.offline_reason)}`
          }</div>
          <div class="acts">${cands.join("")}${c.movable && c.online ? `<button class="ghost" onclick="pick('${esc(c.kind)}')">SPOSTA</button>` : ""}${
            c.kind === "database" ? `<span class="muted small">si sposta con AGGIORNA.bat -SpostaDati</span>` : ""
          }</div></div>`;
      })
      .join("")
  );
  q("#m_kind").innerHTML = ov.categories.filter((c) => c.movable && c.online).map((c) => `<option value="${esc(c.kind)}">${esc(c.label)}</option>`).join("");
  say(
    "#vols",
    `<table class="t"><tr><th>Unita</th><th>Tipo</th><th>Etichetta</th><th>File system</th><th>Libero</th><th>Totale</th></tr>${ov.volumes
      .map((v) => `<tr><td class="mono">${esc(v.root)}</td><td>${esc(v.type)}</td><td>${esc(v.label)}</td><td>${esc(v.fs)}</td><td>${gb(v.free_gb)}</td><td>${gb(v.total_gb)}</td></tr>`)
      .join("")}</table>`
  );
  drawTasks(ov.tasks);
  clearTimeout(S.timer);
  if (ov.tasks.some((t) => t.status === "running")) S.timer = setTimeout(loadDisks, 1500);
}, "#cats");

function drawTasks(tasks) {
  if (!tasks.length) return say("#stasks", `<p class="muted">Nessuna operazione.</p>`);
  const A = { move: "spostamento", relink: "ricollegamento" };
  say(
    "#stasks",
    `<table class="t"><tr><th>Quando</th><th>Categoria</th><th>Operazione</th><th>Esito</th><th>Dettagli</th></tr>${tasks
      .map(
        (t) => `<tr><td>${when(t.created_at)}</td><td>${esc(t.kind)}</td><td>${esc(A[t.action] || t.action)}</td>
        <td><span class="pill ${t.status === "done" ? "ok-pill" : t.status === "failed" ? "bad-pill" : "warn-pill"}">${esc(
          { done: "completata", failed: "non riuscita", running: `in corso ${Math.round((t.progress || 0) * 100)}%` }[t.status] || t.status
        )}</span></td><td>${esc(t.error || t.message || "")}</td></tr>`
      )
      .join("")}</table>`
  );
}

function pick(kind) {
  q("#m_kind").value = kind;
  q("#m_dest").focus();
  q("#movecard").scrollIntoView({ behavior: "smooth" });
}

const checkDest = guard(async () => {
  const c = await api("/api/system/storage/check", json("POST", { path: q("#m_dest").value.trim(), kind: q("#m_kind").value }));
  const s = c.suitable[c.kind];
  say(
    "#m_out",
    `<p class="${s.ok ? "ok" : "bad"}">${s.ok ? "Cartella adatta" : "Cartella non adatta: " + esc(s.reasons.join("; "))}</p>
     <p class="muted">Disco ${esc((c.volume || {}).type || "?")} · libero ${gb(c.free_gb)} · latenza ${esc(c.latency_ms)} ms · scrittura ${esc(c.write_mbps)} MB/s · blocchi SQLite ${c.sqlite_lock_ok ? "funzionanti" : "NON funzionanti"}</p>
     ${c.suitable._note ? `<p class="muted">${esc(c.suitable._note.reasons[0])}</p>` : ""}`
  );
}, "#m_out");

const moveKind = guard(async () => {
  const kind = q("#m_kind").value,
    dest = q("#m_dest").value.trim();
  if (!confirm(`Copiare "${kind}" in ${dest}? I file vengono verificati con SHA-256; la cartella attuale non viene cancellata.`)) return;
  await api(`/api/system/storage/${kind}/move`, json("POST", { dest }));
  say("#m_out", `<p class="muted">Copia in corso…</p>`);
  loadDisks();
}, "#m_out");

const relink = guard(async (kind, path) => {
  if (!confirm(`Usare ${path} per "${kind}"? La cartella contiene il marcatore di questa installazione.`)) return;
  const r = await api(`/api/system/storage/${kind}/relink`, json("POST", { path, confirm: true }));
  showError(`Ricollegato. Lavori ripresi: ${r.requeued_jobs}`);
  loadDisks();
});

// ------------------------------------------------------------------------------------------- offline
const STATUS = { ok: ["Funziona offline", "ok"], ready: ["Pronto (motori locali)", "ready"], not_available: ["Non disponibile", "non"], failed: ["Errore", "insufficiente"] };
const badge = (s) => `<span class="lv lv-${STATUS[s] ? STATUS[s][1] : "non"}">${esc(STATUS[s] ? STATUS[s][0] : s)}</span>`;

function drawResults(rows, at) {
  if (!rows || !rows.length) return say("#off_res", `<p class="muted">Nessuna verifica eseguita.</p>`);
  say(
    "#off_res",
    `${at ? `<p class="muted">Ultima verifica: ${when(at)}</p>` : ""}<div class="fn-grid">${rows
      .map(
        (r) => `<div class="fn"><h3>${esc(r.label)} ${badge(r.status)}</h3><p>${esc(r.message)}</p>${
          r.blocked_connections ? `<p class="bad">Connessioni esterne tentate: ${r.blocked_connections} (${esc((r.hosts || []).join(", "))})</p>` : ""
        }</div>`
      )
      .join("")}</div>`
  );
}

const loadOffline = guard(async () => {
  const s = await api("/api/system/offline");
  q("#off_mode").checked = s.offline;
  say(
    "#off_blocked",
    s.blocked.length
      ? `<p class="muted">Connessioni bloccate di recente: ${s.blocked.slice(-8).map((b) => esc(b.host)).join(", ")}</p>`
      : `<p class="muted">Nessuna connessione esterna bloccata in questa sessione.</p>`
  );
  drawResults(s.last_run && s.last_run.results, s.last_run && s.last_run.at);
}, "#off_blocked");

const setOffline = guard(async (on) => {
  await api("/api/system/offline", json("PUT", { offline: on }));
  showError(on ? "Modalita offline attiva" : "Modalita offline disattivata");
  loadOffline();
});

const verifyOffline = guard(async () => {
  const heavy = q("#off_heavy").checked;
  say("#off_out", `<p class="muted">Verifica in corso${heavy ? " (con le generazioni: alcuni minuti)" : ""}…</p>`);
  const r = await api("/api/system/offline/verify", json("POST", { heavy }));
  const s = r.summary;
  say(
    "#off_out",
    `<p class="${s.failed ? "bad" : "ok"}">${s.ok} funzioni provate offline, ${s.ready} pronte, ${s.not_available} non disponibili, ${s.failed} con errori · connessioni esterne tentate: ${r.network_attempts} · ${r.seconds} s</p>`
  );
  drawResults(r.results);
}, "#off_out");

// ------------------------------------------------------------------------------------------- backup
const loadBackup = guard(async () => {
  const d = await api("/api/system/backups/restore-tests");
  q("#b_hours").value = d.plan.auto_hours;
  q("#b_days").value = d.plan.restore_test_days;
  q("#b_ret").value = d.plan.retention;
  say("#b_last", d.last_auto_backup ? `Ultimo backup automatico: ${when(d.last_auto_backup.created_at)}` : "Nessun backup automatico ancora.");
  say(
    "#b_tests",
    d.tests.length
      ? `<table class="t"><tr><th>Quando</th><th>Backup</th><th>Avvio</th><th>Esito</th><th>Controlli</th></tr>${d.tests
          .map(
            (t) => `<tr><td>${when(t.created_at)}</td><td class="mono">${esc(t.backup_id)}</td><td>${esc({ manual: "manuale", scheduled: "pianificato", offline_check: "verifica offline" }[t.trigger] || t.trigger)}</td>
            <td><span class="pill ${t.status === "ok" ? "ok-pill" : "bad-pill"}">${esc(t.status === "ok" ? "superata" : "non superata")}</span></td>
            <td class="muted small">${t.problems && t.problems.length ? esc(t.problems.join("; ")) : `integrita ${esc((t.checks || {}).integrity)} · progetti ${esc(((t.checks || {}).counts || {}).projects)} · asset ${esc((t.checks || {}).assets_restored)} · ${esc(t.duration_s)} s`}</td></tr>`
          )
          .join("")}</table>`
      : `<p class="muted">Nessuna prova di ripristino ancora.</p>`
  );
}, "#b_tests");

const savePlan = guard(async () => {
  await api("/api/system/backups/plan", json("PUT", { auto_hours: +q("#b_hours").value, restore_test_days: +q("#b_days").value, retention: +q("#b_ret").value }));
  say("#b_out", `<p class="ok">Pianificazione salvata.</p>`);
}, "#b_out");

const restoreTest = guard(async () => {
  say("#b_out", `<p class="muted">Ripristino di prova in una cartella temporanea…</p>`);
  const r = await api("/api/system/backups/restore-test", { method: "POST" });
  say("#b_out", `<p class="${r.ok ? "ok" : "bad"}">${r.ok ? "Ripristino riuscito" : "Ripristino NON riuscito: " + esc(r.problems.join("; "))} (${esc(r.backup_id)}, ${esc(r.duration_s)} s)</p>`);
  loadBackup();
}, "#b_out");

tab(qs.get("tab") || "disks");
