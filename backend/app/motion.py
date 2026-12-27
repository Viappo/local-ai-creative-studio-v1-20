"""Storia animata su qualsiasi PC: fotogrammi chiave SDXL animati, con movimento di camera.

Dalla 1.38.1 ogni inquadratura ha piu fotogrammi chiave della stessa scena (il primo disegnato, gli altri in img2img
dal primo: stessi personaggi e luogo, posa e azione che vanno avanti) uniti con l'interpolazione del movimento di
FFmpeg (minterpolate): i personaggi e le cose si muovono davvero, non solo la camera.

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


# fotogrammi chiave in piu per inquadratura (img2img dal primo) e cosa succede in ciascuno
_ACTIONS = (
    ("a moment later, the action unfolds, characters move and change pose, hair and clothes moving", 0.42),
    ("later in the same moment, action progressing, different gesture and expression, dynamic motion", 0.5),
)


def keyframe_count() -> int:
    """Fotogrammi chiave per inquadratura: 3 con la GPU, 2 sulla CPU (ognuno costa quasi un'immagine)."""
    if comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2:
        return 2
    return 3


def keyframes(pid, shot: dict, still_asset_id: str, generate: bool = True) -> list[str]:
    """Il fotogramma dell'inquadratura e quelli chiave successivi (si riusano se gia fatti). Se un fotogramma chiave
    non riesce l'inquadratura si anima con quelli che ci sono: il film non si ferma."""
    from . import assets, storyboard

    keys = [still_asset_id] + [
        r["child_asset_id"]
        for r in core.rows(
            "SELECT child_asset_id FROM asset_lineage WHERE project_id=? AND parent_asset_id=? AND relation='keyframe' "
            "ORDER BY created_at",
            (pid, still_asset_id),
        )
    ]
    want = keyframe_count()
    for action, denoise in _ACTIONS[len(keys) - 1 : want - 1] if generate else ():
        values, timeout = still_values()
        try:
            r = storyboard.generate_frame(
                pid, shot["id"], timeout=timeout, values=values, init_asset_id=still_asset_id, denoise=denoise,
                action=action, save=False,
            )
        except Exception:  # noqa: BLE001 - meglio meno fotogrammi chiave che un film fermo
            break
        assets.lineage(pid, still_asset_id, r["asset"]["id"], "keyframe")
        keys.append(r["asset"]["id"])
    return keys[:want]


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


def animated_filter(movement: str, frames: int) -> str:
    """Fotogrammi chiave -> movimento interpolato (a 640x360: 4 volte piu veloce sulla CPU) -> movimento di camera."""
    z, x, y = _MOVES.get(movement or "static", _MOVES["static"])
    u = f"(on/{max(1, frames - 1)})"
    z, x, y = (s.replace("u", u) if s not in ("c",) else s for s in (z, x, y))
    return (
        "scale=640:360:force_original_aspect_ratio=increase,crop=640:360,"
        f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
        "scale=1920:1080:flags=lanczos,"
        f"zoompan=z='{z}':x='{_expr(x, 'x')}':y='{_expr(y, 'y')}':d=1:s={OUT_W}x{OUT_H}:fps={FPS},"
        f"tpad=stop_mode=clone:stop_duration={frames / FPS + 2:.2f},format=yuv420p"
    )


def clip_from_still(pid, shot: dict, still_asset_id: str, duration: float, keys: list[str] | None = None) -> dict:
    a = core.one("SELECT path FROM assets WHERE id=?", (still_asset_id,))
    if not a:
        raise EngineNotInstalled("Fotogramma dell'inquadratura non trovato")
    frames = max(FPS, int(round(float(duration) * FPS)))
    paths = [core.resolve(x["path"]) for k in (keys or [still_asset_id])
             if (x := core.one("SELECT path FROM assets WHERE id=?", (k,))) and core.resolve(x["path"]).exists()]
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        out = Path(tmp) / "clip.mp4"
        if len(paths) >= 2:  # i fotogrammi chiave come sequenza a passo costante, l'ultimo ripetuto per arrivare in fondo
            from PIL import Image

            for i, pth in enumerate([*paths, paths[-1]]):
                Image.open(pth).convert("RGB").save(Path(tmp) / f"k{i}.png")
            step = float(duration) / (len(paths) - 1)
            source = ["-framerate", f"{1 / step:.6f}", "-i", str(Path(tmp) / "k%d.png")]
            vf = animated_filter(shot.get("movement") or "static", frames)
        else:
            source = ["-i", str(core.resolve(a["path"]))]
            vf = kenburns_filter(shot.get("movement") or "static", frames)
        providers.ffmpeg().run(
            {
                "capability": "video.render",
                "args": [
                    "-y",
                    *source,
                    "-vf",
                    vf,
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
            {"shot_id": shot["id"], "mode": "keyframes" if len(paths) >= 2 else "motion",
             "movement": shot.get("movement"), "source": still_asset_id, "keyframes": len(paths)},
        )
    assets.lineage(pid, still_asset_id, clip["id"], "animated")
    return clip


def make_shot(pid, shot: dict, duration: float, style_hint: str = "") -> dict:
    still = ensure_still(pid, shot, style_hint)
    clip = None
    from . import parallax

    if parallax.ensure_model():
        # 1.43: camera che si muove nella profondita del fotogramma (niente fotogrammi che si deformano)
        try:
            clip = parallax.clip(pid, shot, still, duration)
        except Exception:  # noqa: BLE001 - profondita non riuscita: fotogrammi chiave come prima
            clip = None
    if clip is None:
        keys = keyframes(pid, shot, still)
        clip = clip_from_still(pid, shot, still, duration, keys)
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
