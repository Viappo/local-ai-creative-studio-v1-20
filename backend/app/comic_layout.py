"""Formati di stampa e layout editoriali del fumetto (sez. 14).

Le vignette sono poligoni in coordinate normalizzate rispetto al formato rifilato (0..1), quindi lo stesso
layout vale a qualsiasi risoluzione. Le gabbie sono calcolate in millimetri: margini, gutter (canalino),
pannelli inclinati, splash a vivo (fino all'abbondanza), lettura da destra a sinistra (manga), doppia pagina.
"""

from __future__ import annotations

import json

from . import core
from .errors import Conflict, InvalidInput, NotFound

FORMATS = {  # mm (larghezza, altezza) del formato rifilato
    "us_comic": (168.3, 260.4, "Comic book USA 6,625 x 10,25 in"),
    "bd": (240.0, 320.0, "Bande dessinee / cartonato francese"),
    "A4": (210.0, 297.0, "A4"),
    "17x24": (170.0, 240.0, "Graphic novel 17x24 cm"),
    "graphic_novel": (152.4, 228.6, "Graphic novel 6 x 9 in"),
    "manga_b6": (128.0, 182.0, "Tankobon B6 (manga)"),
    "manga_a5": (148.0, 210.0, "Manga A5"),
    "square": (210.0, 210.0, "Quadrato 21x21 cm (albo illustrato)"),
}

# Preset: righe (tier) dall'alto; ogni riga = (peso altezza, [pesi larghezza], inclinazione verticale mm, inclinazione bordo inferiore mm)
PRESETS = {
    "grid_2x2": ("Griglia 2x2", [(1, [1, 1], 0, 0), (1, [1, 1], 0, 0)]),
    "grid_3x2": ("Sei vignette (3 righe x 2)", [(1, [1, 1], 0, 0), (1, [1, 1], 0, 0), (1, [1, 1], 0, 0)]),
    "grid_3x3": ("Nove vignette (3x3)", [(1, [1, 1, 1], 0, 0)] * 3),
    "three_tier": ("Tre righe classiche (2-3-2)", [(1, [1, 1], 0, 0), (1, [1, 1, 1], 0, 0), (1, [2, 1], 0, 0)]),
    "hero_top": ("Vignetta grande sopra + 3", [(1.3, [1], 0, 0), (1, [1, 1, 1], 0, 0)]),
    "hero_bottom": ("3 sopra + vignetta grande", [(1, [1, 1, 1], 0, 0), (1.3, [1], 0, 0)]),
    "widescreen": ("Quattro strisce panoramiche", [(1, [1], 0, 0)] * 4),
    "action_slant": ("Azione con tagli obliqui", [(1, [1, 1.2], 12, -10), (1.2, [1], 0, 10), (1, [1.2, 1, 1], -10, 0)]),
    "manga_5": ("Manga dinamico (5 vignette)", [(1, [1.4, 1], 8, 6), (1.2, [1], 0, -8), (1, [1, 1.3], -10, 0)]),
    "conversation": ("Dialogo (3 righe, 2+2+1)", [(1, [1, 1], 0, 0), (1, [1, 1], 0, 0), (0.8, [1], 0, 0)]),
    "splash": ("Splash page a vivo", "splash"),
    "inset": ("Splash con riquadro inserito", "inset"),
}
DEFAULT_MARGIN_MM = 10.0


def meta(pid):
    m = core.one("SELECT * FROM comic_meta WHERE project_id=?", (pid,))
    if not m:
        core.require_project(pid)
        core.exec("INSERT INTO comic_meta(project_id,updated_at) VALUES(?,?)", (pid, core.now()))
        m = core.one("SELECT * FROM comic_meta WHERE project_id=?", (pid,))
    return m


FIELDS = (
    "format",
    "reading_direction",
    "bleed_mm",
    "safe_mm",
    "gutter_mm",
    "border_mm",
    "dpi",
    "lettering_font",
    "uppercase",
    "page_numbers",
    "color_mode",
)


