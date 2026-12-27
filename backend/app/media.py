"""Timeline video/audio, montaggio e master con FFmpeg (sez. 18).

- Clip video in sequenza: rifilatura (trim in/out), divisione, riordino, dissolvenze, transizioni tra clip
  (xfade: dissolvenza incrociata, al nero/bianco, tendine, scorrimenti, iris), cartelli di testo.
- Tracce audio/musica/voce posizionate nel tempo, oppure una sessione del mixer come colonna sonora.
- Anteprima veloce dai proxy (360p) e master finale dagli originali su preset di consegna.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from . import assets, core, exporters, providers, settings
from .errors import InvalidInput, NotFound

TRANSITIONS = ("cut", "dissolve", "fadeblack", "fadewhite", "wipeleft", "wiperight", "slideleft", "circleopen")
PRESETS = {
    "web1080": {
        "label": "Web 1080p (H.264, -14 LUFS)",
        "size": (1920, 1080),
        "fps": 24,
        "crf": 18,
        "lufs": -14,
        "tp": -1,
        "fit": "pad",
    },
    "hd720": {
        "label": "HD 720p (H.264, -14 LUFS)",
        "size": (1280, 720),
        "fps": 24,
        "crf": 20,
        "lufs": -14,
        "tp": -1,
        "fit": "pad",
    },
    "vertical": {
        "label": "Verticale 9:16 per social (1080x1920)",
        "size": (1080, 1920),
        "fps": 30,
        "crf": 19,
        "lufs": -14,
        "tp": -1,
        "fit": "crop",
    },
    "square": {
        "label": "Quadrato 1:1 (1080x1080)",
        "size": (1080, 1080),
        "fps": 30,
        "crf": 19,
        "lufs": -14,
        "tp": -1,
        "fit": "crop",
    },
    "film1080": {
        "label": "Film 1080p (dialoghi -24 LKFS)",
        "size": (1920, 1080),
        "fps": 24,
        "crf": 17,
        "lufs": -24,
        "tp": -2,
        "fit": "pad",
    },
}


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
    out = core.rows(
        "SELECT c.*,a.name asset_name,a.type asset_type,p.path proxy_path,p.filmstrip_path FROM media_clips c "
        "LEFT JOIN assets a ON a.id=c.asset_id LEFT JOIN media_proxies p ON p.asset_id=c.asset_id "
        "WHERE c.timeline_id=? ORDER BY c.track,c.ordinal",
        (tl["id"],),
    )
    for c in out:
        c["meta"] = json.loads(c["metadata_json"] or "{}")
    return out


def _source_duration(a) -> float:
    if a["type"] != "video":
        return 0.0
    from . import proxies

    return proxies.duration(core.resolve(a["path"]))


def add_clip(pid, asset_id, track="video", duration=None, start=0.0, position=None):
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (asset_id, pid))
    if not a:
        raise NotFound("Asset non trovato nel progetto")
    if track not in ("video", "audio", "music", "voice"):
        raise InvalidInput("Traccia non valida (video, audio, music, voice)")
    if track == "video" and a["type"] not in ("video", "image"):
        raise InvalidInput("Sulla traccia video vanno video o immagini")
    if duration is None:
        duration = _source_duration(a) or 4.0
    tl = timeline(pid)
    last = core.one(
        "SELECT COALESCE(MAX(ordinal),0) AS n FROM media_clips WHERE timeline_id=? AND track=?", (tl["id"], track)
    )["n"]
    n = last + 1
    if position is not None and 1 <= int(position) <= last:
        n = int(position)
        core.exec(
            "UPDATE media_clips SET ordinal=ordinal+1 WHERE timeline_id=? AND track=? AND ordinal>=?",
            (tl["id"], track, n),
        )
    i = core.uid()
    core.exec(
        "INSERT INTO media_clips VALUES(?,?,?,?,?,?,?,?,?)",
        (i, tl["id"], track, n, asset_id, start, float(duration), "[]", "{}"),
    )
    if track == "video":
        try:
            from . import proxies

            proxies.ensure(pid, asset_id)
        except Exception:  # noqa: BLE001 - il proxy si puo rigenerare dopo
            pass
    return core.one("SELECT * FROM media_clips WHERE id=?", (i,))


def _clip(pid, clip_id):
    c = core.one(
        "SELECT c.*,a.type asset_type,a.path FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
        "LEFT JOIN assets a ON a.id=c.asset_id WHERE c.id=? AND t.project_id=?",
        (clip_id, pid),
    )
    if not c:
        raise NotFound("Clip non trovata")
    return c


def update_clip(pid, clip_id, x):
    c = _clip(pid, clip_id)
    meta = json.loads(c["metadata_json"] or "{}")
    for k in ("trim_in", "trim_out", "fade_in", "fade_out", "volume", "transition_s"):
        if k in x and x[k] is not None:
            meta[k] = float(x[k])
    if x.get("transition") is not None:
        if x["transition"] not in TRANSITIONS:
            raise InvalidInput("Transizione: " + ", ".join(TRANSITIONS))
        meta["transition"] = x["transition"]
    if meta.get("trim_out") is not None and meta.get("trim_in") is not None and meta["trim_out"] <= meta["trim_in"]:
        raise InvalidInput("Il punto di uscita deve venire dopo quello di entrata")

    def pick(k, cur):
        return cur if x.get(k) is None else x[k]

    dur = float(pick("duration", c["duration_seconds"]))
    if dur <= 0:
        raise InvalidInput("Durata non valida")
    core.exec(
        "UPDATE media_clips SET ordinal=?,start_seconds=?,duration_seconds=?,metadata_json=? WHERE id=?",
        (
            int(pick("ordinal", c["ordinal"])),
            float(pick("start", c["start_seconds"] or 0)),
            dur,
            json.dumps(meta),
            clip_id,
        ),
    )
    return core.one("SELECT * FROM media_clips WHERE id=?", (clip_id,))


def remove_clip(pid, clip_id):
    c = core.one(
        "SELECT c.* FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id WHERE c.id=? AND t.project_id=?",
        (clip_id, pid),
    )
    core.exec(
        "DELETE FROM media_clips WHERE id=? AND timeline_id IN (SELECT id FROM media_timelines WHERE project_id=?)",
        (clip_id, pid),
    )
    if c:
        core.exec(
            "UPDATE media_clips SET ordinal=ordinal-1 WHERE timeline_id=? AND track=? AND ordinal>?",
            (c["timeline_id"], c["track"], c["ordinal"]),
        )
    return True


def move_clip(pid, clip_id, position: int):
    c = _clip(pid, clip_id)
    rows = core.rows(
        "SELECT id FROM media_clips WHERE timeline_id=? AND track=? ORDER BY ordinal", (c["timeline_id"], c["track"])
    )
    ids = [r["id"] for r in rows if r["id"] != clip_id]
    position = max(1, min(len(ids) + 1, int(position)))
    ids.insert(position - 1, clip_id)
    for i, cid in enumerate(ids, 1):
        core.exec("UPDATE media_clips SET ordinal=? WHERE id=?", (i, cid))
    return clips(pid)


def split_clip(pid, clip_id, at: float):
    """Divide la clip al secondo 'at' (dal suo inizio visibile): due clip contigue con rifilature complementari."""
    c = _clip(pid, clip_id)
    if c["track"] != "video":
        raise InvalidInput("La divisione vale per le clip video")
    dur = float(c["duration_seconds"])
    at = float(at)
    if not 0.2 <= at <= dur - 0.2:
        raise InvalidInput(f"Punto di divisione tra 0,2 e {dur - 0.2:.1f} s")
    meta = json.loads(c["metadata_json"] or "{}")
    tin = float(meta.get("trim_in", 0))
    first = {**meta, "trim_out": round(tin + at, 3), "fade_out": 0, "transition": "cut"}
    second = {**meta, "trim_in": round(tin + at, 3), "fade_in": 0}
    if c["asset_type"] == "image":
        first.pop("trim_out")
        second.pop("trim_in")
    core.exec(
        "UPDATE media_clips SET duration_seconds=?,metadata_json=? WHERE id=?",
        (round(at, 3), json.dumps(first), clip_id),
    )
    core.exec(
        "UPDATE media_clips SET ordinal=ordinal+1 WHERE timeline_id=? AND track=? AND ordinal>?",
        (c["timeline_id"], c["track"], c["ordinal"]),
    )
    nid = core.uid()
    core.exec(
        "INSERT INTO media_clips VALUES(?,?,?,?,?,?,?,?,?)",
        (
            nid,
            c["timeline_id"],
            c["track"],
            c["ordinal"] + 1,
            c["asset_id"],
            0,
            round(dur - at, 3),
            "[]",
            json.dumps(second),
        ),
    )
    return [
        core.one("SELECT * FROM media_clips WHERE id=?", (clip_id,)),
        core.one("SELECT * FROM media_clips WHERE id=?", (nid,)),
    ]


def title_card(pid, text, subtitle="", duration=3.0, position=None, bg="#000000", fg="#FFFFFF"):
    """Cartello di testo (titolo, didascalia, 'Tre giorni dopo...') come clip immagine 1920x1080."""
    from PIL import Image, ImageDraw, ImageFont

    from .typeset import FONTS

    if not (text or "").strip():
        raise InvalidInput("Scrivi il testo del cartello")
    W, H = 1920, 1080
    im = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(im)
    big = ImageFont.truetype(str(FONTS / "Montserrat_600SemiBold.ttf"), 84)
    small = ImageFont.truetype(str(FONTS / "EBGaramond_400Regular_Italic.ttf"), 52)
    lines = _wrap(d, text.strip(), big, W - 300)
    sub = _wrap(d, subtitle.strip(), small, W - 400) if subtitle else []
    hb = [d.textbbox((0, 0), ln, font=big) for ln in lines]
    hs = [d.textbbox((0, 0), ln, font=small) for ln in sub]
    total = sum(b[3] - b[1] + 24 for b in hb) + (sum(b[3] - b[1] + 16 for b in hs) + 40 if sub else 0)
    y = (H - total) / 2
    for ln, b in zip(lines, hb):
        d.text(((W - (b[2] - b[0])) / 2, y - b[1]), ln, font=big, fill=fg)
        y += b[3] - b[1] + 24
    y += 40
    for ln, b in zip(sub, hs):
        d.text(((W - (b[2] - b[0])) / 2, y - b[1]), ln, font=small, fill=fg)
        y += b[3] - b[1] + 16
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        f = Path(tmp) / "card.png"
        im.save(f)
        a = assets.ingest(
            pid, f"cartello_{text[:24]}.png", f.read_bytes(), "image/png", "generated-local", {"title_card": text}
        )
    return add_clip(pid, a["id"], "video", float(duration), position=position)


def _wrap(d, text, font, width):
    out, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= width:
            cur = t
        else:
            if cur:
                out.append(cur)
            cur = w
    if cur:
        out.append(cur)
    return out


def rough_cut(pid, replace=True) -> dict:
    """Primo montaggio: le inquadrature generate in ordine di shot list, con le transizioni decise in decoupage."""
    from . import video_gen

    tl = timeline(pid)
    sh = [s for s in video_gen.shots(pid) if s["asset_id"] and s["status"] == "generated"]
    if not sh:
        raise InvalidInput("Nessuna inquadratura generata", hint="Genera le inquadrature dallo shot list")
    if replace:
        core.exec("DELETE FROM media_clips WHERE timeline_id=? AND track='video'", (tl["id"],))
    for s in sh:
        c = add_clip(pid, s["asset_id"], "video")
        update_clip(pid, c["id"], {"transition": s["transition"] or "cut", "transition_s": s["transition_s"] or 0.5})
    return {"clips": len(sh), "timeline": clips(pid)}


# --------------------------------------------------------------------------- rendering
def _video_chain(i, c, meta, w, h, fps, fit):
    d = float(c["duration_seconds"])
    trim = ""
    if c["type"] != "image":
        tin = float(meta.get("trim_in", 0))
        trim = f"trim=start={tin}:duration={d},setpts=PTS-STARTPTS,"
    if fit == "crop":
        geo = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    else:
        geo = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2"
    # la clip dura esattamente d: se la sorgente e piu corta si tiene l'ultimo fotogramma
    chain = f"[{i}:v]{trim}{geo},setsar=1,fps={fps},format=yuv420p,tpad=stop_mode=clone:stop_duration={d},trim=duration={d},setpts=PTS-STARTPTS,settb=1/{fps},fps={fps}"
    if meta.get("fade_in"):
        chain += f",fade=t=in:st=0:d={meta['fade_in']}"
    if meta.get("fade_out"):
        chain += f",fade=t=out:st={max(0.0, d - meta['fade_out']):.3f}:d={meta['fade_out']}"
    return chain + f"[v{i}]", d


def build_video_graph(video, w, h, fps, fit, proxy=False):
    args, filters = [], []
    durs = []
    for i, c in enumerate(video):
        meta = json.loads(c["metadata_json"] or "{}")
        src = core.resolve(c["proxy_path"] if proxy and c.get("proxy_path") and c["type"] != "image" else c["path"])
        if c["type"] == "image":
            args += ["-loop", "1", "-t", str(c["duration_seconds"] or 4), "-i", str(src)]
        else:
            args += ["-i", str(src)]
        ch, d = _video_chain(i, c, meta, w, h, fps, fit)
        filters.append(ch)
        durs.append(d)
    cur, length = "[v0]", durs[0]
    for i in range(1, len(video)):
        meta = json.loads(video[i - 1]["metadata_json"] or "{}")
        tr = meta.get("transition", "cut")
        t = min(float(meta.get("transition_s", 0.5)), durs[i - 1] / 2, durs[i] / 2)
        out = f"[x{i}]"
        if tr != "cut" and t >= 0.05:
            filters.append(
                f"{cur}[v{i}]xfade=transition={tr}:duration={t:.3f}:offset={length - t:.3f},fps={fps},settb=1/{fps}{out}"
            )
            length += durs[i] - t
        else:
            # fps dopo concat: FFmpeg 7 non propaga la frequenza dei fotogrammi e la xfade successiva la rifiuterebbe
            filters.append(f"{cur}[v{i}]concat=n=2:v=1:a=0,fps={fps},settb=1/{fps}{out}")
            length += durs[i]
        cur = out
    filters.append(f"{cur}null[vout]")
    return args, filters, round(length, 3)


# formato esplicito per l'encoder AAC (FFmpeg 7 non converte piu da solo l'uscita di alimiter/apad in ogni caso)
# e in blocchi da 1024 campioni (la dimensione del frame AAC)
AOUT = (
    ",aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asetnsamples=n=1024:p=0,asetpts=PTS-STARTPTS"
)


def _preview_watermark():
    """Scritta ANTEPRIMA (PNG trasparente disegnato con Pillow e il font incluso)."""
    from PIL import Image, ImageDraw, ImageFont

    from .typeset import FONTS

    f = settings.path("cache") / "watermark_anteprima.png"
    if not f.exists():
        font = ImageFont.truetype(str(FONTS / "Montserrat_700Bold.ttf"), 18)
        box = ImageDraw.Draw(Image.new("RGBA", (1, 1))).textbbox((0, 0), "ANTEPRIMA", font=font)
        im = Image.new("RGBA", (box[2] - box[0] + 4, box[3] - box[1] + 4), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((2 - box[0], 2 - box[1]), "ANTEPRIMA", font=font, fill=(255, 255, 255, 153))
        f.parent.mkdir(parents=True, exist_ok=True)
        im.save(f)
    return f


def render(
    pid, width=1280, height=720, fps=24, mix_session_id=None, mode="final", preset=None, subtitles=None,
    require_audio=False,
):
    """Montaggio: clip video con rifilature, dissolvenze e transizioni; audio dalle tracce o dal mixer.
    mode='preview': proxy 360p, veloce, con scritta ANTEPRIMA. mode='final': originali, preset di consegna."""
    p = PRESETS.get(preset) if preset else None
    if preset and not p:
        raise InvalidInput("Preset: " + ", ".join(PRESETS))
    if p:
        (width, height), fps = p["size"], p["fps"]
    fit = p["fit"] if p else "pad"
    rows = core.rows(
        "SELECT c.*,a.path,a.type,x.path proxy_path FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
        "LEFT JOIN assets a ON a.id=c.asset_id LEFT JOIN media_proxies x ON x.asset_id=c.asset_id "
        "WHERE t.project_id=? ORDER BY c.track,c.ordinal",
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
    preview = mode == "preview"
    if preview:
        width, height = (640, 360) if width >= height else (360, 640)
        if fit == "crop" and p:
            width, height = (360, 640) if p["size"][1] > p["size"][0] else (360, 360)
    ff = providers.ffmpeg()
    args, filters, length = build_video_graph(video, width, height, fps, fit, proxy=preview)
    if preview:  # la scritta ANTEPRIMA viene sovrapposta dopo l'audio (non richiede FFmpeg con freetype)
        filters[-1] = filters[-1].replace("null[vout]", "null[vpre]")
    base = len(video)
    alabels = []
    for j, c in enumerate(audio):
        meta = json.loads(c["metadata_json"] or "{}")
        args += ["-i", str(core.resolve(c["path"]))]
        delay = int(float(c["start_seconds"] or 0) * 1000)
        vol = meta.get("volume", 1.0 if c["track"] != "music" else 0.6)
        filters.append(f"[{base + j}:a]adelay={delay}|{delay},volume={vol}[a{j}]")
        alabels.append(f"[a{j}]")
    maps = ["-map", "[vout]"]
    master_af = f",loudnorm=I={p['lufs']}:TP={p['tp']}:LRA=11" if p and not preview else ""
    if mix_master is not None:
        args += ["-i", str(mix_master)]
        filters.append(
            f"[{base}:a]aformat=sample_rates=48000:channel_layouts=stereo{master_af},apad,atrim=0:{length}{AOUT}[aout]"
        )
        maps += ["-map", "[aout]", "-c:a", "aac", "-b:a", "256k"]
    elif alabels:
        voice_l = [lab for lab, c in zip(alabels, audio) if c["track"] == "voice"]
        music_l = [lab for lab, c in zip(alabels, audio) if c["track"] == "music"]
        other_l = [lab for lab in alabels if lab not in voice_l and lab not in music_l]
        mix_in = alabels
        if voice_l and music_l:
            # la musica si abbassa da sola quando parla la voce narrante (ducking) e risale nelle pause
            filters.append("".join(voice_l) + f"amix=inputs={len(voice_l)}:normalize=0,asplit=2[vox][voxsc]")
            filters.append("".join(music_l) + f"amix=inputs={len(music_l)}:normalize=0[mus]")
            filters.append("[mus][voxsc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=600:makeup=1[musd]")
            mix_in = ["[vox]", "[musd]", *other_l]
        filters.append(
            "".join(mix_in)
            + f"amix=inputs={len(mix_in)}:normalize=0,alimiter=limit=0.95{master_af},apad,atrim=0:{length}{AOUT}[aout]"
        )
        maps += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    n_inputs = len(video) + len(audio) + (1 if mix_master is not None else 0)
    if subtitles and not preview and Path(subtitles).exists() and Path(subtitles).stat().st_size:
        # sottotitoli come traccia del file MP4 (attivabili nel lettore), oltre al file SRT tra le consegne
        args += ["-i", str(subtitles)]
        maps += ["-map", f"{n_inputs}:s", "-c:s", "mov_text", "-metadata:s:s:0", "language=ita"]
        n_inputs += 1
    if preview:
        wm_index = n_inputs
        args += ["-i", str(_preview_watermark())]
        filters.append(f"[vpre][{wm_index}:v]overlay=W-w-12:12:format=auto[vout]")
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / (
        "anteprima.mp4" if preview else f"master_{preset or f'{width}x{height}'}.mp4" if preset else "master.mp4"
    )
    venc = [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast" if preview else "veryfast",
        "-crf",
        "30" if preview else str(p["crf"] if p else 20),
    ]
    ff.run(
        {
            "capability": "video.render",
            "args": [
                "-y",
                *args,
                "-filter_complex",
                ";".join(filters),
                *maps,
                *venc,
                "-r",
                str(fps),
                "-t",
                f"{length:.3f}",
                "-movflags",
                "+faststart",
                str(f),
            ],
            "timeout": 7200,
        },
        project_id=pid,
    )
    info = ff.probe(f)
    dur = float((info.get("format") or {}).get("duration") or 0)
    meta = {
        "clips": len(video),
        "audio_tracks": len(audio),
        "mix_session": mix_session_id,
        "duration_s": round(dur, 2),
        "timeline_s": length,
        "resolution": f"{width}x{height}",
        "fps": fps,
        "mode": mode,
        "preset": preset,
        "subtitles": bool(subtitles) and not preview,
    }
    if preview:
        return exporters.register(pid, "video_preview", "Anteprima video", f, meta)
    d = exporters.register(pid, "video_master", "Video master MP4" + (f" ({p['label']})" if p else ""), f, meta)
    try:
        from . import video_qc

        # 1.45: senza preset il controllo si fa sulla risoluzione davvero prodotta. Prima si confrontava sempre con
        # 1920x1080 mentre film e animazioni escono a 1280x720: sul PC di Stefano ogni consegna del corto si bloccava
        # con "Risoluzione 1280x720 diversa dal preset 1920x1080" (export del 18 e del 27 dicembre).
        qc_preset = preset or next((k for k, v in PRESETS.items() if tuple(v["size"]) == (int(width), int(height))),
                                   "custom")
        d["qc"] = video_qc.run(
            pid, f, qc_preset, d["id"], {"duration_s": length, "fps": fps, "audio_required": require_audio}
        )
    except Exception as e:  # noqa: BLE001 - il master resta valido anche se il QC non gira
        d["qc"] = {"status": "skipped", "error": getattr(e, "message", str(e))}
    return d
