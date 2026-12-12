"""1.36.8: blocco della GPU gia all'avvio di ComfyUI, versioni estratte in cartelle diverse, lavori doppi in coda."""

import json

from backend.app import app_versions, comfy_doctor, comfy_runtime, core, maintenance, pipelines, providers, settings

BASE = ["--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"]
CRASH_LOG = (
    "==== 2026-12-12T17:00:00+01:00 avvio comfyui ====\n"
    "[INFO] Device: cuda:0 AMD Radeon RX 6600 : native\n"
    "RuntimeError: CUDA error: unspecified launch failure\n"
    "Search for `hipErrorLaunchFailure' in https://rocm.docs.amd.com\n"
)


def _setup(monkeypatch, log_text, healthy_after_restart=True):
    f = settings.path("tools") / "components.lock.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"components": {"comfyui": {"backend": "rocm", "python": "x",
                                                        "launch_args": BASE + ["--force-fp16"]}}}), encoding="utf-8")
    logs = settings.path("logs")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "comfyui.log").write_text(log_text, encoding="utf-8")
    state = {"up": False, "restarts": 0}
    c = providers.comfyui()
    monkeypatch.setattr(c, "health", lambda: {"ok": state["up"]})
    monkeypatch.setattr(comfy_doctor, "_supervisor", lambda: {"control_url": "x", "token": "y"})

    def restart():
        state["restarts"] += 1
        # il nuovo avvio con gli argomenti piu sicuri riparte da un log pulito
        (logs / "comfyui.log").write_text("==== nuovo avvio comfyui ====\n[INFO] Starting server\n", encoding="utf-8")
        state["up"] = healthy_after_restart
        return {"ok": True}

    monkeypatch.setattr(comfy_doctor, "restart", restart)
    monkeypatch.setattr(comfy_runtime, "wait_healthy", lambda seconds=300: state["up"])
    comfy_runtime._watch["last"] = 0.0
    return state


def test_watchdog_degrades_when_gpu_crashes_at_startup(lacs_home, monkeypatch):
    state = _setup(monkeypatch, CRASH_LOG)
    out = maintenance.tick()
    assert out.get("comfyui", {}).get("ok") and state["restarts"] == 1
    e = comfy_runtime.entry()
    assert comfy_runtime.level() == 1 and "--use-split-cross-attention" in e["launch_args"]
    assert "hipErrorLaunchFailure" in e["fallback_reason"]


def test_watchdog_leaves_slow_but_clean_startup_alone(lacs_home, monkeypatch):
    state = _setup(monkeypatch, "==== avvio comfyui ====\n[INFO] Total VRAM 8176 MB\n")
    assert comfy_runtime.watchdog() is None and state["restarts"] == 0 and comfy_runtime.level() == 0


def test_ensure_running_skips_plain_restart_after_startup_crash(lacs_home, monkeypatch):
    state = _setup(monkeypatch, CRASH_LOG)
    assert comfy_runtime.ensure_running()
    assert state["restarts"] == 1 and comfy_runtime.level() == 1


def test_new_pipeline_cancels_leftover_jobs_of_old_runs(project):
    p = project(kind="comic")
    first = pipelines.start(p["id"])
    core.exec("UPDATE pipeline_runs SET status='blocked' WHERE id=?", (first["run_id"],))
    core.exec("UPDATE jobs SET status='blocked' WHERE project_id=? AND queue='image-gpu'", (p["id"],))
    pipelines.start(p["id"])
    live = core.rows("SELECT queue FROM jobs WHERE project_id=? AND status IN ('pending','blocked')", (p["id"],))
    queues = [j["queue"] for j in live]
    assert len(queues) == len(set(queues)) == len(pipelines.QUEUES["comic"])
    assert core.one("SELECT status FROM pipeline_runs WHERE id=?", (first["run_id"],))["status"] == "canceled"


def _app(d, v):
    (d / "backend" / "app").mkdir(parents=True)
    (d / "backend" / "app" / "main.py").write_text("")
    (d / "bin").mkdir()
    (d / "bin" / "StudioLauncher.exe").write_text("")
    (d / "VERSION").write_text(v + "\n")


def test_versions_warns_about_newer_extracted_folder(lacs_home, tmp_path):
    old = tmp_path / "Agente Artistico"
    _app(old, "1.36.6")
    new = old / "Local_AI_Creative_Studio_1.36.8" / "Local_AI_Creative_Studio"
    _app(new, "1.36.8")
    r = app_versions.check(old)
    assert r["newer_available"] and r["newest"]["version"] == "1.36.8" and "AVVIA.bat" in r["message"]
    assert not app_versions.check(new)["newer_available"]
