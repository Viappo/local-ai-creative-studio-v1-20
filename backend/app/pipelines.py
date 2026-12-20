import json

from . import core, memory, exporters


def gates(pid, kind):
    names = {
        "book": ["Outline", "Manoscritto", "Impaginato"],
        "comic": ["Character Bible", "Storyboard", "Tavole", "Lettering"],
        "film": ["Sceneggiatura", "Storyboard", "Animatic", "Rough Cut", "Master"],
        "animation": ["Sceneggiatura", "Storyboard", "Animatic", "Rough Cut", "Master"],
        "music": ["Composizione", "Mix", "Master"],
        "audio": ["Script", "Mix", "Master"],
        "videogame": ["GDD", "Vertical Slice", "Beta", "Release Candidate"],
    }[kind]
    for n, name in enumerate(names):
        core.exec(
            "INSERT OR IGNORE INTO review_gates VALUES(?,?,?,?,?,?,?)",
            (core.uid(), pid, name, n + 1, 1, "pending", core.now()),
        )


# Solo fasi con un gestore reale (stages.py); le altre compaiono quando il vertical e implementato.
QUEUES = {
    "book": ["text-high", "audio-gpu", "quality-control", "export"],
    "comic": ["text-high", "image-gpu", "render-cpu", "quality-control", "export"],
    "film": ["text-high", "audio-gpu", "video-gpu", "render-cpu", "quality-control", "export"],
    "animation": ["text-high", "audio-gpu", "video-gpu", "render-cpu", "quality-control", "export"],
    "music": ["audio-gpu", "video-gpu", "quality-control", "export"],
    "audio": ["text-high", "audio-gpu", "quality-control", "export"],
    "videogame": ["text-high", "quality-control", "export"],
}


def _retire_old_runs(pid):
    """Una nuova pipeline sostituisce le precedenti non concluse: i loro lavori in coda o bloccati vengono annullati
    (prima restavano in coda accanto ai nuovi e la coda mostrava ogni fase due volte)."""
    t = core.now()
    for j in core.rows(
        "SELECT id,payload_json FROM jobs WHERE project_id=? AND type='pipeline_stage' "
        "AND status IN ('pending','retrying','blocked','planned','failed')",
        (pid,),
    ):
        core.exec(
            "UPDATE jobs SET status='canceled',finished_at=?,error=COALESCE(error,'')||? WHERE id=?",
            (t, " (sostituito da una nuova pipeline)", j["id"]),
        )
    core.exec(
        "UPDATE pipeline_runs SET status='canceled',finished_at=? WHERE project_id=? AND status NOT IN ('completed','running')",
        (t, pid),
    )


def _run_jobs(run):
    return [
        j
        for j in core.rows("SELECT id,queue,status,payload_json,created_at FROM jobs WHERE type='pipeline_stage' ORDER BY created_at")
        if json.loads(j["payload_json"] or "{}").get("pipeline_run") == run
    ]


def _working(run) -> bool:
    return any(j["status"] == "running" for j in _run_jobs(run))


def upgrade_runs():
    """All'avvio del worker: le pipeline create da una versione precedente con fasi diverse (es. un film senza la fase
    voce e musica) vengono rimesse in coda con le fasi di questa versione. Le fasi gia completate non si rifanno."""
    out = []
    for r in core.rows(
        "SELECT r.*,p.kind FROM pipeline_runs r JOIN projects p ON p.id=r.project_id WHERE r.status='running'"
    ):
        want = QUEUES.get(r["kind"])
        jobs = _run_jobs(r["id"])
        if not want or not jobs or _working(r["id"]):
            continue
        plan = json.loads(jobs[0]["payload_json"] or "{}").get("plan")
        if [j["queue"] for j in jobs] == want or plan == want:
            continue
        done = {j["queue"] for j in jobs if j["status"] == "completed"}
        t = core.now()
        for j in jobs:
            if j["status"] != "completed":
                core.exec(
                    "UPDATE jobs SET status='canceled',finished_at=?,error=? WHERE id=?",
                    (t, "Fase aggiornata alla nuova versione dello Studio", j["id"]),
                )
        core.exec("UPDATE pipeline_runs SET status='canceled',finished_at=? WHERE id=?", (t, r["id"]))
        run = core.uid()
        core.exec(
            "INSERT INTO pipeline_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
            (run, r["project_id"], r["kind"], "running", "planning", 0, None, None, core.now(), None),
        )
        todo = [q for q in want if q not in done]
        for n, q in enumerate(todo):
            core.enqueue(
                r["project_id"], q, "pipeline_stage", {"pipeline_run": run, "stage": q, "ordinal": n, "plan": want}
            )
        out.append({"project_id": r["project_id"], "run_id": run, "queues": todo})
    return out


