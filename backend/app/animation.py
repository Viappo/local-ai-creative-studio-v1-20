"""Animazione (sez. 19): riusa Film + Audio + Story e aggiunge la pipeline 2D.

Character Model Sheet (fronte, tre quarti, profilo, retro), expression sheet, pose sheet e bocche per il lip sync;
style lock e palette lock; background bible; keyframe dalle composizioni; movimento (animazione a livelli,
in-betweening AI tra keyframe, image-to-video); lip sync con Rhubarb (o dall'energia della voce); animatic.
"""

from __future__ import annotations

import json
import random
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image

from . import anim_art, assets, core, dependencies, exporters, providers, settings, typeset, video_gen, workflow_library
from .errors import InvalidInput, NotFound

KINDS = ("view", "expression", "pose", "mouth")
ITEMS = {
    "view": list(anim_art.VIEWS),
    "expression": list(anim_art.EXPRESSIONS),
    "pose": list(anim_art.POSES),
    "mouth": list(anim_art.MOUTHS),
}
BG_NEGATIVE = "people, person, character, figure, animal, text, letters, watermark, signature, blurry, deformed"
CHAR_NEGATIVE = (
    "multiple characters, duplicate, cropped, cut off, out of frame, background scenery, cast shadow, text, watermark, "
    "signature, extra limbs, deformed hands, blurry"
)
SHEET_SIZE = (768, 1152)
FACE_SIZE = (768, 768)
# posizione predefinita della bocca nel ritaglio del personaggio (frazioni di larghezza/altezza)
MOUTH_DEFAULT = {
    "view": {"front": (0.5, 0.115), "three_quarter": (0.47, 0.115), "side": (0.36, 0.115), "back": None},
    "pose": (0.5, 0.13),
    "expression": (0.5, 0.62),
}


# ============================================================================================ stile e palette
def style(pid) -> dict:
    p = core.require_project(pid)
    s = core.one("SELECT * FROM anim_style WHERE project_id=?", (pid,))
    if not s:
        core.exec(
            "INSERT INTO anim_style(project_id,style_prompt,negative_prompt,updated_at) VALUES(?,?,?,?)",
            (pid, p["style"] or "2D animation, clean lineart, flat cel shading", "", core.now()),
        )
        s = core.one("SELECT * FROM anim_style WHERE project_id=?", (pid,))
    s["palette"] = json.loads(s.pop("palette_json") or "[]")
    return s


def save_style(pid, x: dict) -> dict:
    cur = style(pid)
    locked_style = bool(cur["style_locked"])
    locked_pal = bool(cur["palette_locked"])
    new_style_lock = bool(x.get("style_locked", locked_style))
    new_pal_lock = bool(x.get("palette_locked", locked_pal))
    style_fields = ("style_prompt", "negative_prompt", "seed", "reference_asset_id")
    changed_style = [k for k in style_fields if k in x and x[k] != cur[k]]
    palette = x.get("palette")
    if palette is not None:
        palette = [_hex(c) for c in palette][:16]
    changed_pal = palette is not None and palette != cur["palette"]
    if "palette_strength" in x and float(x["palette_strength"]) != cur["palette_strength"]:
        changed_pal = True
    if changed_style and locked_style and new_style_lock:
        raise InvalidInput(
            "Lo stile e bloccato: sbloccalo per modificarlo", hint="Togli 'Stile bloccato' e salva di nuovo"
        )
    if changed_pal and locked_pal and new_pal_lock:
        raise InvalidInput("La palette e bloccata: sbloccala per modificarla")
    if new_style_lock and not (x.get("style_prompt", cur["style_prompt"]) or "").strip():
        raise InvalidInput("Per bloccare lo stile serve una descrizione dello stile")
    if new_pal_lock and not (palette if palette is not None else cur["palette"]):
        raise InvalidInput("Per bloccare la palette servono dei colori (estraili da un disegno approvato)")
    seed = x.get("seed", cur["seed"])
    if new_style_lock and seed is None:
        seed = random.randint(1, 2**31 - 1)  # il seme fa parte dello stile bloccato
    core.exec(
        "UPDATE anim_style SET style_prompt=?,negative_prompt=?,style_locked=?,palette_json=?,palette_locked=?,"
        "palette_strength=?,seed=?,reference_asset_id=?,version=version+?,updated_at=? WHERE project_id=?",
        (
            x.get("style_prompt", cur["style_prompt"]),
            x.get("negative_prompt", cur["negative_prompt"]),
            int(new_style_lock),
            json.dumps(palette if palette is not None else cur["palette"]),
            int(new_pal_lock),
            min(1.0, max(0.0, float(x.get("palette_strength", cur["palette_strength"])))),
            seed,
            x.get("reference_asset_id", cur["reference_asset_id"]),
            1 if (changed_style or changed_pal) else 0,
            core.now(),
            pid,
        ),
    )
    out = style(pid)
    if changed_style or changed_pal:  # tutto cio che e stato disegnato con lo stile precedente va rivisto
        out["invalidated"] = dependencies.invalidate(
            pid, "anim_style", [pid], reason="stile o palette dell'animazione cambiati"
        )
    return out


def _hex(c) -> str:
    c = str(c).strip()
    if not c.startswith("#"):
        c = "#" + c
    if len(c) != 7 or any(ch not in "0123456789abcdefABCDEF" for ch in c[1:]):
        raise InvalidInput(f"Colore non valido: {c} (formato #RRGGBB)")
    return c.lower()


def palette_from_asset(pid, asset_id, n=8) -> list[dict]:
    a = _asset(pid, asset_id)
    return anim_art.extract_palette(Image.open(core.resolve(a["path"])), n)


def _asset(pid, aid):
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (aid, pid))
    if not a:
        raise NotFound("Immagine non trovata nel progetto")
    return a


def _image(pid, aid) -> Image.Image:
    return Image.open(core.resolve(_asset(pid, aid)["path"]))


def _style_bits(pid):
    st = style(pid)
    seed = st["seed"] if st["style_locked"] else None
    return st, seed


def _finish_image(pid, img: Image.Image, name, meta, st) -> tuple[Image.Image, dict]:
    """Palette lock: conforma i colori e misura l'aderenza prima di salvare."""
    if st["palette_locked"] and st["palette"]:
        img = anim_art.conform(img, st["palette"], st["palette_strength"])
    adh = anim_art.adherence(img, st["palette"]) if st["palette"] else {"score": None}
    a = assets.ingest(pid, name, anim_art.png_bytes(img), "image/png", "generated-local", {**meta, "palette": adh})
    return img, {"asset": a, "palette": adh}


