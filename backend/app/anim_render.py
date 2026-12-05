"""Composizione a livelli dell'animazione 2D ("cutout"): sfondo, personaggi, immagini e testi animati per chiavi,
con le bocche sincronizzate sulla voce. Ogni fotogramma e composto con Pillow e il video e codificato con FFmpeg
insieme alle battute nella loro posizione.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import anim_art, animation, core, providers, typeset, video_gen

FIELDS = ("x", "y", "scale", "rotation", "opacity")


def _ease(u, mode):
    if mode == "hold":
        return 0.0
    if mode == "ease":
        return u * u * (3 - 2 * u)
    return u


def state_at(layer, t) -> dict:
    """Parametri del livello al tempo t: base + interpolazione delle chiavi (lineare, morbida o a scatto)."""
    st = dict(layer["params"])
    st["asset_id"] = layer["asset_id"]
    keys = layer["keys"]
    if not keys:
        return st
    for f in FIELDS:
        ks = [k for k in keys if f in k]
        if not ks:
            continue
        if t <= ks[0]["t"]:
            st[f] = ks[0][f]
        elif t >= ks[-1]["t"]:
            st[f] = ks[-1][f]
        else:
            for a, b in zip(ks, ks[1:]):
                if a["t"] <= t <= b["t"]:
                    u = (t - a["t"]) / max(1e-6, b["t"] - a["t"])
                    st[f] = a[f] + (b[f] - a[f]) * _ease(u, b.get("ease", "linear"))
                    break
    swaps = [k for k in keys if k.get("asset_id") and k["t"] <= t]
    if swaps:  # cambio di disegno (posa/espressione) a un istante preciso
        st["asset_id"] = swaps[-1]["asset_id"]
    return st


def mouth_at(layer, t):
    ls = layer.get("lipsync") or {}
    cues = ls.get("cues")
    if not cues:
        return None
    tt = t - float(ls.get("offset", 0))
    if tt < 0 or tt > cues[-1]["end"]:
        return "X"
    for c in cues:
        if c["start"] <= tt < c["end"]:
            return c["value"]
    return "X"


class _Images:
    """Cache dei disegni gia scalati: un livello fermo non viene ricalcolato a ogni fotogramma."""

    def __init__(self, pid):
        self.pid = pid
        self.src = {}

    def get(self, aid):
        if aid not in self.src:
            self.src[aid] = animation._image(self.pid, aid).convert("RGBA")
        return self.src[aid]

    @lru_cache(maxsize=256)  # noqa: B019 - vive solo per la durata di un render
    def scaled(self, aid, w, h, flip, rot):
        im = self.get(aid).resize((max(1, w), max(1, h)), Image.LANCZOS)
        if flip:
            im = im.transpose(Image.FLIP_LEFT_RIGHT)
        if rot:
            im = im.rotate(-rot, resample=Image.BICUBIC, expand=True)
        return im

    @lru_cache(maxsize=64)  # noqa: B019
    def mouth(self, shape, w, colors_json):
        m = anim_art.mouth(shape, **json.loads(colors_json))
        h = max(1, int(w * m.height / m.width))
        return m.resize((max(1, w), h), Image.LANCZOS)


def _paste(canvas, im, cx, cy, opacity, anchor_bottom=False):
    if opacity < 1:
        a = im.getchannel("A").point(lambda v: int(v * max(0.0, opacity)))
        im = im.copy()
        im.putalpha(a)
    x = int(round(cx - im.width / 2))
    y = int(round(cy - (im.height if anchor_bottom else im.height / 2)))
    canvas.alpha_composite(im, (max(0, x), max(0, y)), (max(0, -x), max(0, -y)))


def _font(px):
    try:
        return ImageFont.truetype(str(typeset.FONTS / "Montserrat_700Bold.ttf"), max(8, px))
    except OSError:
        return ImageFont.load_default()


def compose(pid, lays, t, size, cache: _Images, mouth_colors: dict, bg_frames=None) -> Image.Image:
    W, H = size
    canvas = Image.new("RGBA", size, (0, 0, 0, 255))
    for l in lays:
        st = state_at(l, t)
        op = float(st.get("opacity", 1))
        if op <= 0:
            continue
        if l["type"] == "background":
            if bg_frames and l["id"] in bg_frames:
                frames = bg_frames[l["id"]]
                src = Image.open(frames[min(len(frames) - 1, int(t * 24))]).convert("RGBA")
            else:
                src = cache.get(st["asset_id"])
            # lo sfondo copre il fotogramma; scale > 1 e x/y = movimento di camera (zoom e panoramica)
            sc = max(W / src.width, H / src.height) * float(st.get("scale", 1))
            w, h = int(src.width * sc), int(src.height * sc)
            im = src.resize((w, h), Image.LANCZOS) if not bg_frames else src.resize((w, h))
            cx = W / 2 + (0.5 - float(st.get("x", 0.5))) * max(0, w - W) * 2
            cy = H / 2 + (0.5 - float(st.get("y", 0.5))) * max(0, h - H) * 2
            _paste(canvas, im, cx, cy, op)
        elif l["type"] == "text":
            txt = st.get("text") or ""
            if not txt:
                continue
            f = _font(int(H * float(st.get("scale", 0.06))))
            d = ImageDraw.Draw(canvas)
            box = d.textbbox((0, 0), txt, font=f)
            tw, th = box[2] - box[0], box[3] - box[1]
            cx, cy = W * float(st["x"]), H * float(st["y"])
            layer = Image.new("RGBA", (tw + 32, th + 24), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            if st.get("box"):
                ld.rounded_rectangle((0, 0, layer.width - 1, layer.height - 1), radius=10, fill=_rgba(st["box"]))
            ld.text((16, 12 - box[1]), txt, font=f, fill=_rgba(st.get("color") or "#ffffff"))
            _paste(canvas, layer, cx, cy, op)
        else:
            src = cache.get(st["asset_id"])
            h = int(H * float(st.get("scale", 0.8)))
            w = int(src.width * h / src.height)
            flip = bool(st.get("flip"))
            rot = round(float(st.get("rotation", 0)), 1)
            im = cache.scaled(st["asset_id"], w, h, flip, rot)
            cx, cy = W * float(st["x"]), H * float(st["y"])
            anchor_bottom = l["type"] == "character"
            shape = mouth_at(l, t) if l["type"] == "character" else None
            if shape:
                anchor = _mouth_anchor(pid, st["asset_id"])
                if anchor:
                    im = im.copy()
                    mw = max(4, int(w * anchor["w"]))
                    m = cache.mouth(shape, mw, json.dumps(mouth_colors, sort_keys=True))
                    if flip:
                        m = m.transpose(Image.FLIP_LEFT_RIGHT)
                    ax = (1 - anchor["x"]) if flip else anchor["x"]
                    mx, my = int(ax * w - m.width / 2), int(anchor["y"] * h - m.height / 2)
                    if not rot:
                        im.alpha_composite(m, (max(0, mx), max(0, my)), (max(0, -mx), max(0, -my)))
            _paste(canvas, im, cx, cy, op, anchor_bottom)
    return canvas


_ANCHORS: dict = {}


def _mouth_anchor(pid, asset_id):
    """Ancoraggio della bocca del disegno usato (dal model sheet); None = nessuna bocca (es. vista di spalle)."""
    key = (pid, asset_id)
    if key not in _ANCHORS:
        r = core.one("SELECT meta_json FROM anim_sheets WHERE project_id=? AND cutout_asset_id=?", (pid, asset_id))
        _ANCHORS[key] = json.loads(r["meta_json"] or "{}").get("mouth") if r else {"x": 0.5, "y": 0.12, "w": 0.16}
    return _ANCHORS[key]


def _rgba(c):
    c = c.lstrip("#")
    if len(c) == 6:
        c += "ff"
    return tuple(int(c[i : i + 2], 16) for i in (0, 2, 4, 6))


def _palette_colors(pid):
    st = animation.style(pid)
    return anim_art.mouth_colors(st["palette"])


def render_still(pid, shot_id, t=0.0, size=(1280, 720)) -> Image.Image:
    _ANCHORS.clear()
    lays = animation.layers(pid, shot_id)
    img = compose(pid, lays, t, size, _Images(pid), _palette_colors(pid), _video_bg(pid, lays, size, single=t))
    return img.convert("RGB")


def _video_bg(pid, lays, size, fps=24, duration=None, single=None):
    """Sfondi video (es. una ripresa generata): estrae i fotogrammi alla dimensione del render."""
    out = {}
    for l in lays:
        if l["type"] != "background" or not l["asset_id"]:
            continue
        a = animation._asset(pid, l["asset_id"])
        if a["type"] != "video":
            continue
        d = Path(tempfile.mkdtemp(prefix="lacs_bg_"))
        args = ["-y"]
        if single is not None:
            args += ["-ss", f"{single:.3f}"]
        args += [
            "-i",
            str(core.resolve(a["path"])),
            "-vf",
            f"fps={fps},scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase",
        ]
        if single is not None:
            args += ["-frames:v", "1"]
        elif duration:
            args += ["-t", f"{duration:.3f}"]
        args.append(str(d / "b%05d.jpg"))
        providers.ffmpeg().run({"capability": "video.edit", "args": args}, project_id=pid)
        frames = sorted(d.glob("b*.jpg"))
        if frames:
            out[l["id"]] = frames
    return out


def render_shot(pid, shot_id, size=(1280, 720), fps=24) -> dict:
    """Render dell'inquadratura animata: fotogrammi composti, battute del lip sync, MP4 come ripresa dell'inquadratura."""
    _ANCHORS.clear()
    s = video_gen.get_shot(pid, shot_id)
    lays = animation.layers(pid, shot_id)
    if not lays:
        from .errors import InvalidInput

        raise InvalidInput("L'inquadratura non ha livelli: aggiungi sfondo e personaggi")
    dur = max(0.5, float(s["duration_s"] or 3))
    n = int(round(dur * fps))
    tmp = Path(tempfile.mkdtemp(prefix="lacs_anim_"))
    core.exec("UPDATE video_shots SET status='running',error=NULL,updated_at=? WHERE id=?", (core.now(), shot_id))
    try:
        cache = _Images(pid)
        colors = _palette_colors(pid)
        bgv = _video_bg(pid, lays, size, fps, dur)
        for i in range(n):
            compose(pid, lays, i / fps, size, cache, colors, bgv).convert("RGB").save(tmp / f"f{i:05d}.jpg", quality=92)
        voices = [
            (
                core.resolve(animation._asset(pid, l["lipsync"]["audio_asset_id"])["path"]),
                float(l["lipsync"].get("offset", 0)),
            )
            for l in lays
            if (l.get("lipsync") or {}).get("audio_asset_id")
        ]
        out = tmp / "shot.mp4"
        args = ["-y", "-framerate", str(fps), "-i", str(tmp / "f%05d.jpg")]
        for f, _ in voices:
            args += ["-i", str(f)]
        if voices:
            parts = [f"[{i + 1}:a]adelay={int(o * 1000)}:all=1[a{i}]" for i, (_, o) in enumerate(voices)]
            parts.append(
                "".join(f"[a{i}]" for i in range(len(voices))) + f"amix=inputs={len(voices)}:normalize=0,apad,"
                f"atrim=0:{dur:.3f}[aout]"
            )
            args += ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        args += [
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-movflags",
            "+faststart",
            str(out),
        ]
        providers.ffmpeg().run({"capability": "video.render", "args": args}, project_id=pid)
        from . import assets

        a = assets.ingest(
            pid,
            f"shot_{s['ordinal']:03d}_anim.mp4",
            out.read_bytes(),
            "video/mp4",
            "generated-local",
            {"shot_id": shot_id, "mode": "anim", "layers": len(lays), "voices": len(voices), "fps": fps},
        )
    except Exception as e:
        core.exec(
            "UPDATE video_shots SET status='failed',error=?,updated_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), shot_id),
        )
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    core.exec(
        "UPDATE video_shots SET asset_id=?,status='generated',mode='anim',frames=?,fps=?,width=?,height=?,updated_at=? "
        "WHERE id=?",
        (a["id"], n, fps, size[0], size[1], core.now(), shot_id),
    )
    try:
        from . import proxies

        proxies.ensure(pid, a["id"])
    except Exception:  # noqa: BLE001
        pass
    from . import dependencies

    dependencies.refreshed(pid, "video_shot", shot_id)
    return video_gen.get_shot(pid, shot_id)


def preview_png(pid, shot_id, t=0.0, width=640) -> bytes:
    img = render_still(pid, shot_id, t, (width, int(width * 9 / 16)))
    return anim_art.png_bytes(img)


__all__ = ["render_shot", "render_still", "preview_png", "state_at", "mouth_at"]
