"""Lettering professionale (sez. 14): balloon con coda, pensiero, urlo, sussurro, didascalie, narrazione, SFX.

- coordinate normalizzate rispetto al formato rifilato, rese alla risoluzione di stampa (dpi)
- corpo del testo in punti tipografici: adattamento automatico tra minimo e massimo
- interlinea (leading) e spaziatura (tracking) configurabili, maiuscolo da fumetto opzionale
- rilevamento overflow: se il testo non entra nemmeno al corpo minimo viene segnalato (QA)
- font OFL inclusi: Comic Neue (dialoghi), Bangers (SFX)
"""

from __future__ import annotations

import json
import math

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import core

FONTS = core.ROOT / "assets" / "fonts"
FONT_FILES = {
    "ComicNeue": ("ComicNeue_400Regular.ttf", "ComicNeue_700Bold.ttf", "ComicNeue_400Regular_Italic.ttf"),
    "Bangers": ("Bangers_400Regular.ttf", "Bangers_400Regular.ttf", "Bangers_400Regular.ttf"),
    "Montserrat": ("Montserrat_400Regular.ttf", "Montserrat_700Bold.ttf", "Montserrat_400Regular.ttf"),
    "Garamond": ("EBGaramond_400Regular.ttf", "EBGaramond_700Bold.ttf", "EBGaramond_400Regular_Italic.ttf"),
}
DEFAULTS = {
    "speech": {
        "font_min": 7.0,
        "font_max": 10.5,
        "bold": True,
        "stroke_pt": 0.9,
        "fill": "#FFFFFF",
        "stroke": "#000000",
        "text": "#111111",
        "align": "center",
    },
    "thought": {
        "font_min": 7.0,
        "font_max": 10.0,
        "bold": True,
        "stroke_pt": 0.9,
        "fill": "#FFFFFF",
        "stroke": "#000000",
        "text": "#111111",
        "align": "center",
    },
    "caption": {
        "font_min": 6.5,
        "font_max": 9.0,
        "bold": True,
        "stroke_pt": 0.9,
        "fill": "#FCE9A8",
        "stroke": "#000000",
        "text": "#111111",
        "align": "left",
    },
    "narration": {
        "font_min": 6.0,
        "font_max": 8.5,
        "fill": "#E8EEF6",
        "stroke": "#000000",
        "text": "#111111",
        "align": "left",
        "italic": True,
    },
    "sfx": {
        "font_min": 10,
        "font_max": 60,
        "fill": "#F7C531",
        "stroke": "#1A1A1A",
        "text": "#F7C531",
        "align": "center",
    },
}
_cache: dict = {}


def font(family, size_px, bold=False, italic=False):
    files = FONT_FILES.get(family, FONT_FILES["ComicNeue"])
    f = files[1] if bold else files[2] if italic else files[0]
    key = (f, int(size_px))
    if key not in _cache:
        _cache[key] = ImageFont.truetype(str(FONTS / f), max(4, int(size_px)))
    return _cache[key]


def _measure(text, fnt, tracking_px):
    return ImageDraw.Draw(Image.new("L", (1, 1))).textlength(text, font=fnt) + tracking_px * max(0, len(text) - 1)


def wrap(text, fnt, max_w, tracking_px=0):
    lines = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            cand = (cur + " " + word).strip()
            if _measure(cand, fnt, tracking_px) <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def fit(
    text,
    box_w,
    box_h,
    family,
    dpi,
    font_min,
    font_max,
    leading=1.15,
    tracking=0.0,
    bold=False,
    italic=False,
    shape="rect",
):
    """Corpo massimo (in punti) a cui il testo entra nel box; con ellisse/nuvola si usa il rettangolo inscritto."""
    k = {"ellipse": 0.74, "cloud": 0.64, "burst": 0.62, "rect": 0.88}.get(shape, 0.88)
    iw, ih = box_w * k, box_h * k
    pt = font_max
    while pt >= font_min - 1e-6:
        px = pt * dpi / 72
        fnt = font(family, px, bold, italic)
        tr = tracking * px
        lines = wrap(text, fnt, iw, tr)
        lh = px * leading
        widest = max((_measure(l, fnt, tr) for l in lines), default=0)
        if widest <= iw and lh * len(lines) <= ih:
            return {"pt": round(pt, 2), "lines": lines, "font": fnt, "line_h": lh, "tracking_px": tr, "overflow": False}
        pt -= 0.25
    px = font_min * dpi / 72
    fnt = font(family, px, bold, italic)
    lines = wrap(text, fnt, iw, tracking * px)
    return {
        "pt": font_min,
        "lines": lines,
        "font": fnt,
        "line_h": px * leading,
        "tracking_px": tracking * px,
        "overflow": True,
    }


