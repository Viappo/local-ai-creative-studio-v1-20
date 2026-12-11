"""Nessuna generazione simulata (D1/D2), job riprendibili (D7), fasi reali."""

import json

from backend.app import core, pipelines, worker


def _drain():
    n = 0
    while worker.once():
        n += 1
    return n


def test_stage_without_engine_is_blocked_not_completed(project):
    """Con Ollama spento la fase testo NON viene marcata completata (v1.20: 'Stage beta completato')."""
    p = project()
    pipelines.start(p["id"])
    _drain()
    rows = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=? ORDER BY created_at", (p["id"],))
    assert all(r["status"] != "completed" for r in rows), rows
    text = next(r for r in rows if r["queue"] == "text-high")
    assert text["status"] == "blocked" and "Ollama" in text["error"]
    later = [r for r in rows if r["queue"] != "text-high"]
    assert all(r["status"] == "blocked" for r in later), "le fasi successive si fermano"
    run = core.one("SELECT * FROM pipeline_runs WHERE project_id=?", (p["id"],))
    assert run["status"] == "blocked"


def test_book_pipeline_end_to_end_with_llm(project, fake_llm):
    p = project()
    pipelines.start(p["id"])
    _drain()
    rows = core.rows("SELECT queue,status FROM jobs WHERE project_id=?", (p["id"],))
    assert {r["status"] for r in rows} == {"completed"}, rows
    types = {d["type"] for d in core.rows("SELECT type FROM deliverables WHERE project_id=?", (p["id"],))}
    assert {"book_docx", "book_pdf", "book_epub"} <= types
    assert core.one("SELECT status FROM pipeline_runs WHERE project_id=?", (p["id"],))["status"] == "completed"


def test_not_implemented_stage_is_explicit(project):
    p = project(kind="videogame")
    j = core.enqueue(p["id"], "image-gpu", "pipeline_stage", {})
    _drain()
    r = core.one("SELECT * FROM jobs WHERE id=?", (j["id"],))
    assert r["status"] == "blocked" and json.loads(r["result_json"])["reason"] == "non_ancora_disponibile"


def test_stale_running_jobs_are_recovered(project):
    p = project()
    j = core.enqueue(p["id"], "quality-control", "pipeline_stage", {})
    core.exec("UPDATE jobs SET status='running',attempt=1 WHERE id=?", (j["id"],))
    j2 = core.enqueue(p["id"], "quality-control", "pipeline_stage", {})
    core.exec("UPDATE jobs SET status='running',attempt=3 WHERE id=?", (j2["id"],))
    assert worker.recover_stale() == 2
    assert core.one("SELECT status FROM jobs WHERE id=?", (j["id"],))["status"] == "retrying"
    assert core.one("SELECT status FROM jobs WHERE id=?", (j2["id"],))["status"] == "failed"
    _drain()
    assert core.one("SELECT status FROM jobs WHERE id=?", (j["id"],))["status"] == "completed"


def test_retry_blocked_job(project, fake_llm):
    p = project()
    j = core.enqueue(p["id"], "text-high", "pipeline_stage", {})
    core.exec("UPDATE jobs SET status='blocked',error='Ollama spento' WHERE id=?", (j["id"],))
    core.retry_job(j["id"])
    _drain()
    assert core.one("SELECT status FROM jobs WHERE id=?", (j["id"],))["status"] == "completed"


def test_planned_jobs_are_not_executed(project):
    p = project()
    core.enqueue(p["id"], "text-high", "write", {}, status="planned")
    assert _drain() == 0


def test_second_pipeline_conflict(project):
    import pytest

    from backend.app.errors import Conflict

    p = project()
    pipelines.start(p["id"])
    with pytest.raises(Conflict):
        pipelines.start(p["id"])


def test_comic_pipeline_stops_at_drawings_when_comfyui_is_down(project, fake_llm):
    from backend.app import quality

    p = project(kind="comic")
    pipelines.start(p["id"])
    _drain()
    st = {r["queue"]: r for r in core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))}
    assert st["text-high"]["status"] == "completed"
    assert st["image-gpu"]["status"] == "blocked" and "ComfyUI non e attivo" in st["image-gpu"]["error"]
    assert st["export"]["status"] == "blocked" and "image-gpu" in st["export"]["error"]
    q = quality.run(p["id"])
    msg = quality.blocking_message(q)
    assert "vignette non ancora disegnate" in msg and "ComfyUI non e attivo" in msg
