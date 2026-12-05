"""Hardware Compatibility Manager (sez. 38 e 44): cosa gira su questa macchina, e con quali limiti.

- valutazione di ogni modello rispetto all'hardware rilevato: ok / limite / insufficiente / non supportato,
  con il ripiego su CPU quando esiste;
- valutazione dei workflow (modelli caricati insieme) e dei profili Basic / Balanced / Quality;
- matrice di compatibilita per classi di hardware di riferimento (installer/compatibility.json);
- collaudo del profilo: prove reali su questa macchina (CPU, disco, FFmpeg, LLM, immagine) registrate nel database.
  Un profilo e "collaudato su questa macchina" solo se le prove richieste sono passate con la stessa impronta hardware.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from . import components, core, hardware, providers, settings
from .errors import NotFound

LEVELS = ("ok", "limite", "insufficiente", "non supportato")
LEVEL_LABEL = {
    "ok": "Compatibile",
    "limite": "Al limite",
    "insufficiente": "Insufficiente",
    "non supportato": "Non supportato",
}
MATRIX_FILE = core.ROOT / "installer" / "compatibility.json"
PROFILE_TESTS = {
    "basic": ["cpu", "disk", "ffmpeg", "llm"],
    "balanced": ["cpu", "disk", "ffmpeg", "llm", "image"],
    "quality": ["cpu", "disk", "ffmpeg", "llm", "image"],
}
GPU_BACKENDS = ("cuda", "rocm", "directml")
_hw_cache: dict = {}


# ------------------------------------------------------------------------------------------------- hardware
def machine(force=False) -> dict:
    """Rilevamento hardware con cache di 60 secondi (su Windows interroga PowerShell)."""
    if force or not _hw_cache or time.time() - _hw_cache["t"] > 60:
        _hw_cache.update(t=time.time(), d=hardware.detect())
    return _hw_cache["d"]


def summary(hw: dict) -> dict:
    """Le grandezze che contano per la compatibilita, in forma compatta."""
    ded = [g for g in hw.get("gpus", []) if g.get("dedicated")]
    best = max(ded, key=lambda g: g.get("vram_total_gb") or 0) if ded else None
    free = [g["vram_free_gb"] for g in ded if g.get("vram_free_gb") is not None]
    return {
        "gpu": best["name"] if best else None,
        "vendor": best["vendor"] if best else None,
        "vram_gb": hw.get("best_dedicated_vram_gb") or 0,
        "vram_free_gb": max(free) if free else None,
        "ram_gb": (hw.get("ram") or {}).get("total_gb") or 0,
        "backends": hw.get("backends") or ["cpu"],
        "driver": best.get("driver") if best else None,
    }


def fingerprint(hw: dict) -> str:
    s = summary(hw)
    key = json.dumps(
        [
            hw.get("os", "").split(" (")[0],
            (hw.get("cpu") or {}).get("name"),
            round(s["ram_gb"]),
            s["gpu"],
            round(s["vram_gb"], 1),
            s["driver"],
        ],
    )
    return hashlib.sha256(key.encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------- valutazione
def evaluate(req: dict, hw: dict) -> dict:
    """Confronta i requisiti stimati di un modello con l'hardware: livello, backend scelto e note."""
    s = summary(hw) if "gpus" in hw else hw
    want = req.get("backends") or ["cpu"]
    gpu_ok = [b for b in s["backends"] if b in GPU_BACKENDS and b in want]
    vmin, vrec, ram = req.get("vram_gb") or 0, req.get("vram_rec_gb") or req.get("vram_gb") or 0, req.get("ram_gb") or 0
    notes = []
    if not vmin and not vrec:
        level, backend = "ok", gpu_ok[0] if gpu_ok else "cpu"
    elif gpu_ok and s["vram_gb"] >= vrec:
        level, backend = "ok", gpu_ok[0]
    elif gpu_ok and s["vram_gb"] >= vmin:
        level, backend = "limite", gpu_ok[0]
        notes.append(f"VRAM {s['vram_gb']:g} GB: sotto i {vrec:g} GB consigliati, possibile offload in RAM")
    elif "cpu" in want:
        level, backend = "limite", "cpu"
        why = "nessun backend GPU supportato" if not gpu_ok else f"VRAM {s['vram_gb']:g} GB < {vmin:g} GB minimi"
        notes.append(f"{why}: esecuzione su CPU ({req.get('cpu_fallback') or 'molto lenta'})")
    elif not gpu_ok:
        level, backend = "non supportato", None
        notes.append("richiede " + " o ".join(b.upper() for b in want if b != "cpu") + ", non disponibile qui")
    else:
        level, backend = "insufficiente", gpu_ok[0]
        notes.append(f"VRAM {s['vram_gb']:g} GB < {vmin:g} GB minimi e nessun ripiego su CPU")
    if ram and s["ram_gb"] and s["ram_gb"] < ram:
        if s["ram_gb"] < ram * 0.6:
            level = _worst(level, "insufficiente")
        else:
            level = _worst(level, "limite")
        notes.append(f"RAM {s['ram_gb']:g} GB < {ram:g} GB consigliati")
    return {
        "level": level,
        "label": LEVEL_LABEL[level],
        "backend": backend,
        "notes": notes,
        "vram_gb": vmin,
        "vram_rec_gb": vrec,
        "ram_gb": ram,
    }


