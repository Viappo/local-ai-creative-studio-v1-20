"""Fumetto completo su un PC come quello di Stefano: Ryzen + RX 6600 8 GB (DirectML/ROCm), ComfyUI anche su CPU."""

import json

import pytest

from conftest import needs_ffmpeg

from backend.app import comic_batch, compat, core, pipelines, settings, worker, workflow_library

# prove end-to-end lunghe (pipeline intere con FFmpeg): nella CI, non nell'autotest dell'installazione
pytestmark = pytest.mark.engine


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
    # ogni vignetta nella forma della sua cornice; sulla CPU con l'area ridotta (circa 640x832), sulla GPU ~1 MP
    sizes = {(n["inputs"]["width"], n["inputs"]["height"]) for g in fake_comfy.graphs for n in g.values()
             if n.get("class_type") == "EmptyLatentImage"}
    assert len(sizes) > 1, sizes  # layout diversi: vignette larghe e alte
    for w, h in sizes:
        assert w % 64 == 0 and h % 64 == 0
        assert (w * h <= 640 * 832 * 1.1) if backend == "cpu" else (0.85e6 <= w * h <= 1.1e6), (w, h)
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


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["film", "animation"])
def test_film_on_amd_is_made_with_animated_stills(project, fake_llm, fake_comfy, fake_piper, monkeypatch, kind):
    """Sulla RX 6600 (niente CUDA) senza LTX-Video installato il film si fa lo stesso: fotogrammi chiave SDXL animati,
    voce, musica, sottotitoli, MP4. (Con LTX-Video installato: test_master_integrity.test_ltx_video_on_amd.)"""
    import subprocess

    from backend.app import ltx_video

    monkeypatch.setattr(ltx_video, "available", lambda pid=None: False)
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    p = project(kind=kind)
    pipelines.start(p["id"])
    _drain()
    jobs = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))
    assert {j["status"] for j in jobs} == {"completed"}, "\n".join(f"{j['queue']} {j['status']} {j['error']}" for j in jobs)
    res = {j["queue"]: j["result_json"] for j in core.rows("SELECT queue,result_json FROM jobs WHERE project_id=?", (p["id"],))}
    shots = core.rows("SELECT * FROM video_shots WHERE project_id=?", (p["id"],))
    assert shots and all(s["status"] == "generated" and s["narration_asset_id"] for s in shots), res["audio-gpu"]
    # nessun modello video (Wan) usato: solo immagini SDXL e musica
    classes = {n.get("class_type") for g in fake_comfy.graphs for n in g.values()}
    assert "SaveVideo" not in classes and "SaveAudio" in classes, res["audio-gpu"]
    master = core.one("SELECT * FROM deliverables WHERE project_id=? AND type='video_master'", (p["id"],))
    meta = json.loads(master["metadata_json"])
    assert meta["subtitles"] and meta["audio_tracks"] >= len(shots) + 1
    f = core.resolve(master["path"])
    from backend.app import providers

    info = providers.ffmpeg().probe(f)
    kinds = {st["codec_type"] for st in info["streams"]}
    assert kinds == {"video", "audio", "subtitle"}, kinds
    assert abs(float(info["format"]["duration"]) - meta["timeline_s"]) < 1.0
    # la camera si muove davvero: primo e ultimo fotogramma della prima clip sono diversi
    clip = core.one("SELECT a.path FROM video_shots s JOIN assets a ON a.id=s.asset_id WHERE s.project_id=? "
                    "ORDER BY s.ordinal LIMIT 1", (p["id"],))
    ff = providers.ffmpeg().exe()
    first = subprocess.run([ff, "-v", "error", "-i", str(core.resolve(clip["path"])), "-vframes", "1", "-f", "rawvideo",
                            "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    last = subprocess.run([ff, "-v", "error", "-sseof", "-0.1", "-i", str(core.resolve(clip["path"])), "-vframes", "1",
                           "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    assert first != last
    types = {d["type"] for d in core.rows("SELECT type FROM deliverables WHERE project_id=?", (p["id"],))}
    assert "subtitles_srt" in types


def test_film_on_nvidia_laptop_generates_video(project, fake_llm, fake_comfy, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: NVIDIA)
    _lock("cuda")
    p = project(kind="film")
    pipelines.start(p["id"])
    _drain()
    st = {r["queue"]: r for r in core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))}
    assert st["video-gpu"]["status"] == "completed", st["video-gpu"]["error"]


