"""Tavole del fumetto: pianificazione e composizione professionale.

compose() rende la tavola alla risoluzione di stampa con abbondanza (bleed), vignette poligonali con bordo,
splash a vivo, doppie pagine, lettering vettoriale-raster ad alta risoluzione e numero di pagina.
Due uscite: 'print' (con abbondanza, dpi di stampa) e 'screen' (rifilata, per CBZ ed ebook).
"""

from __future__ import annotations

import json

from PIL import Image, ImageDraw, ImageOps

from . import comic_staging, comic_layout, core, lettering

SCREEN_DPI = 200


def pages_for(project) -> int:
    """Numero di tavole dalla lunghezza indicata ('24 tavole', '12 pagine'); 8 se non indicata."""
    import re

    m = re.search(r"(\d+)\s*(tavol|pagin)", (project.get("target_length") or "").lower())
    return max(4, min(48, int(m.group(1)))) if m else 8


def plan(pid, page_count=8, panels_per_page=4, presets: list[str] | None = None):
    """Tavole e vignette vuote. presets: un layout per tavola (regia di tavola, comic_pro.plan_presets)."""
    preset = {
        1: "splash",
        2: "inset",
        3: "hero_top",
        4: "grid_2x2",
        5: "manga_5",
        6: "grid_3x2",
        7: "three_tier",
        9: "grid_3x3",
    }.get(panels_per_page, "grid_2x2")
    m = comic_layout.meta(pid)
    W, H = comic_layout.page_size(pid)
    for p in range(1, page_count + 1):
        if presets:
            preset = presets[(p - 1) % len(presets)]
        geo = comic_layout.compute(preset, W, H, gutter=m["gutter_mm"], rtl=m["reading_direction"] == "rtl")
        t = core.now()
        layout = {
            "preset": preset,
            "units": "norm",
            "margin_mm": comic_layout.DEFAULT_MARGIN_MM,
            "panels": geo,
            "elements_units": "norm",
        }
        core.exec(
            "INSERT OR IGNORE INTO comic_pages VALUES(?,?,?,?,?,?,?,?)",
            (core.uid(), pid, p, "draft", json.dumps(layout), None, t, t),
        )
        row = core.one("SELECT * FROM comic_pages WHERE project_id=? AND page_no=?", (pid, p))
        for x in range(1, len(geo) + 1):
            core.exec(
                "INSERT OR IGNORE INTO comic_panels VALUES(?,?,?,?,?,?,?,?,?,?)",
                (core.uid(), row["id"], x, f"Tavola {p}, vignetta {x}", "", "[]", None, "draft", t, t),
            )
    return pages(pid)


def pages(pid):
    out = []
    for p in core.rows("SELECT * FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,)):
        p["panels"] = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (p["id"],))
        for x in p["panels"]:
            x["staging"] = comic_staging.get(x["id"])
        out.append(p)
    return out


def _panel_art(pid, page, panel_no, panel):
    asset_id = panel["asset_id"] if panel else None
    if not asset_id and panel_no == 1:
        lay = json.loads(page["layout_json"] or "{}")
        if lay.get("spread") == "right":  # doppia pagina: usa l'illustrazione della pagina sinistra
            prev = core.one(
                "SELECT p.asset_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id "
                "WHERE g.project_id=? AND g.page_no=? AND p.panel_no=1",
                (pid, page["page_no"] - 1),
            )
            asset_id = prev["asset_id"] if prev else None
    if not asset_id:
        return None
    a = core.one("SELECT * FROM assets WHERE id=?", (asset_id,))
    if not a:
        return None
    try:
        return ImageOps.exif_transpose(Image.open(core.resolve(a["path"]))).convert("RGB")
    except Exception:  # noqa: BLE001 - file danneggiato: la vignetta resta vuota e il QA lo segnala
        return None


def compose(pid, page_id, mode="print", dpi=None):
    """Rende la tavola. Restituisce il percorso del file; il report e in compose_report()."""
    return compose_report(pid, page_id, mode, dpi)["path"]