def _worst(a, b):
    return a if LEVELS.index(a) >= LEVELS.index(b) else b


def _req_for(cid, spec, profile=None):
    r = dict(spec.get("requirements") or {})
    by = r.pop("by_model", None)
    if by:
        model = spec.get("choices", {}).get(profile or "balanced") if spec.get("choices") else spec.get("model")
        if model in by:
            r["vram_gb"], r["vram_rec_gb"], r["ram_gb"] = by[model]
            r["model"] = model
    return r


def combine(reqs: list[dict]) -> dict:
    """Requisiti di piu modelli usati dallo stesso workflow.

    ComfyUI carica encoder, modello principale e VAE in sequenza e scarica cio che non serve: il minimo e il
    modello piu pesante; il consigliato aggiunge gli add-on (encoder, adapter, VAE) per tenerli tutti in VRAM.
    """
    main = [r for r in reqs if not r.get("addon")] or reqs
    add = [r for r in reqs if r.get("addon")]
    base = max(main or [{}], key=lambda r: r.get("vram_gb") or 0)
    vmin = max([r.get("vram_gb") or 0 for r in reqs] or [0])
    rec = max([r.get("vram_rec_gb") or r.get("vram_gb") or 0 for r in main] or [0]) + sum(
        r.get("vram_gb") or 0 for r in add
    )
    out = {
        "vram_gb": round(vmin, 1),
        "vram_rec_gb": round(max(rec, vmin), 1),
        "ram_gb": max([r.get("ram_gb") or 0 for r in reqs] or [0]),
        "cpu_fallback": base.get("cpu_fallback"),
    }
    sets = [set(r.get("backends") or ["cpu"]) for r in reqs]
    out["backends"] = sorted(set.intersection(*sets)) if sets else ["cpu"]
    return out


def file_components() -> dict:
    """Percorso relativo del modello ComfyUI -> id del componente."""
    return {
        spec["dest"]: cid
        for cid, spec in components.manifest()["components"].items()
        if spec["type"] == "hf" and "dest" in spec
    }


def workflow_requirements(model_files: list[str]) -> dict:
    m = components.manifest()["components"]
    fc = file_components()
    reqs, unknown = [], []
    for rel in model_files:
        cid = fc.get(rel)
        if cid and m[cid].get("requirements"):
            reqs.append({**m[cid]["requirements"], "component": cid})
        else:
            unknown.append(rel)
    out = combine(reqs)
    out["components"] = [r["component"] for r in reqs]
    out["unknown"] = unknown
    return out