def _draw_text(d, f, cx, cy, box_w, color, align="center", stroke=None, stroke_w=0):
    total = f["line_h"] * len(f["lines"])
    y = cy - total / 2
    for line in f["lines"]:
        w = _measure(line, f["font"], f["tracking_px"])
        x = cx - w / 2 if align == "center" else cx - box_w / 2
        if f["tracking_px"]:
            for ch in line:
                d.text((x, y), ch, font=f["font"], fill=color, stroke_width=stroke_w, stroke_fill=stroke)
                x += d.textlength(ch, font=f["font"]) + f["tracking_px"]
        else:
            d.text((x, y), line, font=f["font"], fill=color, stroke_width=stroke_w, stroke_fill=stroke)
        y += f["line_h"]


# --------------------------------------------------------------------------- forme
def _ellipse_pts(cx, cy, rx, ry, n=96):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _burst_pts(cx, cy, rx, ry, spikes=22):
    pts = []
    for i in range(spikes * 2):
        a = math.pi * i / spikes
        r = 1.0 if i % 2 == 0 else 0.8
        pts.append((cx + rx * 1.08 * r * math.cos(a), cy + ry * 1.1 * r * math.sin(a)))
    return pts


def _tail_poly(cx, cy, rx, ry, tx, ty, width=0.3):
    """Coda affusolata e leggermente curva (come la disegna un letterista), dalla base dentro l'ellisse alla punta."""
    ang = math.atan2(ty - cy, tx - cx)
    p1 = (cx + rx * 0.8 * math.cos(ang - width), cy + ry * 0.8 * math.sin(ang - width))
    p2 = (cx + rx * 0.8 * math.cos(ang + width), cy + ry * 0.8 * math.sin(ang + width))
    L = math.hypot(tx - cx, ty - cy)
    bend = 0.12 * L
    nx, ny = -math.sin(ang), math.cos(ang)
    side = 1 if math.cos(ang) >= 0 else -1  # la curva si apre verso l'esterno del balloon

    def bez(a, b):
        mx = (a[0] + b[0]) / 2 + nx * bend * side
        my = (a[1] + b[1]) / 2 + ny * bend * side
        return [((1 - t) ** 2 * a[0] + 2 * (1 - t) * t * mx + t * t * b[0],
                 (1 - t) ** 2 * a[1] + 2 * (1 - t) * t * my + t * t * b[1]) for t in (k / 12 for k in range(13))]

    return bez(p1, (tx, ty)) + bez((tx, ty), p2)[1:]


def _shape_mask(size, kind, box, tail, variant):
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    x0, y0, x1, y1 = box
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    if kind in ("caption", "narration"):
        d.rectangle(box, fill=255)
        return m
    if kind == "thought":
        d.ellipse((x0 + rx * 0.08, y0 + ry * 0.1, x1 - rx * 0.08, y1 - ry * 0.1), fill=255)
        for px, py in _ellipse_pts(cx, cy, rx * 0.86, ry * 0.82, 14):
            r = min(rx, ry) * 0.3
            d.ellipse((px - r, py - r, px + r, py + r), fill=255)
        if tail:
            tx, ty = tail
            for k, s in ((0.45, 0.13), (0.7, 0.085), (0.9, 0.05)):
                bx, by = cx + (tx - cx) * k, cy + (ty - cy) * k
                r = min(rx, ry) * s * 1.6
                d.ellipse((bx - r, by - r, bx + r, by + r), fill=255)
        return m
    if variant == "shout":
        d.polygon(_burst_pts(cx, cy, rx, ry), fill=255)
    else:
        d.ellipse(box, fill=255)
    if tail:
        d.polygon(_tail_poly(cx, cy, rx, ry, *tail), fill=255)
    return m