def stop(pid):
    """FERMA PIPELINE: annulla le fasi in coda, ferma quella in corso al prossimo passo (inquadratura, capitolo...)
    e mette in pausa il batch delle vignette. Tutto quello gia fatto resta: AVVIA PIPELINE riprende da li."""
    core.require_project(pid)
    t = core.now()
    jobs = core.rows(
        "SELECT id,status FROM jobs WHERE project_id=? AND type='pipeline_stage' "
        "AND status IN ('pending','retrying','blocked','planned','running','ready')",
        (pid,),
    )
    for j in jobs:
        core.exec(
            "UPDATE jobs SET status='canceled',finished_at=?,error=? WHERE id=?",
            (t, "Fermato dall'utente (FERMA PIPELINE)", j["id"]),
        )
    runs = core.rows("SELECT id FROM pipeline_runs WHERE project_id=? AND status IN ('running','blocked')", (pid,))
    core.exec(
        "UPDATE pipeline_runs SET status='canceled',finished_at=?,error=? WHERE project_id=? AND status IN ('running','blocked')",
        (t, "Fermata dall'utente", pid),
    )
    paused = core.rows("SELECT id FROM comic_batch_runs WHERE project_id=? AND status IN ('pending','running')", (pid,))
    core.exec(
        "UPDATE comic_batch_runs SET status='paused',error=? WHERE project_id=? AND status IN ('pending','running')",
        ("Fermato con FERMA PIPELINE: RIPRENDI o AVVIA PIPELINE continuano", pid),
    )
    return {
        "stopped_jobs": len(jobs),
        "running_now": sum(1 for j in jobs if j["status"] == "running"),
        "runs": len(runs),
        "paused_batches": len(paused),
        "message": "Pipeline fermata. Il lavoro gia fatto resta: AVVIA PIPELINE riprende da dove si era arrivati."
        + (" La fase in corso si ferma alla fine del passo attuale." if any(j["status"] == "running" for j in jobs) else ""),
    }


def start(pid):
    p = core.require_project(pid)
    active = core.one("SELECT id,created_at FROM pipeline_runs WHERE project_id=? AND status='running'", (pid,))
    if active:
        import datetime

        age = datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.fromisoformat(active["created_at"])
        if _working(active["id"]) or age.total_seconds() < 120:
            from .errors import Conflict

            raise Conflict(
                "Una pipeline e gia in esecuzione per questo progetto: guarda la coda dei lavori",
                hint="Se resta ferma, tra due minuti AVVIA PIPELINE la sostituisce",
            )
    if active:  # pipeline in coda ma ferma (nessuna fase in lavorazione): AVVIA PIPELINE la sostituisce
        core.exec("UPDATE pipeline_runs SET status='canceled',finished_at=? WHERE id=?", (core.now(), active["id"]))
    _retire_old_runs(pid)
    gates(pid, p["kind"])
    memory.rebuild(pid)
    run = core.uid()
    core.exec(
        "INSERT INTO pipeline_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
        (run, pid, p["kind"], "running", "planning", 0, None, None, core.now(), None),
    )
    queues = QUEUES[p["kind"]]
    for n, q in enumerate(queues):
        core.enqueue(pid, q, "pipeline_stage", {"pipeline_run": run, "stage": q, "ordinal": n})
    core.exec("UPDATE projects SET status='production',updated_at=? WHERE id=?", (core.now(), pid))
    return {
        "run_id": run,
        "queues": queues,
        "gates": core.rows("SELECT * FROM review_gates WHERE project_id=? ORDER BY ordinal", (pid,)),
    }


def _latest(rows):
    """Lo stesso file esportato piu volte (fine batch, consegna, GENERA DELIVERABLE) compare una volta sola."""
    seen, out = set(), []
    for d in rows:
        if d["path"] not in seen:
            seen.add(d["path"])
            out.append(d)
    return out


def status(pid):
    return {
        "runs": core.rows("SELECT * FROM pipeline_runs WHERE project_id=? ORDER BY created_at DESC", (pid,)),
        "deliverables": _latest(core.rows("SELECT * FROM deliverables WHERE project_id=? ORDER BY created_at DESC", (pid,))),
        "quality": core.rows("SELECT * FROM quality_checks WHERE project_id=? ORDER BY created_at DESC", (pid,)),
        "gates": core.rows("SELECT * FROM review_gates WHERE project_id=? ORDER BY ordinal", (pid,)),
    }


def finalize(pid):
    return exporters.run(pid)


def latest_runs():
    """Ultima pipeline di ogni progetto (per l'avviso "prodotto pronto" nell'app)."""
    return core.rows(
        "SELECT r.project_id,r.status,r.error,r.progress,p.title FROM pipeline_runs r JOIN projects p ON p.id=r.project_id "
        "WHERE r.created_at=(SELECT MAX(created_at) FROM pipeline_runs x WHERE x.project_id=r.project_id)"
    )
