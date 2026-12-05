"""Strumenti grafici dell'animazione (sez. 19), tutti locali e deterministici.

- scheletri OpenPose (formato COCO-18) per le viste del model sheet e il pose sheet: guidano ControlNet OpenPose;
- scontorno del personaggio generato su fondo piatto (fondo stimato dai bordi, riempimento dai bordi, bordo morbido);
- palette: estrazione dai disegni approvati, aderenza (quota di pixel vicini alla palette) e conformazione;
- bocche per il lip sync nel set di Preston Blair usato da Rhubarb (A-H e X), disegnate come vettori.
"""

from __future__ import annotations

import io
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# --------------------------------------------------------------------------------------------- OpenPose
# Ordine COCO-18: naso, collo, spalla/gomito/polso dx, spalla/gomito/polso sx, anca/ginocchio/caviglia dx,
# anca/ginocchio/caviglia sx, occhio dx, occhio sx, orecchio dx, orecchio sx ("dx" = destra del personaggio).
LIMBS = [
    (1, 2),
    (1, 5),
    (2, 3),
    (3, 4),
    (5, 6),
    (6, 7),
    (1, 8),
    (8, 9),
    (9, 10),
    (1, 11),
    (11, 12),
    (12, 13),
    (1, 0),
    (0, 14),
    (14, 16),
    (0, 15),
    (15, 17),
]
COLORS = [
    (255, 0, 0),
    (255, 85, 0),
    (255, 170, 0),
    (255, 255, 0),
    (170, 255, 0),
    (85, 255, 0),
    (0, 255, 0),
    (0, 255, 85),
    (0, 255, 170),
    (0, 255, 255),
    (0, 170, 255),
    (0, 85, 255),
    (0, 0, 255),
    (85, 0, 255),
    (170, 0, 255),
    (255, 0, 255),
    (255, 0, 170),
    (255, 0, 85),
]

_FRONT = [
    (0.50, 0.13),
    (0.50, 0.22),
    (0.41, 0.23),
    (0.38, 0.36),
    (0.37, 0.48),
    (0.59, 0.23),
    (0.62, 0.36),
    (0.63, 0.48),
    (0.45, 0.50),
    (0.45, 0.68),
    (0.45, 0.86),
    (0.55, 0.50),
    (0.55, 0.68),
    (0.55, 0.86),
    (0.48, 0.115),
    (0.52, 0.115),
    (0.46, 0.13),
    (0.54, 0.13),
]


def _mod(base, **changes):
    pts = list(base)
    for k, v in changes.items():
        pts[int(k[1:])] = v
    return pts


def _mirror(pts):
    return [None if p is None else (1 - p[0], p[1]) for p in pts]


_BACK = [
    None,
    (0.50, 0.22),
    (0.59, 0.23),
    (0.62, 0.36),
    (0.63, 0.48),
    (0.41, 0.23),
    (0.38, 0.36),
    (0.37, 0.48),
    (0.55, 0.50),
    (0.55, 0.68),
    (0.55, 0.86),
    (0.45, 0.50),
    (0.45, 0.68),
    (0.45, 0.86),
    None,
    None,
    (0.54, 0.13),
    (0.46, 0.13),
]
# profilo rivolto a sinistra: si vede il lato sinistro del personaggio
_SIDE = [
    (0.44, 0.13),
    (0.50, 0.22),
    (0.49, 0.23),
    (0.47, 0.36),
    (0.46, 0.48),
    (0.51, 0.23),
    (0.53, 0.36),
    (0.54, 0.48),
    (0.49, 0.50),
    (0.47, 0.68),
    (0.46, 0.86),
    (0.51, 0.50),
    (0.53, 0.68),
    (0.54, 0.86),
    None,
    (0.46, 0.115),
    None,
    (0.51, 0.13),
]
_THREE_Q = [
    (0.47, 0.13),
    (0.50, 0.22),
    (0.43, 0.23),
    (0.41, 0.36),
    (0.40, 0.48),
    (0.57, 0.23),
    (0.59, 0.36),
    (0.60, 0.48),
    (0.46, 0.50),
    (0.46, 0.68),
    (0.46, 0.86),
    (0.54, 0.50),
    (0.55, 0.68),
    (0.55, 0.86),
    (0.455, 0.115),
    (0.49, 0.115),
    None,
    (0.53, 0.13),
]

