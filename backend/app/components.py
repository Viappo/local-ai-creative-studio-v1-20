"""Component & Model Manager (sez. 23, 42): cosa prevede il manifest, cosa e installato, con quali licenze.

Le operazioni di installazione/aggiornamento sono eseguite da INSTALLA.bat / AGGIORNA.bat
(installer/*.ps1). Da qui si possono: vedere lo stato, verificare gli hash dei file installati
e installare i modelli Ollama mancanti (operazione sicura e locale).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import core, providers, settings
from .errors import InvalidInput, NotFound

MANIFEST = core.ROOT / "installer" / "components.json"


def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def expand_profile(name: str, m: dict | None = None, seen=None) -> list[str]:
    m = m or manifest()
    seen = seen or set()
    if name in seen:
        return []
    seen.add(name)
    prof = m["profiles"].get(name)
    if not prof:
        raise InvalidInput(f"Profilo sconosciuto: {name}")
    out = []
    for c in prof["components"]:
        items = expand_profile(c[1:], m, seen) if c.startswith("@") else [c]
        for i in items:
            if i not in out:
                out.append(i)
    return out


def installed_profiles() -> list[str]:
    f = settings.path("tools") / "components.lock.json"
    if not f.exists():
        return []
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("profiles", [])
    except ValueError:
        return []


def _model_for(spec, hw_profile):
    model = spec.get("model")
    if model == "@profile.llm":
        model = spec["choices"].get(hw_profile) or spec["choices"]["balanced"]
    return model


def status() -> dict:
    m = manifest()
    lock = providers.components_lock()
    hw_profile = settings.get("profile")
    if hw_profile in (None, "auto"):
        from . import hardware

        hw_profile = hardware.detect()["suggested_profile"]
    ollama_models = set(providers.ollama().installed_models())
    models_root = settings.path("models")
    items = []
    for cid, spec in m["components"].items():
        state = "non installato"
        detail = {}
        if spec["type"] == "ollama":
            model = _model_for(spec, hw_profile)
            detail["model"] = model
            present = model in ollama_models or f"{model}:latest" in ollama_models
            state = (
                "installato"
                if present
                else (
                    "Ollama spento"
                    if not ollama_models and not providers.ollama().health().get("ok")
                    else "non installato"
                )
            )
        elif spec["type"] == "hf":
            dest = models_root / (
                "comfyui/" + spec["dest"] if "dest" in spec else spec["dest_root"] + "/" + spec["file"].split("/")[-1]
            )
            detail["path"] = str(dest)
            state = "installato" if dest.exists() else "non installato"
        elif cid in lock:
            state = "installato"
            detail = {
                k: lock[cid].get(k) for k in ("version", "path", "exe", "sha256", "installed_at") if lock[cid].get(k)
            }
        items.append(
            {
                "id": cid,
                "label": spec["label"],
                "type": spec["type"],
                "license": spec.get("license"),
                "size_mb": spec.get("size_mb"),
                "optional": spec.get("optional", False),
                "version": spec.get("tag") or spec.get("ref") or spec.get("version") or detail.get("model"),
                "state": state,
                **detail,
            }
        )
    profiles = []
    for name, p in m["profiles"].items():
        comp = expand_profile(name, m)
        inst = [i for i in items if i["id"] in comp and i["state"] == "installato"]
        profiles.append(
            {
                "name": name,
                "label": p["label"],
                "components": comp,
                "installed": len(inst),
                "total": len(comp),
                "size_gb": round(sum((m["components"][c].get("size_mb") or 0) for c in comp) / 1024, 1),
            }
        )
    return {
        "release": m["release"],
        "hardware_profile": hw_profile,
        "installed_profiles": installed_profiles(),
        "profiles": profiles,
        "components": items,
    }


def pull_ollama(component_id: str) -> dict:
    spec = manifest()["components"].get(component_id)
    if not spec:
        raise NotFound("Componente sconosciuto")
    if spec["type"] != "ollama":
        raise InvalidInput("Da qui si installano solo i modelli Ollama; per gli altri usa AGGIORNA.bat")
    from . import hardware

    hw = settings.get("profile")
    hw = hardware.detect()["suggested_profile"] if hw in (None, "auto") else hw
    model = _model_for(spec, hw)
    providers.ollama().pull(model)
    return {"model": model, "installed": True}


def verify_installed() -> dict:
    """Ricalcola lo SHA-256 dei file registrati nel lock (verifica integrita, sez. 42)."""
    lock = providers.components_lock()
    out = []
    for cid, e in lock.items():
        for f in e.get("files", []):
            p = Path(f["path"]) if Path(f["path"]).is_absolute() else settings.home() / f["path"]
            if not p.exists():
                out.append({"component": cid, "file": str(p), "ok": False, "error": "mancante"})
                continue
            h = hashlib.sha256()
            with open(p, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            out.append({"component": cid, "file": str(p), "ok": h.hexdigest() == f["sha256"]})
    return {"checked": len(out), "failed": [x for x in out if not x["ok"]]}


def licenses_markdown() -> str:
    m = manifest()
    lines = ["| Componente | Tipo | Versione | Licenza |", "| --- | --- | --- | --- |"]
    for cid, s in m["components"].items():
        ver = s.get("tag") or s.get("ref") or s.get("version") or s.get("model") or ""
        if s.get("choices"):
            ver = ", ".join(s["choices"].values())
        lines.append(f"| {s['label']} | {s['type']} | {ver} | {s.get('license', '')} |")
    return "\n".join(lines)
