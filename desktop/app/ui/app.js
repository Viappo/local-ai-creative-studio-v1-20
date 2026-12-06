// Pagina interna dell'app desktop: avanzamento dell'avvio, stato dei servizi, guasti e ripristino, chiusura.
const invoke = (cmd, args) => window.__TAURI__.core.invoke(cmd, args);
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const view = new URLSearchParams(location.search).get("view") || "start";

const NAMES = { ollama: "Ollama (LLM)", comfyui: "ComfyUI (immagini, video, audio)", backend: "Backend dello Studio", worker: "Worker dei lavori" };
const STATES = {
  pending: ["In attesa", "off"], starting: ["Avvio…", "warn"], ready: ["Attivo", "ok"], unhealthy: ["Non risponde", "bad"],
  crashed: ["Caduto, riavvio…", "warn"], gave_up: ["Fermo dopo troppe cadute", "bad"], stopped: ["Arrestato", "off"],
  external: ["Gia attivo", "ok"], missing: ["Non installato", "off"], failed: ["Avvio non riuscito", "bad"],
};
const OVERALL = {
  starting: ["Avvio in corso", "warn"], ready: ["Pronto", "ok"], degraded: ["Funziona in parte", "warn"],
  failed: ["Avvio non riuscito", "bad"], stopping: ["Arresto…", "warn"], stopped: ["Arrestato", "off"],
};
let openLog = null, autoOpenDone = false, busy = false;

async function act(cmd, args) {
  if (busy) return;
  busy = true;
  try {
    if (cmd === "quit_app") $("closing").classList.remove("hidden");
    await invoke(cmd, args || {});
  } catch (e) {
    banner("bad", String(e));
  } finally {
    busy = false;
    refresh();
  }
}

function banner(kind, html) {
  const b = $("banner");
  if (!html) return b.classList.add("hidden");
  b.className = "banner " + kind;
  b.innerHTML = html;
}

async function showLog(name) {
  openLog = name;
  $("logcard").classList.remove("hidden");
  $("logname").textContent = NAMES[name] || name;
  try {
    const r = await invoke("read_log", { name, tail: 300 });
    const pre = $("log");
    pre.textContent = (r.lines || []).join("\n") || "(log vuoto)";
    pre.scrollTop = pre.scrollHeight;
  } catch (e) {
    $("log").textContent = String(e);
  }
}
function closeLog() {
  openLog = null;
  $("logcard").classList.add("hidden");
}

async function setTray(v) {
  try {
    await invoke("set_close_to_tray", { value: v });
  } catch (e) {
    banner("bad", esc(e));
  }
}

function render(d) {
  const st = d.status;
  $("sub").textContent = `Versione ${d.version}` + (st && st.app_url ? ` · ${st.app_url}` : "");
  $("tray").checked = !!(d.settings && d.settings.close_to_tray);
  $("paths").textContent = `Dati e log: ${d.home}`;
  if (d.quitting) $("closing").classList.remove("hidden");

  const svcs = (st && st.services) || [];
  const ov = (st && st.state) || (d.phase === "error" ? "failed" : "starting");
  const [ovLabel, ovKind] = OVERALL[ov] || [ov, "off"];
  $("overall").textContent = ovLabel;
  $("overall").className = "pill " + ovKind;
  $("title").textContent = view === "status" || d.phase === "running" ? "Stato dei servizi" : "Avvio dei servizi";

  const done = svcs.filter((s) => ["ready", "external"].includes(s.state) || (s.optional && s.state === "missing")).length;
  $("bar").style.width = (svcs.length ? Math.max(5, Math.round((done / svcs.length) * 100)) : 5) + "%";

  $("services").innerHTML = svcs.length
    ? svcs
        .map((s) => {
          let [lab, kind] = STATES[s.state] || [s.state, "off"];
          if (s.state === "missing" && !s.optional) kind = "bad";
          const detail = s.last_error || (s.optional && s.state === "missing" ? "opzionale: le funzioni che lo usano restano bloccate" : s.pid ? `pid ${s.pid}` : "");
          return `<li><span class="dot ${kind}" aria-hidden="true"></span><span class="svc-name">${esc(NAMES[s.name] || s.name)}</span>
            <span><span class="pill ${kind}">${esc(lab)}</span>${s.restarts ? ` <span class="svc-detail">${s.restarts} riavvii</span>` : ""}<br><span class="svc-detail">${esc(detail)}</span></span>
            <span class="svc-acts"><button class="mini" onclick="showLog('${esc(s.name)}')">LOG</button>${
              s.managed && s.state !== "missing" ? `<button class="mini" onclick="act('restart_service',{name:'${esc(s.name)}'})">RIAVVIA</button>` : ""
            }</span></li>`;
        })
        .join("")
    : `<li><span class="dot warn"></span><span class="svc-name">Supervisore</span><span class="svc-detail">${esc(d.phase === "error" ? "non avviato" : "avvio del supervisore dei processi…")}</span><span class="svc-acts"><button class="mini" onclick="showLog('launcher')">LOG</button></span></li>`;

  const ready = ov === "ready" || ov === "degraded";
  $("b-open").classList.toggle("hidden", !ready);
  $("b-browser").classList.toggle("hidden", !ready);
  $("b-retry").classList.toggle("hidden", !(ov === "failed" || ov === "degraded" || d.phase === "error" || d.phase === "failed"));

  if (d.error && d.phase === "degraded")
    banner("warn", `<b>${esc(d.error)}</b><br>Lo Studio si riapre da solo appena il servizio torna attivo. Se non succede entro un paio di minuti, apri il log e premi RIPROVA.`);
  else if (d.error) banner("bad", `<b>${esc(d.error)}</b><br>Apri il log del servizio indicato, poi premi RIPROVA. Se il problema resta, esegui AGGIORNA.bat.`);
  else if (st && st.error) banner("bad", esc(st.error));
  else if (view === "status" && ov === "ready") banner("ok", "Tutti i servizi obbligatori sono attivi.");
  else banner();

  const rec = st && st.recovery;
  if (rec && rec.unclean_previous) {
    $("recovery").classList.remove("hidden");
    $("rec-text").textContent = `La sessione precedente non si era chiusa correttamente. Processi rimasti attivi arrestati: ${rec.orphans_stopped}. All'apertura lo Studio controlla l'integrita del database e riprende i lavori interrotti.`;
  }
  // all'avvio, appena pronto, l'app passa da sola allo Studio (lo fa anche il processo principale)
  if (view === "start" && ov === "ready" && !autoOpenDone && d.app_url) {
    autoOpenDone = true;
    invoke("open_studio").catch(() => {});
  }
}

async function refresh() {
  try {
    render(await invoke("desktop_state"));
    if (openLog) showLog(openLog);
  } catch (e) {
    banner("bad", esc(e));
  }
}

if (view === "closing") $("closing").classList.remove("hidden");
refresh();
setInterval(refresh, 900);