def report(hw: dict | None = None) -> dict:
    """Matrice completa per questa macchina: modelli, workflow, profili."""
    from . import workflow_library

    hw = hw or machine()
    m = components.manifest()
    prof = settings.get("profile")
    if prof in (None, "auto"):
        prof = hw.get("suggested_profile", "balanced")
    models = []
    for cid, spec in m["components"].items():
        if not spec.get("requirements"):
            continue
        req = _req_for(cid, spec, prof)
        models.append(
            {
                "id": cid,
                "name": spec["label"],
                "type": spec["type"],
                "engine": req.get("engine"),
                "model": req.get("model"),
                **evaluate(req, hw),
            }
        )
    wfs = []
    for wf in workflow_library.library_files():
        req = workflow_requirements(wf.get("models", []))
        wfs.append({"name": wf["name"], "kind": wf["kind"], "components": req["components"], **evaluate(req, hw)})
    profiles = [profile_verdict(p, hw) for p in ("basic", "balanced", "quality")]
    return {
        "machine": summary(hw),
        "fingerprint": fingerprint(hw),
        "suggested_profile": hw.get("suggested_profile"),
        "active_profile": prof,
        "models": models,
        "workflows": wfs,
        "profiles": profiles,
        "levels": LEVEL_LABEL,
    }


def profile_verdict(name: str, hw: dict) -> dict:
    """Un profilo e compatibile se i suoi componenti obbligatori lo sono; e 'collaudato' solo dopo le prove reali."""
    m = components.manifest()
    up = name.upper() if name.upper() in m["profiles"] else None
    llm = m["components"].get("llm-main")
    reqs = []
    if llm:
        reqs.append(("llm-main", _req_for("llm-main", llm, name)))
    details = hardware.PROFILES.get(name, {})
    img = "sdxl-base" if details.get("image") else None
    if img and img in m["components"]:
        reqs.append((img, _req_for(img, m["components"][img], name)))
    if details.get("video") and "wan21-t2v-1.3b" in m["components"]:
        reqs.append(("wan21-t2v-1.3b", _req_for("wan21-t2v-1.3b", m["components"]["wan21-t2v-1.3b"], name)))
    level, notes = "ok", []
    for cid, r in reqs:
        e = evaluate(r, hw)
        level = _worst(level, e["level"])
        notes += [f"{m['components'][cid]['label']}: {n}" for n in e["notes"]]
    tested = tested_profile(name, fingerprint(hw))
    return {
        "name": name,
        "label": name.capitalize(),
        "level": level,
        "label_level": LEVEL_LABEL[level],
        "notes": notes,
        "llm": details.get("llm"),
        "image": details.get("image"),
        "video": details.get("video"),
        "music": details.get("music"),
        "tested": tested["tested"],
        "tested_at": tested.get("at"),
        "missing_tests": tested["missing"],
        "manifest_profile": up,
        "status": "collaudato su questa macchina" if tested["tested"] else "non collaudato",
    }


# ------------------------------------------------------------------------------------------------- matrice di riferimento
REFERENCE = [
    {"id": "cpu-16", "label": "Solo CPU, 16 GB RAM", "vram_gb": 0, "ram_gb": 16, "backends": ["cpu"]},
    {"id": "igpu-16", "label": "GPU integrata (Intel/AMD), 16 GB RAM", "vram_gb": 0, "ram_gb": 16, "backends": ["cpu"]},
    {"id": "nv-6", "label": "NVIDIA 6 GB, 16 GB RAM", "vram_gb": 6, "ram_gb": 16, "backends": ["cuda", "cpu"]},
    {
        "id": "nv-8",
        "label": "NVIDIA 8 GB, 32 GB RAM (es. RTX 4060/5070 Laptop)",
        "vram_gb": 8,
        "ram_gb": 32,
        "backends": ["cuda", "cpu"],
    },
    {"id": "nv-12", "label": "NVIDIA 12 GB, 32 GB RAM", "vram_gb": 12, "ram_gb": 32, "backends": ["cuda", "cpu"]},
    {"id": "nv-16", "label": "NVIDIA 16 GB o piu, 64 GB RAM", "vram_gb": 16, "ram_gb": 64, "backends": ["cuda", "cpu"]},
    {
        "id": "amd-dml-8",
        "label": "AMD/Intel dedicata 8 GB con DirectML, 32 GB RAM",
        "vram_gb": 8,
        "ram_gb": 32,
        "backends": ["directml", "cpu"],
    },
    {
        "id": "amd-rocm-16",
        "label": "AMD 16 GB con ROCm (Linux), 32 GB RAM",
        "vram_gb": 16,
        "ram_gb": 32,
        "backends": ["rocm", "cpu"],
    },
]