VIEWS = {
    "front": ("Fronte", "front view, facing the viewer", _FRONT),
    "three_quarter": ("Tre quarti", "three-quarter view", _THREE_Q),
    "side": ("Profilo", "side view, profile", _SIDE),
    "back": ("Retro", "back view, seen from behind", _BACK),
}
POSES = {
    "idle": ("In piedi", "standing relaxed", _FRONT),
    "walk": (
        "Cammina",
        "walking",
        _mod(
            _THREE_Q,
            p3=(0.44, 0.35),
            p4=(0.47, 0.46),
            p6=(0.56, 0.35),
            p7=(0.53, 0.46),
            p9=(0.42, 0.67),
            p10=(0.38, 0.84),
            p12=(0.57, 0.67),
            p13=(0.60, 0.85),
        ),
    ),
    "run": (
        "Corre",
        "running dynamically",
        _mod(
            _THREE_Q,
            p3=(0.36, 0.30),
            p4=(0.40, 0.22),
            p6=(0.63, 0.33),
            p7=(0.66, 0.43),
            p9=(0.38, 0.62),
            p10=(0.30, 0.74),
            p12=(0.60, 0.64),
            p13=(0.62, 0.84),
        ),
    ),
    "sit": (
        "Seduto",
        "sitting",
        _mod(
            _FRONT,
            p8=(0.45, 0.58),
            p9=(0.40, 0.62),
            p10=(0.40, 0.84),
            p11=(0.55, 0.58),
            p12=(0.60, 0.62),
            p13=(0.60, 0.84),
            p0=(0.50, 0.21),
            p1=(0.50, 0.30),
            p2=(0.41, 0.31),
            p5=(0.59, 0.31),
            p3=(0.39, 0.44),
            p6=(0.61, 0.44),
            p4=(0.43, 0.55),
            p7=(0.57, 0.55),
            p14=(0.48, 0.195),
            p15=(0.52, 0.195),
            p16=(0.46, 0.21),
            p17=(0.54, 0.21),
        ),
    ),
    "point": ("Indica", "pointing forward with one arm", _mod(_FRONT, p6=(0.72, 0.21), p7=(0.85, 0.19))),
    "wave": ("Saluta", "waving hello with one hand raised", _mod(_FRONT, p6=(0.68, 0.16), p7=(0.66, 0.05))),
    "jump": (
        "Salta",
        "jumping with arms up",
        _mod(
            _FRONT,
            p3=(0.34, 0.14),
            p4=(0.33, 0.03),
            p6=(0.66, 0.14),
            p7=(0.67, 0.03),
            p9=(0.40, 0.62),
            p10=(0.44, 0.72),
            p12=(0.60, 0.62),
            p13=(0.56, 0.72),
        ),
    ),
    "think": ("Pensa", "thinking, hand on chin", _mod(_FRONT, p3=(0.43, 0.32), p4=(0.48, 0.17))),
    "arms_crossed": (
        "Braccia conserte",
        "arms crossed on the chest",
        _mod(_FRONT, p3=(0.45, 0.36), p4=(0.58, 0.33), p6=(0.55, 0.36), p7=(0.42, 0.33)),
    ),
}
EXPRESSIONS = {
    "neutral": ("Neutra", "neutral expression"),
    "happy": ("Felice", "happy, big smile"),
    "sad": ("Triste", "sad, teary eyes"),
    "angry": ("Arrabbiata", "angry, frowning"),
    "surprised": ("Sorpresa", "surprised, wide eyes, open mouth"),
    "scared": ("Spaventata", "scared, worried"),
    "thinking": ("Pensierosa", "thoughtful, looking up"),
    "laughing": ("Ride", "laughing out loud, eyes closed"),
}
# set di Preston Blair (Rhubarb Lip Sync): A-F di base, G/H/X estesi
MOUTHS = {
    "A": "M, B, P (labbra chiuse)",
    "B": "consonanti, denti serrati",
    "C": "E, vocali aperte",
    "D": "A (bocca spalancata)",
    "E": "O (arrotondata)",
    "F": "U, W (labbra a cerchio)",
    "G": "F, V (denti sul labbro)",
    "H": "L (lingua visibile)",
    "X": "riposo / silenzio",
}


