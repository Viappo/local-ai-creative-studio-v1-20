"""Movimento di camera in profondita (parallasse 2.5D) per le inquadrature senza video AI (1.43.0).

Sul fisso AMD, quando ComfyUI lavora sulla CPU o LTX-Video non c'e, le inquadrature erano fotogrammi chiave
img2img uniti dall'interpolazione: i personaggi "si deformavano" da una posa all'altra invece di muoversi, e non
sembrava una ripresa vera. Qui, come nei documentari e nei trailer professionali:

- Depth Anything V2 Small (Apache-2.0, 100 MB) stima la profondita del fotogramma (con il Python di ComfyUI);
- la camera si muove davvero nello spazio: carrellata avanti, laterale, orbita, gru. Cio che e vicino si sposta piu
  di cio che e lontano, i personaggi si staccano dallo sfondo;
- movimento con accelerazione e frenata dolci, piccola vibrazione della camera a mano se richiesta;
- costa pochi secondi per inquadratura anche sulla CPU, e risparmia i fotogrammi chiave img2img (uno per
  inquadratura in meno da disegnare).
Senza il modello o senza il Python di ComfyUI si torna ai fotogrammi chiave come prima.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from . import assets, core, providers, settings

W, H, FPS = 1280, 720, 24
MODEL_FILES = ("config.json", "preprocessor_config.json", "model.safetensors")


def model_dir() -> Path:
    return settings.path("models") / "depth" / "depth-anything-v2-small"


def comfy_python() -> str | None:
    from . import comfy_doctor

    py = (comfy_doctor._lock_entry() or {}).get("python")
    return py if py and Path(py).exists() else None


def available() -> bool:
    if str(settings.get("video", "parallax") or "on").lower() == "off":
        return False
    return all((model_dir() / f).exists() for f in MODEL_FILES) and comfy_python() is not None


_tried_download = False


def ensure_model() -> bool:
    """1.45: se manca il modello della profondita (100 MB) lo scarica da solo, una volta per avvio. Sul PC di Stefano
    AGGIORNA.bat non era stato rilanciato dopo la 1.43 e il corto ripiegava sulle immagini ferme."""
    global _tried_download
    if available() or _tried_download or str(settings.get("video", "parallax") or "on").lower() == "off":
        return available()
    _tried_download = True
    from . import model_manager

    model_manager.ensure(["depth-anything-v2-small"])
    return available()


def depth_asset(pid, still_asset_id: str) -> str:
    """Mappa di profondita del fotogramma (si calcola una volta e si riusa)."""
    r = core.one(
        "SELECT child_asset_id FROM asset_lineage WHERE project_id=? AND parent_asset_id=? AND relation='depth' "
        "ORDER BY created_at DESC LIMIT 1", (pid, still_asset_id))
    if r and core.one("SELECT id FROM assets WHERE id=?", (r["child_asset_id"],)):
        return r["child_asset_id"]
    a = core.one("SELECT path,name FROM assets WHERE id=?", (still_asset_id,))
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        out = Path(tmp) / "profondita.png"
        worker = Path(__file__).with_name("depth_worker.py")
        p = subprocess.run([comfy_python(), str(worker), str(model_dir()), str(core.resolve(a["path"])), str(out)],
                           capture_output=True, text=True, timeout=900)
        if p.returncode or not out.exists():
            raise RuntimeError("mappa di profondita non riuscita: " + (p.stderr or p.stdout or "?").strip()[-300:])
        d = assets.ingest(pid, f"{Path(a['name']).stem}_profondita.png", out.read_bytes(), "image/png",
                          "generated-local", {"depth_of": still_asset_id, "model": "depth-anything-v2-small"})
    assets.lineage(pid, still_asset_id, d["id"], "depth")
    return d["id"]


def _ease(t: np.ndarray | float) -> float:
    return t * t * (3 - 2 * t)  # parte e frena dolcemente, come un carrello vero


def _cover(img: Image.Image, w: int, h: int) -> Image.Image:
    r = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * r)), max(h, round(img.height * r))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def render(still: Path, depth: Path, movement: str, frames: int, out: Path, strength: float = 1.0) -> None:
    """Scrive la clip MP4 (H.264 yuv420p, 24 fps) con la camera che si muove nella profondita del fotogramma."""
    S = 2  # sorgente al doppio della risoluzione: campionamento fine senza interpolazione costosa
    src = np.asarray(_cover(Image.open(still).convert("RGB"), W * S, H * S), dtype=np.uint8)
    dimg = Image.open(depth).convert("L").resize((src.shape[1], src.shape[0]), Image.BILINEAR)
    dimg = dimg.filter(ImageFilter.GaussianBlur(radius=6 * S))  # bordi morbidi: niente strappi ai contorni
    d = np.asarray(dimg.resize((W, H), Image.BILINEAR), dtype=np.float32) / 255.0  # 1 = vicino
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    u, v = xs / (W - 1) - 0.5, ys / (H - 1) - 0.5  # -0.5..0.5 rispetto al centro
    k = float(strength)
    base = 1.07  # leggero ingrandimento: i bordi non si vedono mai
    mv = (movement or "static").lower()
    exe = providers.ffmpeg().exe()
    p = subprocess.Popen(
        [exe, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(out)],
        stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for i in range(frames):
            t = _ease(i / max(1, frames - 1))
            zoom = np.float32(base)
            dx = np.zeros_like(u)
            dy = np.zeros_like(v)
            if mv in ("dolly_in", "zoom_in", "static", "handheld"):
                amt = {"dolly_in": 0.12, "zoom_in": 0.14, "static": 0.08, "handheld": 0.05}[mv] * k
                zoom = base * (1 + t * amt * (0.45 + 0.9 * d))  # il vicino si avvicina piu dello sfondo
            elif mv == "dolly_out":
                zoom = base * (1 + (1 - t) * 0.12 * k * (0.45 + 0.9 * d))
            elif mv in ("pan", "tracking"):
                sgn = 1 if mv == "pan" else -1
                dx = sgn * (t - 0.5) * 0.07 * k * (0.25 + 1.1 * d)
            elif mv in ("tilt", "crane"):
                sgn = 1 if mv == "crane" else -1
                dy = sgn * (t - 0.5) * 0.06 * k * (0.25 + 1.1 * d)
                zoom = base * (1 + t * 0.03 * k)
            elif mv == "orbit":
                dx = (t - 0.5) * 0.09 * k * (d - 0.45)  # vicino e lontano vanno in direzioni opposte
                zoom = base * (1 + t * 0.05 * k * d)
            if mv == "handheld":
                dx = dx + 0.004 * np.sin(i / 7.0) + 0.002 * np.sin(i / 3.1)
                dy = dy + 0.004 * np.cos(i / 9.0)
            sx = ((u / zoom - dx + 0.5) * (W * S - 1)).astype(np.int32)
            sy = ((v / zoom - dy + 0.5) * (H * S - 1)).astype(np.int32)
            np.clip(sx, 0, W * S - 1, out=sx)
            np.clip(sy, 0, H * S - 1, out=sy)
            p.stdin.write(src[sy, sx].tobytes())
        p.stdin.close()
        err = p.stderr.read().decode("utf-8", "replace")
        if p.wait(timeout=600) != 0:
            raise RuntimeError("FFmpeg (parallasse): " + err[-300:])
    finally:
        if p.poll() is None:
            p.kill()


def clip(pid, shot: dict, still_asset_id: str, duration: float) -> dict:
    """Clip dell'inquadratura con la camera in profondita; salvata come asset (come motion.clip_from_still)."""
    a = core.one("SELECT path FROM assets WHERE id=?", (still_asset_id,))
    dep = core.one("SELECT path FROM assets WHERE id=?", (depth_asset(pid, still_asset_id),))
    frames = max(FPS, int(round(float(duration) * FPS)))
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        out = Path(tmp) / "clip.mp4"
        render(core.resolve(a["path"]), core.resolve(dep["path"]), shot.get("movement") or "dolly_in", frames, out)
        bad = providers.ffmpeg().integrity(out)
        if bad:
            raise RuntimeError(f"clip in profondita rovinata: {bad[0]}")
        c = assets.ingest(pid, f"shot_{shot['ordinal']:03d}_3d.mp4", out.read_bytes(), "video/mp4", "generated-local",
                          {"shot_id": shot["id"], "mode": "parallax", "movement": shot.get("movement"),
                           "source": still_asset_id})
    assets.lineage(pid, still_asset_id, c["id"], "animated")
    return c
