"""Shot Planner e generazione video locale (sez. 18-19).

Tre modalita, tutte Apache-2.0 via ComfyUI e adatte a GPU da 8 GB:
- t2v: Wan 2.1 T2V 1.3B (testo -> video, 480p, 16 fps);
- i2v: Wan 2.2 TI2V 5B (il fotogramma dello storyboard o un'immagine e il primo frame, 24 fps);
- ref: Wan 2.1 VACE 1.3B (video guidato dall'immagine di riferimento del personaggio).
Ogni inquadratura ha la grammatica da set (taglio, angolazione, movimento, ottica, durata, transizione) che entra
nel prompt; le riprese diventano clip della timeline montate da media.render con FFmpeg.
"""

from __future__ import annotations

import json

from . import ai, core, dependencies, media, providers, workflow_library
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
                "items": {
                    "type": "object",
                    "properties": {
                        "prompt_en": {"type": "string"},
                        "narration_it": {"type": "string"},
                        "movement": {"type": "string", "enum": list(MOVES)},
                        "shot_size": {"type": "string", "enum": list(SIZES)},
                    },
                    "required": ["prompt_en", "narration_it"],
                },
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
            f"Stile visivo: {p['style']}\nScena:\n{c['text'][:3000]}\n\nCrea {per_scene} inquadrature da 3-8 secondi. "
            "Ogni prompt in inglese: soggetto, azione, ambientazione, luce. Personaggi descritti in modo coerente "
            "(stesso aspetto, abiti e colori in ogni inquadratura). Per ogni inquadratura scrivi anche la narrazione in "
            "italiano (narration_it, 1-2 frasi da leggere a voce, che raccontano la storia), il movimento di camera "
            f"(movement: {', '.join(MOVES)}) e il taglio (shot_size: {', '.join(SIZES)}).",
            schema,
            project_id=pid,
        )
        from . import english

        planned = data["shots"][:per_scene]
        for s, t in zip(planned, english.ensure(pid, [s.get("prompt_en") or "" for s in planned])):
            s["prompt_en"] = t
        for s in planned:
            n_ord += 1
            sid = core.uid()
            core.exec(
                "INSERT INTO video_shots(id,project_id,node_id,ordinal,prompt,negative_prompt,duration_s,narration,"
                "movement,shot_size,transition,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sid,
                    pid,
                    node["id"],
                    n_ord,
                    s["prompt_en"],
                    NEGATIVE,
                    round(33 / 16, 3),
                    (s.get("narration_it") or "").strip(),
                    s.get("movement") if s.get("movement") in MOVES else "dolly_in",
                    s.get("shot_size") if s.get("shot_size") in SIZES else "MS",
                    "dissolve",
                    core.now(),
                    core.now(),
                ),
            )
            dependencies.link(pid, "narrative_node", node["id"], "video_shot", sid)
            created += 1
    return {"created": created, "shots": shots(pid)}


def add_shot(pid, x):
    core.require_project(pid)
    n = core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM video_shots WHERE project_id=?", (pid,))["n"]
    sid = core.uid()
    core.exec(
        "INSERT INTO video_shots(id,project_id,node_id,ordinal,prompt,negative_prompt,width,height,frames,fps,duration_s,mode,"
        "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
            float(x.get("duration_s") or round(int(x.get("frames", 33)) / int(x.get("fps", 16)), 3)),
            x.get("mode") if x.get("mode") in MODES else "t2v",
            core.now(),
            core.now(),
        ),
    )
    return core.one("SELECT * FROM video_shots WHERE id=?", (sid,))


def generate_shot(pid, shot_id, timeout=3600):
    """Compatibilita v1.21: delega al generatore con modalita (t2v/i2v/ref)."""
    return generate(pid, shot_id, timeout)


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