def draw_balloon(img, el_px, kind, text, style, dpi, family, uppercase):
    """Disegna un elemento in pixel (x, y, w, h) sull'immagine RGB; restituisce il report di adattamento."""
    st = {**DEFAULTS.get(kind, DEFAULTS["speech"]), **style}
    x, y, w, h = el_px
    variant = st.get("variant", "normal")
    txt = (text or "").upper() if uppercase and kind != "sfx" else (text or "")
    stroke_px = max(1, round(float(st.get("stroke_pt", 0.7)) * dpi / 72))
    if kind == "sfx":
        return _draw_sfx(img, el_px, txt, st, dpi)
    tail = None
    if st.get("tail") and kind in ("speech", "thought"):
        tail = st["tail_px"]
    pad = int(stroke_px * 3) + 2
    bx0 = int(min(x, tail[0] if tail else x)) - pad
    by0 = int(min(y, tail[1] if tail else y)) - pad
    bx1 = int(max(x + w, tail[0] if tail else x + w)) + pad
    by1 = int(max(y + h, tail[1] if tail else y + h)) + pad
    region = (bx0, by0, bx1, by1)
    size = (bx1 - bx0, by1 - by0)
    local_box = (x - bx0, y - by0, x + w - bx0, y + h - by0)
    local_tail = (tail[0] - bx0, tail[1] - by0) if tail else None
    mask = _shape_mask(size, kind, local_box, local_tail, variant)
    outline = mask.filter(ImageFilter.MaxFilter(stroke_px * 2 + 1))
    layer = img.crop(region)
    if variant == "whisper":
        # sussurro: riempimento, poi contorno tratteggiato lungo l'ellisse e lati della coda tratteggiati
        layer.paste(st["fill"], (0, 0), mask)
        dl = ImageDraw.Draw(layer)
        lx0, ly0, lx1, ly1 = local_box
        rx, ry = (lx1 - lx0) / 2, (ly1 - ly0) / 2
        perim = math.pi * (3 * (rx + ry) - math.sqrt((3 * rx + ry) * (rx + 3 * ry)))
        n = max(12, int(perim / max(6, stroke_px * 7)))
        span = 360 / n
        tail_ang = (
            math.degrees(math.atan2(local_tail[1] - (ly0 + ry), local_tail[0] - (lx0 + rx))) % 360
            if local_tail
            else None
        )
        for i in range(0, n, 2):
            a0, a1 = i * span, i * span + span * 0.6
            if tail_ang is not None and min(abs((a0 + a1) / 2 - tail_ang), 360 - abs((a0 + a1) / 2 - tail_ang)) < 14:
                continue
            dl.arc(local_box, a0, a1, fill=st["stroke"], width=stroke_px)
        if local_tail:
            tp = _tail_poly(lx0 + rx, ly0 + ry, rx, ry, *local_tail)
            for k in range(0, len(tp) - 1, 2):  # lati della coda tratteggiati
                dl.line([tp[k], tp[k + 1]], fill=st["stroke"], width=stroke_px)
    else:
        layer.paste(st["stroke"], (0, 0), outline)
        layer.paste(st["fill"], (0, 0), mask)
    shape = (
        "rect"
        if kind in ("caption", "narration")
        else "cloud" if kind == "thought" else "burst" if variant == "shout" else "ellipse"
    )
    f = fit(
        txt,
        w,
        h,
        family,
        dpi,
        float(st["font_min"]),
        float(st["font_max"]),
        float(st.get("leading", 1.15)),
        float(st.get("tracking", 0)),
        bold=bool(st.get("bold", variant == "shout")),
        italic=bool(st.get("italic")),
        shape=shape,
    )
    d = ImageDraw.Draw(layer)
    inner_w = w * (0.88 if shape == "rect" else 0.74)
    _draw_text(d, f, local_box[0] + w / 2, local_box[1] + h / 2, inner_w, st["text"], st.get("align", "center"))
    img.paste(layer, region[:2])
    return {"pt": f["pt"], "lines": len(f["lines"]), "overflow": f["overflow"]}