# ============================================================================================ personaggi
def characters(pid) -> list[dict]:
    core.require_project(pid)
    out = []
    for c in core.rows(
        "SELECT id,name,role,description,visual_identity_json FROM story_characters WHERE project_id=? "
        "ORDER BY name",
        (pid,),
    ):
        c["sheets"] = sheet(pid, c["id"])
        done = [s for s in c["sheets"] if s["kind"] == "view" and s["approved"]]
        c["front_approved"] = any(s["item"] == "front" for s in done)
        out.append(c)
    return out


def _character(pid, cid):
    c = core.one("SELECT * FROM story_characters WHERE id=? AND project_id=?", (cid, pid))
    if not c:
        raise NotFound("Personaggio non trovato")
    return c


def sheet(pid, cid) -> list[dict]:
    rows = core.rows("SELECT * FROM anim_sheets WHERE project_id=? AND character_id=? ORDER BY kind,item", (pid, cid))
    order = {k: i for i, k in enumerate(KINDS)}
    for r in rows:
        r["meta"] = json.loads(r.pop("meta_json") or "{}")
    rows.sort(
        key=lambda r: (
            order.get(r["kind"], 9),
            ITEMS.get(r["kind"], []).index(r["item"]) if r["item"] in ITEMS.get(r["kind"], []) else 99,
        )
    )
    return rows


def get_item(pid, sid) -> dict:
    r = core.one("SELECT * FROM anim_sheets WHERE id=? AND project_id=?", (sid, pid))
    if not r:
        raise NotFound("Elemento del model sheet non trovato")
    r["meta"] = json.loads(r.pop("meta_json") or "{}")
    return r


def _look(c) -> str:
    vi = json.loads(c.get("visual_identity_json") or "{}")
    return vi.get("prompt") or vi.get("appearance") or c["description"] or c["name"]


def _upsert_item(pid, cid, kind, item, **vals) -> dict:
    r = core.one(
        "SELECT id FROM anim_sheets WHERE project_id=? AND character_id=? AND kind=? AND item=?", (pid, cid, kind, item)
    )
    now = core.now()
    if not r:
        sid = core.uid()
        core.exec(
            "INSERT INTO anim_sheets(id,project_id,character_id,kind,item,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            (sid, pid, cid, kind, item, now, now),
        )
    else:
        sid = r["id"]
    if vals:
        sets = ",".join(f"{k}=?" for k in vals)
        core.exec(f"UPDATE anim_sheets SET {sets},updated_at=? WHERE id=?", (*vals.values(), now, sid))
    return get_item(pid, sid)


def _reference_for(pid, cid):
    """Riferimento d'identita: la vista frontale (approvata se c'e) nel disegno originale su fondo piatto."""
    r = core.one(
        "SELECT asset_id FROM anim_sheets WHERE project_id=? AND character_id=? AND kind='view' AND item='front' "
        "AND asset_id IS NOT NULL ORDER BY approved DESC LIMIT 1",
        (pid, cid),
    )
    return r["asset_id"] if r else None


def _portrait_points():
    pts = []
    for i, p in enumerate(anim_art.VIEWS["front"][2]):
        keep = i in (0, 1, 2, 5, 14, 15, 16, 17)
        pts.append(((p[0] - 0.5) * 3.2 + 0.5, (p[1] - 0.02) * 3.2) if (keep and p) else None)
    return pts


def generate_item(pid, cid, kind, item, seed=None, timeout=900) -> dict:
    """Disegna una vista, un'espressione, una posa o una bocca del personaggio e ne ricava il ritaglio trasparente."""
    c = _character(pid, cid)
    if kind not in KINDS or item not in ITEMS[kind]:
        raise InvalidInput(f"Elemento non valido: {kind}/{item}")
    st, locked_seed = _style_bits(pid)
    if kind == "mouth":
        colors = anim_art.mouth_colors(st["palette"])
        img = anim_art.mouth(item, **colors)
        a = assets.ingest(
            pid,
            f"bocca_{c['name']}_{item}.png",
            anim_art.png_bytes(img),
            "image/png",
            "generated-local",
            {"character_id": cid, "mouth": item, "procedural": True},
        )
        r = _upsert_item(
            pid,
            cid,
            kind,
            item,
            asset_id=a["id"],
            cutout_asset_id=a["id"],
            status="generated",
            prompt=anim_art.MOUTHS[item],
            error=None,
            meta_json=json.dumps({"colors": colors}),
        )
        dependencies.link(pid, "anim_style", pid, "anim_sheet", r["id"])
        return r
    if kind == "view":
        label, desc, pts = anim_art.VIEWS[item]
        size, framing = SHEET_SIZE, "full body, standing, character turnaround model sheet"
    elif kind == "pose":
        label, desc, pts = anim_art.POSES[item]
        size, framing = SHEET_SIZE, "full body, dynamic pose, character pose sheet"
    else:
        label, desc = anim_art.EXPRESSIONS[item]
        pts, size, framing = _portrait_points(), FACE_SIZE, "head and shoulders portrait, front view, expression sheet"
    ref = None
    if not (kind == "view" and item == "front"):
        ref = _reference_for(pid, cid)
        if not ref:
            raise InvalidInput("Disegna (e approva) prima la vista frontale: e il riferimento per tutte le altre")
    prompt = ", ".join(
        x
        for x in [
            f"{c['name']}, {_look(c)}",
            desc,
            framing,
            st["style_prompt"],
            "single character, centered, isolated on a plain flat light gray background, no shadow, clean edges",
        ]
        if x
    )
    negative = ", ".join(x for x in [CHAR_NEGATIVE, st["negative_prompt"]] if x)
    pose_name = providers.comfyui().upload_image(_tmp_png(anim_art.pose_png(pts, size), f"pose_{kind}_{item}.png"))
    values = {
        "prompt": prompt,
        "negative_prompt": negative,
        "width": size[0],
        "height": size[1],
        "pose_image": pose_name,
        "seed": seed if seed is not None else locked_seed,
    }
    if ref:
        wf = workflow_library.default_for("anim_character_ref", pid)
        values["reference_image"] = video_gen._upload_asset(ref)
    else:
        wf = workflow_library.default_for("anim_character", pid)
    _upsert_item(pid, cid, kind, item, status="running", prompt=prompt, error=None)
    try:
        r = workflow_library.run(
            pid,
            wf,
            values,
            timeout=timeout,
            asset_name=f"anim_{c['name']}_{kind}_{item}",
            extra_meta={"character_id": cid, "sheet": kind, "item": item},
        )
        raw = r["assets"][0]
        img, info = anim_art.cutout(Image.open(core.resolve(raw["path"])))
    except Exception as e:
        _upsert_item(pid, cid, kind, item, status="failed", error=getattr(e, "message", str(e)))
        raise
    img, fin = _finish_image(
        pid,
        img,
        f"anim_{c['name']}_{kind}_{item}_cutout.png",
        {"character_id": cid, "sheet": kind, "item": item, "cutout": True},
        st,
    )
    mouth_at = MOUTH_DEFAULT["view"].get(item) if kind == "view" else MOUTH_DEFAULT[kind]
    meta = {
        **info,
        "palette": fin["palette"],
        "label": label,
        "mouth": {"x": mouth_at[0], "y": mouth_at[1], "w": 0.16 if kind != "expression" else 0.3} if mouth_at else None,
    }
    row = _upsert_item(
        pid,
        cid,
        kind,
        item,
        asset_id=raw["id"],
        cutout_asset_id=fin["asset"]["id"],
        seed=r["seed"],
        status="generated",
        approved=0,
        meta_json=json.dumps(meta),
    )
    dependencies.link(pid, "character", cid, "anim_sheet", row["id"], aspect="visual")
    dependencies.refreshed(pid, "anim_sheet", row["id"])
    dependencies.link(pid, "anim_style", pid, "anim_sheet", row["id"])
    return row


