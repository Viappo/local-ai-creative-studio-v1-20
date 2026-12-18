"""Generazione delle vignette tramite ComfyUI (Provider Layer + libreria workflow)."""

from __future__ import annotations

import json

from . import assets, core, dependencies, personalization, providers, story, workflow_library
from .errors import InvalidInput, NotFound
from .providers import set_path  # noqa: F401  (compatibilita API v1.20)

NEGATIVE = "text, watermark, logo, signature, low quality, blurry, duplicate person, inconsistent face, malformed hands, extra fingers"


def save_workflow(pid, name, kind, workflow, bindings):
    if not isinstance(workflow, dict) or not workflow:
        raise InvalidInput("Il workflow deve essere un oggetto JSON in formato API di ComfyUI")
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO visual_workflows VALUES(?,?,?,?,?,?,?,?,?)",
        (i, pid, name, kind, json.dumps(workflow), json.dumps(bindings), 1, t, t),
    )
    return core.one("SELECT * FROM visual_workflows WHERE id=?", (i,))


def workflows(pid):
    return core.rows(
        "SELECT id,project_id,name,kind,enabled,bindings_json,created_at FROM visual_workflows "
        "WHERE project_id IS NULL OR project_id=? ORDER BY project_id IS NULL, created_at DESC",
        (pid,),
    )


def _mentioned(text, characters):
    t = (text or "").lower()
    hit = [c for c in characters if c["name"].lower() in t]
    return hit or characters[:1]


def build_prompt(pid, panel):
    p = core.project(pid)
    s = story.get(pid)
    pers = personalization.get(pid)
    context = " ".join([panel.get("prompt") or "", panel.get("caption") or "", panel.get("dialogue_json") or ""])
    chars = _mentioned(context, s["characters"])
    from . import comic_pro

    style_pos, style_neg = comic_pro.style_lock(p)
    bits = [style_pos, panel["prompt"], "cinematic composition"]
    if json.loads(panel.get("dialogue_json") or "[]"):  # spazio libero per i balloon
        bits.append("clear uncluttered space in the upper part of the frame")
    if pers:
        bits.append(f"protagonist {pers['display_name']}")
    for c in chars:
        vi = json.loads(c.get("visual_identity_json") or "{}")
        look = vi.get("prompt") or vi.get("appearance") or c["description"]
        bits.append(f"{c['name']}: {look}")
    for vi in core.rows("SELECT identity_prompt FROM visual_identities WHERE project_id=? AND approved=1", (pid,)):
        if vi["identity_prompt"]:
            bits.append(vi["identity_prompt"])
    negs = [NEGATIVE, style_neg] + [
        v["negative_prompt"]
        for v in core.rows("SELECT negative_prompt FROM visual_identities WHERE project_id=? AND approved=1", (pid,))
        if v["negative_prompt"]
    ]
    return ", ".join(x for x in bits if x), ", ".join(negs), chars


def upload_reference(path):
    return providers.comfyui().upload_image(path)


def generate_panel(pid, panel_id, workflow_id=None, timeout=900, values=None):
    panel = core.one(
        "SELECT p.*,g.project_id,g.id page_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id "
        "WHERE p.id=? AND g.project_id=?",
        (panel_id, pid),
    )
    if not panel:
        raise NotFound("Vignetta non trovata")
    from . import comic_batch

    wf = comic_batch.panel_workflow(pid, workflow_id)  # mai un workflow video/musica per una vignetta
    if values is None:
        values, timeout = comic_batch.panel_values(timeout)
    from . import comic_pro

    values = comic_pro.fit_values(wf, comic_pro.size_for(comic_pro.panel_aspect(pid, panel_id), values))
    prompt, negative, chars = build_prompt(pid, panel)
    bindings = json.loads(wf["bindings_json"] or "{}")
    graph = json.loads(wf["workflow_json"])
    applied = apply_identity_controls(pid, graph, bindings)
    if "reference_image" in bindings:
        vi = core.one(
            "SELECT * FROM visual_identities WHERE project_id=? AND approved=1 ORDER BY created_at DESC LIMIT 1", (pid,)
        )
        ids = json.loads(vi["reference_asset_ids_json"]) if vi else []
        if ids:
            a = core.one("SELECT * FROM assets WHERE id=?", (ids[0],))
            if a:
                set_path(graph, bindings["reference_image"], upload_reference(core.resolve(a["path"])))
    wf = {**wf, "workflow_json": json.dumps(graph)}
    gid = core.uid()
    core.exec(
        "INSERT INTO visual_generations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            gid,
            pid,
            panel["page_id"],
            panel_id,
            wf["id"],
            "running",
            prompt,
            negative,
            None,
            None,
            None,
            None,
            core.now(),
            None,
        ),
    )
    try:
        r = workflow_library.run(
            pid,
            wf,
            {**values, "prompt": prompt, "negative_prompt": negative},
            timeout=timeout,
            asset_name=f"vignetta_p{panel['page_id'][:4]}_{panel['panel_no']}",
            extra_meta={"panel_id": panel_id, "identity_controls": applied},
        )
    except Exception as e:
        core.exec(
            "UPDATE visual_generations SET status='failed',error=?,finished_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), gid),
        )
        raise
    a = r["assets"][0]
    core.exec(
        "UPDATE comic_panels SET asset_id=?,status='generated',updated_at=? WHERE id=?", (a["id"], core.now(), panel_id)
    )
    core.exec(
        "UPDATE visual_generations SET status='completed',seed=?,comfy_prompt_id=?,output_asset_id=?,finished_at=? WHERE id=?",
        (r["seed"], r["prompt_id"], a["id"], core.now(), gid),
    )
    dependencies.clear_target(pid, "comic_panel", panel_id)
    for c in chars:
        dependencies.link(pid, "character", c["id"], "comic_panel", panel_id, aspect="visual")
    dependencies.refreshed(pid, "comic_panel", panel_id)
    return {"generation_id": gid, "asset": a, "prompt_id": r["prompt_id"], "seed": r["seed"]}


def generate_page(pid, page_id, workflow_id=None):
    out = []
    for p in core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,)):
        try:
            out.append(generate_panel(pid, p["id"], workflow_id))
        except Exception as e:  # noqa: BLE001 - il risultato per vignetta riporta l'errore
            out.append({"panel_id": p["id"], "error": getattr(e, "message", str(e))})
    return out


def apply_identity_controls(pid, graph, bindings):
    from . import identity_control

    applied = []
    for mode in ("ipadapter", "controlnet", "faceid"):
        preset = identity_control.bindings_for(pid, mode)
        cfg = bindings.get(mode)
        if not preset or not isinstance(cfg, dict):
            continue
        if preset.get("reference_asset_id") and isinstance(cfg.get("image"), list):
            a = core.one("SELECT * FROM assets WHERE id=?", (preset["reference_asset_id"],))
            if a:
                set_path(graph, cfg["image"], upload_reference(core.resolve(a["path"])))
        if isinstance(cfg.get("strength"), list):
            set_path(graph, cfg["strength"], preset["strength"])
        settings_ = json.loads(preset["settings_json"])
        for key, path in cfg.get("settings", {}).items():
            if key in settings_:
                set_path(graph, path, settings_[key])
        applied.append(mode)
    return applied


__all__ = [
    "save_workflow",
    "workflows",
    "build_prompt",
    "generate_panel",
    "generate_page",
    "apply_identity_controls",
    "upload_reference",
    "assets",
]
