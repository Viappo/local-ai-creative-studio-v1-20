"""Storyboard (sez. 18): un fotogramma per inquadratura e il foglio storyboard in PDF.

I fotogrammi si generano con SDXL (lo stesso workflow delle vignette, in 16:9) applicando l'identita visiva dei
personaggi (IP-Adapter se configurato); il fotogramma puo diventare il primo frame dell'image-to-video.
"""

from __future__ import annotations

import json

from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from . import core, dependencies, exporters, settings, typeset, video_gen, visual_comics, workflow_library
from .errors import InvalidInput
from .providers import set_path

ASPECTS = {"16:9": (1344, 768), "9:16": (768, 1344), "2.39:1": (1536, 640), "1:1": (1024, 1024), "4:3": (1152, 896)}


def img2img_graph(graph: dict, image_name: str, denoise: float) -> dict | None:
    """Trasforma un workflow txt2img (EmptyLatentImage -> KSampler) in img2img: parte dall'immagine data
    (LoadImage -> VAEEncode) con la forza di modifica 'denoise'. None se il grafo non ha questa forma."""
    import copy

    g = copy.deepcopy(graph)
    vae = next((v["inputs"].get("vae") for v in g.values() if v.get("class_type") == "VAEDecode"), None)
    for v in g.values():
        if v.get("class_type") not in ("KSampler", "KSamplerAdvanced"):
            continue
        li = v["inputs"].get("latent_image")
        if not (isinstance(li, list) and g.get(str(li[0]), {}).get("class_type") == "EmptyLatentImage") or not vae:
            continue
        g["9101"] = {"class_type": "LoadImage", "inputs": {"image": image_name}}
        g["9102"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["9101", 0], "vae": vae}}
        v["inputs"]["latent_image"] = ["9102", 0]
        v["inputs"]["denoise"] = float(denoise)
        return g
    return None


def generate_frame(
    pid, shot_id, aspect="16:9", timeout=900, values=None, style_hint="", init_asset_id=None, denoise=0.45,
    action="", save=True,
) -> dict:
    """Fotogramma dell'inquadratura. Con init_asset_id e un fotogramma chiave successivo: stessa scena e stessi
    personaggi (img2img dal primo fotogramma) in un momento piu avanti dell'azione."""
    s = video_gen.get_shot(pid, shot_id)
    if aspect not in ASPECTS:
        raise InvalidInput("Formato: " + ", ".join(ASPECTS))
    p = core.project(pid)
    wf = workflow_library.default_for("comic_panel", pid)
    chars = visual_comics._mentioned(
        f"{s['prompt']} {s['description']} {s['dialogue']}",
        core.rows("SELECT * FROM story_characters WHERE project_id=?", (pid,)),
    )
    looks = []
    for c in chars:
        vi = json.loads(c.get("visual_identity_json") or "{}")
        looks.append(f"{c['name']}: {vi.get('prompt') or vi.get('appearance') or c['description']}")
    from . import comic_pro

    # 1.42: prima il prompt cominciava con "storyboard frame" e il modello disegnava bozzetti da storyboard; ora lo
    # stile del film o dell'animazione e bloccato (uguale in tutte le inquadrature) e viene per primo
    style_pos, style_neg = comic_pro.style_lock(p)
    prompt = ", ".join(
        x
        for x in [
            style_pos,
            video_gen.grammar(s),
            s["prompt"],
            action,
            *looks,
            style_hint if style_hint and style_hint not in style_pos else "",
            "professional cinematography, high detail",
        ]
        if x
    )
    negative = ", ".join([visual_comics.NEGATIVE, style_neg, "comic panel, speech bubble, split screen"])
    graph = json.loads(wf["workflow_json"])
    bindings = json.loads(wf["bindings_json"] or "{}")
    applied = visual_comics.apply_identity_controls(pid, graph, bindings)
    if "reference_image" in bindings:
        ref = video_gen._character_reference(pid, s)
        if ref:
            set_path(graph, bindings["reference_image"], video_gen._upload_asset(ref))
    w, h = ASPECTS[aspect]
    vals = {"prompt": prompt, "negative_prompt": negative, "width": w, "height": h, **(values or {})}
    if init_asset_id:
        g2 = img2img_graph(graph, video_gen._upload_asset(init_asset_id), denoise)
        if g2 is None:
            raise InvalidInput("Il workflow delle immagini non permette fotogrammi chiave (img2img)")
        graph = g2
        if vals.get("steps"):  # con denoise < 1 ComfyUI esegue solo la parte finale dei passi
            vals["steps"] = max(vals["steps"], 12)
        vals["denoise"] = denoise  # per i modelli Turbo (workflow_library.run): passi in piu in img2img
    r = workflow_library.run(
        pid,
        {**wf, "workflow_json": json.dumps(graph)},
        vals,
        timeout=timeout,
        asset_name=f"storyboard_{s['ordinal']:03d}" + ("_chiave" if init_asset_id else ""),
        extra_meta={"shot_id": shot_id, "storyboard": True, "identity_controls": applied,
                    **({"keyframe_of": init_asset_id, "denoise": denoise} if init_asset_id else {})},
    )
    a = r["assets"][0]
    if not save:
        return {"shot": s, "asset": a}
    core.exec("UPDATE video_shots SET storyboard_asset_id=?,updated_at=? WHERE id=?", (a["id"], core.now(), shot_id))
    for c in chars:
        dependencies.link(pid, "character", c["id"], "storyboard_frame", shot_id, aspect="visual")
    dependencies.refreshed(pid, "storyboard_frame", shot_id)
    return {"shot": video_gen.get_shot(pid, shot_id), "asset": a}


