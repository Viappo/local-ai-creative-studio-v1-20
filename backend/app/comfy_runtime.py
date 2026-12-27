"""Modalita di esecuzione di ComfyUI con ripiego automatico quando la GPU si blocca.

Su alcune GPU (per esempio RX 6600 con PyTorch ROCm per Windows) un calcolo di prova passa ma SDXL si blocca con
"hipErrorLaunchFailure" / "unspecified launch failure": spesso e il limite di tempo dei driver Windows (TDR) su
kernel lunghi o la VRAM piena. Invece di fermarsi, lo Studio scende di un livello e riavvia ComfyUI da solo:

  0  GPU, impostazioni normali
  1  GPU in modalita sicura: attenzione a blocchi (--use-split-cross-attention) e --lowvram (kernel piu corti,
     meno VRAM), VAE in fp32
  2  CPU (--cpu): sempre funzionante, piu lenta; vignette a risoluzione ridotta

Il livello e gli argomenti originali restano nell'installazione (components.lock.json): RIPROVA LA GPU in
Sistema > Motori torna al livello 0 (per esempio dopo un aggiornamento del driver).
"""

from __future__ import annotations

import json
import os
import re
import time

from . import settings

BASE = ["--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"]
SAFE = ["--use-split-cross-attention", "--lowvram", "--fp32-vae", "--disable-smart-memory"]
GPU_CRASH = re.compile(
    r"hipError|HIP error|CUDA error|launch failure|device-side assert|out of memory|OutOfMemory|"
    r"Tempo massimo superato|ComfyUI non raggiungibile|Connection refused|ConnectError|RemoteProtocolError",
    re.I,
)
# blocchi della GPU che si vedono gia all'avvio di ComfyUI (nel log dell'ultimo avvio)
START_CRASH = re.compile(
    r"hipError|HIP error|CUDA error|launch failure|device-side assert|out of memory|OutOfMemory|"
    r"no kernel image|Torch not compiled with CUDA|amdhip|AMDGPU|access violation",
    re.I,
)
LEVEL_LABEL = {0: "GPU", 1: "GPU in modalita sicura", 2: "CPU"}


def _lock_file():
    return settings.path("tools") / "components.lock.json"


def _read() -> dict:
    try:
        return json.loads(_lock_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(lock: dict) -> None:
    f = _lock_file()
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, f)


def entry() -> dict:
    return (_read().get("components") or {}).get("comfyui") or {}


def level() -> int:
    e = entry()
    if e.get("fallback_level") is not None:
        return int(e["fallback_level"])
    return 2 if e.get("backend") == "cpu" else 0


def is_gpu_crash(err: str | None) -> bool:
    return bool(err and GPU_CRASH.search(err))


def set_level(n: int, reason: str = "") -> dict:
    lock = _read()
    e = (lock.get("components") or {}).get("comfyui")
    if not e:
        return {}
    if "gpu_launch_args" not in e:  # argomenti dell'installazione, per tornare alla GPU
        # 1.45: senza "--cpu", altrimenti dopo un ripiego "tornare alla GPU" lasciava ComfyUI sulla CPU
        e["gpu_launch_args"] = [a for a in (e.get("launch_args") or BASE) if a != "--cpu"]
        e["gpu_backend"] = e.get("backend") or "cpu"
    gpu_args = [a for a in e["gpu_launch_args"] if a != "--cpu"]
    if n <= 0:
        e["launch_args"], e["backend"] = list(e["gpu_launch_args"]), e["gpu_backend"]
    elif n == 1:
        e["launch_args"] = gpu_args + [a for a in SAFE if a not in gpu_args]
        e["backend"] = e["gpu_backend"]
    else:
        e["launch_args"], e["backend"] = BASE + ["--cpu"], "cpu"
    e["fallback_level"] = max(0, min(2, n))
    e["fallback_reason"] = reason[:300]
    e["fallback_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    _write(lock)
    return e


def wait_healthy(seconds: int = 300) -> bool:
    from . import providers

    end = time.time() + seconds
    while time.time() < end:
        if providers.comfyui().health().get("ok"):
            return True
        time.sleep(3)
    return False


def can_restart() -> bool:
    from . import comfy_doctor

    return comfy_doctor._supervisor() is not None


def restart(wait: int = 300) -> bool:
    """Riavvio tramite il supervisore dello Studio (rilegge gli argomenti dal lock); True se torna attivo."""
    from . import comfy_doctor

    r = comfy_doctor.restart()
    if not r.get("ok"):
        return False
    return wait_healthy(wait)


def degrade(reason: str) -> dict:
    """Scende di un livello (GPU -> GPU sicura -> CPU) e riavvia ComfyUI. Restituisce l'esito per i messaggi."""
    cur = level()
    if not can_restart():
        return {"ok": False, "level": cur, "message": "ComfyUI si e bloccato: chiudi e riapri lo Studio"}
    if cur >= 2:
        return {"ok": False, "level": cur, "message": "ComfyUI e gia sulla CPU"}
    nxt = cur + 1
    if entry().get("backend") == "cpu" and nxt < 2:
        nxt = 2
    set_level(nxt, reason)
    ok = restart()
    return {
        "ok": ok,
        "level": nxt,
        "message": f"ComfyUI si e bloccato sulla GPU ({reason[:120]}): passo a {LEVEL_LABEL[nxt]} e riprendo"
        + ("" if ok else ". ComfyUI non e ripartito: chiudi e riapri lo Studio"),
    }


def startup_crash() -> str | None:
    """Riga del log dell'ultimo avvio che mostra un blocco della GPU (per esempio hipErrorLaunchFailure), se c'e."""
    from . import comfy_doctor

    for line in reversed(comfy_doctor._tail("comfyui.log", 400, last_start=True)):
        if START_CRASH.search(line):
            return line.strip()[:300]
    return None


_watch = {"last": 0.0}


def repairing() -> bool:
    from . import comfy_doctor

    return bool(comfy_doctor._repair_state.get("running"))


def watchdog(now: float | None = None) -> dict | None:
    """Controllo periodico (worker): se ComfyUI non risponde perche la GPU si e bloccata gia all'avvio, scende da solo
    a GPU sicura e poi a CPU, senza aspettare che parta un disegno e senza pulsanti da premere."""
    from . import providers

    now = now or time.time()
    if now - _watch["last"] < 60 or not entry() or level() >= 2 or not can_restart() or repairing():
        return None
    _watch["last"] = now
    if providers.comfyui().health().get("ok"):
        return None
    crash = startup_crash()
    if not crash:
        return None
    return degrade(crash)


def ensure_running() -> bool:
    """ComfyUI deve rispondere prima di disegnare: riavvio, poi un livello piu sicuro, poi la CPU."""
    from . import providers

    if providers.comfyui().health().get("ok"):
        return True
    if repairing():
        return False  # 1.45: durante RIPARA COMFYUI non si riavvia nulla (i file dell'ambiente sono in uso)
    if not can_restart():
        return False  # Studio non avviato dall'app desktop: nessun supervisore a cui chiedere il riavvio
    crash = startup_crash()
    if crash and level() < 2:  # la GPU si blocca gia all'avvio: un riavvio uguale non serve, si scende subito
        if degrade(crash)["ok"]:
            return True
    elif restart():
        return True
    while level() < 2:
        if degrade("ComfyUI non risponde")["ok"]:
            return True
    return False
