"""Cortometraggio fermo in coda (14 dic, 1.37.0): il worker dava sempre la precedenza alle vignette dei fumetti, quindi
con un fumetto lungo in batch le fasi del film restavano 'in coda' per sempre. Inoltre una pipeline creata dalla 1.36
non aveva la fase voce e musica."""

import json
import time

import pytest

from conftest import needs_ffmpeg

from backend.app import comic_batch, comics, compat, core, pipelines, settings, stages, worker, worker_status, workflow_library
from backend.app.errors import Conflict

from test_comic_amd_e2e import AMD, _lock, _realistic


def _old_run(pid, kind, queues, done=()):
    """Pipeline come la creava la 1.36.8: un film senza la fase audio-gpu."""
    run = core.uid()
    core.exec(
        "INSERT INTO pipeline_runs VALUES(?,?,?,?,?,?,?,?,?,?)",
        (run, pid, kind, "running", "planning", 0, None, None, "2026-12-13T10:00:00+00:00", None),
    )
    for n, q in enumerate(queues):
        core.enqueue(pid, q, "pipeline_stage", {"pipeline_run": run, "stage": q, "ordinal": n},
                     status="completed" if q in done else "pending")
        time.sleep(0.002)
    return run


def test_jobs_run_while_a_comic_batch_is_pending(project, monkeypatch):
    calls = []
    monkeypatch.setattr(comic_batch, "process_one", lambda: calls.append("vignetta") or True)  # fumetto infinito
    monkeypatch.setattr(stages, "handle", lambda j, p: calls.append(j["queue"]) or {})
    p = project(kind="film")
    pipelines.start(p["id"])
    for turn in range(12):
        worker.step(turn)
    assert [c for c in calls if c != "vignetta"] == pipelines.QUEUES["film"]
    assert calls.count("vignetta") == 6  # si alternano
    assert core.one("SELECT status FROM pipeline_runs WHERE project_id=?", (p["id"],))["status"] == "completed"


def test_a_failing_batch_does_not_stop_the_jobs(project, monkeypatch):
    def boom():
        raise RuntimeError("ComfyUI esploso")

    monkeypatch.setattr(comic_batch, "process_one", boom)
    monkeypatch.setattr(stages, "handle", lambda j, p: {})
    monkeypatch.setattr(worker.time, "sleep", lambda s: None)
    p = project(kind="book")
    pipelines.start(p["id"])
    for turn in range(10):
        worker.step(turn)
    assert {j["status"] for j in core.rows("SELECT status FROM jobs WHERE project_id=?", (p["id"],))} == {"completed"}


def test_old_film_pipeline_gets_the_new_stages(project):
    p = project(kind="film")
    old = ["text-high", "video-gpu", "render-cpu", "quality-control", "export"]
    run = _old_run(p["id"], "film", old, done={"text-high"})
    up = pipelines.upgrade_runs()
    assert len(up) == 1 and up[0]["queues"] == ["audio-gpu", "video-gpu", "render-cpu", "quality-control", "export"]
    assert core.one("SELECT status FROM pipeline_runs WHERE id=?", (run,))["status"] == "canceled"
    pending = core.rows("SELECT queue,payload_json FROM jobs WHERE project_id=? AND status='pending' ORDER BY created_at", (p["id"],))
    assert [j["queue"] for j in pending] == up[0]["queues"]
    assert [json.loads(j["payload_json"])["ordinal"] for j in pending] == [0, 1, 2, 3, 4]
    assert pipelines.upgrade_runs() == []  # gia aggiornata
    # una pipeline gia allineata non si tocca
    q = project(kind="comic")
    pipelines.start(q["id"])
    assert pipelines.upgrade_runs() == []


def test_avvia_pipeline_replaces_a_stuck_run_but_not_a_working_one(project):
    p = project(kind="film")
    _old_run(p["id"], "film", ["text-high", "video-gpu", "render-cpu", "quality-control", "export"])
    r = pipelines.start(p["id"])  # prima: "Una pipeline e gia in esecuzione"
    assert r["queues"] == pipelines.QUEUES["film"]
    live = core.rows("SELECT queue FROM jobs WHERE project_id=? AND status='pending'", (p["id"],))
    assert len(live) == len(pipelines.QUEUES["film"])
    core.exec("UPDATE jobs SET status='running' WHERE project_id=? AND queue='text-high' AND status='pending'", (p["id"],))
    with pytest.raises(Conflict):
        pipelines.start(p["id"])


def test_worker_heartbeat_and_health(project, client, monkeypatch):
    st = worker_status.status(auto_restart=False)
    assert not st["ok"] and "non risponde" in st["error"]
    worker.set_activity("Inquadrature del film - Prova", "x")
    worker.write_status()
    st = client.get("/api/system/worker").json()
    assert st["ok"] and st["doing"] == "Inquadrature del film - Prova"
    assert client.get("/api/health").json()["worker"]["ok"]
    # battito fermo da 10 minuti con lavori in coda: si chiede al supervisore di riavviare il worker
    f = settings.path("logs") / "worker_status.json"
    d = json.loads(f.read_text())
    d["at"] -= 600
    f.write_text(json.dumps(d))
    p = project(kind="book")
    pipelines.start(p["id"])
    asked = []
    from backend.app import comfy_doctor

    monkeypatch.setattr(comfy_doctor, "_control", lambda m, path, timeout=20: asked.append(path) or {"ok": True})
    monkeypatch.setitem(worker_status._last_restart, "at", 0.0)
    st = worker_status.status()
    assert not st["ok"] and st["restarted"] and asked == ["/v1/services/worker/restart"]
    assert not worker_status.status()["restarted"]  # al massimo una volta ogni 10 minuti


@needs_ffmpeg
def test_short_film_from_old_version_finishes_while_long_comic_is_drawing(
    project, fake_llm, fake_comfy, fake_piper, monkeypatch
):
    """Il caso di Stefano: fumetto lungo in batch + cortometraggio creato con la 1.36 (senza voce/musica)."""
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    c = project(kind="comic")
    comics.plan(c["id"], 12, 4)
    b = comic_batch.create(c["id"], workflow_library.default_for("comic_panel", c["id"])["id"], {})
    f = project(kind="film")
    _old_run(f["id"], "film", ["text-high", "video-gpu", "render-cpu", "quality-control", "export"])
    pipelines.upgrade_runs()
    for turn in range(400):
        worker.step(turn)
        if core.one("SELECT status FROM pipeline_runs WHERE project_id=? AND status!='canceled'", (f["id"],))["status"] != "running":
            break
    jobs = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=? AND status!='canceled'", (f["id"],))
    assert {j["status"] for j in jobs} == {"completed"}, "\n".join(f"{j['queue']} {j['status']} {j['error']}" for j in jobs)
    assert "audio-gpu" in {j["queue"] for j in jobs}
    assert core.one("SELECT * FROM deliverables WHERE project_id=? AND type='video_master'", (f["id"],))
    left = core.one("SELECT COUNT(*) n FROM comic_batch_items WHERE batch_id=? AND status='pending'", (b["id"],))["n"]
    assert left > 0  # il film e finito mentre il fumetto stava ancora disegnando
    for turn in range(400):
        if not worker.step(turn):
            break
    assert core.one("SELECT status FROM comic_batch_runs WHERE id=?", (b["id"],))["status"] == "completed"