def _draw_sfx(img, el_px, txt, st, dpi):
    x, y, w, h = el_px
    rot = float(st.get("rotation", -8))
    W2, H2 = int(w * 1.5), int(h * 1.5)
    layer = Image.new("RGBA", (W2, H2), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    f = fit(
        txt.upper(),
        w,
        h,
        "Bangers",
        dpi,
        float(st["font_min"]),
        float(st["font_max"]),
        1.0,
        float(st.get("tracking", 0.04)),
    )
    outline = max(2, int(f["pt"] * dpi / 72 * 0.09))
    _draw_text(d, f, W2 / 2, H2 / 2, w, st.get("text", "#F7C531"), "center", st.get("stroke", "#1A1A1A"), outline)
    layer = layer.rotate(rot, resample=Image.BICUBIC, expand=False)
    img.paste(layer, (int(x + w / 2 - W2 / 2), int(y + h / 2 - H2 / 2)), layer)
    return {"pt": f["pt"], "lines": len(f["lines"]), "overflow": f["overflow"]}


# --------------------------------------------------------------------------- auto-lettering
def element_norm(e, layout):
    """Coordinate normalizzate dell'elemento (converte i px800 della v1.20)."""
    if layout.get("elements_units") == "px800":
        return e["x"] / 800, e["y"] / 1100, e["width"] / 800, e["height"] / 1100
    return e["x"], e["y"], e["width"], e["height"]


def auto_letter(pid, page_id, replace=True):
    """Crea didascalie e balloon dalla sceneggiatura delle vignette (dialogue_json, caption), in ordine di lettura."""
    from . import board_editor, comic_layout, comic_staging

    page = core.one("SELECT * FROM comic_pages WHERE id=? AND project_id=?", (page_id, pid))
    if not page:
        from .errors import NotFound

        raise NotFound("Tavola non trovata")
    layout = comic_layout.page_layout(pid, page)
    if layout.get("elements_units") != "norm":
        layout["elements_units"] = "norm"
        board_editor.save_layout(pid, page_id, layout)
    rtl = comic_layout.meta(pid)["reading_direction"] == "rtl"
    panels = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,))
    if replace:
        board_editor.snapshot(pid, page_id, "before-auto-lettering")
        core.exec(
            "DELETE FROM board_elements WHERE page_id=? AND element_type IN ('speech','thought','caption','narration')",
            (page_id,),
        )
    created = 0
    for p, geo in zip(panels, layout["panels"]):
        bx0, by0, bx1, by1 = inner_box(geo["poly"])
        if geo.get("bleed"):
            bx0, by0, bx1, by1 = bx0 + 0.06, by0 + 0.05, bx1 - 0.06, by1 - 0.05
        bw, bh = bx1 - bx0, by1 - by0
        y = by0 + bh * 0.04
        if (p["caption"] or "").strip():
            cw = min(bw * 0.6, 0.42, max(0.2, 0.0042 * len(p["caption"]) + 0.08))  # box della misura del testo
            ch = min(bh * 0.16, 0.06) + 0.012 * (len(p["caption"]) // 60)
            cx = bx1 - bw * 0.03 - cw if rtl else bx0 + bw * 0.03
            _insert(page_id, p["id"], "caption", p["caption"], cx, y, cw, ch, {})
            y += ch + bh * 0.03
            created += 1
        lines = json.loads(p["dialogue_json"] or "[]")
        staging = comic_staging.for_panel(pid, p)
        shot = comic_staging.shot_type(p["prompt"])
        seen = _seen(pid, p, geo["poly"], (bx0, by0, bx1, by1))  # 1.49: dove sono davvero i personaggi
        multi = len({(x.get("speaker") if isinstance(x, dict) else "") for x in lines[:3]}) > 1
        placed = [(cx, by0 + bh * 0.04, cx + cw, y - bh * 0.03)] if (p["caption"] or "").strip() else []
        prev_top = None
        for i, line in enumerate(lines[:3]):
            text = line.get("text") if isinstance(line, dict) else str(line)
            if not text:
                continue
            speaker = line.get("speaker", "") if isinstance(line, dict) else ""
            n = len(text)
            ew = min(bw * (0.46 if multi else 0.62), max(0.15, 0.0034 * n + 0.11))
            eh = min(bh * 0.3, max(0.055, 0.0011 * n + 0.045))
            a = comic_staging.anchor(staging, speaker, shot, headroom=True)
            if seen and seen["heads"] and not a.get("off"):  # la testa vera piu vicina a quella prevista
                hd = min(seen["heads"], key=lambda b: abs(b["x"] - a["x"]) + abs(b["y"] - a["y"]) * 0.5)
                a = {**a, "x": hd["x"], "y": hd["y"], "r": max(hd["r"], 0.05)}
            # ogni balloon nella colonna di chi parla; piu in basso del precedente (ordine di lettura) e senza
            # sovrapporsi a didascalie o altri balloon
            by = by0 + bh * 0.04 if prev_top is None else prev_top + bh * 0.06
            for _ in range(6):
                ex, tail = place_balloon((bx0, by0, bx1, by1), by, ew, eh, a, i, rtl)
                hit = next((r for r in placed if ex < r[2] and ex + ew > r[0] and by < r[3] and by + eh > r[1]), None)
                if not hit:
                    break
                by = hit[3] + bh * 0.025
            if seen and seen["cost"]((ex, by, ex + ew, by + eh)) > SKIN_MAX:
                ex, by, tail = _free_spot(seen, (bx0, by0, bx1, by1), ex, by, ew, eh, a, i, rtl, placed)
            placed.append((ex, by, ex + ew, by + eh))
            prev_top = by
            _insert(page_id, p["id"], "speech", text, ex, by, ew, eh, {"tail": tail, "speaker": speaker})
            created += 1
    return {"created": created}


def unblock(pid, page_id) -> int:
    """Sposta i balloon gia messi che coprono un personaggio (tavole letterate con le versioni precedenti)."""
    from . import comic_layout, comic_staging

    page = core.one("SELECT * FROM comic_pages WHERE id=? AND project_id=?", (page_id, pid))
    layout = comic_layout.page_layout(pid, page)
    if layout.get("elements_units") == "px800":
        return 0
    rtl = comic_layout.meta(pid)["reading_direction"] == "rtl"
    panels = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,))
    moved = 0
    for p, geo in zip(panels, layout["panels"]):
        els = core.rows("SELECT * FROM board_elements WHERE panel_id=? AND element_type IN "
                        "('speech','thought','caption','narration') ORDER BY created_at", (p["id"],))
        if not els:
            continue
        box = inner_box(geo["poly"])
        if geo.get("bleed"):
            box = (box[0] + 0.06, box[1] + 0.05, box[2] - 0.06, box[3] - 0.05)
        seen = _seen(pid, p, geo["poly"], box)
        if not seen:
            continue
        placed = [(e["x"], e["y"], e["x"] + e["width"], e["y"] + e["height"]) for e in els]
        staging = comic_staging.for_panel(pid, p)
        shot = comic_staging.shot_type(p["prompt"])
        for i, e in enumerate(els):
            r = placed[i]
            if e["element_type"] not in ("speech", "thought") or seen["cost"](r) <= SKIN_MAX:
                continue
            st = json.loads(e["style_json"] or "{}")
            a = comic_staging.anchor(staging, st.get("speaker", ""), shot, headroom=True)
            if seen["heads"] and not a.get("off"):
                hd = min(seen["heads"], key=lambda b: abs(b["x"] - a["x"]) + abs(b["y"] - a["y"]) * 0.5)
                a = {**a, "x": hd["x"], "y": hd["y"], "r": max(hd["r"], 0.05)}
            others = placed[:i] + placed[i + 1:]
            x, y, tail = _free_spot(seen, box, e["x"], e["y"], e["width"], e["height"], a, i, rtl, others)
            if seen["cost"]((x, y, x + e["width"], y + e["height"])) >= seen["cost"](r):
                continue
            placed[i] = (x, y, x + e["width"], y + e["height"])
            if not moved:
                from . import board_editor

                board_editor.snapshot(pid, page_id, "before-balloon-move")
            if st.get("tail"):
                st["tail"] = tail
            core.exec("UPDATE board_elements SET x=?,y=?,style_json=?,updated_at=? WHERE id=?",
                      (round(x, 5), round(y, 5), json.dumps(st, ensure_ascii=False), core.now(), e["id"]))
            moved += 1
    return moved


