"""Proxy di montaggio (sez. 18): copie leggere (360p, H.264 ultrafast, keyframe ravvicinati) per anteprime
fluide e filmstrip per la timeline. Il master finale usa sempre gli originali."""

from __future__ import annotations

from pathlib import Path

from . import core, providers, settings
from .errors import NotFound

HEIGHT = 360
THUMBS = 8


def _dir(pid) -> Path:
    d = settings.path("exports") / pid / "proxies"
    d.mkdir(parents=True, exist_ok=True)
    return d


def duration(path: Path) -> float:
    info = providers.ffmpeg().probe(path)
    try:
        return float((info.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        return 0.0


def get(pid, asset_id):
    r = core.one("SELECT * FROM media_proxies WHERE asset_id=? AND project_id=?", (asset_id, pid))
    if r and core.resolve(r["path"]).exists():
        return r
    return None


def ensure(pid, asset_id, force=False) -> dict:
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (asset_id, pid))
    if not a:
        raise NotFound("Asset non trovato")
    if not force:
        r = get(pid, asset_id)
        if r:
            return r
    src = core.resolve(a["path"])
    ff = providers.ffmpeg()
    d = _dir(pid)
    strip = d / f"{asset_id}_filmstrip.jpg"
    if a["type"] == "image":
        out = d / f"{asset_id}.jpg"
        ff.run(
            {
                "capability": "video.edit",
                "args": ["-y", "-i", str(src), "-vf", f"scale=-2:{HEIGHT}", "-q:v", "4", str(out)],
            },
            project_id=pid,
        )
        ff.run(
            {
                "capability": "video.edit",
                "args": ["-y", "-i", str(src), "-vf", "scale=160:-2", "-q:v", "5", str(strip)],
            },
            project_id=pid,
        )
        dur, w, h = 0.0, None, HEIGHT
    else:
        out = d / f"{asset_id}.mp4"
        ff.run(
            {
                "capability": "video.edit",
                "args": [
                    "-y",
                    "-i",
                    str(src),
                    "-vf",
                    f"scale=-2:{HEIGHT},format=yuv420p",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "28",
                    "-g",
                    "12",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "96k",
                    "-movflags",
                    "+faststart",
                    str(out),
                ],
            },
            project_id=pid,
        )
        dur = duration(src)
        rate = max(0.01, THUMBS / max(dur, 0.1))
        ff.run(
            {
                "capability": "video.edit",
                "args": [
                    "-y",
                    "-i",
                    str(src),
                    "-vf",
                    f"fps={rate:.4f},scale=160:-2,tile={THUMBS}x1",
                    "-frames:v",
                    "1",
                    "-q:v",
                    "5",
                    str(strip),
                ],
            },
            project_id=pid,
        )
        info = ff.probe(out)
        vs = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
        w, h = vs.get("width"), vs.get("height")
    core.exec(
        "INSERT OR REPLACE INTO media_proxies VALUES(?,?,?,?,?,?,?,?)",
        (
            asset_id,
            pid,
            core.relpath(out),
            w,
            h,
            round(dur, 3),
            core.relpath(strip) if strip.exists() else None,
            core.now(),
        ),
    )
    return get(pid, asset_id)


def ensure_timeline(pid) -> dict:
    done, failed = 0, []
    for c in core.rows(
        "SELECT DISTINCT c.asset_id FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
        "WHERE t.project_id=? AND c.track='video'",
        (pid,),
    ):
        try:
            ensure(pid, c["asset_id"])
            done += 1
        except Exception as e:  # noqa: BLE001
            failed.append({"asset_id": c["asset_id"], "error": getattr(e, "message", str(e))})
    return {"proxies": done, "failed": failed}