def _gpu_crashes(fake_comfy, monkeypatch, n):
    """Le prime n vignette fanno crollare la GPU come sulla RX 6600 (hipErrorLaunchFailure)."""
    from backend.app import comfy_doctor, providers
    from backend.app.errors import ProviderError

    c = providers.comfyui()
    orig = c.execute
    state = {"crashes": 0, "restarts": 0}

    def execute(job, *a, **k):
        if state["crashes"] < n:
            state["crashes"] += 1
            raise ProviderError("Errore durante l'esecuzione del workflow: CUDA error: unspecified launch failure "
                                "Search for `hipErrorLaunchFailure'")
        return orig(job, *a, **k)

    monkeypatch.setattr(c, "execute", execute)
    monkeypatch.setattr(comfy_doctor, "_supervisor", lambda: {"control_url": "x", "token": "y"})

    def restart():
        state["restarts"] += 1
        return {"ok": True, "message": "riavvio"}

    monkeypatch.setattr(comfy_doctor, "restart", restart)
    return state


def _lock_args(backend, args):
    f = settings.path("tools") / "components.lock.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"components": {"comfyui": {"backend": backend, "python": "x", "launch_args": args}}}),
                 encoding="utf-8")


@pytest.mark.parametrize("crashes,level,width", [(1, 1, 896), (2, 2, 640)])
def test_gpu_crash_falls_back_and_finishes_comic(project, fake_llm, fake_comfy, monkeypatch, crashes, level, width):
    from backend.app import comfy_runtime

    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    base = ["--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"]
    _lock_args("rocm", base + ["--force-fp16"])
    _realistic(fake_comfy, monkeypatch)
    state = _gpu_crashes(fake_comfy, monkeypatch, crashes)
    p = project(kind="comic")
    pipelines.start(p["id"])
    _drain()
    jobs = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))
    assert {j["status"] for j in jobs} == {"completed"}, jobs
    assert state["restarts"] == crashes
    e = comfy_runtime.entry()
    assert comfy_runtime.level() == level and e["gpu_launch_args"] == base + ["--force-fp16"]
    if level == 1:
        assert "--use-split-cross-attention" in e["launch_args"] and "--force-fp16" in e["launch_args"]
    else:
        assert e["launch_args"] == base + ["--cpu"] and e["backend"] == "cpu"
    widths = {n["inputs"].get("width") for g in fake_comfy.graphs for n in g.values() if "width" in n.get("inputs", {})}
    assert width in widths
    panels = core.rows(
        "SELECT p.asset_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE g.project_id=?", (p["id"],)
    )
    assert all(x["asset_id"] for x in panels)
    # RIPROVA LA GPU torna agli argomenti dell'installazione
    from backend.app import comfy_doctor

    comfy_doctor.retry_gpu()
    assert comfy_runtime.level() == 0 and comfy_runtime.entry()["launch_args"] == base + ["--force-fp16"]


def test_pipeline_resumes_paused_batch_instead_of_new_one(project, fake_llm, fake_comfy, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _realistic(fake_comfy, monkeypatch)
    p = project(kind="comic")
    from backend.app import comics

    comics.plan(p["id"], 2, 2)
    b = comic_batch.create(p["id"], None, {})
    core.exec("UPDATE comic_batch_runs SET status='paused',error='vecchio errore' WHERE id=?", (b["id"],))
    pipelines.start(p["id"])
    _drain()
    rows = core.rows("SELECT status FROM comic_batch_runs WHERE project_id=?", (p["id"],))
    assert [r["status"] for r in rows] == ["completed"]