SKIN_MAX = 0.08  # oltre questa quota di pelle sotto il balloon si cerca un altro posto (viso, mani, corpo)


def _seen(pid, panel, poly, inner) -> dict | None:
    """Mappa della pelle e teste trovate nel disegno della vignetta, in coordinate della tavola (come i balloon)."""
    from PIL import ImageOps

    from . import comic_layout, subject_map

    if not panel.get("asset_id"):
        return None
    a = core.one("SELECT path FROM assets WHERE id=?", (panel["asset_id"],))
    art = subject_map.load(core.resolve(a["path"])) if a else None
    if art is None:
        return None
    try:
        wmm, hmm = comic_layout.page_size(core.one("SELECT project_id FROM comic_pages WHERE id=?",
                                                   (panel["page_id"],))["project_id"])
    except Exception:  # noqa: BLE001
        wmm, hmm = 170, 260
    xs, ys = [x for x, _ in poly], [y for _, y in poly]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    pw, ph = (x1 - x0) * wmm, (y1 - y0) * hmm
    k = 192 / max(pw, ph)
    fitted = ImageOps.fit(art, (max(8, int(pw * k)), max(8, int(ph * k))), Image.BILINEAR)
    m = subject_map.skin_mask(fitted)
    bx0, by0, bx1, by1 = inner
    heads = []
    for hd in subject_map.heads(fitted):
        px, py, pr = x0 + hd["x"] * (x1 - x0), y0 + hd["y"] * (y1 - y0), hd["r"] * (y1 - y0)
        heads.append({"x": (px - bx0) / max(1e-6, bx1 - bx0), "y": (py - by0) / max(1e-6, by1 - by0),
                      "r": pr / max(1e-6, by1 - by0)})

    def cost(r):
        return subject_map.coverage(m, ((r[0] - x0) / (x1 - x0), (r[1] - y0) / (y1 - y0),
                                        (r[2] - x0) / (x1 - x0), (r[3] - y0) / (y1 - y0)))

    return {"heads": heads, "cost": cost}