def save_meta(pid, x):
    meta(pid)
    v = {k: x[k] for k in FIELDS if k in x and x[k] is not None}
    if "format" in v and v["format"] not in FORMATS:
        raise InvalidInput("Formato non valido: " + ", ".join(FORMATS))
    if "reading_direction" in v and v["reading_direction"] not in ("ltr", "rtl"):
        raise InvalidInput("Verso di lettura: ltr o rtl")
    if "dpi" in v and not 150 <= int(v["dpi"]) <= 1200:
        raise InvalidInput("Risoluzione ammessa 150-1200 dpi")
    if "color_mode" in v and v["color_mode"] not in ("rgb", "cmyk", "grayscale"):
        raise InvalidInput("Colore: rgb, cmyk, grayscale")
    if v:
        core.exec(
            f"UPDATE comic_meta SET {','.join(k + '=?' for k in v)},updated_at=? WHERE project_id=?",
            (*v.values(), core.now(), pid),
        )
    return meta(pid)


def page_size(pid):
    m = meta(pid)
    w, h, _ = FORMATS[m["format"]]
    return w, h


# --------------------------------------------------------------------------- geometria
def _intersect(p1, p2, p3, p4):
    """Intersezione tra la retta p1-p2 e la retta p3-p4."""
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(d) < 1e-9:
        return ((x1 + x3) / 2, (y1 + y3) / 2)
    a = x1 * y2 - y1 * x2
    b = x3 * y4 - y3 * x4
    return ((a * (x3 - x4) - (x1 - x2) * b) / d, (a * (y3 - y4) - (y1 - y2) * b) / d)


def compute(preset: str, W: float, H: float, margin=DEFAULT_MARGIN_MM, gutter=4.0, rtl=False) -> list[dict]:
    """Restituisce le vignette in ordine di lettura: {'poly': [[x,y],...] normalizzati, 'bleed': bool}."""
    if preset not in PRESETS:
        raise InvalidInput("Layout non valido: " + ", ".join(PRESETS))
    spec = PRESETS[preset][1]
    if spec == "splash":
        return [{"poly": [[0, 0], [1, 0], [1, 1], [0, 1]], "bleed": True}]
    if spec == "inset":
        iw, ih = 0.36, 0.26
        x0 = 1 - margin / W - iw if not rtl else margin / W
        y0 = 1 - margin / H - ih
        return [
            {"poly": [[0, 0], [1, 0], [1, 1], [0, 1]], "bleed": True},
            {"poly": [[x0, y0], [x0 + iw, y0], [x0 + iw, y0 + ih], [x0, y0 + ih]], "bleed": False, "inset": True},
        ]
    L, T, R, B = margin, margin, W - margin, H - margin
    total_h = sum(t[0] for t in spec)
    avail_h = (B - T) - gutter * (len(spec) - 1)
    panels = []
    y = T
    prev_bottom = ((L, T), (R, T))  # bordo superiore della riga corrente (retta)
    for ti, (hw, widths, vslant, bslant) in enumerate(spec):
        h = avail_h * hw / total_h
        last = ti == len(spec) - 1
        yb = y + h
        bottom = ((L, B), (R, B)) if last else ((L, yb - bslant / 2), (R, yb + bslant / 2))
        top = prev_bottom
        avail_w = (R - L) - gutter * (len(widths) - 1)
        tw = sum(widths)
        x = L
        tier = []
        for ci, ww in enumerate(widths):
            w = avail_w * ww / tw
            left = ((L, T), (L, B)) if ci == 0 else ((x + vslant / 2, y), (x - vslant / 2, yb))
            xr = x + w
            right = ((R, T), (R, B)) if ci == len(widths) - 1 else ((xr + vslant / 2, y), (xr - vslant / 2, yb))
            corners = [
                _intersect(*top, *left),
                _intersect(*top, *right),
                _intersect(*bottom, *right),
                _intersect(*bottom, *left),
            ]
            tier.append({"poly": [[round(px / W, 5), round(py / H, 5)] for px, py in corners], "bleed": False})
            x = xr + gutter
        if rtl:  # specchio: la prima vignetta di ogni riga finisce a destra e resta prima nell'ordine di lettura
            for p in tier:
                p["poly"] = [[round(1 - px, 5), py] for px, py in p["poly"]]
                p["poly"] = [p["poly"][1], p["poly"][0], p["poly"][3], p["poly"][2]]
        panels.extend(tier)
        # bordo superiore della riga successiva = bordo inferiore spostato del gutter
        prev_bottom = ((bottom[0][0], bottom[0][1] + gutter), (bottom[1][0], bottom[1][1] + gutter))
        y = yb + gutter
    return panels