def build_matrix() -> dict:
    """Matrice di riferimento generata dai requisiti del manifest (la stessa logica usata sulla macchina reale)."""
    from . import workflow_library

    m = components.manifest()
    rows = []
    for ref in REFERENCE:
        hw = {"vram_gb": ref["vram_gb"], "ram_gb": ref["ram_gb"], "backends": ref["backends"], "vram_free_gb": None}
        row = {"id": ref["id"], "label": ref["label"], "models": {}, "workflows": {}, "profiles": {}}
        for cid, spec in m["components"].items():
            if spec.get("requirements"):
                row["models"][cid] = evaluate(_req_for(cid, spec), hw)["level"]
        for wf in workflow_library.library_files():
            row["workflows"][wf["name"]] = evaluate(workflow_requirements(wf.get("models", [])), hw)["level"]
        for p in ("basic", "balanced", "quality"):
            lv = "ok"
            for cid in ("llm-main", "sdxl-base") + (("wan21-t2v-1.3b",) if hardware.PROFILES[p]["video"] else ()):
                if cid in m["components"]:
                    lv = _worst(lv, evaluate(_req_for(cid, m["components"][cid], p), hw)["level"])
            row["profiles"][p] = lv
        rows.append(row)
    return {
        "schema": 1,
        "release": m.get("release"),
        "source": "stime dal manifest (components.json, requirements)",
        "levels": LEVEL_LABEL,
        "hardware": rows,
    }


def matrix() -> dict:
    if MATRIX_FILE.exists():
        return json.loads(MATRIX_FILE.read_text(encoding="utf-8"))
    return build_matrix()


# ------------------------------------------------------------------------------------------------- collaudo
def _ok(test, value, unit, status="ok", **details):
    return {"test": test, "status": status, "value": value, "unit": unit, "details": details}


def bench_cpu():
    data = os.urandom(8 << 20)
    t0 = time.perf_counter()
    for _ in range(8):
        hashlib.sha256(data).digest()
    mbps = 64 / max(time.perf_counter() - t0, 1e-6)
    return _ok("cpu", round(mbps, 1), "MB/s SHA-256", "ok" if mbps > 50 else "limite")


def bench_disk():
    f = settings.path("cache") / f"bench_{core.uid()}.bin"
    data = os.urandom(64 << 20)
    try:
        t0 = time.perf_counter()
        with open(f, "wb") as h:
            h.write(data)
            h.flush()
            os.fsync(h.fileno())
        w = 64 / max(time.perf_counter() - t0, 1e-6)
        t0 = time.perf_counter()
        f.read_bytes()
        r = 64 / max(time.perf_counter() - t0, 1e-6)
    finally:
        f.unlink(missing_ok=True)
    return _ok(
        "disk", round(w, 1), "MB/s scrittura", "ok" if w > 80 else "limite", read_mbps=round(r, 1), path=str(f.parent)
    )


