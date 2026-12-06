// Funzioni condivise da tutte le pagine: escape HTML, messaggi d'errore leggibili, avvisi.
window.esc = function (s) {
  return String(s ?? "").replace(/[&<>"'`]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#96;" })[c]);
};
window.errMsg = function (j) {
  if (j && typeof j === "object") {
    if (j.message) return j.message + (j.hint ? "\n" + j.hint : "");
    if (j.detail) return typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    return JSON.stringify(j);
  }
  return String(j || "Errore sconosciuto");
};
window.showError = function (msg) {
  let box = document.getElementById("lacs-toast");
  if (!box) {
    box = document.createElement("div");
    box.id = "lacs-toast";
    box.setAttribute("role", "alert");
    box.style.cssText =
      "position:fixed;right:16px;bottom:16px;max-width:460px;z-index:9999;background:#3a1218;color:#fff;" +
      "border:1px solid #c0392b;border-radius:8px;padding:12px 36px 12px 14px;font:14px/1.4 system-ui,sans-serif;white-space:pre-line;box-shadow:0 6px 24px #0008";
    const x = document.createElement("button");
    x.textContent = "×";
    x.setAttribute("aria-label", "Chiudi");
    x.style.cssText = "position:absolute;top:4px;right:8px;background:none;border:0;color:#fff;font-size:20px;cursor:pointer";
    x.onclick = () => box.remove();
    box.appendChild(x);
    box.appendChild(document.createElement("span"));
    document.body.appendChild(box);
  }
  box.lastChild.textContent = msg;
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => box && box.remove(), 12000);
};
window.addEventListener("unhandledrejection", (e) => showError(e.reason && e.reason.message ? e.reason.message : String(e.reason)));
window.addEventListener("error", (e) => e.message && showError(e.message));

// Barra di navigazione globale (P9): progetti, studi del progetto aperto, sistema, modelli e hardware,
// con lo stato della coda GPU. Si inserisce da sola in ogni pagina tranne la dashboard (che ha la barra laterale).
(function () {
  const STUDIOS = [
    ["regia", "Regia"], ["book", "Libro"], ["board", "Tavole"], ["batch", "Fumetto"], ["audio", "Audio"], ["music", "Musica"],
    ["film", "Film"], ["anim", "Animazione"], ["game", "Gioco"], ["media", "Media"], ["qc", "Dipendenze e QC"],
    ["chat", "Agenti"], ["advanced", "Avanzato"],
  ];
  function build() {
    const page = (location.pathname.split("/").pop() || "index.html").replace(".html", "");
    if (page === "index" || page === "" || document.getElementById("lacs-nav")) return;
    const pid = new URLSearchParams(location.search).get("project") || sessionStorage.getItem("lacs-pid");
    try {
      if (new URLSearchParams(location.search).get("project")) sessionStorage.setItem("lacs-pid", pid);
    } catch (e) {}
    const a = (href, label, on) => `<a href="${href}"${on ? ' class="on" aria-current="page"' : ""}>${esc(label)}</a>`;
    let html = `<span class="brand">LACS</span>` + a("/", "Progetti", false);
    if (pid) {
      const p = "?project=" + encodeURIComponent(pid);
      html += `<span class="sep">│</span>` + STUDIOS.map(([f, l]) => a(`/static/${f}.html${p}`, l, page === f)).join("");
    }
    html += `<span class="grow"></span>` + a("/static/system.html", "Sistema", page === "system");
    html += a("/static/models.html", "Modelli e hardware", page === "models");
    html += a("/static/storage.html", "Dischi e offline", page === "storage");
    html += a("/static/collaudo.html", "Collaudo", page === "collaudo");
    html += `<span id="lacs-gpu" class="gpu" title="Coda dei lavori GPU"></span>`;
    const nav = document.createElement("div");
    nav.id = "lacs-nav";
    nav.setAttribute("role", "navigation");
    nav.innerHTML = html;
    const st = document.createElement("style");
    st.textContent =
      "body{display:block!important}#lacs-nav{position:sticky;top:0;z-index:50;display:flex;gap:2px;align-items:center;flex-wrap:wrap;padding:6px 14px;" +
      "background:#050912ee;border-bottom:1px solid #1d2c42;font:13px Segoe UI,system-ui,sans-serif;backdrop-filter:blur(6px)}" +
      "#lacs-nav a{color:#a9bdd6;text-decoration:none;padding:5px 9px;border-radius:6px}#lacs-nav a:hover{background:#13213a;color:#fff}" +
      "#lacs-nav a.on{background:#38d9ff;color:#04111f;font-weight:700}#lacs-nav .brand{color:#38d9ff;font-weight:800;margin-right:8px;letter-spacing:1px}" +
      "#lacs-nav .sep{color:#2b3f5a;margin:0 4px}#lacs-nav .grow{flex:1}#lacs-nav .gpu{margin-left:8px;font-size:12px;padding:3px 8px;border-radius:10px;background:#12452b}" +
      "#lacs-nav .gpu.busy{background:#4a3a10}";
    document.head.appendChild(st);
    document.body.insertBefore(nav, document.body.firstChild);
    const poll = async () => {
      try {
        const r = await fetch("/api/system/resources");
        if (!r.ok) return;
        const s = await r.json(), el = document.getElementById("lacs-gpu");
        const n = s.active.length, w = s.waiting.length;
        el.textContent = n ? `GPU: ${n} in corso${w ? ", " + w + " in coda" : ""}` : "GPU libera";
        el.className = "gpu" + (n ? " busy" : "");
        el.title = n ? s.active.map((x) => x.label).join(", ") : "Nessun lavoro GPU in corso";
      } catch (e) {}
    };
    poll();
    setInterval(poll, 10000);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