def _tmp_png(data: bytes, name: str) -> Path:
    d = settings.path("cache") / "anim"
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_bytes(data)
    return f


def generate_set(pid, cid, kind, items=None) -> dict:
    """Disegna una serie; senza elenco esplicito salta i disegni gia approvati e aggiornati."""
    done, errors = [], []
    if items is None:
        keep = {r["item"] for r in sheet(pid, cid) if r["kind"] == kind and r["approved"] and r["status"] == "approved"}
        items = [i for i in ITEMS[kind] if i not in keep]
    for it in items:
        try:
            done.append(generate_item(pid, cid, kind, it))
        except Exception as e:  # noqa: BLE001 - continua con gli altri, l'errore resta sull'elemento
            errors.append({"item": it, "error": getattr(e, "message", str(e))})
            if kind == "view" and it == "front":
                break
    return {"generated": len(done), "errors": errors, "items": sheet(pid, cid)}


def approve_item(pid, sid, approved=True) -> dict:
    r = get_item(pid, sid)
    if approved and r["status"] not in ("generated", "approved"):
        raise InvalidInput("Si approva solo un disegno generato e aggiornato")
    core.exec(
        "UPDATE anim_sheets SET approved=?,status=?,updated_at=? WHERE id=?",
        (int(approved), "approved" if approved else "generated", core.now(), sid),
    )
    st = style(pid)
    if approved and r["kind"] == "view" and r["item"] == "front" and not st["palette"] and r["cutout_asset_id"]:
        # la prima vista approvata propone la palette del progetto (non ancora bloccata)
        pal = [p["hex"] for p in palette_from_asset(pid, r["cutout_asset_id"], 8)]
        core.exec(
            "UPDATE anim_style SET palette_json=?,updated_at=? WHERE project_id=?", (json.dumps(pal), core.now(), pid)
        )
    return get_item(pid, sid)


def set_mouth_anchor(pid, sid, x, y, w) -> dict:
    r = get_item(pid, sid)
    meta = r["meta"]
    meta["mouth"] = {"x": min(1, max(0, float(x))), "y": min(1, max(0, float(y))), "w": min(1, max(0.02, float(w)))}
    core.exec("UPDATE anim_sheets SET meta_json=?,updated_at=? WHERE id=?", (json.dumps(meta), core.now(), sid))
    return get_item(pid, sid)


