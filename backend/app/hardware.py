"""Hardware Compatibility Manager (sez. 38): rilevamento reale, nessuna ipotesi sulla VRAM libera.

- CPU, RAM totale/disponibile (psutil)
- GPU: nvidia-smi (VRAM totale/libera, driver); su Windows anche il registro di sistema
  (qwMemorySize: VRAM dedicata corretta anche per AMD e per schede >4 GB) e Win32_VideoController
- Backend: CUDA, DirectML, ROCm, CPU solo se rilevati
- Profilo suggerito: Basic / Balanced / Quality, marcato 'non testato' finche non certificato
La memoria condivisa della GPU integrata NON viene sommata alla VRAM dedicata.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys

from . import settings

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
GB = 1024**3


def _cmd(args, timeout=15):
    try:
        p = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=NO_WINDOW,
            encoding="utf-8",
            errors="replace",
        )
        return p.stdout if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _powershell(script, timeout=20):
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        return ""
    return _cmd([exe, "-NoProfile", "-NonInteractive", "-Command", script], timeout)


def nvidia_gpus():
    exe = shutil.which("nvidia-smi")
    if not exe and sys.platform == "win32":
        cand = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        exe = cand if os.path.exists(cand) else None
    if not exe:
        return []
    out = _cmd(
        [exe, "--query-gpu=name,memory.total,memory.free,driver_version,compute_cap", "--format=csv,noheader,nounits"]
    )
    gpus = []
    for line in out.strip().splitlines():
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 4:
            gpus.append(
                {
                    "vendor": "NVIDIA",
                    "name": parts[0],
                    "vram_total_gb": round(float(parts[1]) / 1024, 2),
                    "vram_free_gb": round(float(parts[2]) / 1024, 2),
                    "driver": parts[3],
                    "compute_capability": parts[4] if len(parts) > 4 else None,
                    "dedicated": True,
                    "source": "nvidia-smi",
                }
            )
    return gpus


def windows_gpus():
    if sys.platform != "win32":
        return []
    script = r"""