# =========================================================================== P5: grammatica delle inquadrature
SIZES = {
    "EWS": ("Campo lunghissimo", "extreme wide establishing shot"),
    "WS": ("Campo lungo", "wide shot"),
    "FS": ("Figura intera", "full shot"),
    "MS": ("Piano medio", "medium shot"),
    "MCU": ("Primo piano largo", "medium close-up"),
    "CU": ("Primo piano", "close-up"),
    "ECU": ("Primissimo piano / dettaglio", "extreme close-up"),
    "OTS": ("Sopra la spalla", "over-the-shoulder shot"),
    "POV": ("Soggettiva", "point-of-view shot"),
    "INSERT": ("Inserto", "insert shot of a detail"),
}
ANGLES = {
    "eye": ("Altezza occhi", "eye-level angle"),
    "high": ("Dall'alto", "high angle"),
    "low": ("Dal basso", "low angle"),
    "overhead": ("Zenitale", "overhead top-down angle"),
    "dutch": ("Inclinata", "dutch angle"),
}
MOVES = {
    "static": ("Fissa", "static camera"),
    "pan": ("Panoramica", "slow pan"),
    "tilt": ("Tilt", "slow tilt"),
    "dolly_in": ("Carrello avanti", "slow dolly in"),
    "dolly_out": ("Carrello indietro", "slow dolly out"),
    "tracking": ("Carrello laterale", "tracking shot following the subject"),
    "handheld": ("Camera a mano", "handheld camera"),
    "crane": ("Gru", "crane shot rising"),
    "zoom_in": ("Zoom avanti", "slow zoom in"),
    "orbit": ("Orbita", "camera orbiting around the subject"),
}
TRANSITIONS = {
    "cut": "Stacco",
    "dissolve": "Dissolvenza incrociata",
    "fadeblack": "Dissolvenza al nero",
    "fadewhite": "Dissolvenza al bianco",
    "wipeleft": "Tendina a sinistra",
    "wiperight": "Tendina a destra",
    "slideleft": "Scorrimento a sinistra",
    "circleopen": "Iris in apertura",
}
MODES = {
    "t2v": "Testo -> video (Wan 2.1 1.3B)",
    "i2v": "Immagine -> video (Wan 2.2 5B)",
    "ref": "Da riferimento (VACE 1.3B)",
    "anim": "Animazione a livelli (cutout + lip sync)",
    "inbetween": "In-betweening tra keyframe (VACE 1.3B)",
}
LIMITS = {
    "t2v": (16, 81),
    "i2v": (24, 121),
    "ref": (16, 81),
    "anim": (24, 100000),
    "inbetween": (16, 81),
}  # fps, frame max


def _frames(duration, fps, cap):
    n = int(round(float(duration) * fps / 4)) * 4 + 1
    return max(17, min(cap, n))


def grammar(s) -> str:
    bits = [
        SIZES.get(s.get("shot_size"), ("", ""))[1],
        ANGLES.get(s.get("angle"), ("", ""))[1],
        MOVES.get(s.get("movement"), ("", ""))[1],
        f"{s['lens']} lens" if s.get("lens") else "",
    ]
    return ", ".join(b for b in bits if b)


def get_shot(pid, sid):
    s = core.one("SELECT * FROM video_shots WHERE id=? AND project_id=?", (sid, pid))
    if not s:
        raise NotFound("Inquadratura non trovata")
    return s


def update_shot(pid, sid, x) -> dict:
    s = get_shot(pid, sid)
    checks = {"shot_size": SIZES, "angle": ANGLES, "movement": MOVES, "transition": TRANSITIONS, "mode": MODES}
    for k, allowed in checks.items():
        if x.get(k) is not None and x[k] not in allowed:
            raise InvalidInput(f"{k}: " + ", ".join(allowed))
    fields = (
        "prompt",
        "negative_prompt",
        "shot_size",
        "angle",
        "movement",
        "lens",
        "duration_s",
        "description",
        "dialogue",
        "mode",
        "keyframe_asset_id",
        "reference_asset_id",
        "transition",
        "transition_s",
        "notes",
        "width",
        "height",
        "fps",
        "seed",
    )
    vals = {k: x[k] for k in fields if k in x and x[k] is not None}
    if "duration_s" in vals and not 1 <= float(vals["duration_s"]) <= 10:
        raise InvalidInput("Durata dell'inquadratura: 1-10 secondi")
    if "transition_s" in vals and not 0.1 <= float(vals["transition_s"]) <= 3:
        raise InvalidInput("Durata della transizione: 0,1-3 secondi")
    for k in ("width", "height"):
        if k in vals and int(vals[k]) % 16:
            raise InvalidInput("Larghezza e altezza devono essere multipli di 16")
    for k in ("keyframe_asset_id", "reference_asset_id"):
        if vals.get(k) and not core.one(
            "SELECT id FROM assets WHERE id=? AND project_id=? AND type='image'", (vals[k], pid)
        ):
            raise InvalidInput("L'immagine indicata non e tra gli asset del progetto")
    if vals:
        core.exec(
            f"UPDATE video_shots SET {','.join(k + '=?' for k in vals)},updated_at=? WHERE id=?",
            (*vals.values(), core.now(), sid),
        )
        if s["status"] == "generated" and set(vals) & {
            "prompt",
            "shot_size",
            "angle",
            "movement",
            "lens",
            "mode",
            "keyframe_asset_id",
            "reference_asset_id",
            "duration_s",
            "width",
            "height",
        }:
            core.exec("UPDATE video_shots SET status='stale' WHERE id=?", (sid,))
    return get_shot(pid, sid)


def delete_shot(pid, sid):
    get_shot(pid, sid)
    core.exec("DELETE FROM video_shots WHERE id=?", (sid,))
    return True


