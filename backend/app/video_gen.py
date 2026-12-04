"""Shot Planner e generazione video locale (sez. 18-19).

Text-to-video con Wan 2.1 T2V 1.3B (Apache-2.0) via ComfyUI: adatto a GPU da 8 GB.
Le riprese diventano clip della timeline, montate da media.render con FFmpeg.
"""

from __future__ import annotations

import json

from . import ai, core, dependencies, media, workflow_library
from .errors import InvalidInput, NotFound

NEGATIVE = "static, blurry, low quality, distorted, watermark, text, subtitles, deformed, extra limbs, jpeg artifacts"


def shots(pid):
    return core.rows(
        "SELECT s.*,a.name asset_name FROM video_shots s LEFT JOIN assets a ON a.id=s.asset_id "
        "WHERE s.project_id=? ORDER BY s.ordinal",
        (pid,),
    )


def plan_shots(pid, per_scene=1):
    """Dallo script delle scene a una shot list con prompt visivi in inglese."""
    p = core.require_project(pid)
    scenes = [n for n in core.nodes(pid) if n["type"] == "scene" and n["status"] not in ("stale", "archived")]
    written = [(n, json.loads(n["content_json"] or "{}")) for n in scenes]
    written = [(n, c) for n, c in written if c.get("text")]
    if not written:
        raise InvalidInput("Nessuna scena scritta", hint="Esegui prima la fase testo della pipeline")
    schema = {
        "type": "object",
        "properties": {
            "shots": {
                "type": "array",
                "items": {"type": "object", "properties": {"prompt_en": {"type": "string"}}, "required": ["prompt_en"]},
            }
        },
        "required": ["shots"],
    }
    n_ord = core.one("SELECT COALESCE(MAX(ordinal),0) n FROM video_shots WHERE project_id=?", (pid,))["n"]
    created = 0
    for node, c in written:
        if core.one(
            "SELECT id FROM video_shots WHERE project_id=? AND node_id=? AND status!='stale'", (pid, node["id"])
        ):
            continue
        data = ai.structured(
            "Sei un direttore della fotografia. Scrivi prompt per un generatore text-to-video.",
            f"Stile visivo: {p['style']}\nScena:\n{c['text'][:3000]}\n\nCrea {per_scene} inquadrature da 2-5 secondi. "
            "Ogni prompt in inglese: soggetto, azione, ambientazione, movimento di camera, luce. Personaggi descritti in modo coerente.",
            schema,
            project_id=pid,
        )
        for s in data["shots"][:per_scene]:
            n_ord += 1
            sid = core.uid()
            core.exec(
                "INSERT INTO video_shots(id,project_id,node_id,ordinal,prompt,negative_prompt,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (sid, pid, node["id"], n_ord, s["prompt_en"], NEGATIVE, core.now(), core.now()),
            )
            dependencies.link(pid, "narrative_node", node["id"], "video_shot", sid)
            created += 1
    return {"created": created, "shots": shots(pid)}


def add_shot(pid, x):
    core.require_project(pid)
    n = core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM video_shots WHERE project_id=?", (pid,))["n"]
    sid = core.uid()
    core.exec(
        "INSERT INTO video_shots(id,project_id,node_id,ordinal,prompt,negative_prompt,width,height,frames,fps,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            sid,
            pid,
            x.get("node_id"),
            n,
            x["prompt"],
            x.get("negative_prompt") or NEGATIVE,
            int(x.get("width", 832)),
            int(x.get("height", 480)),
            int(x.get("frames", 33)),
            int(x.get("fps", 16)),
            core.now(),
            core.now(),
        ),
    )
    return core.one("SELECT * FROM video_shots WHERE id=?", (sid,))


def generate_shot(pid, shot_id, timeout=3600):
    s = core.one("SELECT * FROM video_shots WHERE id=? AND project_id=?", (shot_id, pid))
    if not s:
        raise NotFound("Inquadratura non trovata")
    if s["frames"] % 4 != 1:
        raise InvalidInput("Il numero di frame deve essere 4k+1 (es. 33, 49, 81)")
    wf = workflow_library.default_for("video_shot", pid)
    core.exec("UPDATE video_shots SET status='running',error=NULL,updated_at=? WHERE id=?", (core.now(), shot_id))
    try:
        r = workflow_library.run(
            pid,
            wf,
            {
                "prompt": s["prompt"],
                "negative_prompt": s["negative_prompt"],
                "seed": s["seed"],
                "width": s["width"],
                "height": s["height"],
                "length": s["frames"],
                "fps": s["fps"],
            },
            timeout=timeout,
            asset_name=f"shot_{s['ordinal']:03d}",
            extra_meta={"shot_id": shot_id},
        )
    except Exception as e:
        core.exec(
            "UPDATE video_shots SET status='failed',error=?,updated_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), shot_id),
        )
        raise
    a = r["assets"][0]
    core.exec(
        "UPDATE video_shots SET asset_id=?,seed=?,status='generated',updated_at=? WHERE id=?",
        (a["id"], r["seed"], core.now(), shot_id),
    )
    return core.one("SELECT * FROM video_shots WHERE id=?", (shot_id,))


def generate_all(pid):
    done, errors = 0, []
    for s in shots(pid):
        if s["status"] in ("generated",):
            continue
        try:
            generate_shot(pid, s["id"])
            done += 1
        except Exception as e:  # noqa: BLE001
            errors.append({"shot": s["ordinal"], "error": getattr(e, "message", str(e))})
            if getattr(e, "status", 0) in (501, 503):  # motore assente: inutile proseguire
                break
    return {"generated": done, "errors": errors}


def to_timeline(pid):
    tl = media.timeline(pid)
    existing = {
        c["asset_id"]
        for c in core.rows("SELECT asset_id FROM media_clips WHERE timeline_id=? AND track='video'", (tl["id"],))
    }
    added = 0
    for s in shots(pid):
        if s["asset_id"] and s["status"] == "generated" and s["asset_id"] not in existing:
            media.add_clip(pid, s["asset_id"], "video", round(s["frames"] / max(1, s["fps"]), 2))
            added += 1
    return {"added": added}