def _free_spot(seen, box, ex, by, ew, eh, a, i, rtl, placed):
    """Il posto piu vicino a quello scelto dove il balloon non copre personaggi ne altri balloon."""
    bx0, by0, bx1, by1 = box
    bw, bh = bx1 - bx0, by1 - by0
    best = None
    for gy in range(12):
        y = by0 + bh * 0.03 + (bh * 0.94 - eh) * gy / 11
        for gx in range(12):
            x = bx0 + bw * 0.03 + (bw * 0.94 - ew) * gx / 11
            if any(x < r[2] and x + ew > r[0] and y < r[3] and y + eh > r[1] for r in placed):
                continue
            c = seen["cost"]((x, y, x + ew, y + eh)) * 10 + abs(y - by) / bh * 1.2 + abs(x - ex) / bw * 0.6
            c += max(0.0, (y + eh / 2 - by0) / bh - 0.6) * 2  # i balloon stanno di preferenza in alto
            if best is None or c < best[0]:
                best = (c, x, y)
    if best is None:
        _, tail = place_balloon(box, by, ew, eh, a, i, rtl)
        return ex, by, tail
    _, x, y = best
    return x, y, _tail_to(x, y, ew, eh, box, a)


def _tail_to(ex, y, ew, eh, box, a):
    bx0, by0, bx1, by1 = box
    bw, bh = bx1 - bx0, by1 - by0
    if a.get("off"):
        return [bx1 if ex + ew / 2 > bx0 + bw / 2 else bx0, y + eh * 0.75]
    hx, hy, hr = bx0 + bw * a["x"], by0 + bh * a["y"], bh * a["r"]
    cx, cy = ex + ew / 2, y + eh / 2
    dx, dy = hx - cx, (hy - hr * 0.2) - cy
    d = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / d, dy / d
    t_edge = 1 / max(1e-6, ((ux / (ew / 2)) ** 2 + (uy / (eh / 2)) ** 2) ** 0.5)
    stop = max(t_edge + bh * 0.03, min(d - hr * 1.35, t_edge + bh * 0.3))
    return [cx + ux * stop, cy + uy * stop]