def reorder_shots(pid, ids):
    for i, sid in enumerate(ids, 1):
        core.exec("UPDATE video_shots SET ordinal=? WHERE id=? AND project_id=?", (i, sid, pid))
    return shots(pid)


SHOT_SCHEMA = {
    "type": "object",
    "properties": {
        "shots": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "prompt_en": {"type": "string"},
                    "shot_size": {"type": "string", "enum": list(SIZES)},
                    "angle": {"type": "string", "enum": list(ANGLES)},
                    "movement": {"type": "string", "enum": list(MOVES)},
                    "lens": {"type": "string"},
                    "duration_s": {"type": "number"},
                    "dialogue": {"type": "string"},
                    "transition": {"type": "string", "enum": list(TRANSITIONS)},
                },
                "required": ["description", "prompt_en", "shot_size", "angle", "movement", "duration_s"],
            },
        }
    },
    "required": ["shots"],
}


def plan_from_screenplay(pid, screenplay_ids=None, max_shots=8, replace=True) -> dict:
    """Decoupage: per ogni scena della sceneggiatura, inquadrature con grammatica da set e prompt per il video."""
    from . import screenplay

    p = core.require_project(pid)
    sc = [s for s in screenplay.scenes(pid) if not screenplay_ids or s["id"] in screenplay_ids]
    if not sc:
        raise InvalidInput("La sceneggiatura e vuota", hint="Crea o genera la sceneggiatura prima dello shot planner")
    chars = core.rows("SELECT name,description,visual_identity_json FROM story_characters WHERE project_id=?", (pid,))
    looks = "; ".join(
        f"{c['name']}: {json.loads(c['visual_identity_json'] or '{}').get('prompt') or c['description']}" for c in chars
    )
    created = 0
    for s in sc:
        if replace:
            core.exec(
                "DELETE FROM video_shots WHERE project_id=? AND screenplay_id=? AND status IN ('draft','stale','failed')",
                (pid, s["id"]),
            )
        elif core.one("SELECT id FROM video_shots WHERE project_id=? AND screenplay_id=?", (pid, s["id"])):
            continue
        script = "\n".join(f"[{e['type']}] {e['text']}" for e in s["elements"])
        r = ai.structured(
            "Sei un regista e direttore della fotografia. Fai il decoupage tecnico di una scena. Rispondi solo in JSON.",
            f"Stile visivo: {p['style']}. Aspetto dei personaggi: {looks or 'da dedurre'}.\nScena {s['ordinal']}: {s['heading']}\n{script[:6000]}\n\n"
            f"Dividi la scena in 2-{max_shots} inquadrature da 2-5 secondi. description in italiano (cosa si vede); prompt_en in inglese "
            "per un generatore video: soggetto con aspetto coerente, azione, ambiente, luce, atmosfera (senza termini di camera, "
            "che aggiungo io); dialogue = la battuta pronunciata nell'inquadratura, se c'e; transition 'cut' salvo cambi di tempo/luogo.",
            SHOT_SCHEMA,
            project_id=pid,
            temperature=0.4,
        )
        from . import english

        planned = r.get("shots", [])[:max_shots]
        for sh, t in zip(planned, english.ensure(pid, [sh.get("prompt_en") or "" for sh in planned])):
            sh["prompt_en"] = t
        for sh in planned:
            n = core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM video_shots WHERE project_id=?", (pid,))["n"]
            sid = core.uid()
            vals = {
                "id": sid,
                "project_id": pid,
                "node_id": s["node_id"],
                "screenplay_id": s["id"],
                "ordinal": n,
                "prompt": sh["prompt_en"],
                "negative_prompt": NEGATIVE,
                "shot_size": sh.get("shot_size") if sh.get("shot_size") in SIZES else "MS",
                "angle": sh.get("angle") if sh.get("angle") in ANGLES else "eye",
                "movement": sh.get("movement") if sh.get("movement") in MOVES else "static",
                "lens": (sh.get("lens") or "35mm")[:12],
                "duration_s": round(min(10.0, max(1.0, float(sh.get("duration_s") or 3))), 1),
                "description": sh.get("description", ""),
                "dialogue": sh.get("dialogue", ""),
                "transition": sh.get("transition") if sh.get("transition") in TRANSITIONS else "cut",
                "created_at": core.now(),
                "updated_at": core.now(),
            }
            core.exec(
                f"INSERT INTO video_shots({','.join(vals)}) VALUES({','.join('?' * len(vals))})", tuple(vals.values())
            )
            dependencies.link(pid, "screenplay_scene", s["id"], "video_shot", sid)
            created += 1
    _renumber(pid)
    return {"created": created, "shots": shots(pid)}