def bench_ffmpeg():
    exe = providers.find_executable("ffmpeg", ["ffmpeg", "ffmpeg.exe"])
    if not exe:
        return _ok("ffmpeg", None, "", "non disponibile", error="FFmpeg non installato")
    out = settings.path("cache") / f"bench_{core.uid()}.mp4"
    t0 = time.perf_counter()
    p = subprocess.run(
        [
            exe,
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=1280x720:rate=30:duration=4",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        creationflags=hardware.NO_WINDOW,
    )
    dt = time.perf_counter() - t0
    out.unlink(missing_ok=True)
    if p.returncode:
        return _ok("ffmpeg", None, "", "errore", error=p.stderr[-300:])
    speed = 4 / max(dt, 1e-6)
    return _ok("ffmpeg", round(speed, 2), "x tempo reale (720p H.264)", "ok" if speed >= 1 else "limite")


def bench_llm():
    o = providers.ollama()
    h = o.health()
    if not h.get("ok"):
        return _ok("llm", None, "", "non disponibile", error="Ollama non avviato")
    model = settings.get("models", "llm")
    if model not in h.get("models", []) and f"{model}:latest" not in h.get("models", []):
        return _ok("llm", None, "", "non disponibile", error=f"modello {model} non installato")
    r = o.generate_stats(model, "Scrivi tre frasi su un faro al tramonto.", 96)
    tps = r.get("tokens_per_s") or 0
    return _ok("llm", round(tps, 1), "token/s", "ok" if tps >= 8 else "limite", model=model, load_s=r.get("load_s"))


def bench_image():
    from . import workflow_library

    c = providers.comfyui()
    if not c.health().get("ok"):
        return _ok("image", None, "", "non disponibile", error="ComfyUI non avviato")
    wf = workflow_library.get("comic_sdxl_txt2img")
    if workflow_library.missing_models(wf):
        return _ok("image", None, "", "non disponibile", error="SDXL non installato")
    b = json.loads(wf["bindings_json"])
    g = providers.apply_bindings(
        json.loads(wf["workflow_json"]),
        {k: v for k, v in b.items() if not k.startswith("_")},
        {
            "prompt": "a lighthouse at sunset, illustration",
            "negative_prompt": "",
            "seed": 1,
            "steps": 20,
            "cfg": 6,
            "width": 1024,
            "height": 1024,
        },
    )
    t0 = time.perf_counter()
    c.run(
        {
            "capability": "workflow.run",
            "graph": g,
            "timeout": 900,
            "seed": 1,
            "model": "sdxl-base",
            "workflow": "collaudo",
        }
    )
    dt = time.perf_counter() - t0
    return _ok("image", round(dt, 1), "s per immagine SDXL 1024px (20 passi)", "ok" if dt <= 60 else "limite")


BENCHES = ("cpu", "disk", "ffmpeg", "llm", "image")


def run_benchmark(tests: list[str] | None = None) -> dict:
    """Collaudo su questa macchina: esegue le prove e le registra con l'impronta hardware."""
    hw = machine(force=True)
    fp = fingerprint(hw)
    run_id = core.uid()
    out = []
    for t in tests or list(BENCHES):
        if t not in BENCHES:
            continue
        try:
            r = globals()["bench_" + t]()
        except Exception as e:  # noqa: BLE001 - la prova fallita resta registrata
            r = _ok(t, None, "", "errore", error=getattr(e, "message", str(e))[:300])
        core.exec(
            "INSERT INTO hardware_benchmarks(id,run_id,fingerprint,machine_json,test,status,value,unit,details_json,"
            "created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                core.uid(),
                run_id,
                fp,
                json.dumps(summary(hw)),
                t,
                r["status"],
                r["value"],
                r["unit"],
                json.dumps(r["details"], ensure_ascii=False),
                core.now(),
            ),
        )
        out.append(r)
    return {
        "run_id": run_id,
        "fingerprint": fp,
        "results": out,
        "profiles": [profile_verdict(p, hw) for p in ("basic", "balanced", "quality")],
    }


def benchmarks(limit=200) -> list[dict]:
    rows = core.rows("SELECT * FROM hardware_benchmarks ORDER BY created_at DESC LIMIT ?", (limit,))
    for r in rows:
        r["details"] = json.loads(r.pop("details_json") or "{}")
        r["machine"] = json.loads(r.pop("machine_json") or "{}")
    return rows


def benchmark_run(run_id) -> list[dict]:
    rows = [r for r in benchmarks(1000) if r["run_id"] == run_id]
    if not rows:
        raise NotFound("Collaudo non trovato")
    return rows


def tested_profile(name: str, fp: str) -> dict:
    """Ultimo esito di ciascuna prova richiesta dal profilo, sulla stessa impronta hardware."""
    need = PROFILE_TESTS.get(name, [])
    rows = core.rows(
        "SELECT test,status,created_at FROM hardware_benchmarks WHERE fingerprint=? ORDER BY created_at DESC", (fp,)
    )
    last = {}
    for r in rows:
        last.setdefault(r["test"], r)
    missing = [t for t in need if last.get(t, {}).get("status") not in ("ok", "limite")]
    at = max((last[t]["created_at"] for t in need if t in last), default=None)
    return {"tested": not missing, "missing": missing, "at": at}


def write_matrix(path: Path | None = None) -> Path:
    p = path or MATRIX_FILE
    p.write_text(json.dumps(build_matrix(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p
