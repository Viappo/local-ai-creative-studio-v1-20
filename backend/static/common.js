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
