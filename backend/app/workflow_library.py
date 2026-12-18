"""Libreria di workflow ComfyUI versionati (sez. 37: workflow versionati, validati, con dipendenze).

I file in workflows/library/*.json vengono registrati come workflow globali (project_id NULL).
Ogni file dichiara: name, kind, version, description, license, models (file richiesti), workflow, bindings.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from . import assets, core, providers, resources, settings
from .errors import EngineNotInstalled, InvalidInput, NotFound

LIB = core.ROOT / "workflows" / "library"


def library_files() -> list[dict]:
    out = []
    for f in sorted(LIB.glob("*.json")):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        d["file"] = f.name
        out.append(d)
    return out


def sync_library() -> int:
    """Registra/aggiorna i workflow di libreria; restituisce quanti sono stati scritti."""
    n = 0
    for d in library_files():
        name = d["name"]
        ex = core.one("SELECT id,bindings_json FROM visual_workflows WHERE project_id IS NULL AND name=?", (name,))
        bindings = dict(d.get("bindings", {}))
        bindings["_meta"] = {k: d.get(k) for k in ("version", "description", "license", "models", "outputs")}
        t = core.now()
        if ex:
            old = json.loads(ex["bindings_json"] or "{}").get("_meta", {})
            if old.get("version") == d.get("version"):
                continue
            core.exec(
                "UPDATE visual_workflows SET kind=?,workflow_json=?,bindings_json=?,enabled=1,updated_at=? WHERE id=?",
                (d["kind"], json.dumps(d["workflow"]), json.dumps(bindings), t, ex["id"]),
            )
        else:
            core.exec(
                "INSERT INTO visual_workflows VALUES(?,?,?,?,?,?,?,?,?)",
                (core.uid(), None, name, d["kind"], json.dumps(d["workflow"]), json.dumps(bindings), 1, t, t),
            )
        n += 1
    return n


def get(workflow_id_or_name: str, project_id: str | None = None) -> dict:
    wf = core.one("SELECT * FROM visual_workflows WHERE id=? AND enabled=1", (workflow_id_or_name,))
    if not wf:
        wf = core.one(
            "SELECT * FROM visual_workflows WHERE name=? AND enabled=1 AND (project_id IS NULL OR project_id=?) "
            "ORDER BY project_id IS NULL, created_at DESC LIMIT 1",
            (workflow_id_or_name, project_id),
        )
    if not wf:
        raise NotFound(f"Workflow '{workflow_id_or_name}' non trovato")
    return wf


def default_for(kind_key: str, project_id: str | None = None) -> dict:
    """kind_key: comic_panel | video_shot | music_track (impostazioni 'workflows')."""
    name = settings.get("workflows", kind_key)
    if not name:
        raise EngineNotInstalled(f"Nessun workflow predefinito configurato per '{kind_key}'")
    if kind_key == "comic_panel":
        # 1.41: DreamShaper XL Turbo (illustrazione migliore, 8 passi) quando e installato e l'utente non ha scelto
        # un altro workflow; con una scheda/foto di riferimento la variante IP-Adapter (personaggio somigliante)
        ref = bool(project_id and _has_reference(project_id))
        names = ([PRO_IDENTITY_WORKFLOW] if ref and name == STANDARD_COMIC else []) + ([IDENTITY_WORKFLOW] if ref else [])
        names += [PRO_COMIC_WORKFLOW] if name == STANDARD_COMIC else []
        for n in names:
            try:
                wf = get(n, project_id)
                if not missing_models(wf):
                    return wf
            except NotFound:
                pass
    return get(name, project_id)


def plain_for(kind_key: str, project_id: str | None = None) -> dict:
    """Workflow senza riferimento (per disegnare la scheda del personaggio): il migliore installato."""
    name = settings.get("workflows", kind_key)
    if kind_key == "comic_panel" and name == STANDARD_COMIC:
        try:
            wf = get(PRO_COMIC_WORKFLOW, project_id)
            if not missing_models(wf):
                return wf
        except NotFound:
            pass
    return get(name, project_id)


STANDARD_COMIC = "comic_sdxl_txt2img"
PRO_COMIC_WORKFLOW = "comic_dreamshaper_turbo"
IDENTITY_WORKFLOW = "comic_sdxl_ipadapter"
PRO_IDENTITY_WORKFLOW = "comic_dreamshaper_turbo_ipadapter"


def is_turbo(wf: dict) -> bool:
    return "turbo" in (wf.get("name") or "").lower()


def _has_reference(project_id) -> bool:
    return bool(
        core.one(
            "SELECT id FROM identity_presets WHERE project_id=? AND mode='ipadapter' AND enabled=1 "
            "AND reference_asset_id IS NOT NULL LIMIT 1",
            (project_id,),
        )
    )


def required_models(wf: dict) -> list[str]:
    return list((json.loads(wf["bindings_json"] or "{}").get("_meta") or {}).get("models") or [])


def missing_models(wf: dict) -> list[str]:
    """Verifica sul disco (cartella modelli ComfyUI configurata) i file dichiarati dal workflow."""
    base = settings.path("models") / "comfyui"
    out = []
    for rel in required_models(wf):
        if not (base / rel).exists():
            out.append(rel)
    return out


def run(
    project_id: str,
    wf: dict,
    values: dict,
    *,
    timeout: int = 900,
    asset_name: str = "output",
    asset_license: str | None = None,
    extra_meta: dict | None = None,
) -> dict:
    """Esegue un workflow con i valori dati, salva gli output come asset e li restituisce."""
    if is_turbo(wf):
        # modelli Turbo: 8 passi e cfg 2 (i passi pensati per SDXL base li rallenterebbero e li brucerebbero);
        # img2img con denoise < 1 esegue solo la parte finale dei passi: qualcuno in piu
        values = {k: v for k, v in values.items() if k not in ("steps", "cfg")}
        if "steps" in json.loads(wf["bindings_json"] or "{}") and float(values.get("denoise", 1) or 1) < 1:
            values["steps"] = 12
    graph = json.loads(wf["workflow_json"])
    bindings = json.loads(wf["bindings_json"] or "{}")
    meta = bindings.get("_meta") or {}
    missing = missing_models(wf)
    if missing:
        raise EngineNotInstalled(
            "Modelli non installati per il workflow '" + wf["name"] + "': " + ", ".join(missing),
            hint="Esegui AGGIORNA.bat con il profilo che li include (Sistema > Componenti mostra cosa manca).",
        )
    vals = dict(values)
    if "seed" in bindings and vals.get("seed") is None:
        vals["seed"] = random.randint(1, 2**31 - 1)
    for k, v in list(bindings.items()):
        if k.endswith("_value") and k[:-6] not in vals:
            vals[k[:-6]] = v
    g = providers.apply_bindings(graph, {k: v for k, v in bindings.items() if not k.startswith("_")}, vals)
    lic = asset_license or meta.get("license") or "generated-local"
    pre = resources.preflight(wf["name"], required_models(wf))
    with resources.gpu_slot(wf["name"], project_id):
        try:  # il modello di testo di Ollama occupa VRAM (qwen3:8b ~6 GB): su schede da 8 GB SDXL non ci sta insieme
            providers.ollama().unload_all()
        except Exception:  # noqa: BLE001 - Ollama spento o non installato: niente da liberare
            pass
        r = _run_comfy(project_id, wf, g, timeout, vals, lic)
    if pre["warnings"]:
        extra_meta = {**(extra_meta or {}), "resource_warnings": pre["warnings"]}
    return _save_outputs(project_id, wf, r, vals, lic, meta, asset_name, extra_meta)


def _run_comfy(project_id, wf, g, timeout, vals, lic):
    return providers.comfyui().run(
        {
            "capability": "workflow.run",
            "graph": g,
            "timeout": timeout,
            "seed": vals.get("seed"),
            "model": ",".join(required_models(wf)) or wf["name"],
            "license": lic,
            "workflow": wf["name"],
        },
        project_id=project_id,
    )


def _save_outputs(project_id, wf, r, vals, lic, meta, asset_name, extra_meta):
    saved = []
    for i, f in enumerate(r["files"]):
        m = f["meta"]
        mime = _mime(m["filename"])
        a = assets.ingest(
            project_id,
            f"{asset_name}_{i + 1}{Path(m['filename']).suffix}",
            f["data"],
            mime,
            lic,
            {
                "engine": "ComfyUI",
                "workflow": wf["name"],
                "workflow_version": meta.get("version"),
                "prompt_id": r["prompt_id"],
                "seed": vals.get("seed"),
                "provider_run": r["run_id"],
                **(extra_meta or {}),
            },
        )
        saved.append(a)
    return {"assets": saved, "seed": vals.get("seed"), "prompt_id": r["prompt_id"], "run_id": r["run_id"]}


def _mime(name: str) -> str:
    ext = Path(name).suffix.lower()
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".flac": "audio/flac",
        ".wav": "audio/wav",
        ".mp3": "audio/mpeg",
        ".ogg": "audio/ogg",
        ".opus": "audio/ogg",
    }.get(ext, "application/octet-stream")


def validate(wid: str) -> dict:
    from . import identity_control

    out = identity_control.validate_workflow(wid)
    wf = get(wid)
    out["models_required"] = required_models(wf)
    out["models_missing"] = missing_models(wf)
    return out


def check_values(values: dict, required: list[str]):
    miss = [k for k in required if not values.get(k)]
    if miss:
        raise InvalidInput("Campi obbligatori mancanti: " + ", ".join(miss))
