"""1.38: avanzamento dentro le fasi lunghe, FERMA PIPELINE, avviso di fine, clip vecchie riproducibili."""

import json

import pytest

from conftest import needs_ffmpeg

from backend.app import comic_batch, compat, core, pipelines, stages, worker
from backend.app.errors import JobCanceled

from test_comic_amd_e2e import AMD, _lock, _realistic


def test_step_updates_progress_and_note(project):
    p = project(kind="film")
    j = core.enqueue(p["id"], "video-gpu", "pipeline_stage", {})
    core.exec("UPDATE jobs SET status='running' WHERE id=?", (j["id"],))
    notes = []
    core.set_current_job(j["id"], notes.append)
    try:
        core.step(4, 24, "inquadratura 5 di 24")
    finally:
        core.set_current_job(None)
    r = core.one("SELECT progress,progress_note,progress_at FROM jobs WHERE id=?", (j["id"],))
    assert abs(r["progress"] - 4 / 24) < 1e-3 and r["progress_note"] == "inquadratura 5 di 24" and r["progress_at"]
    assert notes == ["inquadratura 5 di 24"]
    core.step(1, 2, "fuori da un lavoro")  # senza lavoro corrente non fa nulla


def test_stop_cancels_queue_and_running_stage_stops_at_next_step(project, monkeypatch):
    p = project(kind="film")
    pipelines.start(p["id"])
    seen, seen_stop = [], []

    def handle(j, proj):
        if j["queue"] == "text-high":
            for i in range(5):
                if i == 2 and not seen_stop:  # a meta fase l'utente preme FERMA PIPELINE
                    seen_stop.append(1)
                    r = pipelines.stop(proj["id"])
                    assert r["running_now"] == 1
                core.step(i, 5, f"testo {i + 1} di 5")
                seen.append(i)
        return {}

    monkeypatch.setattr(stages, "handle", handle)
    for turn in range(10):
        worker.step(turn)
    assert seen == [0, 1]  # si e fermata al passo successivo
    seen.clear()
    jobs = core.rows("SELECT queue,status FROM jobs WHERE project_id=?", (p["id"],))
    assert {j["status"] for j in jobs} == {"canceled"}
    assert core.one("SELECT status FROM pipeline_runs WHERE project_id=?", (p["id"],))["status"] == "canceled"
    # AVVIA PIPELINE riparte subito
    r = pipelines.start(p["id"])
    assert r["queues"] == pipelines.QUEUES["film"]
    for turn in range(14):
        worker.step(turn)
    # la nuova pipeline arriva in fondo e risulta completata (la vecchia resta annullata)
    runs = {x["id"]: x["status"] for x in core.rows("SELECT id,status FROM pipeline_runs WHERE project_id=?", (p["id"],))}
    assert runs[r["run_id"]] == "completed" and sorted(runs.values()) == ["canceled", "completed"]


def test_stop_pauses_comic_batch(project, fake_comfy):
    from backend.app import comics, workflow_library

    p = project(kind="comic")
    comics.plan(p["id"], 2, 2)
    b = comic_batch.create(p["id"], workflow_library.default_for("comic_panel", p["id"])["id"], {})
    pipelines.stop(p["id"])
    assert core.one("SELECT status FROM comic_batch_runs WHERE id=?", (b["id"],))["status"] == "paused"


def test_latest_runs_and_stop_api(client, project):
    p = project(kind="book")
    pipelines.start(p["id"])
    rs = client.get("/api/pipelines/latest").json()
    assert [r["status"] for r in rs if r["project_id"] == p["id"]] == ["running"]
    r = client.post(f"/api/projects/{p['id']}/pipeline/stop").json()
    assert r["stopped_jobs"] == len(pipelines.QUEUES["book"]) and "riprende" in r["message"]
    assert [x["status"] for x in client.get("/api/pipelines/latest").json() if x["project_id"] == p["id"]] == ["canceled"]
    assert "FERMA PIPELINE" in client.get("/").text


@needs_ffmpeg
def test_film_shows_shot_progress_and_old_clips_become_playable(project, fake_llm, fake_comfy, fake_piper, monkeypatch):
    import subprocess

    from backend.app import exporters, providers

    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    notes = []
    orig = core.step
    monkeypatch.setattr(core, "step", lambda d, t, n="": (notes.append(n), orig(d, t, n))[1])
    p = project(kind="film")
    pipelines.start(p["id"])
    for turn in range(400):
        if not worker.step(turn):
            break
    assert any(n.startswith("inquadratura ") for n in notes) and any(n.startswith("voce narrante") for n in notes)
    clip = core.one("SELECT a.id,a.path FROM video_shots s JOIN assets a ON a.id=s.asset_id WHERE s.project_id=? LIMIT 1", (p["id"],))
    f = core.resolve(clip["path"])
    old = f.with_name("old.mp4")
    subprocess.run([providers.ffmpeg().exe(), "-y", "-loglevel", "error", "-i", str(f), "-c:v", "libx264", "-pix_fmt", "yuv444p", str(old)], check=True)
    old.replace(f)
    assert not exporters.playable(f)
    assert exporters.fix_unplayable_clips(p["id"]) == 1
    assert exporters.playable(f)
    assert core.one("SELECT size FROM assets WHERE id=?", (clip["id"],))["size"] == f.stat().st_size