def export_character_sheet(pid, cid) -> dict:
    """Model sheet del personaggio in PDF A4 orizzontale: viste, espressioni, pose, bocche e palette."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    c = _character(pid, cid)
    items = sheet(pid, cid)
    if not any(i["kind"] == "view" and i["cutout_asset_id"] for i in items):
        raise InvalidInput("Il model sheet e vuoto: disegna almeno la vista frontale")
    typeset.register_fonts()
    st = style(pid)
    out = exporters._out(pid) / f"{exporters.safe(c['name'])}_model_sheet.pdf"
    W, H = landscape(A4)
    cv = rl_canvas.Canvas(str(out), pagesize=(W, H))
    cv.setTitle(f"Model sheet - {c['name']}")
    titles = {
        "view": "Model sheet - viste",
        "expression": "Espressioni",
        "pose": "Pose",
        "mouth": "Bocche per il lip sync",
    }
    labels = {"view": anim_art.VIEWS, "pose": anim_art.POSES}
    pages = 0
    for kind in KINDS:
        group = [i for i in items if i["kind"] == kind and i["cutout_asset_id"]]
        if not group:
            continue
        pages += 1
        cv.setFont("Montserrat-Bold", 18)
        cv.drawString(15 * mm, H - 18 * mm, f"{c['name']} - {titles[kind]}")
        cv.setFont("Montserrat", 9)
        cv.drawString(15 * mm, H - 24 * mm, (st["style_prompt"] or "")[:150])
        cols = 4 if kind in ("view", "expression") else (5 if kind == "pose" else 5)
        rows = max(1, -(-len(group) // cols))
        cw, ch = (W - 30 * mm) / cols, (H - 55 * mm) / rows
        if kind == "view":  # linee guida delle altezze, come nei turnaround
            cv.setStrokeColorRGB(0.75, 0.8, 0.9)
            for f in (0.0, 0.125, 0.25, 0.5, 0.75, 1.0):
                y = H - 32 * mm - f * (ch - 12 * mm)
                cv.line(15 * mm, y, W - 15 * mm, y)
        for k, it in enumerate(group):
            img = _image(pid, it["cutout_asset_id"])
            x0 = 15 * mm + (k % cols) * cw
            y0 = H - 32 * mm - (k // cols + 1) * ch
            sc = min((cw - 6 * mm) / img.width, (ch - 12 * mm) / img.height)
            iw, ih = img.width * sc, img.height * sc
            cv.drawImage(ImageReader(img), x0 + (cw - iw) / 2, y0 + 10 * mm, iw, ih, mask="auto")
            name = (
                labels[kind][it["item"]][0]
                if kind in labels
                else (
                    anim_art.EXPRESSIONS[it["item"]][0]
                    if kind == "expression"
                    else f"{it['item']} - {anim_art.MOUTHS[it['item']]}"
                )
            )
            cv.setFont("Montserrat", 9)
            cv.drawCentredString(x0 + cw / 2, y0 + 4 * mm, name + (" (approvato)" if it["approved"] else ""))
        if st["palette"]:
            sw = 12 * mm
            for i, hx in enumerate(st["palette"]):
                r_, g_, b_ = anim_art.hex_rgb(hx)
                cv.setFillColorRGB(r_ / 255, g_ / 255, b_ / 255)
                cv.rect(15 * mm + i * (sw + 2 * mm), 8 * mm, sw, 8 * mm, fill=1, stroke=0)
            cv.setFillColorRGB(0, 0, 0)
            cv.drawString(
                15 * mm + len(st["palette"]) * (sw + 2 * mm) + 3 * mm,
                10 * mm,
                "Palette" + (" bloccata" if st["palette_locked"] else ""),
            )
        cv.showPage()
    cv.save()
    return exporters.register(
        pid,
        "character_model_sheet",
        f"Model sheet {c['name']}",
        out,
        {"character_id": cid, "pages": pages, "items": len(items)},
    )


# ============================================================================================ background bible
def backgrounds(pid) -> list[dict]:
    core.require_project(pid)
    out = core.rows("SELECT * FROM anim_backgrounds WHERE project_id=? ORDER BY name", (pid,))
    for b in out:
        b["meta"] = json.loads(b.pop("meta_json") or "{}")
    return out


def get_background(pid, bid) -> dict:
    b = core.one("SELECT * FROM anim_backgrounds WHERE id=? AND project_id=?", (bid, pid))
    if not b:
        raise NotFound("Sfondo non trovato")
    b["meta"] = json.loads(b.pop("meta_json") or "{}")
    return b


def save_background(pid, x: dict, bid=None) -> dict:
    core.require_project(pid)
    name = (x.get("name") or "").strip() or " - ".join(v for v in (x.get("location"), x.get("time_of_day")) if v)
    if not name:
        raise InvalidInput("Serve un nome o un luogo per lo sfondo")
    now = core.now()
    vals = {k: x.get(k, "") or "" for k in ("location", "time_of_day", "description", "prompt")}
    if bid:
        old = get_background(pid, bid)
        changed = any(vals[k] != old[k] for k in vals)
        core.exec(
            "UPDATE anim_backgrounds SET name=?,location=?,time_of_day=?,description=?,prompt=?,status=?,updated_at=? "
            "WHERE id=?",
            (name, *vals.values(), "stale" if changed and old["asset_id"] else old["status"], now, bid),
        )
        if changed:
            dependencies.invalidate(pid, "anim_background", [bid])
        return get_background(pid, bid)
    bid = core.uid()
    core.exec(
        "INSERT INTO anim_backgrounds(id,project_id,name,location,time_of_day,description,prompt,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (bid, pid, name, *vals.values(), now, now),
    )
    loc = core.one(
        "SELECT id FROM story_locations WHERE project_id=? AND lower(name)=lower(?)", (pid, vals["location"])
    )
    if loc:  # il luogo canonico della Story Bible: se cambia, lo sfondo va rifatto
        dependencies.link(pid, "location", loc["id"], "anim_background", bid, aspect="visual")
    return get_background(pid, bid)


def delete_background(pid, bid) -> bool:
    get_background(pid, bid)
    core.exec("DELETE FROM anim_backgrounds WHERE id=?", (bid,))
    return True


def backgrounds_from_story(pid) -> dict:
    """Un ambiente per ogni coppia luogo/momento della sceneggiatura, piu i luoghi della Story Bible."""
    from . import screenplay

    have = {(b["location"].lower(), b["time_of_day"].lower()) for b in backgrounds(pid)}
    created = 0
    for s in screenplay.scenes(pid):
        key = (s["location"].lower(), s["time_of_day"].lower())
        if not s["location"] or key in have:
            continue
        action = next((e["text"] for e in s["elements"] if e["type"] == "action"), "")
        save_background(
            pid,
            {
                "location": s["location"].upper(),
                "time_of_day": s["time_of_day"].upper(),
                "description": (s["synopsis"] or action)[:400],
                "prompt": f"{'interior' if s['int_ext'].startswith('INT') else 'exterior'}",
            },
        )
        have.add(key)
        created += 1
    for loc in core.rows("SELECT name,description FROM story_locations WHERE project_id=?", (pid,)):
        if not any(loc["name"].lower() == k[0] for k in have):
            save_background(pid, {"location": loc["name"].upper(), "description": loc["description"][:400]})
            have.add((loc["name"].lower(), ""))
            created += 1
    return {"created": created, "backgrounds": backgrounds(pid)}


TIME_LIGHT = {
    "NOTTE": "night, moonlight",
    "ALBA": "dawn, soft pink light",
    "TRAMONTO": "sunset, warm golden light",
    "SERA": "evening, dusk light",
    "MATTINA": "morning light",
    "GIORNO": "daylight",
}


def generate_background(pid, bid, timeout=900) -> dict:
    b = get_background(pid, bid)
    st, seed = _style_bits(pid)
    prompt = ", ".join(
        x
        for x in [
            "background art for 2D animation, empty environment, establishing layout, no characters",
            b["location"].lower(),
            TIME_LIGHT.get(b["time_of_day"].upper(), b["time_of_day"].lower()),
            b["prompt"],
            b["description"],
            st["style_prompt"],
            "wide shot, depth, detailed environment",
        ]
        if x
    )
    negative = ", ".join(x for x in [BG_NEGATIVE, st["negative_prompt"]] if x)
    wf = workflow_library.default_for("anim_background", pid)
    core.exec("UPDATE anim_backgrounds SET status='running',error=NULL,updated_at=? WHERE id=?", (core.now(), bid))
    try:
        r = workflow_library.run(
            pid,
            wf,
            {"prompt": prompt, "negative_prompt": negative, "width": 1344, "height": 768, "seed": seed},
            timeout=timeout,
            asset_name=f"bg_{exporters.safe(b['name'])}",
            extra_meta={"background_id": bid},
        )
    except Exception as e:
        core.exec(
            "UPDATE anim_backgrounds SET status='failed',error=?,updated_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), bid),
        )
        raise
    raw = r["assets"][0]
    img = Image.open(core.resolve(raw["path"])).convert("RGB")
    img, fin = _finish_image(pid, img, f"bg_{exporters.safe(b['name'])}_finale.png", {"background_id": bid}, st)
    meta = {"palette": fin["palette"], "raw_asset_id": raw["id"], "colors": anim_art.extract_palette(img, 6)}
    core.exec(
        "UPDATE anim_backgrounds SET asset_id=?,seed=?,status='generated',approved=0,meta_json=?,updated_at=? WHERE id=?",
        (fin["asset"]["id"], r["seed"], json.dumps(meta), core.now(), bid),
    )
    dependencies.link(pid, "anim_style", pid, "anim_background", bid)
    dependencies.refreshed(pid, "anim_background", bid)
    return get_background(pid, bid)


def approve_background(pid, bid, approved=True) -> dict:
    b = get_background(pid, bid)
    if approved and not b["asset_id"]:
        raise InvalidInput("Genera lo sfondo prima di approvarlo")
    core.exec(
        "UPDATE anim_backgrounds SET approved=?,status=?,updated_at=? WHERE id=?",
        (int(approved), "approved" if approved else "generated", core.now(), bid),
    )
    return get_background(pid, bid)


def export_background_bible(pid) -> dict:
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    bgs = [b for b in backgrounds(pid) if b["asset_id"]]
    if not bgs:
        raise InvalidInput("Nessuno sfondo generato")
    typeset.register_fonts()
    p = core.project(pid)
    out = exporters._out(pid) / f"{exporters.safe(p['title'])}_background_bible.pdf"
    W, H = landscape(A4)
    cv = rl_canvas.Canvas(str(out), pagesize=(W, H))
    cv.setTitle(f"Background bible - {p['title']}")
    for b in bgs:
        img = _image(pid, b["asset_id"]).convert("RGB")
        cv.setFont("Montserrat-Bold", 16)
        cv.drawString(15 * mm, H - 16 * mm, b["name"] + ("  (approvato)" if b["approved"] else ""))
        sc = min((W - 30 * mm) / img.width, (H - 62 * mm) / img.height)
        cv.drawImage(ImageReader(img), 15 * mm, H - 22 * mm - img.height * sc, img.width * sc, img.height * sc)
        cv.setFont("Montserrat", 9)
        y = 30 * mm
        for line in _wrap(b["description"], 150)[:3]:
            cv.drawString(15 * mm, y, line)
            y -= 4.5 * mm
        for i, c in enumerate(b["meta"].get("colors", [])):
            r_, g_, b_ = anim_art.hex_rgb(c["hex"])
            cv.setFillColorRGB(r_ / 255, g_ / 255, b_ / 255)
            cv.rect(W - 15 * mm - (i + 1) * 14 * mm, 10 * mm, 12 * mm, 8 * mm, fill=1, stroke=0)
        cv.setFillColorRGB(0, 0, 0)
        adh = (b["meta"].get("palette") or {}).get("score")
        if adh is not None:
            cv.drawString(15 * mm, 10 * mm, f"Aderenza alla palette del progetto: {round(adh * 100)}%")
        cv.showPage()
    cv.save()
    return exporters.register(pid, "background_bible", "Background bible", out, {"backgrounds": len(bgs)})


def _wrap(text, n):
    out, line = [], ""
    for w in (text or "").split():
        if len(line) + len(w) + 1 > n:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        out.append(line)
    return out


# ============================================================================================ livelli della scena
LAYER_TYPES = ("background", "character", "image", "text")


def layers(pid, shot_id) -> list[dict]:
    video_gen.get_shot(pid, shot_id)
    out = core.rows("SELECT * FROM anim_layers WHERE project_id=? AND shot_id=? ORDER BY ordinal", (pid, shot_id))
    for l in out:
        l["params"] = json.loads(l.pop("params_json") or "{}")
        l["keys"] = json.loads(l.pop("keys_json") or "[]")
        l["lipsync"] = json.loads(l.pop("lipsync_json") or "{}")
    return out


def get_layer(pid, lid) -> dict:
    l = core.one("SELECT * FROM anim_layers WHERE id=? AND project_id=?", (lid, pid))
    if not l:
        raise NotFound("Livello non trovato")
    l["params"] = json.loads(l.pop("params_json") or "{}")
    l["keys"] = json.loads(l.pop("keys_json") or "[]")
    l["lipsync"] = json.loads(l.pop("lipsync_json") or "{}")
    return l


DEFAULT_PARAMS = {
    "background": {"x": 0.5, "y": 0.5, "scale": 1.0, "rotation": 0, "opacity": 1, "flip": False},
    "character": {"x": 0.5, "y": 0.95, "scale": 0.8, "rotation": 0, "opacity": 1, "flip": False},
    "image": {"x": 0.5, "y": 0.5, "scale": 0.5, "rotation": 0, "opacity": 1, "flip": False},
    "text": {
        "x": 0.5,
        "y": 0.88,
        "scale": 0.06,
        "rotation": 0,
        "opacity": 1,
        "text": "",
        "color": "#ffffff",
        "box": "#000000aa",
    },
}


def _check_keys(keys):
    out = []
    for k in keys or []:
        if "t" not in k:
            raise InvalidInput("Ogni chiave di animazione ha bisogno del tempo t")
        kk = {"t": max(0.0, float(k["t"]))}
        for f in ("x", "y", "scale", "rotation", "opacity"):
            if k.get(f) is not None:
                kk[f] = float(k[f])
        if k.get("asset_id"):
            kk["asset_id"] = k["asset_id"]
        if k.get("ease") in ("linear", "ease", "hold"):
            kk["ease"] = k["ease"]
        out.append(kk)
    return sorted(out, key=lambda k: k["t"])


def add_layer(pid, shot_id, x: dict) -> dict:
    video_gen.get_shot(pid, shot_id)
    typ = x.get("type")
    if typ not in LAYER_TYPES:
        raise InvalidInput("Tipo di livello: " + ", ".join(LAYER_TYPES))
    aid = x.get("asset_id")
    if typ == "background" and x.get("background_id") and not aid:
        aid = get_background(pid, x["background_id"])["asset_id"]
    if typ == "character" and x.get("character_id") and not aid:
        aid = default_cutout(pid, x["character_id"])
    if typ != "text" and not aid:
        raise InvalidInput("Il livello ha bisogno di un'immagine (sfondo, ritaglio del personaggio o asset)")
    if aid:
        _asset(pid, aid)
    n = core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM anim_layers WHERE shot_id=?", (shot_id,))["n"]
    if typ == "background":  # lo sfondo sta sotto tutto
        core.exec("UPDATE anim_layers SET ordinal=ordinal+1 WHERE shot_id=?", (shot_id,))
        n = 1
    lid = core.uid()
    params = {**DEFAULT_PARAMS[typ], **(x.get("params") or {})}
    now = core.now()
    core.exec(
        "INSERT INTO anim_layers(id,project_id,shot_id,ordinal,type,asset_id,character_id,background_id,name,params_json,"
        "keys_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            lid,
            pid,
            shot_id,
            n,
            typ,
            aid,
            x.get("character_id"),
            x.get("background_id"),
            x.get("name") or typ,
            json.dumps(params),
            json.dumps(_check_keys(x.get("keys"))),
            now,
            now,
        ),
    )
    if x.get("character_id"):
        dependencies.link(pid, "character", x["character_id"], "video_shot", shot_id, aspect="visual")
    if x.get("background_id"):
        dependencies.link(pid, "anim_background", x["background_id"], "video_shot", shot_id)
    _mark_shot(pid, shot_id)
    return get_layer(pid, lid)


def update_layer(pid, lid, x: dict) -> dict:
    l = get_layer(pid, lid)
    params = {**l["params"], **(x.get("params") or {})}
    keys = _check_keys(x["keys"]) if "keys" in x and x["keys"] is not None else l["keys"]
    aid = x.get("asset_id") or l["asset_id"]
    if aid != l["asset_id"]:
        _asset(pid, aid)
    core.exec(
        "UPDATE anim_layers SET params_json=?,keys_json=?,asset_id=?,name=?,updated_at=? WHERE id=?",
        (json.dumps(params), json.dumps(keys), aid, x.get("name") or l["name"], core.now(), lid),
    )
    _mark_shot(pid, l["shot_id"])
    return get_layer(pid, lid)


def delete_layer(pid, lid) -> bool:
    l = get_layer(pid, lid)
    core.exec("DELETE FROM anim_layers WHERE id=?", (lid,))
    for i, r in enumerate(core.rows("SELECT id FROM anim_layers WHERE shot_id=? ORDER BY ordinal", (l["shot_id"],)), 1):
        core.exec("UPDATE anim_layers SET ordinal=? WHERE id=?", (i, r["id"]))
    _mark_shot(pid, l["shot_id"])
    return True


def reorder_layers(pid, shot_id, ids) -> list[dict]:
    have = {l["id"] for l in layers(pid, shot_id)}
    if set(ids) != have:
        raise InvalidInput("L'ordine deve contenere tutti i livelli dell'inquadratura")
    for i, lid in enumerate(ids, 1):
        core.exec("UPDATE anim_layers SET ordinal=? WHERE id=?", (i, lid))
    _mark_shot(pid, shot_id)
    return layers(pid, shot_id)


def _mark_shot(pid, shot_id):
    s = video_gen.get_shot(pid, shot_id)
    if s["status"] == "generated" and s["mode"] == "anim":
        core.exec("UPDATE video_shots SET status='stale',updated_at=? WHERE id=?", (core.now(), shot_id))


def default_cutout(pid, cid, prefer=("pose:idle", "view:front", "view:three_quarter")):
    items = sheet(pid, cid)
    for pref in prefer:
        kind, item = pref.split(":")
        for it in sorted(items, key=lambda r: -r["approved"]):
            if it["kind"] == kind and it["item"] == item and it["cutout_asset_id"]:
                return it["cutout_asset_id"]
    raise InvalidInput("Il personaggio non ha ancora un model sheet: disegna almeno la vista frontale")


def auto_layout(pid, shot_id, replace=False) -> list[dict]:
    """Prima composizione: lo sfondo del luogo della scena e i personaggi citati, distribuiti sulla scena."""
    from . import screenplay

    s = video_gen.get_shot(pid, shot_id)
    if layers(pid, shot_id):
        if not replace:
            raise InvalidInput("L'inquadratura ha gia dei livelli")
        core.exec("DELETE FROM anim_layers WHERE shot_id=?", (shot_id,))
    bg = None
    if s.get("screenplay_id"):
        try:
            sc = screenplay.get(pid, s["screenplay_id"])
            bg = next(
                (
                    b
                    for b in backgrounds(pid)
                    if b["asset_id"]
                    and b["location"].lower() == sc["location"].lower()
                    and (not b["time_of_day"] or b["time_of_day"].lower() == sc["time_of_day"].lower())
                ),
                None,
            )
        except NotFound:
            pass
    if not bg:
        bg = next((b for b in backgrounds(pid) if b["asset_id"]), None)
    if bg:
        add_layer(pid, shot_id, {"type": "background", "background_id": bg["id"], "name": bg["name"]})
    text = f"{s['prompt']} {s['description']} {s['dialogue']}".lower()
    chars = [c for c in characters(pid) if c["name"].lower() in text and any(i["cutout_asset_id"] for i in c["sheets"])]
    for i, c in enumerate(chars):
        x = (i + 1) / (len(chars) + 1)
        add_layer(
            pid,
            shot_id,
            {
                "type": "character",
                "character_id": c["id"],
                "name": c["name"],
                "params": {"x": x, "flip": x > 0.5 and len(chars) > 1},
            },
        )
    if not s["mode"] or s["mode"] == "t2v":
        core.exec("UPDATE video_shots SET mode='anim',updated_at=? WHERE id=?", (core.now(), shot_id))
    return layers(pid, shot_id)


# ============================================================================================ lip sync
def _wav(pid, asset_id) -> tuple[Path, float]:
    a = _asset(pid, asset_id)
    if a["type"] != "audio":
        raise InvalidInput("Per il lip sync serve un file audio (una take della voce)")
    d = Path(tempfile.mkdtemp(prefix="lacs_lip_"))
    out = d / "voice.wav"
    providers.ffmpeg().run(
        {
            "capability": "audio.edit",
            "args": [
                "-y",
                "-i",
                str(core.resolve(a["path"])),
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(out),
            ],
        },
        project_id=pid,
    )
    with wave.open(str(out)) as w:
        dur = w.getnframes() / w.getframerate()
    return out, dur


def energy_cues(wav_path: Path, fps=24) -> list[dict]:
    """Lip sync senza riconoscimento fonetico: apertura della bocca dall'energia, forma dal timbro (centroide)."""
    with wave.open(str(wav_path)) as w:
        sr = w.getframerate()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64) / 32768
    hop = int(sr / fps)
    if len(x) < hop:
        return [{"start": 0.0, "end": round(len(x) / sr, 3), "value": "X"}]
    n = len(x) // hop
    frames = x[: n * hop].reshape(n, hop)
    rms = np.sqrt((frames**2).mean(axis=1))
    peak = np.percentile(rms, 95) or 1e-9
    level = rms / peak
    spec = np.abs(np.fft.rfft(frames * np.hanning(hop), axis=1))
    freqs = np.fft.rfftfreq(hop, 1 / sr)
    centroid = (spec * freqs).sum(axis=1) / (spec.sum(axis=1) + 1e-9)
    shapes = []
    for lv, cen in zip(level, centroid):
        if lv < 0.08:
            shapes.append("X")
        elif lv < 0.25:
            shapes.append("A" if cen < 600 else "B")
        elif lv < 0.55:
            shapes.append("F" if cen < 700 else ("C" if cen > 1600 else "E"))
        else:
            shapes.append("D" if cen > 900 else "E")
    # niente sfarfallio: una forma resta almeno 2 fotogrammi
    for i in range(1, len(shapes) - 1):
        if shapes[i] != shapes[i - 1] and shapes[i] != shapes[i + 1]:
            shapes[i] = shapes[i - 1]
    cues, start = [], 0
    for i in range(1, len(shapes) + 1):
        if i == len(shapes) or shapes[i] != shapes[start]:
            cues.append({"start": round(start / fps, 3), "end": round(i / fps, 3), "value": shapes[start]})
            start = i
    return cues