def skeleton(points, size=(768, 1152)) -> Image.Image:
    """Immagine OpenPose (sfondo nero, arti colorati come nel preprocessore standard)."""
    w, h = size
    img = Image.new("RGB", size, (0, 0, 0))
    over = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    sw = max(3, int(4 * w / 512))
    px = [None if p is None else (p[0] * w, p[1] * h) for p in points]
    for i, (a, b) in enumerate(LIMBS):
        if px[a] is None or px[b] is None:
            continue
        (x1, y1), (x2, y2) = px[a], px[b]
        length = math.hypot(x2 - x1, y2 - y1)
        ang = math.atan2(y2 - y1, x2 - x1)
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        poly = []
        for k in range(24):
            t = 2 * math.pi * k / 24
            ex, ey = length / 2 * math.cos(t), sw * math.sin(t)
            poly.append((cx + ex * math.cos(ang) - ey * math.sin(ang), cy + ex * math.sin(ang) + ey * math.cos(ang)))
        d.polygon(poly, fill=COLORS[i] + (153,))
    img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
    d = ImageDraw.Draw(img)
    for i, p in enumerate(px):
        if p is not None:
            d.ellipse((p[0] - sw, p[1] - sw, p[0] + sw, p[1] + sw), fill=COLORS[i])
    return img


def pose_png(points, size=(768, 1152)) -> bytes:
    b = io.BytesIO()
    skeleton(points, size).save(b, "PNG")
    return b.getvalue()


# --------------------------------------------------------------------------------------------- scontorno
def background_color(img: Image.Image) -> tuple:
    a = np.asarray(img.convert("RGB")).astype(np.int32)
    border = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    return tuple(int(v) for v in np.median(border, axis=0))


def cutout(img: Image.Image, tolerance=38, feather=1.5, margin=12) -> tuple[Image.Image, dict]:
    """Rende trasparente il fondo piatto collegato ai bordi; restituisce l'immagine RGBA ritagliata e le misure."""
    rgb = img.convert("RGB")
    a = np.asarray(rgb).astype(np.int32)
    bg = np.array(background_color(rgb))
    dist = np.sqrt(((a - bg) ** 2).sum(axis=2))
    near = (dist < tolerance).astype(np.uint8) * 255
    mask = Image.fromarray(near, "L").copy()  # copia scrivibile per il riempimento
    h, w = near.shape
    step = max(8, min(w, h) // 64)
    seeds = [(x, 0) for x in range(0, w, step)] + [(x, h - 1) for x in range(0, w, step)]
    seeds += [(0, y) for y in range(0, h, step)] + [(w - 1, y) for y in range(0, h, step)]
    for s in seeds:
        if mask.getpixel(s) == 255:
            ImageDraw.floodfill(mask, s, 128, thresh=0)
    m = np.asarray(mask)
    alpha = np.where(m == 128, 0, 255).astype(np.uint8)
    # bordo morbido: i pixel di contorno prendono un'alfa proporzionale alla distanza dal fondo
    soft = np.clip((dist - tolerance * 0.5) / (tolerance * 0.5) * 255, 0, 255).astype(np.uint8)
    edge = np.asarray(Image.fromarray(alpha).filter(ImageFilter.MinFilter(3))) != np.asarray(
        Image.fromarray(alpha).filter(ImageFilter.MaxFilter(3))
    )
    alpha = np.where(edge & (alpha == 255), soft, alpha)
    am = Image.fromarray(alpha, "L")
    if feather:
        am = am.filter(ImageFilter.GaussianBlur(feather))
    out = rgb.convert("RGBA")
    out.putalpha(am)
    box = Image.fromarray((np.asarray(am) > 24).astype(np.uint8) * 255).getbbox()
    if not box:
        raise ValueError("Nessun soggetto separabile dal fondo")
    x0, y0, x1, y1 = box
    box = (max(0, x0 - margin), max(0, y0 - margin), min(w, x1 + margin), min(h, y1 + margin))
    out = out.crop(box)
    coverage = float((np.asarray(am) > 24).mean())
    return out, {
        "background": "#%02x%02x%02x" % tuple(bg),
        "bbox": list(box),
        "coverage": round(coverage, 3),
        "size": list(out.size),
    }


def png_bytes(img: Image.Image) -> bytes:
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


# --------------------------------------------------------------------------------------------- palette
def hex_rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))


