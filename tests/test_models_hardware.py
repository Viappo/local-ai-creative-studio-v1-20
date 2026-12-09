"""P9: Model Manager, Hardware Compatibility Manager, gestione risorse GPU e pagina Modelli e hardware.

Rete e hardware sono simulati: i download passano da _open (finto) e la macchina da compat.machine.
"""

import hashlib
import io
import json
import threading
import time

import pytest

from backend.app import compat, components, core, model_manager, resources, settings, workflow_library
from backend.app.errors import Conflict, InsufficientResources, InvalidInput
from conftest import FAKE_HW
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CPU_HW = {
    "os": "Windows 11 (test)",
    "cpu": {"name": "CPU di test"},
    "ram": {"total_gb": 16.0, "available_gb": 8.0},
    "gpus": [],
    "backends": ["cpu"],
    "best_dedicated_vram_gb": 0,
    "suggested_profile": "basic",
}


class FakeResp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


@pytest.fixture
def net(monkeypatch):
    """Hugging Face simulato: un file per URL, SHA-256 pubblicato coerente (o volutamente sbagliato)."""
    state = {"data": b"pesi-del-modello" * 1000, "sha": None, "calls": []}

    def fake_open(url):
        state["calls"].append(url)
        return FakeResp(state["data"])

    monkeypatch.setattr(model_manager, "_open", fake_open)
    monkeypatch.setattr(
        model_manager, "_hf_sha256", lambda spec: state["sha"] or hashlib.sha256(state["data"]).hexdigest()
    )
    monkeypatch.setattr(compat, "machine", lambda force=False: FAKE_HW)
    return state


def _lock():
    return json.loads((settings.path("tools") / "components.lock.json").read_text(encoding="utf-8"))["components"]


def test_manifest_requirements_and_matrix_in_sync():
    m = components.manifest()
    assert m["schema"] == 2
    for cid, spec in m["components"].items():
        if spec["type"] in ("hf", "ollama") and not cid.startswith("voice-"):
            r = spec.get("requirements")
            assert r and r.get("engine") and r.get("backends"), cid
            assert "vram_gb" in r or "by_model" in r, cid
    # la matrice distribuita deve essere quella generata dai requisiti attuali
    shipped = json.loads(compat.MATRIX_FILE.read_text(encoding="utf-8"))
    assert shipped["hardware"] == compat.build_matrix()["hardware"]
    nv8 = next(h for h in shipped["hardware"] if h["id"] == "nv-8")
    assert nv8["profiles"]["balanced"] == "ok" and nv8["workflows"]["comic_sdxl_txt2img"] == "ok"
    cpu = next(h for h in shipped["hardware"] if h["id"] == "cpu-16")
    assert cpu["workflows"]["video_wan21_t2v_1_3b"] == "non supportato"
    assert cpu["workflows"]["comic_sdxl_txt2img"] == "limite"  # ripiego su CPU


def test_evaluate_levels():
    req = {"vram_gb": 6, "vram_rec_gb": 8, "ram_gb": 16, "backends": ["cuda", "cpu"], "cpu_fallback": "lento"}
    assert compat.evaluate(req, FAKE_HW)["level"] == "ok"
    six = {**FAKE_HW, "gpus": [{**FAKE_HW["gpus"][0], "vram_total_gb": 6}], "best_dedicated_vram_gb": 6}
    e = compat.evaluate(req, six)
    assert e["level"] == "limite" and "consigliati" in e["notes"][0]
    e = compat.evaluate(req, CPU_HW)
    assert e["level"] == "limite" and e["backend"] == "cpu" and "CPU" in e["notes"][0]
    assert compat.evaluate({**req, "backends": ["cuda"]}, CPU_HW)["level"] == "non supportato"
    four = {**six, "best_dedicated_vram_gb": 4}
    assert compat.evaluate({**req, "backends": ["cuda"]}, four)["level"] == "insufficiente"
    low_ram = {**FAKE_HW, "ram": {"total_gb": 8}}
    assert compat.evaluate(req, low_ram)["level"] == "insufficiente"  # 8 < 16*0.6
    # workflow: il minimo e il modello piu pesante, gli add-on entrano nel consigliato
    wr = compat.workflow_requirements(workflow_library.required_models(workflow_library.get("comic_sdxl_ipadapter")))
    assert wr["vram_gb"] == 6 and wr["vram_rec_gb"] == 10.5 and len(wr["components"]) == 3