def lipsync(pid, layer_id, audio_asset_id, offset=0.0, engine="auto", dialog: str | None = None) -> dict:
    """Forme di bocca temporizzate per un livello personaggio; l'audio entra nel render dell'inquadratura."""
    l = get_layer(pid, layer_id)
    if l["type"] != "character":
        raise InvalidInput("Il lip sync si applica a un livello personaggio")
    wav_path, dur = _wav(pid, audio_asset_id)
    used = engine
    rb = providers.rhubarb()
    if engine in ("auto", "rhubarb") and rb.health().get("ok"):
        job = {
            "capability": "audio.lipsync",
            "audio": str(wav_path),
            "out": str(wav_path.with_suffix(".json")),
            "recognizer": "phonetic",
        }  # 'phonetic' funziona con qualsiasi lingua, italiano compreso
        if dialog:
            f = wav_path.with_suffix(".txt")
            f.write_text(dialog, encoding="utf-8")
            job["dialog_file"] = str(f)
        cues = rb.run(job, project_id=pid)["cues"]
        used = "rhubarb"
    elif engine == "rhubarb":
        raise InvalidInput(
            "Rhubarb Lip Sync non e installato", hint="Profilo ANIMATION in AGGIORNA, o usa il motore 'energia'"
        )
    else:
        cues = energy_cues(wav_path)
        used = "energy"
    data = {
        "audio_asset_id": audio_asset_id,
        "offset": float(offset),
        "engine": used,
        "duration": round(dur, 3),
        "cues": cues,
        "shapes": sorted({c["value"] for c in cues}),
    }
    core.exec("UPDATE anim_layers SET lipsync_json=?,updated_at=? WHERE id=?", (json.dumps(data), core.now(), layer_id))
    s = video_gen.get_shot(pid, l["shot_id"])
    need = float(offset) + dur + 0.3
    if (s["duration_s"] or 0) < need:  # l'inquadratura dura almeno quanto la battuta
        core.exec("UPDATE video_shots SET duration_s=?,updated_at=? WHERE id=?", (round(need, 2), core.now(), s["id"]))
    _mark_shot(pid, l["shot_id"])
    return get_layer(pid, layer_id)