def legacy_to_preset(layout: dict) -> str:
    return {"2x2": "grid_2x2", "hero3": "hero_top"}.get(layout.get("grid"), layout.get("preset") or "grid_2x2")


def page_layout(pid, page) -> dict:
    """Layout effettivo di una tavola (converte al volo i layout v1.20)."""
    lay = json.loads(page["layout_json"] or "{}")
    if lay.get("panels") and lay.get("units") == "norm":
        return lay
    m = meta(pid)
    W, H = page_size(pid)
    preset = legacy_to_preset(lay)
    return {
        **lay,
        "preset": preset,
        "units": "norm",
        "panels": compute(
            preset, W, H, lay.get("margin_mm", DEFAULT_MARGIN_MM), m["gutter_mm"], m["reading_direction"] == "rtl"
        ),
        "elements_units": lay.get("elements_units", "px800" if "grid" in lay else "norm"),
    }


def apply_preset(pid, page_id, preset, margin_mm=None, spread=None):
    from . import board_editor

    page = core.one("SELECT * FROM comic_pages WHERE id=? AND project_id=?", (page_id, pid))
    if not page:
        raise NotFound("Tavola non trovata")
    m = meta(pid)
    W, H = page_size(pid)
    old = json.loads(page["layout_json"] or "{}")
    margin = DEFAULT_MARGIN_MM if margin_mm is None else float(margin_mm)
    panels = compute(preset, W, H, margin, m["gutter_mm"], m["reading_direction"] == "rtl")
    rows = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,))
    if len(rows) > len(panels):
        extra = rows[len(panels) :]
        if any(r["asset_id"] or (r["caption"] or "").strip() for r in extra):
            raise Conflict(
                f"Il layout ha {len(panels)} vignette ma la tavola ne ha {len(rows)} gia lavorate",
                hint="Scegli un layout con piu vignette o svuota prima quelle in eccesso.",
            )
        for r in extra:
            core.exec("DELETE FROM comic_panels WHERE id=?", (r["id"],))
    for k in range(len(rows) + 1, len(panels) + 1):
        core.exec(
            "INSERT INTO comic_panels VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                core.uid(),
                page_id,
                k,
                f"Tavola {page['page_no']}, vignetta {k}",
                "",
                "[]",
                None,
                "draft",
                core.now(),
                core.now(),
            ),
        )
    layout = {
        "preset": preset,
        "units": "norm",
        "margin_mm": margin,
        "panels": panels,
        "elements_units": old.get("elements_units", "px800" if "grid" in old else "norm"),
    }
    if spread in ("left", "right"):
        layout["spread"] = spread
    return board_editor.save_layout(pid, page_id, layout)


def presets_info(pid=None):
    W, H = page_size(pid) if pid else FORMATS["us_comic"][:2]
    rtl = bool(pid) and meta(pid)["reading_direction"] == "rtl"
    return [{"id": k, "label": v[0], "panels": compute(k, W, H, rtl=rtl)} for k, v in PRESETS.items()]


def polygon_area(poly):
    a = 0.0
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        a += x1 * y2 - x2 * y1
    return abs(a) / 2
