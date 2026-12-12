"""Worker persistente: job riprendibili, fasi reali, stato 'blocked' quando manca un motore."""

from __future__ import annotations

import json
import logging
import signal
import time
import traceback

from . import comic_batch, core, settings, stages
from .errors import EngineNotInstalled, NotImplementedYet, ProviderUnavailable, StorageOffline, StudioError

log = logging.getLogger("lacs.worker")
MAX_ATTEMPTS = 3
_stop = False


def recover_stale():
    """Dopo un crash o una chiusura forzata: i job 'running' tornano in coda (o falliscono dopo 3 tentativi)."""
    n = 0
    for j in core.rows("SELECT id,attempt FROM jobs WHERE status='running'"):
        if j["attempt"] < MAX_ATTEMPTS:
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
            "SELECT * FROM jobs WHERE status IN ('pending','ready','retrying') ORDER BY priority,created_at LIMIT 1"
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
    try:
        process(j)
    except Exception as e:  # noqa: BLE001 - errore inatteso: registrato, il worker continua
        log.error("Job %s: %s", j["id"], traceback.format_exc())
        _finish(j, "failed", error=f"Errore interno: {type(e).__name__}: {e}")
    return True


def _on_signal(*_):
    global _stop
    _stop = True


def main():
    logging.basicConfig(
        filename=settings.path("logs") / "worker.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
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
    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)
    last_care = 0.0
    while not _stop:
        try:
            if (
                time.time() - last_care > 30
            ):  # manutenzione: dischi ricollegati, backup e prove di ripristino pianificati
                last_care = time.time()
                from . import maintenance

                maintenance.tick()
            if comic_batch.process_one():
                continue
            if not once():
                time.sleep(1)
        except Exception:  # noqa: BLE001
            log.error(traceback.format_exc())
            time.sleep(3)
    log.info("Worker arrestato")


if __name__ == "__main__":
    main()