def clear_lipsync(pid, layer_id) -> dict:
    l = get_layer(pid, layer_id)
    core.exec("UPDATE anim_layers SET lipsync_json='{}',updated_at=? WHERE id=?", (core.now(), layer_id))
    _mark_shot(pid, l["shot_id"])
    return get_layer(pid, layer_id)


# ============================================================================================ keyframe e movimento
def keyframes(pid, shot_id) -> list[dict]:
    video_gen.get_shot(pid, shot_id)
    out = core.rows("SELECT * FROM anim_keyframes WHERE shot_id=? AND project_id=? ORDER BY t", (shot_id, pid))
    for k in out:
        k["meta"] = json.loads(k.pop("meta_json") or "{}")
    return out


def make_keyframe(pid, shot_id, position="start") -> dict:
    """Fotogramma chiave dalla composizione a livelli all'inizio o alla fine dell'inquadratura."""
    from . import anim_render

    if position not in ("start", "end"):
        raise InvalidInput("Posizione: start o end")
    s = video_gen.get_shot(pid, shot_id)
    if not layers(pid, shot_id):
        raise InvalidInput("Componi prima l'inquadratura (sfondo e personaggi)")
    t = 0.0 if position == "start" else max(0.0, float(s["duration_s"] or 3) - 1 / 24)
    img = anim_render.render_still(pid, shot_id, t, (1280, 720))
    st = style(pid)
    adh = anim_art.adherence(img, st["palette"]) if st["palette"] else {"score": None}
    a = assets.ingest(
        pid,
        f"keyframe_{s['ordinal']:03d}_{position}.png",
        anim_art.png_bytes(img),
        "image/png",
        "generated-local",
        {"shot_id": shot_id, "keyframe": position, "palette": adh},
    )
    now = core.now()
    ex = core.one("SELECT id FROM anim_keyframes WHERE shot_id=? AND position=?", (shot_id, position))
    meta = json.dumps({"palette": adh})
    if ex:
        core.exec(
            "UPDATE anim_keyframes SET asset_id=?,t=?,status='generated',meta_json=?,updated_at=? WHERE id=?",
            (a["id"], t, meta, now, ex["id"]),
        )
        kid = ex["id"]
    else:
        kid = core.uid()
        core.exec(
            "INSERT INTO anim_keyframes(id,project_id,shot_id,position,t,asset_id,status,meta_json,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (kid, pid, shot_id, position, t, a["id"], "generated", meta, now, now),
        )
    if position == "start":
        core.exec("UPDATE video_shots SET keyframe_asset_id=?,updated_at=? WHERE id=?", (a["id"], now, shot_id))
    dependencies.link(pid, "video_shot", shot_id, "anim_keyframe", kid)
    return {**core.one("SELECT * FROM anim_keyframes WHERE id=?", (kid,)), "asset": a}


