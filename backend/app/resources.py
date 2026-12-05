"""Gestione risorse GPU (sez. 38): verifica preventiva, coda dei lavori GPU, rilascio della memoria.

- preflight: prima di avviare un workflow si stimano VRAM e RAM dai requisiti dei suoi modelli e si confrontano
  con l'hardware. Se il lavoro non puo girare (VRAM insufficiente senza ripiego su CPU, backend assente) viene
  bloccato con un errore chiaro invece di finire in "out of memory" a meta; se e al limite parte con un avviso.
- gpu_slot: al massimo `limits.gpu_jobs` lavori GPU insieme (predefinito 1), gli altri aspettano in coda.
- release: libera la VRAM chiedendo a ComfyUI di scaricare i modelli e a Ollama di scaricare quelli in memoria.
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager

from . import compat, core, providers, settings
from .errors import InsufficientResources, InvalidInput, StudioError

DEFAULT_LIMITS = {"gpu_jobs": 1, "vram_policy": "block", "free_after_job": False, "queue_timeout_s": 3600}
_state_lock = threading.Lock()
_sem: threading.BoundedSemaphore | None = None
_sem_size = 0
_active: dict[str, dict] = {}
_waiting: dict[str, dict] = {}
_last: list[dict] = []


def limits() -> dict:
    return {**DEFAULT_LIMITS, **(settings.load().get("limits") or {})}


def preflight(name: str, model_files: list[str], hw: dict | None = None, policy: str | None = None) -> dict:
    """Stima delle risorse per un workflow; solleva InsufficientResources se non puo girare."""
    req = compat.workflow_requirements(model_files)
    hw = hw or compat.machine()
    ev = compat.evaluate(req, hw)
    s = compat.summary(hw)
    warnings = list(ev["notes"])
    if ev["level"] == "ok" and s["vram_free_gb"] is not None and req["vram_gb"] and s["vram_free_gb"] < req["vram_gb"]:
        ev["level"] = "limite"
        warnings.append(
            f"VRAM libera ora {s['vram_free_gb']:g} GB < {req['vram_gb']:g} GB stimati: altri programmi la occupano"
        )
    out = {
        "workflow": name,
        "level": ev["level"],
        "label": compat.LEVEL_LABEL[ev["level"]],
        "backend": ev["backend"],
        "estimate": {k: req[k] for k in ("vram_gb", "vram_rec_gb", "ram_gb")},
        "machine": s,
        "warnings": warnings,
        "components": req["components"],
        "at": core.now(),
    }
    _last.insert(0, out)
    del _last[20:]
    pol = policy or limits()["vram_policy"]
    if ev["level"] in ("insufficiente", "non supportato") and pol == "block":
        raise InsufficientResources(
            f"Risorse insufficienti per '{name}': " + "; ".join(warnings),
            hint="Scegli un workflow piu leggero o un profilo inferiore (Modelli e hardware > Compatibilita); "
            "per provare comunque imposta 'Solo avviso' in Modelli e hardware > Risorse.",
            details={"preflight": out},
        )
    return out


def _semaphore():
    global _sem, _sem_size
    n = max(1, int(limits()["gpu_jobs"]))
    with _state_lock:
        if _sem is None or (n != _sem_size and not _active):
            _sem, _sem_size = threading.BoundedSemaphore(n), n
        return _sem


@contextmanager
def gpu_slot(label: str, project_id: str | None = None):
    """Coda dei lavori GPU: un lavoro alla volta (o quanti indicati in limits.gpu_jobs)."""
    sem = _semaphore()
    key = core.uid()
    info = {"label": label, "project_id": project_id, "since": core.now()}
    _waiting[key] = info
    try:
        if not sem.acquire(timeout=float(limits()["queue_timeout_s"])):
            raise InsufficientResources("La GPU e occupata da troppo tempo da altri lavori: riprova piu tardi")
    finally:
        _waiting.pop(key, None)
    _active[key] = {**info, "started": core.now(), "t0": time.time()}
    try:
        yield
    finally:
        _active.pop(key, None)
        sem.release()
        if limits()["free_after_job"] and not _active:
            try:
                release()
            except Exception:  # noqa: BLE001 - il rilascio e un'ottimizzazione
                pass


def release() -> dict:
    """Libera la VRAM: ComfyUI scarica i modelli, Ollama scarica quelli tenuti in memoria."""
    out = {"comfyui": None, "ollama": []}
    try:
        out["comfyui"] = providers.comfyui().free()
    except StudioError as e:
        out["comfyui"] = {"ok": False, "error": e.message}
    try:
        out["ollama"] = providers.ollama().unload_all()
    except StudioError as e:
        out["ollama"] = {"ok": False, "error": e.message}
    return out


def status() -> dict:
    hw = compat.machine()
    return {
        "limits": limits(),
        "active": [
            {k: v for k, v in a.items() if k != "t0"} | {"running_s": round(time.time() - a["t0"])}
            for a in _active.values()
        ],
        "waiting": list(_waiting.values()),
        "machine": compat.summary(hw),
        "recent_preflight": _last[:10],
    }


def set_limits(patch: dict) -> dict:
    clean = {}
    if "gpu_jobs" in patch:
        n = int(patch["gpu_jobs"])
        if not 1 <= n <= 4:
            raise InvalidInput("gpu_jobs deve essere tra 1 e 4")
        clean["gpu_jobs"] = n
    if "vram_policy" in patch:
        if patch["vram_policy"] not in ("block", "warn"):
            raise InvalidInput("vram_policy: block oppure warn")
        clean["vram_policy"] = patch["vram_policy"]
    if "free_after_job" in patch:
        clean["free_after_job"] = bool(patch["free_after_job"])
    if "queue_timeout_s" in patch:
        clean["queue_timeout_s"] = max(60, min(86400, int(patch["queue_timeout_s"])))
    settings.save({"limits": clean})
    return limits()