def test_profiles_and_benchmark(monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: FAKE_HW)
    monkeypatch.setattr(compat, "bench_llm", lambda: compat._ok("llm", 42.0, "token/s", model="qwen3:8b"))
    monkeypatch.setattr(compat, "bench_image", lambda: compat._ok("image", 18.5, "s per immagine"))
    rep = compat.report()
    prof = {p["name"]: p for p in rep["profiles"]}
    assert prof["balanced"]["level"] == "ok" and not prof["balanced"]["tested"]
    assert prof["balanced"]["status"] == "non collaudato"
    r = compat.run_benchmark(["cpu", "disk", "llm"])
    assert {x["test"] for x in r["results"]} == {"cpu", "disk", "llm"}
    assert all(x["status"] in ("ok", "limite") for x in r["results"])
    basic = next(p for p in r["profiles"] if p["name"] == "basic")
    assert not basic["tested"] and basic["missing_tests"] == ["ffmpeg"]
    if not __import__("shutil").which("ffmpeg"):
        pytest.skip("FFmpeg non installato")
    r = compat.run_benchmark(["ffmpeg", "image"])
    v = {p["name"]: p for p in r["profiles"]}
    assert v["basic"]["tested"] and v["balanced"]["tested"]
    assert v["balanced"]["status"] == "collaudato su questa macchina"
    # un'altra macchina (impronta diversa) non eredita il collaudo
    other = {**FAKE_HW, "gpus": [{**FAKE_HW["gpus"][0], "name": "Altra GPU"}]}
    assert not compat.profile_verdict("balanced", other)["tested"]
    rows = compat.benchmarks()
    assert len(rows) == 5 and rows[0]["machine"]["gpu"] == "GeForce RTX di test"


def test_benchmark_failure_is_recorded(monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: CPU_HW)

    def boom():
        raise RuntimeError("disco pieno")

    monkeypatch.setattr(compat, "bench_disk", boom)
    r = compat.run_benchmark(["disk", "llm"])
    st = {x["test"]: x for x in r["results"]}
    assert st["disk"]["status"] == "errore" and "disco pieno" in st["disk"]["details"]["error"]
    assert st["llm"]["status"] == "non disponibile"  # Ollama non avviato nei test


def test_model_manager_install_verify_remove(net):
    m = {x["id"]: x for x in model_manager.models()}
    assert m["sdxl-base"]["status"] == "non installato" and m["sdxl-base"]["vram_gb"] == 6
    assert m["sdxl-base"]["managed_in_app"] and not m["chatterbox"]["managed_in_app"]
    assert any(u["workflow"] == "comic_sdxl_txt2img" and u["default"] for u in m["sdxl-base"]["used_by"])
    assert "COMIC" in m["sdxl-base"]["profiles"]

    t = model_manager.install("sdxl-base", background=False)
    assert t["status"] == "done", t
    assert "huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/" in net["calls"][0]
    dest = settings.path("models") / "comfyui" / "checkpoints" / "sd_xl_base_1.0.safetensors"
    assert dest.read_bytes() == net["data"] and not dest.with_suffix(".safetensors.part").exists()
    lk = _lock()["sdxl-base"]
    assert lk["sha256"] == hashlib.sha256(net["data"]).hexdigest() and lk["source"] == "model-manager"
    got = model_manager.get("sdxl-base")
    assert got["status"] == "installato" and got["checksum"] == lk["sha256"]

    assert model_manager.verify("sdxl-base")["ok"]
    dest.write_bytes(b"manomesso")
    v = model_manager.verify("sdxl-base")
    assert not v["ok"] and v["status"] == "corrotto"
    assert model_manager.get("sdxl-base")["status"] == "corrotto"
    t = model_manager.update("sdxl-base", background=False)
    assert t["status"] == "done" and model_manager.verify("sdxl-base")["ok"]

    with pytest.raises(Conflict) as e:
        model_manager.remove("sdxl-base")
    assert "comic_sdxl_txt2img" in e.value.message
    r = model_manager.remove("sdxl-base", force=True)
    assert r["ok"] and "comic_sdxl_txt2img" in r["blocked_workflows"] and not dest.exists()
    assert "sdxl-base" not in _lock()
    assert [x["action"] for x in model_manager.tasks()][:2] == ["remove", "verify"]


