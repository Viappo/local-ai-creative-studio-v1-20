"""Stato del worker (chi esegue i lavori in coda) letto dal suo battito in logs/worker_status.json.

Se il battito si ferma (worker chiuso o bloccato) e lo Studio e stato avviato dall'app desktop, si chiede al
supervisore di riavviarlo, al massimo una volta ogni 10 minuti."""

from __future__ import annotations

import json
import time

from . import core, settings

STALE_S = 120
_last_restart = {"at": 0.0}


def _read() -> dict | None:
    try:
        return json.loads((settings.path("logs") / "worker_status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _queue() -> dict:
    r = core.one(
        "SELECT SUM(status IN ('pending','retrying','ready')) waiting, SUM(status='running') running FROM jobs"
    ) or {}
    b = core.one("SELECT COUNT(*) n FROM comic_batch_runs WHERE status IN ('pending','running')") or {}
    return {"waiting": r.get("waiting") or 0, "running": r.get("running") or 0, "batches": b.get("n") or 0}


def _restart() -> bool:
    from . import comfy_doctor

    if time.time() - _last_restart["at"] < 600:
        return False
    _last_restart["at"] = time.time()
    return comfy_doctor._control("POST", "/v1/services/worker/restart") is not None


def status(auto_restart: bool = True) -> dict:
    s = _read()
    q = _queue()
    now = time.time()
    alive = bool(s) and now - float(s.get("at") or 0) < STALE_S
    out = {"ok": alive, "queue": q, "restarted": False}
    if s:
        out.update(
            pid=s.get("pid"),
            doing=s.get("doing"),
            project_id=s.get("project_id"),
            since=s.get("since"),
            busy_s=int(now - float(s.get("since") or now)),
            last_beat_s=int(now - float(s.get("at") or 0)),
        )
    if alive:
        idle = (s.get("doing") or "").startswith("in attesa")
        out["message"] = "Pronto: nessun lavoro in corso" if idle else f"Sta lavorando: {s.get('doing')}"
        if q["waiting"] and q["batches"]:
            out["message"] += (
                " (fumetti e altre pipeline si alternano: i lavori in coda partono tra una vignetta e l'altra)"
            )
        return out
    out["error"] = (
        "Il worker che esegue i lavori non risponde" + (f" da {out['last_beat_s'] // 60} min" if s else "")
    )
    if auto_restart and (q["waiting"] or q["batches"]) and _restart():
        out["restarted"] = True
        out["error"] += ": riavvio automatico richiesto"
    else:
        out["hint"] = "Chiudi e riapri lo Studio dal collegamento sul desktop"
    return out
