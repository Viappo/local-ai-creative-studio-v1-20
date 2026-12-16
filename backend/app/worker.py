"""Worker persistente: job riprendibili, fasi reali, stato 'blocked' quando manca un motore."""

from __future__ import annotations

import json
import logging
import os
import signal
import threading
import time
import traceback

from . import comic_batch, core, settings, stages
from .errors import EngineNotInstalled, JobCanceled, NotImplementedYet, ProviderUnavailable, StorageOffline, StudioError

log = logging.getLogger("lacs.worker")
MAX_ATTEMPTS = 3
MAX_INTERRUPTIONS = 10  # chiudere lo Studio a meta di un lavoro lungo (es. un film sulla CPU) non e un errore
_stop = False
_activity = {"doing": "avvio", "since": time.time(), "project_id": None}


def set_activity(doing: str, project_id: str | None = None) -> None:
    if _activity.get("doing") != doing:
        _activity.update(doing=doing, since=time.time(), project_id=project_id)


def write_status() -> None:
    """Battito del worker in logs/worker_status.json: l'app mostra cosa sta facendo e si accorge se si e fermato."""
    f = settings.path("logs") / "worker_status.json"
    data = {
        "pid": os.getpid(),
        "at": time.time(),
        "doing": _activity["doing"],
        "since": _activity["since"],
        "project_id": _activity["project_id"],
    }
    tmp = f.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
    except OSError:
        pass


_lock_fh = None


def acquire_single_instance() -> bool:
    """Un solo worker per cartella dati. Con due worker attivi (due versioni dello Studio aperte insieme, o un
    riavvio mentre il vecchio processo era ancora vivo) due lavori potevano rifare lo stesso film nello stesso
    momento e il master usciva illeggibile. Il blocco e del sistema operativo: si libera da solo se il processo
    muore."""
    global _lock_fh
    if _lock_fh is not None:
        return True
    f = open(settings.path("logs") / "worker.lock", "a+b")  # noqa: SIM115 - resta aperto per tutta la vita del worker
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _lock_fh = f
    return True


def release_single_instance() -> None:
    global _lock_fh
    if _lock_fh is not None:
        try:
            _lock_fh.close()
        finally:
            _lock_fh = None


def _heartbeat():
    while not _stop:
        write_status()
        time.sleep(15)


def recover_stale():
    """Dopo un crash o una chiusura forzata: i job 'running' tornano in coda (o falliscono dopo 3 tentativi)."""
    n = 0
    for j in core.rows("SELECT id,attempt FROM jobs WHERE status='running'"):
        if j["attempt"] < MAX_INTERRUPTIONS:
            core.exec(
                "UPDATE jobs SET status='retrying',error='Interrotto: ripreso automaticamente' WHERE id=?", (j["id"],)
            )
        else:
            core.exec(
                "UPDATE jobs SET status='failed',error='Interrotto troppe volte',finished_at=? WHERE id=?",
                (core.now(), j["id"]),
            )
        n += 1
    core.exec("UPDATE comic_batch_items SET status='pending' WHERE status='running'")
    core.exec("UPDATE comic_batch_runs SET status='pending' WHERE status='running'")
    core.exec("UPDATE video_shots SET status='draft',error='Interrotto' WHERE status='running'")
    return n


def claim():
    with core.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute(
            "SELECT * FROM jobs WHERE status IN ('pending','ready','retrying') "
            # le fasi dopo i disegni aspettano che il batch delle vignette del loro progetto sia finito
            "AND NOT (type='pipeline_stage' AND project_id IN "
            "(SELECT project_id FROM comic_batch_runs WHERE status IN ('pending','running'))) "
            "ORDER BY priority,created_at LIMIT 1"
        ).fetchone()
        if not r:
            return None
        c.execute("UPDATE jobs SET status='running',started_at=?,attempt=attempt+1 WHERE id=?", (core.now(), r["id"]))
        return dict(r)