def test_install_rejects_bad_checksum_and_non_models(net):
    net["sha"] = "0" * 64
    t = model_manager.install("wan21-vae", background=False)
    assert t["status"] == "failed" and "SHA-256" in t["error"]
    dest = settings.path("models") / "comfyui" / "vae" / "wan_2.1_vae.safetensors"
    assert not dest.exists() and not list(dest.parent.glob("*.part"))
    with pytest.raises(InvalidInput):
        model_manager.install("chatterbox")
    with pytest.raises(InvalidInput):
        model_manager.install("ffmpeg")
    # file messo a mano: la prima verifica registra lo SHA-256 come riferimento
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"vae")
    v = model_manager.verify("wan21-vae")
    assert (
        v["ok"] and v["status"] == "registrato" and _lock()["wan21-vae"]["sha256"] == hashlib.sha256(b"vae").hexdigest()
    )


def test_background_install_progress(net, monkeypatch):
    gate = threading.Event()
    orig = model_manager._download

    def slow(tid, url, dest, sha):
        gate.wait(60)  # su Windows components.status() puo richiedere alcuni secondi
        return orig(tid, url, dest, sha)

    monkeypatch.setattr(model_manager, "_download", slow)
    t = model_manager.install("wan21-vae")
    assert t["status"] == "running"
    assert model_manager.get("wan21-vae")["status"] == "in corso"
    with pytest.raises(Conflict):
        model_manager.install("wan21-vae")
    gate.set()
    for _ in range(1200):  # fino a 60 s su macchine lente
        if model_manager.task(t["id"])["status"] != "running":
            break
        time.sleep(0.05)
    assert model_manager.task(t["id"])["status"] == "done"
    assert model_manager.get("wan21-vae")["status"] == "installato"


def test_ollama_models(monkeypatch):
    from backend.app import providers

    o = providers.ollama()
    calls = []
    monkeypatch.setattr(o, "health", lambda: {"ok": True, "models": ["qwen3:8b"]})
    monkeypatch.setattr(o, "installed_models", lambda: ["qwen3:8b"])
    monkeypatch.setattr(o, "pull", lambda m: calls.append(("pull", m)) or {"status": "success"})
    monkeypatch.setattr(o, "delete_model", lambda m: calls.append(("delete", m)) or {"ok": True})
    monkeypatch.setattr(compat, "machine", lambda force=False: FAKE_HW)
    settings.save({"profile": "balanced"})
    m = {x["id"]: x for x in model_manager.models()}
    assert m["llm-main"]["installed"] and m["llm-main"]["model"] == "qwen3:8b" and m["llm-main"]["vram_gb"] == 6
    assert m["embed"]["status"] == "non installato"
    assert model_manager.install("embed", background=False)["status"] == "done"
    assert ("pull", "nomic-embed-text") in calls
    assert model_manager.remove("llm-main")["ok"] and ("delete", "qwen3:8b") in calls


