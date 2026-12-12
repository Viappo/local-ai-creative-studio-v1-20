"""Fumetto completo su un PC come quello di Stefano: Ryzen + RX 6600 8 GB (DirectML/ROCm), ComfyUI anche su CPU."""

import json

import pytest

from backend.app import comic_batch, compat, core, pipelines, settings, worker, workflow_library

AMD = {
    "os": "Windows 10.0.26300",
    "cpu": {"name": "AMD Ryzen", "cores": 8, "threads": 16},
    "ram": {"total_gb": 64, "available_gb": 50},
    "gpus": [{"name": "AMD Radeon RX 6600", "vendor": "AMD", "dedicated": True, "vram_total_gb": 8, "vram_free_gb": 7.5}],
    "backends": ["directml", "cpu"],
    "best_dedicated_vram_gb": 8,
    "suggested_profile": "balanced",
}


NVIDIA = {
    **AMD,
    "cpu": {"name": "Intel Core Ultra", "cores": 16, "threads": 22},
    "ram": {"total_gb": 32, "available_gb": 24},
    "gpus": [{"name": "NVIDIA GeForce RTX 5070 Laptop GPU", "vendor": "NVIDIA", "dedicated": True, "vram_total_gb": 8, "vram_free_gb": 7.4}],
    "backends": ["cuda", "cpu"],
}


def _lock(backend):
    f = settings.path("tools") / "components.lock.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"components": {"comfyui": {"backend": backend, "python": "x"}}}), encoding="utf-8")


def _realistic(fake_comfy, monkeypatch):
    """Le vignette finte diventano immagini con dettaglio, diverse tra loro e della risoluzione chiesta (come SDXL)."""
    import io
    import random

    from PIL import Image, ImageDraw

    from backend.app import providers

    c = providers.comfyui()
    orig = c.execute

    def execute(job, *a, **k):
        r = orig(job, *a, **k)
        g = job["graph"]
        size = next(((n["inputs"]["width"], n["inputs"]["height"]) for n in g.values() if "width" in n.get("inputs", {})), None)
        if size and r["files"][0]["meta"]["filename"].startswith("comic"):
            rnd = random.Random(len(fake_comfy.graphs))
            img = Image.new("RGB", size, tuple(rnd.randint(0, 255) for _ in range(3)))
            d = ImageDraw.Draw(img)
            for _ in range(60):
                x, y = rnd.randint(0, size[0]), rnd.randint(0, size[1])
                d.ellipse((x, y, x + rnd.randint(20, 300), y + rnd.randint(20, 300)), fill=tuple(rnd.randint(0, 255) for _ in range(3)))
            b = io.BytesIO()
            img.save(b, "PNG")
            r["files"][0]["data"] = b.getvalue()
        return r

    monkeypatch.setattr(c, "execute", execute)


def _drain():
    for _ in range(2000):
        if not (comic_batch.process_one() or worker.once()):
            return


@pytest.mark.parametrize("backend", ["rocm", "cpu", "cuda"])
def test_full_comic_on_amd(project, fake_llm, fake_comfy, monkeypatch, backend):
    monkeypatch.setattr(compat, "machine", lambda force=False: NVIDIA if backend == "cuda" else AMD)
    _lock(backend)
    _realistic(fake_comfy, monkeypatch)
    p = project(kind="comic")
    pipelines.start(p["id"])
    _drain()
    jobs = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))
    assert {j["status"] for j in jobs} == {"completed"}, "\n".join(f"{j['queue']} {j['status']} {j['error']}" for j in jobs)
    panels = core.rows(
        "SELECT p.asset_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE g.project_id=?", (p["id"],)
    )
    assert panels and all(x["asset_id"] for x in panels)
    b = core.one("SELECT status,workflow_id FROM comic_batch_runs WHERE project_id=?", (p["id"],))
    assert b["status"] == "completed"
    assert workflow_library.get(b["workflow_id"])["kind"] == "comic_panel"
    types = {d["type"] for d in core.rows("SELECT type FROM deliverables WHERE project_id=?", (p["id"],))}
    assert types and any("pdf" in t for t in types) and any("cbz" in t for t in types), types
    widths = {n["inputs"].get("width") for g in fake_comfy.graphs for n in g.values() if "width" in n.get("inputs", {})}
    assert widths == ({640} if backend == "cpu" else {896})
    assert core.one("SELECT status FROM pipeline_runs WHERE project_id=?", (p["id"],))["status"] == "completed"


def test_video_workflow_is_never_used_for_panels(project, fake_llm, fake_comfy, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    p = project(kind="comic")
    from backend.app import comics

    comics.plan(p["id"], 2, 2)
    video = workflow_library.get("video_wan22_ti2v_5b_i2v")
    b = comic_batch.create(p["id"], video["id"], {})
    assert workflow_library.get(b["workflow_id"])["kind"] == "comic_panel"
    # batch rimasto da una versione precedente con il workflow video: annullato all'avvio del worker
    core.exec("UPDATE comic_batch_runs SET workflow_id=?,status='paused' WHERE id=?", (video["id"], b["id"]))
    assert comic_batch.fix_wrong_workflows() == 1
    assert core.one("SELECT status FROM comic_batch_runs WHERE id=?", (b["id"],))["status"] == "canceled"


def test_film_on_amd_says_video_needs_nvidia(project, fake_llm, fake_comfy, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    p = project(kind="film")
    pipelines.start(p["id"])
    _drain()
    st = {r["queue"]: r for r in core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))}
    assert st["video-gpu"]["status"] == "blocked" and "CUDA" in st["video-gpu"]["error"]


def test_film_on_nvidia_laptop_generates_video(project, fake_llm, fake_comfy, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: NVIDIA)
    _lock("cuda")
    p = project(kind="film")
    pipelines.start(p["id"])
    _drain()
    st = {r["queue"]: r for r in core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))}
    assert st["video-gpu"]["status"] == "completed", st["video-gpu"]["error"]
