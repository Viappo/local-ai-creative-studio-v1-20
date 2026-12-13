"""Storia animata su qualsiasi PC: fotogrammi SDXL animati con un movimento di camera (effetto Ken Burns).

I modelli video (Wan) richiedono una GPU NVIDIA con CUDA. Sulle schede AMD (ROCm/DirectML) e sulla CPU lo Studio
disegna un fotogramma per inquadratura con lo stesso workflow immagini del fumetto e lo trasforma in una clip con
FFmpeg: carrello avanti/indietro, panoramica, tilt o gru secondo la grammatica dell'inquadratura, alla durata della
narrazione. Su NVIDIA le inquadrature restano video veri; se una ripresa video fallisce si usa comunque questa via,
cosi il film arriva sempre in fondo.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from . import assets, comfy_runtime, comic_batch, core, providers, settings
from .errors import EngineNotInstalled

OUT_W, OUT_H, FPS = 1280, 720, 24

# movimento dell'inquadratura -> (zoom, x, y) per zoompan; u = avanzamento 0..1
_MOVES = {
    "zoom_in": ("1+0.18*u", "c", "c"),
    "dolly_in": ("1+0.15*u", "c", "c"),
    "dolly_out": ("1.18-0.15*u", "c", "c"),
    "pan": ("1.15", "u", "c"),
    "tracking": ("1.15", "1-u", "c"),
    "tilt": ("1.15", "c", "1-u"),
    "crane": ("1.15", "c", "u"),
    "orbit": ("1.12+0.05*u", "u", "c"),
    "handheld": ("1.1+0.02*sin(on/7)", "0.5+0.04*sin(on/11)", "0.5+0.04*cos(on/13)"),
    "static": ("1+0.06*u", "c", "c"),
}


def still_values() -> tuple[dict, int]:
    """Dimensioni e passi del fotogramma secondo la modalita di ComfyUI (CPU: piu piccolo e meno passi)."""
    if comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2:
        return {"width": 896, "height": 512, "steps": 18}, 3600
    if comfy_runtime.level() == 1:
        return {"width": 1344, "height": 768}, 1800
    return {"width": 1344, "height": 768}, 900


def ensure_still(pid, shot: dict, style_hint: str = "") -> str:
    """Fotogramma dell'inquadratura (storyboard): lo disegna se manca, scendendo di livello se la GPU si blocca."""
    if shot.get("storyboard_asset_id"):
        return shot["storyboard_asset_id"]
    from . import storyboard

    last = None
    for _ in range(3):  # GPU -> GPU sicura -> CPU
        values, timeout = still_values()
        try:
            r = storyboard.generate_frame(pid, shot["id"], timeout=timeout, values=values, style_hint=style_hint)
            return r["asset"]["id"]
        except Exception as e:  # noqa: BLE001
            msg = getattr(e, "message", str(e))
            last = e
            if comfy_runtime.is_gpu_crash(msg) and comfy_runtime.level() < 2 and comfy_runtime.degrade(msg)["ok"]:
                continue
            raise
    raise last  # type: ignore[misc]


def _expr(v: str, axis: str) -> str:
    size = "iw" if axis == "x" else "ih"
    if v == "c":
        return f"{size}/2-({size}/zoom/2)"
    return f"({size}-{size}/zoom)*({v})"


def kenburns_filter(movement: str, frames: int) -> str:
    z, x, y = _MOVES.get(movement or "static", _MOVES["static"])
    u = f"(on/{max(1, frames - 1)})"
    z, x, y = (s.replace("u", u) if s not in ("c",) else s for s in (z, x, y))
    # immagine ingrandita prima dello zoompan: il movimento resta fluido (niente scatti di un pixel)
    return (
        f"scale={OUT_W * 2}:{OUT_H * 2}:force_original_aspect_ratio=increase,crop={OUT_W * 2}:{OUT_H * 2},"
        f"zoompan=z='{z}':x='{_expr(x, 'x')}':y='{_expr(y, 'y')}':d={frames}:s={OUT_W}x{OUT_H}:fps={FPS},"
        "format=yuv420p"
    )


def clip_from_still(pid, shot: dict, still_asset_id: str, duration: float) -> dict:
    a = core.one("SELECT path FROM assets WHERE id=?", (still_asset_id,))
    if not a:
        raise EngineNotInstalled("Fotogramma dell'inquadratura non trovato")
    frames = max(FPS, int(round(float(duration) * FPS)))
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        out = Path(tmp) / "clip.mp4"
        providers.ffmpeg().run(
            {
                "capability": "video.render",
                "args": [
                    "-y",
                    "-i",
                    str(core.resolve(a["path"])),
                    "-vf",
                    kenburns_filter(shot.get("movement") or "static", frames),
                    "-frames:v",
                    str(frames),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "20",
                    "-movflags",
                    "+faststart",
                    str(out),
                ],
                "timeout": 1800,
            },
            project_id=pid,
        )
        clip = assets.ingest(
            pid,
            f"shot_{shot['ordinal']:03d}_motion.mp4",
            out.read_bytes(),
            "video/mp4",
            "generated-local",
            {"shot_id": shot["id"], "mode": "motion", "movement": shot.get("movement"), "source": still_asset_id},
        )
    assets.lineage(pid, still_asset_id, clip["id"], "animated")
    return clip


def make_shot(pid, shot: dict, duration: float, style_hint: str = "") -> dict:
    still = ensure_still(pid, shot, style_hint)
    clip = clip_from_still(pid, shot, still, duration)
    core.exec(
        "UPDATE video_shots SET asset_id=?,status='generated',error=NULL,fps=?,frames=?,duration_s=?,updated_at=? "
        "WHERE id=?",
        (clip["id"], FPS, int(round(duration * FPS)), round(duration, 3), core.now(), shot["id"]),
    )
    try:
        from . import proxies

        proxies.ensure(pid, clip["id"])
    except Exception:  # noqa: BLE001 - il proxy si rifa in montaggio
        pass
    return clip