def compose_report(pid, page_id, mode="print", dpi=None, preview=False):
    page = core.one("SELECT * FROM comic_pages WHERE id=? AND project_id=?", (page_id, pid))
    if not page:
        from .errors import NotFound

        raise NotFound("Tavola non trovata")
    m = comic_layout.meta(pid)
    layout = comic_layout.page_layout(pid, page)
    Wmm, Hmm = comic_layout.page_size(pid)
    dpi = int(dpi or (m["dpi"] if mode == "print" else SCREEN_DPI))
    px = lambda mm: mm * dpi / 25.4  # noqa: E731
    bleed = m["bleed_mm"] if mode == "print" else 0.0
    W, H = round(px(Wmm)), round(px(Hmm))
    ox, oy = round(px(bleed)), round(px(bleed))
    canvas = Image.new("RGB", (W + 2 * ox, H + 2 * oy), "white")
    d = ImageDraw.Draw(canvas)
    panels = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,))
    border = max(1, round(px(m["border_mm"])))
    spread = layout.get("spread")
    report = {
        "page_no": page["page_no"],
        "dpi": dpi,
        "mode": mode,
        "size_px": list(canvas.size),
        "panels": [],
        "elements": [],
    }
    for i, geo in enumerate(layout["panels"]):
        panel = panels[i] if i < len(panels) else None
        pts = []
        for x, y in geo["poly"]:
            X, Y = ox + x * W, oy + y * H
            if geo.get("bleed"):  # i bordi sul rifilo si estendono fino all'abbondanza
                X = 0 if x <= 0.0001 else canvas.width if x >= 0.9999 else X
                Y = 0 if y <= 0.0001 else canvas.height if y >= 0.9999 else Y
            pts.append((X, Y))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        bx0, by0, bx1, by1 = int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1
        bw, bh = bx1 - bx0, by1 - by0
        art = _panel_art(pid, page, i + 1, panel)
        info = {
            "panel_no": i + 1,
            "panel_id": panel["id"] if panel else None,
            "box_px": [bx0, by0, bw, bh],
            "has_art": art is not None,
        }
        if art is not None:
            if spread in ("left", "right") and i == 0 and geo.get("bleed"):
                full = ImageOps.fit(art, (bw * 2, bh), Image.LANCZOS)
                fitted = full.crop((0, 0, bw, bh)) if spread == "left" else full.crop((bw, 0, bw * 2, bh))
            else:
                fitted = ImageOps.fit(art, (bw, bh), Image.LANCZOS)
            scale = max(bw / art.width, bh / art.height)
            info["upscale"] = round(scale, 3)
            info["crop_loss"] = round(1 - (bw * bh) / (art.width * scale * art.height * scale), 3)
            mask = Image.new("L", (bw, bh), 0)
            ImageDraw.Draw(mask).polygon([(x - bx0, y - by0) for x, y in pts], fill=255)
            canvas.paste(fitted, (bx0, by0), mask)
        else:
            d.polygon(pts, fill="#E6E9EE")
            label = f"Vignetta {i + 1}: immagine da generare"
            d.text((bx0 + bw * 0.06, by0 + bh * 0.06), label, fill="#6B7280", font=lettering.font("Montserrat", px(3)))
        if not geo.get("bleed") or geo.get("inset"):
            d.line(pts + [pts[0]], fill="black", width=border, joint="curve")
        report["panels"].append(info)
    # lettering
    family = m["lettering_font"] if m["lettering_font"] in lettering.FONT_FILES else "ComicNeue"
    safe = (ox + px(m["safe_mm"]), oy + px(m["safe_mm"]), ox + W - px(m["safe_mm"]), oy + H - px(m["safe_mm"]))
    for e in core.rows("SELECT * FROM board_elements WHERE page_id=? ORDER BY z_index", (page_id,)):
        if e["element_type"] == "image":
            continue
        x, y, w, h = lettering.element_norm(e, layout)
        st = json.loads(e["style_json"] or "{}")
        if st.get("tail"):
            tx, ty = st["tail"]
            if layout.get("elements_units") == "px800":
                tx, ty = tx / 800, ty / 1100
            st["tail_px"] = (ox + tx * W, oy + ty * H)
        el_px = (ox + x * W, oy + y * H, w * W, h * H)
        r = lettering.draw_balloon(
            canvas, el_px, e["element_type"], e["content"], st, dpi, family, bool(m["uppercase"])
        )
        outside = (
            el_px[0] < safe[0] - 1
            or el_px[1] < safe[1] - 1
            or el_px[0] + el_px[2] > safe[2] + 1
            or el_px[1] + el_px[3] > safe[3] + 1
        )
        report["elements"].append(
            {
                "id": e["id"],
                "type": e["element_type"],
                **r,
                "outside_safe": bool(outside and e["element_type"] != "sfx"),
                "box_norm": [x, y, w, h],
            }
        )
    if m["page_numbers"] and not any(g.get("bleed") and not g.get("inset") for g in layout["panels"]):
        n = str(page["page_no"])
        f = lettering.font("Montserrat", px(2.6))
        tw = d.textlength(n, font=f)
        right_page = page["page_no"] % 2 == 1
        if m["reading_direction"] == "rtl":
            right_page = not right_page
        nx = ox + W - px(m["safe_mm"]) - tw if right_page else ox + px(m["safe_mm"])
        d.text((nx, oy + H - px(m["safe_mm"]) + px(1)), n, fill="#333333", font=f)
    out = core.EX / pid
    out.mkdir(parents=True, exist_ok=True)
    name = (
        f"comic_page_{page['page_no']:03}"
        + ("" if mode == "print" else "_screen")
        + ("_preview" if preview else "")
        + ".jpg"
    )
    f = out / name
    if m["color_mode"] == "grayscale":
        canvas = canvas.convert("L")
    # 1.43: scrittura atomica: un export lanciato mentre ne gira un altro (pulsante + pipeline) leggeva la tavola a
    # meta ("image file is truncated") e falliva
    part = f.with_name(f".{core.uid()}.{f.name}")
    canvas.save(part, "JPEG", quality=95 if mode == "print" else 90, dpi=(dpi, dpi))
    core.replace_file(part, f)
    if preview:  # filigrana solo sulle anteprime, non sulle uscite finali
        from . import watermarks

        wm = watermarks.active(pid, "preview")
        if wm:
            watermarks.apply(f, wm)
    report["path"] = f
    return report