def _predecessor_problem(j, payload):
    run = payload.get("pipeline_run")
    if not run:
        return None
    for prev in core.rows("SELECT id,queue,status FROM jobs WHERE project_id=? AND id!=?", (j["project_id"], j["id"])):
        pp = json.loads(core.one("SELECT payload_json FROM jobs WHERE id=?", (prev["id"],))["payload_json"])
        if (
            pp.get("pipeline_run") == run
            and pp.get("ordinal", 0) < payload.get("ordinal", 0)
            and prev["status"] in ("blocked", "failed", "canceled")
        ):
            return f"Fase precedente '{prev['queue']}' non completata ({prev['status']})"
    return None


def _finish(j, status, result=None, error=None):
    core.exec(
        "UPDATE jobs SET status=?,progress=?,result_json=?,error=?,finished_at=? WHERE id=?",
        (
            status,
            1 if status == "completed" else 0,
            json.dumps(result or {}, ensure_ascii=False, default=str),
            error,
            core.now(),
            j["id"],
        ),
    )
    payload = json.loads(j["payload_json"] or "{}")
    run = payload.get("pipeline_run")
    if run and (core.one("SELECT status FROM pipeline_runs WHERE id=?", (run,)) or {}).get("status") == "canceled":
        run = None  # pipeline fermata o sostituita: il suo stato non torna "in esecuzione"
    if run:
        sibs = [
            json.loads(x["payload_json"]).get("pipeline_run") == run and x
            for x in core.rows("SELECT status,payload_json FROM jobs WHERE project_id=?", (j["project_id"],))
        ]
        sibs = [x for x in sibs if x]
        done = sum(1 for x in sibs if x["status"] == "completed")
        state = (
            "blocked"
            if any(x["status"] in ("blocked", "failed") for x in sibs)
            else ("completed" if done == len(sibs) else "running")
        )
        core.exec(
            "UPDATE pipeline_runs SET status=?,stage=?,progress=?,error=?,finished_at=? WHERE id=?",
            (
                state,
                j["queue"],
                round(done / max(1, len(sibs)), 3),
                error if status != "completed" else None,
                core.now() if state != "running" else None,
                run,
            ),
        )


def process(j):
    payload = json.loads(j["payload_json"] or "{}")
    problem = _predecessor_problem(j, payload)
    if problem:
        _finish(j, "blocked", {"reason": "previous_stage"}, problem)
        return
    p = core.project(j["project_id"]) if j["project_id"] else None
    if not p and j["queue"] != "acceptance":  # il collaudo crea i propri progetti di prova
        _finish(j, "failed", error="Progetto inesistente")
        return
    try:
        result = stages.handle(j, p)
        _finish(j, "completed", result)
    except StorageOffline as e:
        # disco scollegato: il lavoro aspetta (nessun tentativo consumato) e riparte al ricollegamento
        core.exec("UPDATE jobs SET attempt=MAX(0,attempt-1) WHERE id=?", (j["id"],))
        _finish(j, "blocked", {"reason": e.code, "hint": e.hint, "details": e.details}, e.message)
    except JobCanceled as e:
        _finish(j, "canceled", {"reason": e.code}, e.message)
    except (EngineNotInstalled, NotImplementedYet) as e:
        _finish(j, "blocked", {"reason": e.code, "hint": e.hint}, e.message)
    except ProviderUnavailable as e:
        if j["attempt"] < MAX_ATTEMPTS:
            core.exec(
                "UPDATE jobs SET status='retrying',error=? WHERE id=?", (e.message + " (nuovo tentativo)", j["id"])
            )
            time.sleep(2)
        else:
            _finish(j, "blocked", {"reason": e.code, "hint": e.hint}, e.message)
    except StudioError as e:
        _finish(j, "failed", {"reason": e.code, "details": e.details}, e.message)


