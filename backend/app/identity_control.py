import json
from . import core, providers
from .errors import InvalidInput, NotFound, StudioError

MODES = ("ipadapter", "controlnet", "faceid")


def save(pid, x):
    if x["mode"] not in MODES:
        raise InvalidInput(f"Modalita non supportata: {x['mode']}. Ammesse: ipadapter, controlnet, faceid")
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO identity_presets VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            pid,
            x["name"],
            x["mode"],
            x.get("reference_asset_id"),
            float(x.get("strength", 0.8)),
            json.dumps(x.get("settings", {}), ensure_ascii=False),
            1,
            t,
            t,
        ),
    )
    return core.one("SELECT * FROM identity_presets WHERE id=?", (i,))


def list_(pid):
    return core.rows("SELECT * FROM identity_presets WHERE project_id=? ORDER BY mode,name", (pid,))


def object_info():
    return providers.comfyui().object_info()


def validate_workflow(wid):
    wf = core.one("SELECT * FROM visual_workflows WHERE id=?", (wid,))
    if not wf:
        raise NotFound("Workflow non trovato")
    graph = json.loads(wf["workflow_json"])
    classes = {n.get("class_type") for n in graph.values() if isinstance(n, dict)}
    remote = None
    try:
        remote = set(object_info())
    except StudioError:
        remote = None  # ComfyUI spento: si valida solo la struttura del workflow
    missing_runtime = sorted(c for c in classes if remote is not None and c not in remote)
    modes = []
    for mode, keywords in [
        ("ipadapter", ["ipadapter"]),
        ("controlnet", ["controlnet"]),
        ("faceid", ["faceid", "instantid"]),
    ]:
        found = sorted(c for c in classes if any(k in (c or "").lower() for k in keywords))
        modes.append(
            {
                "mode": mode,
                "workflow_nodes": found,
                "available": bool(found),
                "runtime_missing": [c for c in found if c in missing_runtime],
            }
        )
    return {
        "workflow_id": wid,
        "node_classes": sorted(x for x in classes if x),
        "runtime_checked": remote is not None,
        "missing_runtime": missing_runtime,
        "modes": modes,
    }


def bindings_for(pid, mode):
    p = core.one(
        "SELECT * FROM identity_presets WHERE project_id=? AND mode=? AND enabled=1 ORDER BY created_at DESC LIMIT 1",
        (pid, mode),
    )
    return p