def test_preflight_blocks_and_queues(fake_comfy, project, monkeypatch):
    pid = project()["id"]
    wf = workflow_library.get("video_wan21_t2v_1_3b")
    # 12 GB NVIDIA: parte
    r = workflow_library.run(pid, wf, {"prompt": "mare"}, asset_name="clip")
    assert r["assets"]
    assert resources.status()["recent_preflight"][0]["level"] == "ok"
    # solo CPU: il video Wan non puo girare, viene bloccato prima di ComfyUI
    monkeypatch.setattr(compat, "machine", lambda force=False: CPU_HW)
    n = len(fake_comfy.calls) if hasattr(fake_comfy, "calls") else None
    with pytest.raises(InsufficientResources) as e:
        workflow_library.run(pid, wf, {"prompt": "mare"})
    assert e.value.status == 507 and "CUDA" in e.value.message
    if n is not None:
        assert len(fake_comfy.calls) == n
    # SDXL su CPU: al limite, parte con l'avviso registrato nei metadati dell'asset
    r = workflow_library.run(pid, workflow_library.get("comic_sdxl_txt2img"), {"prompt": "faro"}, asset_name="tav")
    meta = json.loads(core.one("SELECT metadata_json FROM assets WHERE id=?", (r["assets"][0]["id"],))["metadata_json"])
    assert any("CPU" in w for w in meta["resource_warnings"])
    # con "solo avviso" anche il video parte
    resources.set_limits({"vram_policy": "warn"})
    assert workflow_library.run(pid, wf, {"prompt": "mare"})["assets"]
    with pytest.raises(InvalidInput):
        resources.set_limits({"gpu_jobs": 9})


