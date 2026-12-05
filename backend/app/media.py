"""Timeline video/audio e render master con FFmpeg (sez. 18)."""

from __future__ import annotations

import json

from . import core, exporters, providers, settings
from .errors import InvalidInput, NotFound


def timeline(pid, kind="video", name="Master"):
    row = core.one("SELECT * FROM media_timelines WHERE project_id=? AND kind=?", (pid, kind))
    if row:
        return row
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO media_timelines VALUES(?,?,?,?,?,?,?,?)",
        (i, pid, kind, name, "draft", json.dumps({"fps": 24, "resolution": "1920x1080"}), t, t),
    )
    return core.one("SELECT * FROM media_timelines WHERE id=?", (i,))


def clips(pid):
    tl = timeline(pid)
    return core.rows(
        "SELECT c.*,a.name asset_name,a.type asset_type FROM media_clips c LEFT JOIN assets a ON a.id=c.asset_id "
        "WHERE c.timeline_id=? ORDER BY c.track,c.ordinal",
        (tl["id"],),
    )


def add_clip(pid, asset_id, track="video", duration=5, start=0.0):
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (asset_id, pid))
    if not a:
        raise NotFound("Asset non trovato nel progetto")
    if track not in ("video", "audio", "music", "voice"):
        raise InvalidInput("Traccia non valida (video, audio, music, voice)")
    tl = timeline(pid)
    n = core.one(
        "SELECT COALESCE(MAX(ordinal),0)+1 AS n FROM media_clips WHERE timeline_id=? AND track=?", (tl["id"], track)
    )["n"]
    i = core.uid()
    core.exec(
        "INSERT INTO media_clips VALUES(?,?,?,?,?,?,?,?,?)",
        (i, tl["id"], track, n, asset_id, start, duration, "[]", "{}"),
    )
    return core.one("SELECT * FROM media_clips WHERE id=?", (i,))


def update_clip(pid, clip_id, x):
    c = core.one(
        "SELECT c.* FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id WHERE c.id=? AND t.project_id=?",
        (clip_id, pid),
    )
    if not c:
        raise NotFound("Clip non trovata")
    meta = json.loads(c["metadata_json"] or "{}")
    for k in ("trim_in", "trim_out", "fade_in", "fade_out", "volume"):
        if k in x and x[k] is not None:
            meta[k] = float(x[k])
    core.exec(
        "UPDATE media_clips SET ordinal=?,duration_seconds=?,metadata_json=? WHERE id=?",
        (
            int(x.get("ordinal", c["ordinal"])),
            float(x.get("duration", c["duration_seconds"])),
            json.dumps(meta),
            clip_id,
        ),
    )
    return core.one("SELECT * FROM media_clips WHERE id=?", (clip_id,))


def remove_clip(pid, clip_id):
    core.exec(
        "DELETE FROM media_clips WHERE id=? AND timeline_id IN (SELECT id FROM media_timelines WHERE project_id=?)",
        (clip_id, pid),
    )
    return True


def render(pid, width=1280, height=720, fps=24, mix_session_id=None):
    """Montaggio: ogni clip video viene tagliata, scalata/letterbox e portata allo stesso fps;
    le tracce audio/musica/voce vengono miscelate sotto il video. Output H.264/AAC MP4."""
    rows = core.rows(
        "SELECT c.*,a.path,a.type FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
        "LEFT JOIN assets a ON a.id=c.asset_id WHERE t.project_id=? ORDER BY c.track,c.ordinal",
        (pid,),
    )
    video = [r for r in rows if r["track"] == "video" and r["path"]]
    audio = [r for r in rows if r["track"] in ("audio", "music", "voice") and r["path"]]
    mix_master = None
    if mix_session_id:  # colonna sonora dal mixer multitraccia: sostituisce le tracce audio della timeline
        from . import mixer

        mix_master = mixer.master_path(pid, mix_session_id)
        audio = []
    if not video:
        raise InvalidInput("Aggiungi almeno una clip video alla timeline")
    ff = providers.ffmpeg()
    args, filters, vlabels = [], [], []
    for i, c in enumerate(video):
        meta = json.loads(c["metadata_json"] or "{}")
        src = core.resolve(c["path"])
        if c["type"] == "image":
            args += ["-loop", "1", "-t", str(c["duration_seconds"] or 5), "-i", str(src)]
        else:
            args += ["-i", str(src)]
        trim = ""
        if meta.get("trim_in") or meta.get("trim_out"):
            end = f":end={meta['trim_out']}" if meta.get("trim_out") else ""
            trim = f"trim=start={meta.get('trim_in', 0)}{end},setpts=PTS-STARTPTS,"
        fade = ""
        if meta.get("fade_in"):
            fade += f",fade=t=in:st=0:d={meta['fade_in']}"
        filters.append(
            f"[{i}:v]{trim}scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p{fade}[v{i}]"
        )
        vlabels.append(f"[v{i}]")
    filters.append("".join(vlabels) + f"concat=n={len(vlabels)}:v=1:a=0[vout]")
    base = len(video)
    alabels = []
    for j, c in enumerate(audio):
        meta = json.loads(c["metadata_json"] or "{}")
        args += ["-i", str(core.resolve(c["path"]))]
        delay = int(float(c["start_seconds"] or 0) * 1000)
        vol = meta.get("volume", 1.0 if c["track"] != "music" else 0.6)
        filters.append(f"[{base + j}:a]adelay={delay}|{delay},volume={vol}[a{j}]")
        alabels.append(f"[a{j}]")
    if mix_master is not None:
        args += ["-i", str(mix_master)]
        filters.append(f"[{base}:a]aformat=sample_rates=48000:channel_layouts=stereo[a0]")
        alabels = ["[a0]"]
    maps = ["-map", "[vout]"]
    if mix_master is not None:
        filters.append("[a0]anull[aout]")
        maps += ["-map", "[aout]", "-c:a", "aac", "-b:a", "256k", "-shortest"]
    elif alabels:
        filters.append("".join(alabels) + f"amix=inputs={len(alabels)}:normalize=0,alimiter=limit=0.95[aout]")
        maps += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-shortest"]
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / "master.mp4"
    ff.run(
        {
            "capability": "video.render",
            "args": [
                "-y",
                *args,
                "-filter_complex",
                ";".join(filters),
                *maps,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-movflags",
                "+faststart",
                str(f),
            ],
        },
        project_id=pid,
    )
    info = ff.probe(f)
    dur = float((info.get("format") or {}).get("duration") or 0)
    return exporters.register(
        pid,
        "video_master",
        "Video master MP4",
        f,
        {
            "clips": len(video),
            "audio_tracks": len(audio),
            "mix_session": mix_session_id,
            "duration_s": round(dur, 2),
            "resolution": f"{width}x{height}",
            "fps": fps,
        },
    )