def inbetween(pid, shot_id, timeout=3600) -> dict:
    """Movimento generato tra il keyframe iniziale e quello finale (Wan 2.1 VACE), con il riferimento del personaggio."""
    s = video_gen.get_shot(pid, shot_id)
    ks = {k["position"]: k for k in keyframes(pid, shot_id)}
    if "start" not in ks or "end" not in ks:
        raise InvalidInput("Per l'in-betweening servono il keyframe iniziale e quello finale")
    fps, cap = 16, 81
    frames = max(17, min(cap, int(round(float(s["duration_s"] or 3) * fps / 4)) * 4 + 1))
    st, seed = _style_bits(pid)
    ref = None
    for l in layers(pid, shot_id):
        if l["type"] == "character" and l.get("character_id"):
            ref = _reference_for(pid, l["character_id"]) or l["asset_id"]
            break
    ref = ref or ks["start"]["asset_id"]
    values = {
        "prompt": ", ".join(
            x
            for x in [
                s["prompt"],
                s["description"],
                st["style_prompt"],
                "smooth 2D animation, consistent character design, stable background",
            ]
            if x
        ),
        "negative_prompt": ", ".join(x for x in [video_gen.NEGATIVE, st["negative_prompt"], "morphing, flicker"] if x),
        "seed": s["seed"] or seed,
        "length": frames,
        "fps": fps,
        "gray_frames": frames - 2,
        "mask_frames": frames - 2,
        "start_image": video_gen._upload_asset(ks["start"]["asset_id"]),
        "end_image": video_gen._upload_asset(ks["end"]["asset_id"]),
        "reference_image": video_gen._upload_asset(ref),
    }
    wf = workflow_library.default_for("anim_inbetween", pid)
    core.exec(
        "UPDATE video_shots SET status='running',error=NULL,mode='inbetween',frames=?,fps=?,updated_at=? WHERE id=?",
        (frames, fps, core.now(), shot_id),
    )
    try:
        r = workflow_library.run(
            pid,
            wf,
            values,
            timeout=timeout,
            asset_name=f"shot_{s['ordinal']:03d}_inbetween",
            extra_meta={"shot_id": shot_id, "mode": "inbetween"},
        )
    except Exception as e:
        core.exec(
            "UPDATE video_shots SET status='failed',error=?,updated_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), shot_id),
        )
        raise
    a = r["assets"][0]
    core.exec(
        "UPDATE video_shots SET asset_id=?,seed=?,status='generated',width=832,height=480,updated_at=? WHERE id=?",
        (a["id"], r["seed"], core.now(), shot_id),
    )
    try:
        from . import proxies

        proxies.ensure(pid, a["id"])
    except Exception:  # noqa: BLE001
        pass
    return video_gen.get_shot(pid, shot_id)