def _renumber(pid):
    """Ordine delle inquadrature = ordine delle scene della sceneggiatura, poi ordine interno."""
    rows = core.rows(
        "SELECT s.id FROM video_shots s LEFT JOIN screenplay_scenes c ON c.id=s.screenplay_id WHERE s.project_id=? "
        "ORDER BY COALESCE(c.ordinal, 9999), s.ordinal",
        (pid,),
    )
    for i, r in enumerate(rows, 1):
        core.exec("UPDATE video_shots SET ordinal=? WHERE id=?", (i, r["id"]))


def _character_reference(pid, s):
    """Immagine di riferimento: quella scelta per l'inquadratura, altrimenti l'identita approvata del personaggio citato."""
    if s.get("reference_asset_id"):
        return s["reference_asset_id"]
    text = f"{s['prompt']} {s.get('description', '')} {s.get('dialogue', '')}".lower()
    for c in core.rows("SELECT id,name FROM story_characters WHERE project_id=?", (pid,)):
        if c["name"].lower() in text:
            vi = core.one(
                "SELECT reference_asset_ids_json FROM visual_identities WHERE project_id=? AND (character_id=? OR name=?) "
                "ORDER BY approved DESC, updated_at DESC LIMIT 1",
                (pid, c["id"], c["name"]),
            )
            ids = json.loads(vi["reference_asset_ids_json"] or "[]") if vi else []
            if ids:
                return ids[0]
    return None


def _upload_asset(aid) -> str:
    a = core.one("SELECT path FROM assets WHERE id=?", (aid,))
    if not a:
        raise NotFound("Immagine non trovata")
    return providers.comfyui().upload_image(core.resolve(a["path"]))


def generate(pid, shot_id, timeout=3600):
    """Genera l'inquadratura nella sua modalita (t2v, i2v, ref) con la grammatica da set nel prompt."""
    s = get_shot(pid, shot_id)
    if s["mode"] == "anim":  # animazione 2D: composizione a livelli, nessun modello video
        from . import anim_render

        return anim_render.render_shot(pid, shot_id)
    if s["mode"] == "inbetween":
        from . import animation

        return animation.inbetween(pid, shot_id, timeout=timeout)
    if s["frames"] % 4 != 1:
        raise InvalidInput("Il numero di frame deve essere 4k+1 (es. 33, 49, 81)")
    mode = s["mode"] or "t2v"
    fps, cap = LIMITS[mode]
    frames = _frames(s["duration_s"] or 3, fps, cap)
    from . import motion_prompt

    prompt = motion_prompt.cached(pid, s) + " Cinematic, film grain."  # 1.43: movimento raccontato
    values = {
        "prompt": prompt,
        "negative_prompt": s["negative_prompt"],
        "seed": s["seed"],
        "length": frames,
        "fps": fps,
        "width": s["width"],
        "height": s["height"],
    }
    if mode == "i2v":
        key = s["keyframe_asset_id"] or s["storyboard_asset_id"]
        if not key:
            raise InvalidInput("Per l'image-to-video serve un fotogramma: genera lo storyboard o scegli un'immagine")
        values["start_image"] = _upload_asset(key)
        if key == s["storyboard_asset_id"]:  # il video nasce dal fotogramma: se lo storyboard cambia, va rifatto
            dependencies.link(pid, "storyboard_frame", shot_id, "video_shot", shot_id, aspect="visual")
        if (s["width"], s["height"]) == (832, 480):  # risoluzione nativa del 5B
            values["width"], values["height"] = 1280, 704
        wf = workflow_library.default_for("video_i2v", pid)
    elif mode == "ref":
        ref = _character_reference(pid, s)
        if not ref:
            raise InvalidInput(
                "Per il video da riferimento serve un'immagine: approva l'identita del personaggio o sceglila"
            )
        values["reference_image"] = _upload_asset(ref)
        wf = workflow_library.default_for("video_reference", pid)
    else:
        wf = workflow_library.default_for("video_shot", pid)
    text = f"{s['prompt']} {s['description']} {s['dialogue']}".lower()
    for c in core.rows("SELECT id,name FROM story_characters WHERE project_id=?", (pid,)):
        if c["name"].lower() in text:  # l'aspetto dei personaggi citati entra nella ripresa
            dependencies.link(pid, "character", c["id"], "video_shot", shot_id, aspect="visual")
    core.exec(
        "UPDATE video_shots SET status='running',error=NULL,frames=?,fps=?,updated_at=? WHERE id=?",
        (frames, fps, core.now(), shot_id),
    )
    try:
        r = workflow_library.run(
            pid,
            wf,
            values,
            timeout=timeout,
            asset_name=f"shot_{s['ordinal']:03d}_{mode}",
            extra_meta={"shot_id": shot_id, "mode": mode},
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
    try:
        from . import proxies

        proxies.ensure(pid, a["id"])
    except Exception:  # noqa: BLE001 - il proxy si rifa in montaggio
        pass
    dependencies.refreshed(pid, "video_shot", shot_id)
    return get_shot(pid, shot_id)