$out=@()
$base='HKLM:\SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
Get-ChildItem $base -ErrorAction SilentlyContinue | Where-Object {$_.PSChildName -match '^\d{4}$'} | ForEach-Object {
  $p=Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue
  if($p.DriverDesc){ $out+=[pscustomobject]@{name=$p.DriverDesc;vram=$p.'HardwareInformation.qwMemorySize';driver=$p.DriverVersion} }
}
$out | ConvertTo-Json -Compress
"""
    raw = _powershell(script)
    try:
        data = json.loads(raw) if raw.strip() else []
    except ValueError:
        data = []
    if isinstance(data, dict):
        data = [data]
    gpus = []
    for g in data:
        name = g.get("name") or ""
        if any(v in name for v in VIRTUAL_ADAPTERS):
            continue  # schede video virtuali (macchine virtuali, desktop remoto, monitor indiretti): niente GPU
        vendor = (
            "NVIDIA"
            if "NVIDIA" in name.upper()
            else (
                "AMD"
                if ("AMD" in name.upper() or "RADEON" in name.upper())
                else "Intel" if "INTEL" in name.upper() else "Altro"
            )
        )
        vram = g.get("vram")
        up = name.upper()
        integrated = (vendor == "Intel" and not re.search(r"ARC(\(TM\))? [AB]\d{3}", up)) or (
            vendor == "AMD" and "RX" not in up and "GRAPHICS" in up
        )
        gpus.append(
            {
                "vendor": vendor,
                "name": name,
                "vram_total_gb": round(int(vram) / GB, 2) if vram else None,
                "vram_free_gb": None,
                "driver": g.get("driver"),
                "dedicated": not integrated and (vendor != "Altro" or bool(vram and int(vram) >= GB)),
                "source": "registro",
            }
        )
    return gpus


VIRTUAL_ADAPTERS = (
    "Basic Display",
    "Remote",
    "Hyper-V",
    "VMware",
    "VirtualBox",
    "Parallels",
    "Virtual Display",
    "Virtual Monitor",
    "Indirect Display",
    "Parsec",
    "Citrix",
)


def gpus():
    nv = nvidia_gpus()
    out = list(nv)
    for g in windows_gpus():
        if g["vendor"] == "NVIDIA" and nv:
            continue  # gia rilevata con dati migliori
        out.append(g)
    return out


def backends(gpu_list):
    out = ["cpu"]
    if any(g["vendor"] == "NVIDIA" for g in gpu_list):
        out.insert(0, "cuda")
    if sys.platform == "win32" and any(g["vendor"] in ("AMD", "Intel") and g.get("dedicated") for g in gpu_list):
        out.insert(0, "directml")
    if sys.platform.startswith("linux") and (shutil.which("rocminfo") or os.path.exists("/opt/rocm")):
        out.insert(0, "rocm")
    if sys.platform == "win32" and os.environ.get("HIP_PATH"):
        out.insert(0, "rocm")
    if "rocm" not in out and _comfy_backend() == "rocm":
        out.insert(0, "rocm")  # ComfyUI installato con PyTorch ROCm per Windows (AMD TheRock)
    return out


def _comfy_backend() -> str:
    try:
        from . import settings

        f = settings.path("tools") / "components.lock.json"
        return (json.loads(f.read_text(encoding="utf-8")).get("components", {}).get("comfyui") or {}).get("backend") or ""
    except Exception:  # noqa: BLE001
        return ""


def profile_for(ram_gb, best_vram, backend_list):
    if "cuda" in backend_list and best_vram >= 12 and ram_gb >= 32:
        return "quality"
    if ("cuda" in backend_list and best_vram >= 7.5) or (best_vram >= 8 and ram_gb >= 32):
        return "balanced"
    return "basic"


PROFILES = {
    "basic": {
        "llm": "qwen3:8b",
        "image": "sdxl",
        "video": False,
        "music": False,
        "note": "LLM piccolo; immagini lente; video e musica sconsigliati",
    },
    "balanced": {
        "llm": "qwen3:8b",
        "image": "sdxl",
        "video": "wan2.1-1.3b",
        "music": "ace-step",
        "note": "Adatto a GPU NVIDIA da 8 GB (es. RTX 5070 Laptop)",
    },
    "quality": {
        "llm": "qwen3:8b",
        "image": "flux-schnell",
        "video": "wan2.1-1.3b",
        "music": "ace-step",
        "note": "GPU con 12 GB o piu",
    },
}


def detect():
    try:
        import psutil

        vm = psutil.virtual_memory()
        ram_total, ram_avail = vm.total / GB, vm.available / GB
        cores = psutil.cpu_count(logical=False) or os.cpu_count()
        threads = psutil.cpu_count()
    except ImportError:
        ram_total = ram_avail = 0.0
        cores = threads = os.cpu_count()
    cpu = platform.processor() or platform.machine()
    if sys.platform == "win32":
        name = _powershell("(Get-CimInstance Win32_Processor | Select-Object -First 1).Name").strip()
        cpu = name or cpu
    g = gpus()
    b = backends(g)
    dedicated = [x["vram_total_gb"] or 0 for x in g if x.get("dedicated")]
    best = max(dedicated) if dedicated else 0
    prof = profile_for(ram_total, best, b)
    disks = {}
    for k in ("database", "assets", "models", "exports", "backups", "cache"):
        reason = settings.offline_reason(k)
        if reason:
            disks[k] = {"path": str(settings._configured(k)), "offline": reason}
            continue
        p = settings.path(k)
        try:
            u = shutil.disk_usage(p)
            disks[k] = {"path": str(p), "free_gb": round(u.free / GB, 1), "total_gb": round(u.total / GB, 1)}
        except OSError as e:
            disks[k] = {"path": str(p), "error": str(e)}
    return {
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "python": platform.python_version(),
        "cpu": {"name": cpu, "cores": cores, "threads": threads},
        "ram": {"total_gb": round(ram_total, 1), "available_gb": round(ram_avail, 1)},
        "gpus": g,
        "backends": b,
        "best_dedicated_vram_gb": best,
        "suggested_profile": prof,
        "profile_details": PROFILES[prof],
        "profile_tested": False,
        "storage": disks,
        "notes": [
            "La VRAM della GPU integrata (memoria condivisa) non viene sommata a quella dedicata.",
            "I profili restano 'non testati' fino alla certificazione su hardware reale (sez. 38, 44).",
        ],
    }


def estimate(job_vram_gb: float, job_ram_gb: float = 0) -> dict:
    """Verifica preventiva: avverte se un carico non sembra sostenibile (sez. 38)."""
    d = detect()
    free = [x.get("vram_free_gb") for x in d["gpus"] if x.get("vram_free_gb") is not None]
    vram_free = max(free) if free else None
    warn = []
    if vram_free is not None and job_vram_gb > vram_free:
        warn.append(
            f"VRAM libera {vram_free} GB < richiesta stimata {job_vram_gb} GB: possibile lentezza o errore memoria"
        )
    if job_ram_gb and job_ram_gb > d["ram"]["available_gb"]:
        warn.append(f"RAM disponibile {d['ram']['available_gb']} GB < stimata {job_ram_gb} GB")
    return {"ok": not warn, "warnings": warn, "vram_free_gb": vram_free}