def once():
    j = claim()
    if not j:
        return False
    p = core.project(j["project_id"]) if j.get("project_id") else None
    set_activity(f"{LABELS.get(j['queue'], j['queue'])}" + (f" - {p['title']}" if p else ""), j.get("project_id"))
    base = _activity["doing"]
    core.set_current_job(j["id"], lambda note: _activity.update(doing=f"{base} - {note}"))  # "da X min" resta
    try:
        process(j)
    except Exception as e:  # noqa: BLE001 - errore inatteso: registrato, il worker continua
        log.error("Job %s: %s", j["id"], traceback.format_exc())
        _finish(j, "failed", error=f"Errore interno: {type(e).__name__}: {e}")
    finally:
        core.set_current_job(None)
    return True


LABELS = {
    "text-high": "Scrittura dei testi",
    "image-gpu": "Disegni",
    "video-gpu": "Inquadrature del film",
    "audio-gpu": "Voce, musica e copertina",
    "render-cpu": "Montaggio e impaginazione",
    "quality-control": "Controllo qualita",
    "export": "Consegna",
    "director": "Regia",
    "acceptance": "Collaudo",
}


def _safe(fn) -> bool:
    try:
        return bool(fn())
    except Exception:  # noqa: BLE001 - un errore di una coda non deve fermare l'altra
        log.error(traceback.format_exc())
        time.sleep(2)
        return False


def _batch() -> bool:
    b = core.one(
        "SELECT b.project_id,b.completed_panels,b.total_panels,p.title FROM comic_batch_runs b "
        "LEFT JOIN projects p ON p.id=b.project_id WHERE b.status='pending' ORDER BY b.priority ASC,b.created_at LIMIT 1"
    )
    if b:
        set_activity(
            f"Disegno vignette {b['completed_panels'] + 1}/{b['total_panels']} - {b['title'] or ''}".rstrip(" -"),
            b["project_id"],
        )
    return comic_batch.process_one()


def step(turn: int) -> bool:
    """Un passo del worker. Vignette dei fumetti e fasi delle pipeline si alternano: un fumetto lungo non blocca piu
    il film o il libro di un altro progetto (prima le vignette avevano sempre la precedenza)."""
    order = (_batch, once) if turn % 2 == 0 else (once, _batch)
    for fn in order:
        if _safe(fn):
            return True
    set_activity("in attesa di lavori")
    return False


def _on_signal(*_):
    global _stop
    _stop = True


def main():
    logging.basicConfig(
        filename=settings.path("logs") / "worker.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    waited = False
    while not acquire_single_instance():  # un altro worker lavora gia su questa cartella dati: si aspetta
        if not waited:
            log.warning("Un altro worker dello Studio e gia attivo su questi dati: resto in attesa")
            print("Un altro worker dello Studio e gia attivo: in attesa", flush=True)
            waited = True
        if _stop:
            return
        time.sleep(5)
    core.migrate()
    from . import offline, workflow_library

    offline.apply_setting()

    workflow_library.sync_library()
    n = recover_stale()
    fixed = comic_batch.fix_wrong_workflows()
    if fixed:
        log.info("Batch del fumetto con workflow non adatto annullati: %s", fixed)
    log.info("Worker avviato (job ripresi: %s)", n)
    print("Worker avviato", flush=True)
    try:
        from . import pipelines

        up = pipelines.upgrade_runs()
        if up:
            log.info("Pipeline aggiornate alle fasi di questa versione: %s", up)
    except Exception:  # noqa: BLE001
        log.error(traceback.format_exc())
    try:
        from . import exporters

        redo = exporters.redo_unplayable_masters()
        if redo:
            log.info("Master video da rifare (non riproducibili in Windows): %s", redo)
    except Exception:  # noqa: BLE001
        log.error(traceback.format_exc())
    threading.Thread(target=_heartbeat, daemon=True).start()
    last_care = 0.0
    turn = 0
    while not _stop:
        if time.time() - last_care > 30:  # manutenzione: dischi ricollegati, backup e prove di ripristino pianificati
            last_care = time.time()
            from . import maintenance

            _safe(maintenance.tick)
        if not step(turn):
            time.sleep(1)
        turn += 1
    log.info("Worker arrestato")


if __name__ == "__main__":
    main()