def extract_palette(img: Image.Image, n=8) -> list[dict]:
    """Colori dominanti dei pixel opachi: k-means con avvio "maximin" (deterministico, cattura anche i colori piccoli
    ma distinti come la pelle o un accessorio), centri quasi uguali fusi, quota di ciascuno."""
    im = img.convert("RGBA")
    im.thumbnail((192, 192))
    a = np.asarray(im)
    px = a[a[..., 3] > 200][:, :3].astype(np.float64)
    if not len(px):
        return []
    q = (px // 8).astype(np.int64)
    keys, counts = np.unique(q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2], return_counts=True)
    first = px[(q[:, 0] * 1024 + q[:, 1] * 32 + q[:, 2]) == keys[np.argmax(counts)]][0]
    centers = [first]
    dmin = ((px - first) ** 2).sum(axis=1)
    for _ in range(1, n):
        i = int(np.argmax(dmin))
        if dmin[i] < 24**2:
            break
        centers.append(px[i])
        dmin = np.minimum(dmin, ((px - px[i]) ** 2).sum(axis=1))
    c = np.array(centers)
    for _ in range(12):
        lab = ((px[:, None, :] - c[None]) ** 2).sum(axis=2).argmin(axis=1)
        c = np.array([px[lab == k].mean(axis=0) if (lab == k).any() else c[k] for k in range(len(c))])
    lab = ((px[:, None, :] - c[None]) ** 2).sum(axis=2).argmin(axis=1)
    share = np.bincount(lab, minlength=len(c)) / len(px)
    out = []
    for k in np.argsort(-share):
        if share[k] < 0.004:
            continue
        r, g, b = (int(round(v)) for v in c[k])
        out.append({"hex": "#%02x%02x%02x" % (r, g, b), "share": round(float(share[k]), 3)})
    return out


def _nearest(a: np.ndarray, pal: np.ndarray):
    """Distanza 'redmean' (approssima la percezione) di ogni pixel dal colore piu vicino della palette."""
    best = np.full(a.shape[:-1], np.inf)
    idx = np.zeros(a.shape[:-1], dtype=np.int32)
    for i, c in enumerate(pal):
        rm = (a[..., 0] + c[0]) / 2
        dr, dg, db = a[..., 0] - c[0], a[..., 1] - c[1], a[..., 2] - c[2]
        d = np.sqrt((2 + rm / 256) * dr * dr + 4 * dg * dg + (2 + (255 - rm) / 256) * db * db)
        better = d < best
        best = np.where(better, d, best)
        idx = np.where(better, i, idx)
    return best, idx


def adherence(img: Image.Image, palette: list[str], tolerance=60.0) -> dict:
    """Quota dei pixel opachi vicini a un colore della palette (QC dello style/palette lock)."""
    if not palette:
        return {"score": None}
    im = img.convert("RGBA")
    im.thumbnail((256, 256))
    a = np.asarray(im).astype(np.float64)
    opaque = a[..., 3] > 128
    pal = np.array([hex_rgb(h) for h in palette], dtype=np.float64)
    d, _ = _nearest(a[..., :3], pal)
    d = d[opaque]
    if not d.size:
        return {"score": None}
    return {"score": round(float((d <= tolerance).mean()), 3), "mean_distance": round(float(d.mean()), 1)}


