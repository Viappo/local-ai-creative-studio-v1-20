"""1.49: dove sono davvero i personaggi in una vignetta disegnata.

Nel fumetto "Erik e Il Samurai Calciatore" (PC di Stefano, 30 dicembre) i balloon coprivano i visi e il ritocco dei
volti incollava una faccia sul corpo: tutte e due le cose usavano la posizione della testa *prevista* dalla regia
(sinistra, centro, destra), non quella dove il modello ha davvero disegnato il personaggio.

Qui si guarda l'immagine: la pelle (volti, braccia, gambe) si riconosce dal colore nello spazio YCbCr, e le teste sono
le parti alte delle macchie di pelle. Nessun modello o pacchetto da installare (solo numpy e Pillow), pochi
millisecondi per vignetta. Non e un rilevatore di volti perfetto: serve a non coprire i personaggi e a non ritoccare
un viso dove non c'e."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

GRID = 96  # lato lungo della mappa ridotta
DETAIL_MIN = 40  # contrasto minimo (0-255) perche una macchia di pelle sia un viso


def skin_mask(img: Image.Image) -> np.ndarray:
    """Mappa booleana (ridotta, lato lungo GRID) della pelle."""
    im = img.convert("RGB")
    w, h = im.size
    s = GRID / max(w, h)
    small = im.resize((max(8, int(w * s)), max(8, int(h * s))), Image.BILINEAR)
    ycc = np.asarray(small.convert("YCbCr")).astype(np.int16)
    y, cb, cr = ycc[..., 0], ycc[..., 1], ycc[..., 2]
    m = (cr >= 135) & (cr <= 178) & (cb >= 80) & (cb <= 130) & (y >= 55)
    # chiusura morfologica leggera: unisce occhi, bocca e ombre dentro il viso
    mi = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    return np.asarray(mi) > 127


def _blobs(m: np.ndarray, min_px: int) -> list[np.ndarray]:
    seen = np.zeros_like(m, dtype=bool)
    h, w = m.shape
    out = []
    for sy, sx in zip(*np.nonzero(m)):
        if seen[sy, sx]:
            continue
        stack, pts = [(sy, sx)], []
        seen[sy, sx] = True
        while stack:
            y, x = stack.pop()
            pts.append((y, x))
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not seen[ny, nx]:
                    seen[ny, nx] = True
                    stack.append((ny, nx))
        if len(pts) >= min_px:
            out.append(np.array(pts))
    return out


def _detail(img: Image.Image, x: float, y: float, r: float) -> float:
    """Contrasto dentro il cerchio della testa: un viso ha occhi, sopracciglia e bocca scuri, un muro color pelle no."""
    w, h = img.size
    rr = max(4, int(r * h * 0.7))
    cx, cy = int(x * w), int(y * h)
    crop = img.crop((max(0, cx - rr), max(0, cy - rr), min(w, cx + rr), min(h, cy + rr))).convert("L")
    crop = crop.resize((48, 48), Image.BILINEAR)
    a = np.asarray(crop).astype(np.float32)
    return float(np.percentile(a, 95) - np.percentile(a, 5))


def heads(img: Image.Image, limit: int = 4) -> list[dict]:
    """Teste trovate nell'immagine: centro e raggio in frazioni (x, y della larghezza e altezza, r dell'altezza),
    le piu grandi prima."""
    m = skin_mask(img)
    h, w = m.shape
    out = []
    blobs = _blobs(m, max(6, int(h * w * 0.0025)))
    boxes = [(b[:, 1].min(), b[:, 0].min(), b[:, 1].max(), b[:, 0].max()) for b in blobs]
    for k, pts in enumerate(blobs):
        ys, xs = pts[:, 0], pts[:, 1]
        top = ys.min()
        if len(pts) > m.size * 0.2 or xs.max() - xs.min() + 1 > w * 0.85:
            continue  # sfondo dai toni caldi unito alle figure: non dice dove sia una testa
        # 1.49.1: un busto (torso nudo, collo separato dall'ombra) ha una testa subito sopra: non e una testa. Era la
        # causa dei volti incollati sul petto nel fumetto di Erik anche con la 1.49.0
        bx0, _, bx1, _ = boxes[k]
        if any(j != k and o[3] < top and top - o[3] <= max(3, (bx1 - bx0) * 0.5) and o[0] <= bx1 and o[2] >= bx0
               and (o[2] - o[0]) < (bx1 - bx0) for j, o in enumerate(boxes)):
            continue
        # la testa e la parte alta della macchia: alta quanto e larga la macchia nelle sue prime righe
        # 1.49.1: la testa finisce dove la macchia si allarga di colpo (spalle, busto nudo): prima si prendeva la
        # larghezza del primo quarto della macchia e testa e busto diventavano un'unica "testa" enorme sul petto
        width, wmax = 1, 1
        for yy in range(top, ys.max() + 1):
            row = xs[ys == yy]
            if not len(row):
                continue
            rw = row.max() - row.min() + 1
            if yy - top >= max(2, wmax * 0.7) and rw > wmax * 1.45:
                break
            wmax = max(wmax, rw)
            width = wmax
        side = max(3, min(width * 1.2, ys.max() - top + 1))
        head = pts[ys <= top + side]
        hx = head[:, 1].mean()
        hy = top + side / 2
        ratio = (ys.max() - top + 1) / max(1, xs.max() - xs.min() + 1)
        if ratio < 0.35:  # macchia larga e bassa (braccio steso, sfondo color pelle): non e una testa
            continue
        b = {"x": float(hx / w), "y": float(hy / h), "r": float(side / 2 / h), "area": len(head)}
        b["detail"] = _detail(img, b["x"], b["y"], b["r"])
        if b["detail"] < DETAIL_MIN:
            continue
        out.append(b)
    out.sort(key=lambda b: -b["area"])
    return out[:limit]


def load(path: str | Path) -> Image.Image | None:
    try:
        with Image.open(path) as im:
            return im.convert("RGB")
    except Exception:  # noqa: BLE001
        return None


def coverage(m: np.ndarray, box: tuple[float, float, float, float]) -> float:
    """Frazione di pelle dentro un riquadro (frazioni dell'immagine x0, y0, x1, y1)."""
    h, w = m.shape
    x0, y0, x1, y1 = (int(round(box[0] * w)), int(round(box[1] * h)), int(round(box[2] * w)), int(round(box[3] * h)))
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(w, max(x0 + 1, x1)), min(h, max(y0 + 1, y1))
    return float(m[y0:y1, x0:x1].mean()) if (x1 > x0 and y1 > y0) else 0.0
