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
        "font_min": 6.5,
        "font_max": 9.5,
        "fill": "#FFFFFF",
        "stroke": "#000000",
        "text": "#111111",
        "align": "center",
    },
    "thought": {
        "font_min": 6.5,
        "font_max": 9.0,
        "fill": "#FFFFFF",
        "stroke": "#000000",
        "text": "#111111",
        "align": "center",
    },
    "caption": {
        "font_min": 6.0,
        "font_max": 8.5,
        "fill": "#FFF3C4",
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


def _tail_poly(cx, cy, rx, ry, tx, ty, width=0.32):
    ang = math.atan2(ty - cy, tx - cx)
    p1 = (cx + rx * 0.82 * math.cos(ang - width), cy + ry * 0.82 * math.sin(ang - width))
    p2 = (cx + rx * 0.82 * math.cos(ang + width), cy + ry * 0.82 * math.sin(ang + width))
    return [p1, (tx, ty), p2]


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
            for a, b in ((tp[0], tp[1]), (tp[1], tp[2])):
                for k in range(0, 10, 2):
                    p0 = (a[0] + (b[0] - a[0]) * k / 10, a[1] + (b[1] - a[1]) * k / 10)
                    p1 = (a[0] + (b[0] - a[0]) * (k + 1) / 10, a[1] + (b[1] - a[1]) * (k + 1) / 10)
                    dl.line([p0, p1], fill=st["stroke"], width=stroke_px)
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
    from . import board_editor, comic_layout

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
        for i, line in enumerate(lines[:3]):
            text = line.get("text") if isinstance(line, dict) else str(line)
            if not text:
                continue
            n = len(text)
            ew = min(bw * 0.55, max(0.16, 0.0032 * n + 0.12))
            eh = min(bh * 0.3, max(0.055, 0.0011 * n + 0.045))
            left_side = (i % 2 == 0) != rtl
            ex = bx0 + bw * 0.04 if left_side else bx1 - bw * 0.04 - ew
            # coda corta verso il centro della vignetta (chi parla), non una lancia lunga nel cielo
            tail = [ex + ew * (0.7 if left_side else 0.3), min(by1 - bh * 0.18, y + eh + min(bh * 0.08, 0.045))]
            _insert(
                page_id,
                p["id"],
                "speech",
                text,
                ex,
                y,
                ew,
                eh,
                {"tail": tail, "speaker": line.get("speaker") if isinstance(line, dict) else ""},
            )
            y += eh + bh * 0.035
            created += 1
    return {"created": created}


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