def generate_all(pid, only_missing=True, aspect="16:9") -> dict:
    done, errors = 0, []
    for s in video_gen.shots(pid):
        if only_missing and s["storyboard_asset_id"]:
            continue
        try:
            generate_frame(pid, s["id"], aspect)
            done += 1
        except Exception as e:  # noqa: BLE001
            errors.append({"shot": s["ordinal"], "error": getattr(e, "message", str(e))})
            if getattr(e, "status", 0) in (501, 503):
                break
    return {"generated": done, "errors": errors}


def _fit(img: Image.Image, w, h):
    r = min(w / img.width, h / img.height)
    return img.width * r, img.height * r


def export_pdf(pid, per_row=3, rows=2) -> dict:
    """Foglio storyboard A4 orizzontale: 3x2 riquadri con numero, scena, taglio/movimento, durata, azione e battuta."""
    from . import screenplay

    p = core.require_project(pid)
    sh = video_gen.shots(pid)
    if not sh:
        raise InvalidInput("Nessuna inquadratura: pianifica prima lo shot list")
    typeset.register_fonts()
    heads = {s["id"]: (s["ordinal"], s["heading"]) for s in screenplay.scenes(pid)}
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"{exporters.safe(p['title'])}_storyboard.pdf"
    W, H = landscape(A4)
    c = rl_canvas.Canvas(str(f), pagesize=(W, H), initialFontName="Montserrat")
    c.setTitle(p["title"] + " - storyboard")
    margin, gap = 12 * mm, 6 * mm
    cw = (W - 2 * margin - (per_row - 1) * gap) / per_row
    ih = cw * 9 / 16
    ch = (H - 2 * margin - 12 * mm - (rows - 1) * gap) / rows
    per_page = per_row * rows
    pages = (len(sh) + per_page - 1) // per_page
    total = 0.0
    for pi in range(pages):
        c.setFont("Montserrat-Bold", 13)
        c.drawString(margin, H - margin - 4 * mm, p["title"])
        c.setFont("Montserrat", 9)
        c.drawRightString(W - margin, H - margin - 4 * mm, f"Storyboard - pagina {pi + 1}/{pages}")
        for k, s in enumerate(sh[pi * per_page : (pi + 1) * per_page]):
            col, row = k % per_row, k // per_row
            x = margin + col * (cw + gap)
            y = H - margin - 12 * mm - row * (ch + gap)
            # riquadro immagine
            c.setStrokeColor(HexColor("#222222"))
            c.setLineWidth(0.8)
            c.rect(x, y - ih, cw, ih)
            if s["storyboard_asset_id"]:
                a = core.one("SELECT path FROM assets WHERE id=?", (s["storyboard_asset_id"],))
                try:
                    img = Image.open(core.resolve(a["path"])).convert("RGB")
                    iw, ihh = _fit(img, cw, ih)
                    c.drawImage(ImageReader(img), x + (cw - iw) / 2, y - ih + (ih - ihh) / 2, iw, ihh)
                except Exception:  # noqa: BLE001
                    pass
            else:
                c.setFillColor(HexColor("#999999"))
                c.drawCentredString(x + cw / 2, y - ih / 2, "fotogramma da generare")
            c.setFillColor(HexColor("#000000"))
            sc = heads.get(s["screenplay_id"])
            ty = y - ih - 4.5 * mm
            c.setFont("Montserrat-Bold", 9)
            c.drawString(x, ty, f"{s['ordinal']}" + (f"  ·  Sc. {sc[0]}" if sc else ""))
            c.setFont("Montserrat", 8)
            c.drawRightString(x + cw, ty, f"{s['duration_s']:.1f} s")
            ty -= 4 * mm
            meta = " · ".join(
                [
                    video_gen.SIZES.get(s["shot_size"], ("",))[0],
                    video_gen.ANGLES.get(s["angle"], ("",))[0],
                    video_gen.MOVES.get(s["movement"], ("",))[0],
                    s["lens"],
                ]
            )
            c.drawString(x, ty, meta[:80])
            ty -= 4 * mm
            from reportlab.lib.utils import simpleSplit

            for ln in simpleSplit(s["description"] or s["prompt"], "Montserrat", 8, cw)[:3]:
                c.drawString(x, ty, ln)
                ty -= 3.6 * mm
            if s["dialogue"]:
                c.setFont("Garamond-Italic", 9)
                for ln in simpleSplit("«" + s["dialogue"] + "»", "Garamond-Italic", 9, cw)[:2]:
                    c.drawString(x, ty, ln)
                    ty -= 3.6 * mm
                c.setFont("Montserrat", 8)
            if s["transition"] != "cut":
                c.setFont("Montserrat-SemiBold", 7)
                c.drawRightString(x + cw, ty, video_gen.TRANSITIONS[s["transition"]].upper())
                c.setFont("Montserrat", 8)
            total += s["duration_s"] or 0
        c.showPage()
    c.save()
    return exporters.register(
        pid, "storyboard_pdf", "Storyboard PDF", f, {"shots": len(sh), "pages": pages, "duration_s": round(total, 1)}
    )
