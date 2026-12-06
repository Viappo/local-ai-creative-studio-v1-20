"""Sessione dell'applicazione e recovery dopo una chiusura anomala (sez. 24, P10).

All'avvio del backend si crea un marcatore di sessione nella cartella dei log; una chiusura ordinata lo toglie.
Se all'avvio il marcatore c'e ancora, la sessione precedente si e chiusa male (crash, spegnimento, processo
terminato): si controlla l'integrita del database, si contano i lavori interrotti (il worker li rimette in coda)
e si indica l'ultimo backup verificato da usare se il database risultasse danneggiato.
"""

from __future__ import annotations

import json
import os
import time

from . import core, settings

_state: dict = {}


def _marker():
    return settings.path("logs") / "backend.session"


def start() -> dict:
    """Da chiamare una volta all'avvio del backend."""
    m = _marker()
    m.parent.mkdir(parents=True, exist_ok=True)
    prev = None
    if m.exists():
        try:
            prev = json.loads(m.read_text(encoding="utf-8"))
        except ValueError:
            prev = {}
    _state.clear()
    _state.update(
        started_at=core.now(),
        pid=os.getpid(),
        unclean_previous=prev is not None,
        previous=prev,
        checked=False,
    )
    m.write_text(json.dumps({"pid": os.getpid(), "started_at": _state["started_at"]}), encoding="utf-8")
    if prev is not None:
        core.audit(None, "recovery.unclean_shutdown", {"previous": prev})
    return dict(_state)


def end():
    """Chiusura ordinata: il prossimo avvio non segnalera una chiusura anomala."""
    try:
        _marker().unlink(missing_ok=True)
    except OSError:
        pass


def health() -> dict:
    """Controllo leggero per il supervisore (ogni pochi secondi): nessuna scansione del database."""
    t0 = time.perf_counter()
    with core.conn() as c:
        c.execute("SELECT 1").fetchone()
    return {
        "ok": True,
        "version": settings.app_version(),
        "pid": os.getpid(),
        "since": _state.get("started_at"),
        "db_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def recovery(force_check=False) -> dict:
    """Esito del recovery: chiusura precedente, integrita del database, lavori ripresi, backup disponibile."""
    from . import backup

    if not _state:
        start()
    out = {
        "unclean_previous": _state["unclean_previous"],
        "previous": _state.get("previous"),
        "started_at": _state["started_at"],
    }
    if _state["unclean_previous"] or force_check:
        if not _state["checked"] or force_check:
            _state["db"] = core.db_status()
            _state["checked"] = True
        out["db"] = _state["db"]
    else:
        out["db"] = None
    db = out["db"]
    out["db_ok"] = db is None or (db["integrity"] == "ok" and db["foreign_key_violations"] == 0)
    out["resumed_jobs"] = core.one("SELECT COUNT(*) n FROM jobs WHERE status='retrying' AND error LIKE 'Interrotto%'")[
        "n"
    ]
    out["failed_jobs"] = core.one(
        "SELECT COUNT(*) n FROM jobs WHERE status='failed' AND error='Interrotto troppe volte'"
    )["n"]
    good = [b for b in backup.listing() if "error" not in b and b.get("kind") != "project"]
    out["last_backup"] = good[0] if good else None
    if not out["db_ok"]:
        out["advice"] = (
            "Il database risulta danneggiato: ripristina l'ultimo backup verificato da Sistema > Backup "
            "prima di continuare a lavorare."
        )
    elif out["unclean_previous"]:
        out["advice"] = "La sessione precedente non si e chiusa correttamente: database integro, lavori ripresi."
    else:
        out["advice"] = None
    return out
