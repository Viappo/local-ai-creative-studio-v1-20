"""Manutenzione periodica eseguita dal worker (sez. 27, 39).

- lavori fermi per un disco scollegato: ripartono quando il disco torna;
- backup automatico quando l'ultimo e piu vecchio di `backup.auto_hours` (e ci sono state modifiche);
- prova di ripristino automatica ogni `backup.restore_test_days` giorni sull'ultimo backup completo.
Un disco dei backup scollegato non blocca nulla: si riprova al giro successivo.
"""

from __future__ import annotations

import datetime
import logging

from . import backup, core, settings, storage
from .errors import NotFound, StorageOffline

log = logging.getLogger("lacs.maintenance")


def _parse(ts: str | None):
    if not ts:
        return None
    try:
        return datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def _age_hours(ts: str | None, now: datetime.datetime) -> float:
    t = _parse(ts)
    if t is None:
        return float("inf")
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return (now - t).total_seconds() / 3600


def last_auto_backup() -> dict | None:
    return core.one("SELECT * FROM backup_runs WHERE kind='auto' ORDER BY created_at DESC LIMIT 1")


CHANGE_COLUMNS = (
    ("audit_events", "created_at"),
    ("projects", "updated_at"),
    ("assets", "created_at"),
    ("narrative_nodes", "updated_at"),
    ("entities", "updated_at"),
    ("jobs", "created_at"),
)


def changed_since(ts: str | None) -> bool:
    """Ci sono state modifiche dopo `ts` (nuovi asset, testi, progetti, lavori)?"""
    if not ts:
        return True
    with core.conn() as c:
        for table, col in CHANGE_COLUMNS:
            try:
                row = c.execute(f"SELECT MAX({col}) FROM {table}").fetchone()  # noqa: S608 - nomi fissi
            except Exception:  # noqa: BLE001 - tabella assente in schemi vecchi
                continue
            if row and row[0] and row[0] > ts:
                return True
    return False


def auto_backup_if_due(now=None) -> dict | None:
    hours = float(settings.get("backup", "auto_hours", 24) or 0)
    if hours <= 0:
        return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    last = last_auto_backup()
    if last and _age_hours(last["created_at"], now) < hours:
        return None
    if last and not changed_since(last["created_at"]):
        return None
    if not core.one("SELECT 1 x FROM projects LIMIT 1"):
        return None
    r = backup.create(kind="auto")
    log.info("Backup automatico creato: %s", r["id"])
    return r


def restore_test_if_due(now=None) -> dict | None:
    days = float(settings.get("backup", "restore_test_days", 7) or 0)
    if days <= 0:
        return None
    now = now or datetime.datetime.now(datetime.timezone.utc)
    last = core.one("SELECT created_at FROM restore_tests ORDER BY created_at DESC LIMIT 1")
    if last and _age_hours(last["created_at"], now) < days * 24:
        return None
    try:
        r = backup.restore_test(trigger="scheduled")
    except NotFound:
        return None
    if not r["ok"]:
        log.error("Prova di ripristino NON superata su %s: %s", r["backup_id"], r["problems"])
        core.audit(None, "backup.restore_test_failed", {"backup": r["backup_id"], "problems": r["problems"]})
    return r


def tick(now=None) -> dict:
    out = {"requeued": 0, "backup": None, "restore_test": None}
    from . import offline

    offline.apply_setting()  # la modalita offline scelta nell'app vale anche per il worker
    try:
        storage.adopt_unregistered()
        out["requeued"] = storage.requeue_waiting()
    except Exception as e:  # noqa: BLE001 - la manutenzione non deve fermare il worker
        log.warning("Controllo dischi: %s", e)
    try:
        from . import comfy_runtime

        r = comfy_runtime.watchdog()
        if r:
            out["comfyui"] = r
            log.warning("%s", r.get("message"))
    except Exception as e:  # noqa: BLE001
        log.warning("Controllo ComfyUI: %s", e)
    for key, fn in (("backup", auto_backup_if_due), ("restore_test", restore_test_if_due)):
        try:
            r = fn(now)
            out[key] = r and (r.get("id") or True)
        except StorageOffline as e:
            log.warning("%s rimandato: %s", key, e.message)
        except Exception as e:  # noqa: BLE001
            log.error("%s non riuscito: %s", key, e)
    return out
