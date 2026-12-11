import json

from backend.app import comfy_doctor, settings


def _lock(entry):
    f = settings.path("tools") / "components.lock.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"components": {"comfyui": entry}}), encoding="utf-8")


def _log(text):
    f = settings.path("logs") / "comfyui.log"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")


def test_not_installed(lacs_home):
    d = comfy_doctor.diagnose()
    assert not d["ok"] and d["action_id"] == "install"


def test_directml_needs_repair(lacs_home):
    _lock({"backend": "directml", "launch_args": ["--directml"], "python": "x"})
    d = comfy_doctor.diagnose()
    assert "DirectML" in d["cause"] and d["action_id"] == "repair"


def test_rocm_crash_suggests_cpu_and_only_last_start(lacs_home, tmp_path):
    py = tmp_path / "python.exe"
    py.write_text("")
    _lock({"backend": "rocm", "torch": "2.15.0", "launch_args": ["--force-fp16"], "python": str(py)})
    _log("==== t1 avvio comfyui ====\nModuleNotFoundError: x\n==== t2 avvio comfyui ====\n"
         "RuntimeError: HIP error: invalid device function\n")
    d = comfy_doctor.diagnose()
    assert d["action_id"] == "repair_cpu" and "ROCm" in d["cause"]
    assert all("ModuleNotFoundError" not in x for x in d["log_comfyui"])
    t = comfy_doctor.report_text()
    assert "DIAGNOSI COMFYUI" in t and "HIP error" in t


def test_unknown_crash_shows_last_line(lacs_home, tmp_path):
    py = tmp_path / "python.exe"
    py.write_text("")
    _lock({"backend": "cpu", "launch_args": ["--cpu"], "python": str(py)})
    _log("==== t avvio comfyui ====\nqualcosa\nValueError: boom C:\\Users\\Stefano\\x\n")
    d = comfy_doctor.diagnose()
    assert "boom" in d["cause"] and "Stefano" not in d["cause"]


def test_endpoints(client, lacs_home):
    assert client.get("/api/system/comfyui/diagnosis").status_code == 200
    r = client.get("/api/system/comfyui/report")
    assert r.status_code == 200 and "DIAGNOSI COMFYUI" in r.text
    r = client.post("/api/system/comfyui/restart").json()
    assert r["ok"] is False and "desktop" in r["message"]