def conform(img: Image.Image, palette: list[str], strength=0.5) -> Image.Image:
    """Avvicina ogni pixel al colore di palette piu vicino (0 = nulla, 1 = colori piatti di palette)."""
    if not palette or strength <= 0:
        return img
    im = img.convert("RGBA")
    a = np.asarray(im).astype(np.float64)
    pal = np.array([hex_rgb(h) for h in palette], dtype=np.float64)
    _, idx = _nearest(a[..., :3], pal)
    target = pal[idx]
    rgb = a[..., :3] * (1 - strength) + target * strength
    out = np.concatenate([rgb, a[..., 3:4]], axis=2).clip(0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA").convert(img.mode if img.mode in ("RGB", "RGBA") else "RGBA")


def palette_swatch(palette: list[str], w=480, h=60) -> Image.Image:
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    n = max(1, len(palette))
    for i, c in enumerate(palette):
        d.rectangle((i * w // n, 0, (i + 1) * w // n - 2, h), fill=c)
    return img


# --------------------------------------------------------------------------------------------- bocche
def mouth(
    shape: str, size=(240, 150), line="#2b1a1a", inside="#6e1f2a", lip="#c0646a", teeth="#ffffff", tongue="#e07a8a"
) -> Image.Image:
    """Bocca vettoriale nel set di Preston Blair su fondo trasparente (si colora con la palette del personaggio)."""
    w, h = size
    s = 4  # sovracampionamento per bordi lisci
    img = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = w * s / 2, h * s / 2
    lw = int(5 * s)

    def oval(rw, rh, dy=0):
        return (cx - rw * s, cy - rh * s + dy * s, cx + rw * s, cy + rh * s + dy * s)

    if shape in ("A", "X"):
        curve = 6 if shape == "X" else 2
        d.line([(cx - 70 * s, cy), (cx, cy + curve * s), (cx + 70 * s, cy)], fill=line, width=lw, joint="curve")
        if shape == "A":
            d.line([(cx - 74 * s, cy - 6 * s), (cx - 70 * s, cy + 6 * s)], fill=line, width=lw // 2)
            d.line([(cx + 74 * s, cy - 6 * s), (cx + 70 * s, cy + 6 * s)], fill=line, width=lw // 2)
    elif shape == "B":
        d.rounded_rectangle(oval(66, 16), radius=14 * s, fill=inside, outline=line, width=lw)
        d.rectangle((cx - 58 * s, cy - 9 * s, cx + 58 * s, cy + 9 * s), fill=teeth)
        d.line([(cx - 58 * s, cy), (cx + 58 * s, cy)], fill=line, width=lw // 3)
    elif shape == "C":
        d.ellipse(oval(64, 30), fill=inside, outline=line, width=lw)
        d.chord(oval(56, 24), 200, 340, fill=teeth)
        d.chord(oval(46, 18, 10), 20, 160, fill=tongue)
    elif shape == "D":
        d.ellipse(oval(60, 48), fill=inside, outline=line, width=lw)
        d.chord(oval(52, 40), 205, 335, fill=teeth)
        d.chord(oval(42, 26, 18), 15, 165, fill=tongue)
    elif shape == "E":
        d.ellipse(oval(38, 36), fill=inside, outline=line, width=lw)
        d.chord(oval(28, 20, 12), 20, 160, fill=tongue)
    elif shape == "F":
        d.ellipse(oval(24, 20), fill=lip, outline=line, width=lw)
        d.ellipse(oval(10, 8), fill=inside)
    elif shape == "G":
        d.rounded_rectangle(oval(60, 20), radius=18 * s, fill=inside, outline=line, width=lw)
        d.rectangle((cx - 44 * s, cy - 14 * s, cx + 44 * s, cy - 1 * s), fill=teeth)
        d.chord(oval(60, 16, 10), 180, 360, fill=lip)
    elif shape == "H":
        d.ellipse(oval(56, 30), fill=inside, outline=line, width=lw)
        d.chord(oval(48, 22), 200, 340, fill=teeth)
        d.ellipse(oval(18, 14, -8), fill=tongue)
    else:
        raise ValueError(f"Forma di bocca sconosciuta: {shape}")
    return img.resize(size, Image.LANCZOS)


def mouth_colors(palette: list[str]) -> dict:
    """Colori della bocca dalla palette: il piu scuro per il contorno, un rosso/rosa per labbra e lingua."""
    if not palette:
        return {}
    rgb = [(h, hex_rgb(h)) for h in palette]
    dark = min(rgb, key=lambda c: sum(c[1]))[0]
    warm = sorted(rgb, key=lambda c: -(c[1][0] - (c[1][1] + c[1][2]) / 2))
    out = {"line": dark}
    if warm and warm[0][1][0] - (warm[0][1][1] + warm[0][1][2]) / 2 > 40:
        out["lip"] = warm[0][0]
    return out


def mouth_sheet(colors=None) -> Image.Image:
    from PIL import ImageFont

    cols = 3
    cw, ch = 260, 200
    img = Image.new("RGB", (cols * cw, 3 * ch), "white")
    d = ImageDraw.Draw(img)
    try:
        from . import typeset

        font = ImageFont.truetype(str(typeset.FONTS / "Montserrat_600SemiBold.ttf"), 16)
    except Exception:  # noqa: BLE001
        font = ImageFont.load_default()
    for i, (k, label) in enumerate(MOUTHS.items()):
        x, y = (i % cols) * cw, (i // cols) * ch
        m = mouth(k, **(colors or {}))
        img.paste(m, (x + (cw - m.width) // 2, y + 18), m)
        d.text((x + 10, y + ch - 30), f"{k}  {label}", fill="#222", font=font)
    return img