def test_gpu_slot_serializes(monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: FAKE_HW)  # niente rilevamento reale (lento su Windows)
    order, active, peak = [], [0], [0]

    def job(i):
        with resources.gpu_slot(f"lavoro {i}"):
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            order.append(i)
            time.sleep(0.2)
            active[0] -= 1

    ts = [threading.Thread(target=job, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    seen = None
    for _ in range(200):  # i thread partono con tempi diversi su ogni sistema
        st = resources.status()
        if len(st["active"]) == 1 and len(st["waiting"]) >= 1:
            seen = st
            break
        time.sleep(0.005)
    [t.join() for t in ts]
    assert seen, "coda GPU non osservata"
    assert peak[0] == 1 and sorted(order) == [0, 1, 2, 3]
    resources.set_limits({"gpu_jobs": 2})
    ts = [threading.Thread(target=job, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert peak[0] == 2


def test_api_models_compat_resources(client, net, monkeypatch):
    from backend.app import providers

    d = client.get("/api/system/models").json()
    assert {"models", "disk", "tasks"} <= set(d) and any(m["id"] == "sdxl-base" for m in d["models"])
    t = client.post("/api/system/models/wan21-vae/install").json()
    for _ in range(1200):  # fino a 60 s su macchine lente
        t = client.get(f"/api/system/models/tasks/{t['id']}").json()
        if t["status"] != "running":
            break
        time.sleep(0.05)
    assert t["status"] == "done"
    assert client.post("/api/system/models/wan21-vae/verify").json()["ok"]
    r = client.post("/api/system/models/wan21-vae/remove", json={})
    assert r.status_code == 409 and "comic" not in r.json()["message"]  # il VAE Wan e usato solo dai video
    assert client.post("/api/system/models/wan21-vae/remove", json={"force": True}).json()["ok"]
    assert client.post("/api/system/models/ffmpeg/install").status_code == 422
    assert client.get("/api/system/models/nope").status_code == 404

    c = client.get("/api/system/compat").json()
    assert c["machine"]["vram_gb"] == 12 and len(c["workflows"]) == len(workflow_library.library_files())
    assert {p["name"] for p in c["profiles"]} == {"basic", "balanced", "quality"}
    assert len(client.get("/api/system/compat/matrix").json()["hardware"]) == len(compat.REFERENCE)
    p = client.get("/api/system/compat/workflow/video_wan22_ti2v_5b_i2v").json()
    assert p["level"] in ("ok", "limite") and p["estimate"]["vram_gb"] == 8

    monkeypatch.setattr(compat, "machine", lambda force=False: CPU_HW)
    p = client.get("/api/system/compat/workflow/video_wan21_t2v_1_3b").json()
    assert p["level"] == "non supportato"  # in sola lettura non blocca, mostra l'esito

    b = client.post("/api/system/benchmarks", json={"tests": ["cpu"]}).json()
    assert b["results"][0]["test"] == "cpu"
    assert client.get(f"/api/system/benchmarks/{b['run_id']}").json()[0]["test"] == "cpu"
    assert len(client.get("/api/system/benchmarks").json()) == 1

    s = client.get("/api/system/resources").json()
    assert s["limits"]["gpu_jobs"] == 1 and s["limits"]["vram_policy"] == "block"
    s = client.put("/api/system/resources/limits", json={"gpu_jobs": 2, "vram_policy": "warn"}).json()
    assert s["gpu_jobs"] == 2 and settings.get("limits")["vram_policy"] == "warn"
    assert client.put("/api/system/resources/limits", json={"vram_policy": "boh"}).status_code == 422

    c = providers.comfyui()
    o = providers.ollama()
    monkeypatch.setattr(c, "free", lambda: {"ok": True, "status": 200})
    monkeypatch.setattr(o, "unload_all", lambda: ["qwen3:8b"])
    r = client.post("/api/system/resources/release").json()
    assert r["comfyui"]["ok"] and r["ollama"] == ["qwen3:8b"]

    for page in ("models.html", "models.js", "models.css", "common.js"):
        assert client.get(f"/static/{page}").status_code == 200
    html = client.get("/static/models.html").text
    for t in ("MODELLI", "HARDWARE E PROFILI", "COMPATIBILITA", "RISORSE"):
        assert t in html
    assert "lacs-nav" in client.get("/static/common.js").text
    assert "models.html" in client.get("/static/index.html").text


def test_windows_registry_gpus_skip_virtual_adapters(monkeypatch):
    from backend.app import hardware

    data = [
        {"name": "Microsoft Hyper-V Video", "vram": 0, "driver": "10.0"},
        {"name": "VMware SVGA 3D", "vram": 0, "driver": "9"},
        {"name": "AMD Radeon RX 6600", "vram": 8 * 1024**3, "driver": "31.0"},
        {"name": "Intel(R) UHD Graphics 770", "vram": 128 * 1024**2, "driver": "31"},
        {"name": "Strana Scheda", "vram": None, "driver": "1"},
    ]
    monkeypatch.setattr(hardware.sys, "platform", "win32")
    monkeypatch.setattr(hardware, "_powershell", lambda script, timeout=20: json.dumps(data))
    g = {x["name"]: x for x in hardware.windows_gpus()}
    assert set(g) == {"AMD Radeon RX 6600", "Intel(R) UHD Graphics 770", "Strana Scheda"}
    assert g["AMD Radeon RX 6600"]["dedicated"] and g["AMD Radeon RX 6600"]["vram_total_gb"] == 8
    assert not g["Intel(R) UHD Graphics 770"]["dedicated"] and not g["Strana Scheda"]["dedicated"]


def test_only_allowed_ollama_models(tmp_path, monkeypatch):
    """1.35.0: la suite usa solo i modelli Ollama rimasti sul PC di Stefano."""
    import json as _json

    from backend.app import settings

    allowed = {"qwen3:8b", "gpt-oss:20b", "qwen3-coder:30b", "nomic-embed-text"}
    settings.save({"models": {"llm": "qwen3:14b", "llm_fast": "qwen3:4b", "vision": "qwen2.5vl:7b", "embedding": "x"}})
    m = settings.load(force=True)["models"]
    assert m["llm"] == "qwen3:8b" and m["llm_fast"] == "qwen3:8b"
    assert m["embedding"] == "nomic-embed-text" and m["vision"] == ""
    settings.save({"models": {"llm": "gpt-oss:20b", "llm_fast": "qwen3:latest"}})
    m = settings.load(force=True)["models"]
    assert m["llm"] == "gpt-oss:20b" and m["llm_fast"] == "qwen3:8b"
    manifest = _json.loads((ROOT / "installer" / "components.json").read_text(encoding="utf-8"))
    ollama = {c["model"] for c in manifest["components"].values() if c["type"] == "ollama"}
    assert ollama <= allowed
    from backend.app import hardware

    assert {p["llm"] for p in hardware.PROFILES.values()} <= allowed


def test_installer_python_fallback_present():
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    for fn in ("function Test-PythonRuns", "function New-AppVenv", "function New-PortablePython",
               "function Get-ExecutionBlockDiagnosis", "function Get-OllamaModelsDir"):
        assert fn in common
    assert "Invoke-Uv @('venv'" in common and common.count("New-AppVenv ") >= 3


def test_torch_constraints_use_package_metadata():
    """1.35.1: torch.__version__ ("2.4.1+cpu") non deve finire nei vincoli di ComfyUI (DirectML)."""
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    assert 'import torch;print(torch.__version__)' not in common
    assert "Get-InstalledPins $py @('torch', 'torchvision', 'torchaudio')" in common


def test_installer_handles_defender_asr_block():
    """1.35.3: la regola ASR 'prevalenza' di Defender blocca gli exe dello Studio: l'installer la segnala e offre l'esclusione."""
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    assert "01443614-cd74-433a-b99e-2ecdc07bfc25" in common and "function Add-StudioAsrExclusion" in common
    for f in ("install.ps1", "update.ps1"):
        assert "[switch]$EsclusioneDefender" in (ROOT / "installer" / f).read_text(encoding="utf-8-sig")
    assert "ForEach-Object { Write-Host" in common  # output di python nel log dell'installazione
    assert b"EsclusioneDefender" in (ROOT / "AVVIA.bat").read_bytes()


def test_amd_uses_rocm_not_directml_for_comfyui():
    """1.36.0: torch-directml (PyTorch 2.4.1) non fa partire ComfyUI 0.47; sulle AMD si usa PyTorch ROCm o la CPU."""
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    assert "'torch-directml', 'torchvision==0.19.1'" not in common
    assert "function Install-RocmTorch" in common and "function Test-TorchGpu" in common
    assert "'RX 6600' = 'gfx1032'" in common and "https://stable.repo.amd.com/rocm/whl-next/" in common


def test_comfy_reason_only_last_start_and_stale_directml():
    import json

    from backend.app import settings
    import importlib

    comfyui = importlib.import_module("backend.app.providers.comfyui")

    log = settings.path("logs") / "comfyui.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("\n==== t1 avvio comfyui ====\nmain.py: error: unrecognized arguments: --directml\n"
                   "\n==== t2 avvio comfyui ====\nStarting server\n", encoding="utf-8")
    assert comfyui._log_reason() is None  # l'errore e di un avvio precedente
    log.write_text(log.read_text(encoding="utf-8") + "RuntimeError: boom\n", encoding="utf-8")
    assert "boom" in comfyui._log_reason()
    lock = settings.path("tools") / "components.lock.json"
    lock.parent.mkdir(parents=True, exist_ok=True)
    old = lock.read_text(encoding="utf-8") if lock.exists() else None
    try:
        lock.write_text(json.dumps({"components": {"comfyui": {"backend": "directml", "launch_args": ["--directml"]}}}),
                        encoding="utf-8")
        assert "RIPARA_COMFYUI" in comfyui._log_reason()
    finally:
        if old is None:
            lock.unlink()
        else:
            lock.write_text(old, encoding="utf-8")


def test_installer_verifies_comfy_start_and_repairs_directml():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    common = (root / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    assert "--quick-test-for-ci" in common and "Test-ComfyStale" in common
    assert "'--directml'" not in common.replace("-contains '--directml'", "")
    assert "repair_comfyui.ps1" in (root / "AVVIA.bat").read_text(encoding="utf-8")
    assert (root / "RIPARA_COMFYUI.bat").exists()