def place_balloon(box, y, ew, eh, a, i, rtl):
    """Balloon sopra chi parla e coda verso la sua testa, che si ferma prima del viso (non lo copre mai).
    a = comic_staging.anchor: testa in frazioni della vignetta, oppure fuori campo (coda verso il bordo)."""
    bx0, by0, bx1, by1 = box
    bw, bh = bx1 - bx0, by1 - by0
    margin = bw * 0.03
    if a.get("off"):
        right = not rtl
        ex = bx1 - margin - ew if right else bx0 + margin
        return ex, [bx1 if right else bx0, y + eh * 0.75]
    hx, hy, hr = bx0 + bw * a["x"], by0 + bh * a["y"], bh * a["r"]
    ex = min(max(hx - ew / 2, bx0 + margin), bx1 - margin - ew)
    if y + eh > hy - hr * 1.15 and ex < hx + hr and ex + ew > hx - hr:
        # il balloon coprirebbe il viso (primo piano): di fianco alla testa se c'e spazio, dal lato del bordo
        # (mai dal lato dell'altro personaggio); altrimenti resta sopra
        outer_left = a["x"] < 0.5
        if outer_left and hx - hr * 1.25 - ew >= bx0 + margin:
            ex = hx - hr * 1.25 - ew
        elif not outer_left and hx + hr * 1.25 + ew <= bx1 - margin:
            ex = hx + hr * 1.25
        elif abs(a["x"] - 0.5) < 0.1:  # personaggio al centro: il lato con piu spazio
            ex = max(bx0 + margin, hx - hr * 1.25 - ew) if hx - bx0 > bx1 - hx else min(bx1 - margin - ew, hx + hr * 1.25)
    cx, cy = ex + ew / 2, y + eh / 2
    # punto del bordo del balloon verso la testa, poi coda fino a poco prima della testa
    dx, dy = hx - cx, (hy - hr * 0.2) - cy
    d = max(1e-6, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / d, dy / d
    t_edge = 1 / max(1e-6, ((ux / (ew / 2)) ** 2 + (uy / (eh / 2)) ** 2) ** 0.5)
    stop = max(t_edge + bh * 0.03, min(d - hr * 1.35, t_edge + bh * 0.3))
    return ex, [cx + ux * stop, cy + uy * stop]


def inner_box(poly):
    """Rettangolo interno a una vignetta quadrilatera (TL, TR, BR, BL): i balloon non escono dai lati inclinati."""
    if len(poly) == 4:
        (tlx, tly), (trx, try_), (brx, bry), (blx, bly) = poly
        return max(tlx, blx), max(tly, try_), min(trx, brx), min(bly, bry)
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _insert(page_id, panel_id, kind, content, x, y, w, h, style):
    core.exec(
        "INSERT INTO board_elements VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            core.uid(),
            page_id,
            panel_id,
            kind,
            content,
            round(x, 5),
            round(y, 5),
            round(w, 5),
            round(h, 5),
            20,
            json.dumps(style, ensure_ascii=False),
            core.now(),
            core.now(),
        ),
    )
