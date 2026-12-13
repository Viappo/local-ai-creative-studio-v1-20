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
    "music": ["audio-gpu", "quality-control", "export"],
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


def start(pid):
    p = core.require_project(pid)
    active = core.one("SELECT id FROM pipeline_runs WHERE project_id=? AND status='running'", (pid,))
    if active:
        from .errors import Conflict

        raise Conflict("Una pipeline e gia in esecuzione per questo progetto")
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


def status(pid):
    return {
        "runs": core.rows("SELECT * FROM pipeline_runs WHERE project_id=? ORDER BY created_at DESC", (pid,)),
        "deliverables": core.rows("SELECT * FROM deliverables WHERE project_id=? ORDER BY created_at DESC", (pid,)),
        "quality": core.rows("SELECT * FROM quality_checks WHERE project_id=? ORDER BY created_at DESC", (pid,)),
        "gates": core.rows("SELECT * FROM review_gates WHERE project_id=? ORDER BY ordinal", (pid,)),
    }


def finalize(pid):
    return exporters.run(pid)