# ============================================================================================ animatic
def animatic(pid, fps=12, size=(1280, 720), with_audio=True) -> dict:
    """Animatic: per ogni inquadratura il keyframe (o la composizione, o lo storyboard) per la sua durata, con numero
    di inquadratura, timecode e battuta; le voci del lip sync al loro posto."""
    from PIL import ImageDraw, ImageFont

    from . import anim_render

    shots = video_gen.shots(pid)
    if not shots:
        raise InvalidInput("La shot list e vuota: pianifica le inquadrature nel Film Studio")
    W, H = size
    try:
        font = ImageFont.truetype(str(typeset.FONTS / "Montserrat_600SemiBold.ttf"), max(14, H // 36))
        small = ImageFont.truetype(str(typeset.FONTS / "Montserrat_400Regular.ttf"), max(12, H // 44))
    except OSError:
        font = small = ImageFont.load_default()
    tmp = Path(tempfile.mkdtemp(prefix="lacs_animatic_"))
    frame_no, audio, t0, sources = 0, [], 0.0, {}
    for s in shots:
        dur = max(0.5, float(s["duration_s"] or 3))
        ks = {k["position"]: k for k in keyframes(pid, s["id"])}
        base, src = None, "card"
        if "start" in ks and ks["start"]["asset_id"]:
            base, src = _image(pid, ks["start"]["asset_id"]), "keyframe"
        elif layers(pid, s["id"]):
            base, src = anim_render.render_still(pid, s["id"], 0.0, size), "composizione"
        elif s["storyboard_asset_id"]:
            base, src = _image(pid, s["storyboard_asset_id"]), "storyboard"
        sources[src] = sources.get(src, 0) + 1
        card = Image.new("RGB", size, (24, 26, 32))
        if base is not None:
            b = base.convert("RGB")
            sc = min(W / b.width, H / b.height)
            b = b.resize((max(1, int(b.width * sc)), max(1, int(b.height * sc))))
            card.paste(b, ((W - b.width) // 2, (H - b.height) // 2))
        else:
            d = ImageDraw.Draw(card)
            for i, line in enumerate(_wrap(s["description"] or s["prompt"], 60)[:6]):
                d.text((W * 0.1, H * 0.35 + i * font.size * 1.4), line, fill="#dddddd", font=font)
        d = ImageDraw.Draw(card)
        if s["dialogue"]:
            lines = _wrap(s["dialogue"], 70)[:2]
            bh = len(lines) * small.size * 1.5 + 16
            d.rectangle((0, H - bh - 10, W, H - 10), fill=(0, 0, 0))
            for i, line in enumerate(lines):
                d.text((W / 2, H - bh - 2 + i * small.size * 1.5), line, fill="white", font=small, anchor="ma")
        d.rectangle((0, 0, W, font.size + 16), fill=(0, 0, 0))
        d.text((12, 8), f"SH {s['ordinal']:03d}  ·  {s['shot_size']}  ·  {dur:.1f}s", fill="white", font=font)
        n = int(round(dur * fps))
        for i in range(n):
            f = card.copy()
            tc = (frame_no + i) / fps
            ImageDraw.Draw(f).text((W - 12, 8), _tc(tc, fps), fill="#ffd400", font=font, anchor="ra")
            f.save(tmp / f"f{frame_no + i:06d}.jpg", quality=88)
        if with_audio:
            for l in layers(pid, s["id"]):
                ls = l["lipsync"]
                if ls.get("audio_asset_id"):
                    audio.append(
                        (core.resolve(_asset(pid, ls["audio_asset_id"])["path"]), t0 + float(ls.get("offset", 0)))
                    )
        frame_no += n
        t0 += n / fps
    p = core.project(pid)
    out = exporters._out(pid) / f"{exporters.safe(p['title'])}_animatic.mp4"
    args = ["-y", "-framerate", str(fps), "-i", str(tmp / "f%06d.jpg")]
    for f, _ in audio:
        args += ["-i", str(f)]
    if audio:
        parts = [f"[{i + 1}:a]adelay={int(at * 1000)}:all=1[a{i}]" for i, (_, at) in enumerate(audio)]
        mix = "".join(f"[a{i}]" for i in range(len(audio)))
        parts.append(f"{mix}amix=inputs={len(audio)}:normalize=0,apad[aout]")
        args += [
            "-filter_complex",
            ";".join(parts),
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-shortest",
        ]
    args += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(fps),
        "-movflags",
        "+faststart",
        str(out),
    ]
    providers.ffmpeg().run({"capability": "video.render", "args": args}, project_id=pid)
    for f in tmp.glob("*.jpg"):
        f.unlink()
    return exporters.register(
        pid,
        "animatic",
        "Animatic",
        out,
        {"shots": len(shots), "duration_s": round(t0, 2), "fps": fps, "sources": sources, "voices": len(audio)},
    )


def _tc(sec, fps):
    fr = int(round(sec * fps))
    s, f = divmod(fr, fps)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}:{f:02d}"


# ============================================================================================ quadro d'insieme
def overview(pid) -> dict:
    chars = characters(pid)
    shots = video_gen.shots(pid)
    bgs = backgrounds(pid)
    st = style(pid)
    with_layers = {
        r["shot_id"] for r in core.rows("SELECT DISTINCT shot_id FROM anim_layers WHERE project_id=?", (pid,))
    }
    lips = core.one("SELECT COUNT(*) n FROM anim_layers WHERE project_id=? AND lipsync_json LIKE '%cues%'", (pid,))["n"]
    return {
        "style_locked": bool(st["style_locked"]),
        "palette_locked": bool(st["palette_locked"]),
        "characters": len(chars),
        "characters_with_front": sum(1 for c in chars if c["front_approved"]),
        "sheet_items": sum(len(c["sheets"]) for c in chars),
        "backgrounds": len(bgs),
        "backgrounds_approved": sum(1 for b in bgs if b["approved"]),
        "shots": len(shots),
        "shots_composed": sum(1 for s in shots if s["id"] in with_layers),
        "shots_rendered": sum(1 for s in shots if s["status"] == "generated"),
        "lipsync_layers": lips,
        "animatic": bool(core.one("SELECT id FROM deliverables WHERE project_id=? AND type='animatic'", (pid,))),
    }
