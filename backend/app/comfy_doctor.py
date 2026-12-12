"""Diagnosi e riparazione di ComfyUI dall'interfaccia (Sistema > Motori > ComfyUI).

Raccoglie in un posto solo quello che serve per capire perche ComfyUI non parte: stato del motore, come e stato
installato (PyTorch, argomenti di avvio), stato nel launcher e le ultime righe dei log. Da qui si puo anche
riavviare ComfyUI o rifarne l'ambiente (finestra separata con installer/repair_comfyui.ps1), senza cercare file.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from . import settings

# righe che spiegano un avvio non riuscito, dalla piu specifica: (espressione, causa, cosa fare)
KNOWN = [
    (r"unrecognized arguments: --directml", "ComfyUI e ancora configurato per DirectML, non piu supportato", "repair"),
    (r"hipErrorNoBinaryForGpu|HIP error|hipError|ROCm|amdhip", "PyTorch ROCm non funziona con questa GPU/driver", "repair_cpu"),
    (r"Torch not compiled with CUDA|CUDA error|no kernel image", "PyTorch non riesce a usare la GPU", "repair_cpu"),
    (r"out of memory|OutOfMemory", "memoria della GPU esaurita all'avvio", "restart"),
    (r"address already in use|Errno 10048|only one usage of each socket", "la porta 8188 e gia occupata da un altro programma", "restart"),
    (r"ModuleNotFoundError|ImportError|DLL load failed", "mancano pacchetti nell'ambiente di ComfyUI", "repair"),
    (r"Access is denied|Accesso negato|PermissionError", "Windows o l'antivirus bloccano ComfyUI", "defender"),
]
ACTIONS = {
    "repair": "Premi RIPARA COMFYUI: rifa l'ambiente (PyTorch per la tua GPU, oppure CPU) e lo riavvia.",
    "repair_cpu": "Lo Studio passa da solo alla GPU in modalita sicura e, se serve, alla CPU (piu lenta ma stabile). "
    "Dopo un aggiornamento del driver premi RIPROVA LA GPU.",
    "restart": "Chiudi i programmi che usano la GPU o la porta 8188 e premi RIAVVIA COMFYUI.",
    "defender": "Esegui INSTALLA.bat -EsclusioneDefender (oppure aggiungi l'esclusione in Sicurezza di Windows).",
    "install": "ComfyUI non e installato: esegui AGGIORNA.bat -Profili COMIC.",
    "launcher": "Lo Studio non ha avviato ComfyUI: premi RIAVVIA COMFYUI.",
}
_repair_state = {"running": False, "started_at": None, "rc": None}


def _lock_entry() -> dict:
    try:
        f = settings.path("tools") / "components.lock.json"
        return json.loads(f.read_text(encoding="utf-8")).get("components", {}).get("comfyui") or {}
    except (OSError, ValueError):
        return {}


def _tail(name: str, n: int = 60, last_start: bool = False) -> list[str]:
    f = settings.path("logs") / name
    try:
        with open(f, "rb") as fh:
            fh.seek(max(0, f.stat().st_size - 200_000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    if last_start:
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].startswith("==== ") and " avvio " in lines[i]:
                lines = lines[i:]
                break
    return [_redact(x) for x in lines[-n:]]


def _redact(line: str) -> str:
    return re.sub(r"(?i)([A-Z]:\\Users\\)[^\\]+", r"\1<utente>", line)


def _supervisor() -> dict | None:
    try:
        info = json.loads((settings.path("logs") / "supervisor.json").read_text(encoding="utf-8"))
        return info if info.get("control_url") and info.get("token") else None
    except (OSError, ValueError):
        return None


def _control(method: str, path: str, timeout: float = 20) -> dict | None:
    sv = _supervisor()
    if not sv:
        return None
    try:
        r = httpx.request(method, sv["control_url"] + path, headers={"X-LACS-Token": sv["token"]}, timeout=timeout)
        return r.json() if r.status_code < 500 else None
    except (httpx.HTTPError, ValueError):
        return None


def _launcher_service() -> dict | None:
    st = _control("GET", "/v1/status", 5)
    if not st:
        return None
    for s in st.get("services") or []:
        if s.get("name") == "comfyui":
            return {k: s.get(k) for k in ("state", "last_error", "restarts", "started_at", "healthy_at")}
    return {"state": "assente", "last_error": "ComfyUI non e tra i servizi avviati dallo Studio"}


def diagnose() -> dict:
    from . import providers

    health = providers.comfyui().health()
    e = _lock_entry()
    log = _tail("comfyui.log", 80, last_start=True)
    repair = _tail("repair.log", 40)
    svc = _launcher_service()
    cause, action = None, None
    if health.get("ok"):
        cause = "ComfyUI e attivo"
    elif not e:
        cause, action = "ComfyUI non risulta installato", "install"
    elif e.get("backend") == "directml" or "--directml" in (e.get("launch_args") or []):
        cause, action = "ComfyUI e ancora configurato per DirectML, non piu supportato", "repair"
    elif e.get("python") and not Path(e["python"]).exists():
        cause, action = "manca l'ambiente Python di ComfyUI", "repair"
    else:
        text = "\n".join(log)
        for rx, c, a in KNOWN:
            if re.search(rx, text, re.I):
                cause, action = c, a
                break
        if not cause and svc and svc.get("state") in ("assente", "stopped", "missing"):
            cause, action = "lo Studio non ha avviato ComfyUI", "launcher"
        if not cause:
            last = next((x for x in reversed(log) if x.strip() and not x.startswith("====")), "")
            cause = "ComfyUI si chiude all'avvio" + (f": {last.strip()[:200]}" if last else "")
            action = "repair"
    if _repair_state["running"]:
        cause, action = "riparazione in corso in una finestra separata", None
    from . import comfy_runtime

    lvl = comfy_runtime.level() if e else 0
    return {
        "ok": bool(health.get("ok")),
        "cause": cause,
        "action": ACTIONS.get(action) if action else None,
        "action_id": action,
        "health_error": health.get("error"),
        "install": {
            "versione": e.get("version"),
            "pytorch": e.get("torch"),
            "backend": e.get("backend"),
            "argomenti": e.get("launch_args"),
            "python_presente": bool(e.get("python")) and Path(e.get("python", "")).exists(),
        },
        "launcher": svc,
        "modalita": comfy_runtime.LEVEL_LABEL.get(lvl),
        "livello": lvl,
        "ripiego": e.get("fallback_reason"),
        "gpu_disponibile": (e.get("gpu_backend") or e.get("backend")) in ("cuda", "rocm"),
        "repair": dict(_repair_state),
        "can_repair": sys.platform == "win32" and (settings.APP_ROOT / "installer" / "repair_comfyui.ps1").exists(),
        "log_comfyui": log,
        "log_riparazione": repair,
    }


def report_text() -> str:
    d = diagnose()
    out = [
        f"DIAGNOSI COMFYUI - Local AI Creative Studio {settings.app_version()}",
        f"Stato: {'attivo' if d['ok'] else 'NON ATTIVO'}",
        f"Causa: {d['cause']}",
        f"Cosa fare: {d['action'] or '-'}",
        f"Errore del controllo: {d['health_error'] or '-'}",
        "Installazione: " + json.dumps(d["install"], ensure_ascii=False),
        "Launcher: " + json.dumps(d["launcher"], ensure_ascii=False),
        f"Modalita: {d['modalita']} (livello {d['livello']}) - ripiego: {d['ripiego'] or '-'}",
        "",
        "--- comfyui.log (ultimo avvio) ---",
        *d["log_comfyui"],
        "",
        "--- repair.log ---",
        *d["log_riparazione"],
    ]
    return "\n".join(out)


def restart() -> dict:
    r = _control("POST", "/v1/services/comfyui/restart")
    if r is None:
        return {"ok": False, "message": "Lo Studio non e stato avviato dall'app desktop: chiudilo e riaprilo"}
    if r.get("error"):
        return {"ok": False, "message": "ComfyUI non e installato o va riparato: premi RIPARA COMFYUI"}
    return {"ok": True, "message": "Riavvio di ComfyUI in corso: puo richiedere fino a 4 minuti"}


def repair(cpu: bool = False) -> dict:
    if sys.platform != "win32":
        return {"ok": False, "message": "La riparazione si fa su Windows (RIPARA_COMFYUI.bat)"}
    if _repair_state["running"]:
        return {"ok": False, "message": "Riparazione gia in corso"}
    script = settings.APP_ROOT / "installer" / "repair_comfyui.ps1"
    _control("POST", "/v1/services/comfyui/stop", 30)  # i file dell'ambiente non devono essere in uso
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-DaLauncher", "-Forza"]
    if cpu:
        args += ["-Backend", "cpu"]
    p = subprocess.Popen(args, cwd=str(settings.APP_ROOT), env=dict(os.environ), creationflags=0x00000010)  # nuova console
    _repair_state.update(running=True, started_at=time.time(), rc=None)

    def wait():
        rc = p.wait()
        _repair_state.update(running=False, rc=rc)
        if rc == 0:
            restart()

    threading.Thread(target=wait, daemon=True).start()
    return {"ok": True, "message": "Riparazione avviata in una finestra separata (10-15 minuti): poi ComfyUI riparte da solo"}


def retry_gpu() -> dict:
    """Torna alla GPU con le impostazioni normali (per esempio dopo un aggiornamento del driver)."""
    from . import comfy_runtime

    comfy_runtime.set_level(0, "riprova della GPU richiesta dall'utente")
    r = restart()
    return {**r, "message": "ComfyUI torna sulla GPU: " + r["message"]}
