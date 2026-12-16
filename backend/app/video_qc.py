"""QC del master video (sez. 22): frame neri, immagine bloccata, silenzi, sincronia audio/video, formato, loudness."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import core, providers


def _segments(log: str, kind: str) -> list[dict]:
    out = []
    if kind == "black":
        for m in re.finditer(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", log):
            out.append({"start": float(m.group(1)), "end": float(m.group(2)), "duration": float(m.group(3))})
    elif kind == "freeze":
        starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", log)]
        durs = [float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", log)]
        out = [{"start": s, "duration": d, "end": s + d} for s, d in zip(starts, durs)]
    elif kind == "silence":
        starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
        ends = re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", log)
        for s, (e, d) in zip(starts, ends):
            out.append({"start": max(0.0, s), "end": float(e), "duration": float(d)})
    return out


def analyze(path: Path) -> dict:
    ff = providers.ffmpeg()
    info = ff.probe(path)
    streams = info.get("streams", [])
    vs = next((s for s in streams if s.get("codec_type") == "video"), None)
    au = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt_dur = float((info.get("format") or {}).get("duration") or 0)

    def sdur(s):
        try:
            return float(s.get("duration"))
        except (TypeError, ValueError):
            return fmt_dur

    args = [
        "-i",
        str(path),
        "-map",
        "0:v:0",
        "-vf",
        "blackdetect=d=0.5:pic_th=0.999:pix_th=0.10,freezedetect=n=-60dB:d=2",
    ]
    if au:
        args += ["-map", "0:a:0", "-af", "silencedetect=n=-50dB:d=3"]
    integrity = ff.integrity(Path(path)) if vs else []
    try:
        log = "" if integrity else ff.ffmpeg([*args, "-f", "null", "-"], timeout=3600)
    except Exception as e:  # noqa: BLE001 - un file che FFmpeg non legge e esso stesso il problema
        integrity, log = [f"FFmpeg non riesce a leggerlo: {getattr(e, 'message', str(e))[:200]}"], ""
    fr = vs.get("avg_frame_rate", "0/1") if vs else "0/1"
    num, _, den = fr.partition("/")
    out = {
        "duration_s": round(fmt_dur, 3),
        "video": (
            {
                "codec": vs.get("codec_name"),
                "width": vs.get("width"),
                "height": vs.get("height"),
                "fps": round(float(num) / float(den or 1), 3) if den and float(den or 1) else None,
                "duration_s": round(sdur(vs), 3),
                "start_s": float(vs.get("start_time") or 0),
                "pix_fmt": vs.get("pix_fmt"),
                "profile": vs.get("profile"),
            }
            if vs
            else None
        ),
        "audio": (
            {
                "codec": au.get("codec_name"),
                "sample_rate": int(au.get("sample_rate") or 0),
                "channels": au.get("channels"),
                "duration_s": round(sdur(au), 3),
                "start_s": float(au.get("start_time") or 0),
            }
            if au
            else None
        ),
        "integrity": integrity,
        "black": _segments(log, "black"),
        "freeze": _segments(log, "freeze"),
        "silence": _segments(log, "silence") if au else [],
    }
    if au:
        try:
            out["loudness"] = ff.loudness(path)
        except Exception as e:  # noqa: BLE001
            out["loudness"] = {"error": getattr(e, "message", str(e))}
    return out


def check(a: dict, preset: str = "web1080", expected: dict | None = None) -> dict:
    from .media import PRESETS

    p = PRESETS.get(preset)
    expected = expected or {}
    problems, warnings = [], []
    v, au = a.get("video"), a.get("audio")
    if not v:
        problems.append("Nessuna traccia video")
    else:
        if p and (v["width"], v["height"]) != p["size"]:
            problems.append(f"Risoluzione {v['width']}x{v['height']} diversa dal preset {p['size'][0]}x{p['size'][1]}")
        want_fps = expected.get("fps") or (p or {}).get("fps")
        if want_fps and v.get("fps") and abs(v["fps"] - want_fps) > 0.05:
            problems.append(f"Fotogrammi al secondo {v['fps']} invece di {want_fps}")
        if expected.get("duration_s"):
            diff = abs(a.get("duration_s", 0) - expected["duration_s"])
            if diff > 0.5:
                problems.append(
                    f"Durata {a.get('duration_s', 0):.2f} s, attesa {expected['duration_s']:.2f} s dalla timeline"
                )
            elif diff > 0.15:
                warnings.append(f"Durata diversa di {diff:.2f} s da quella della timeline")
        if v.get("pix_fmt") not in ("yuv420p", "yuvj420p", None):
            problems.append(
                f"Formato pixel {v['pix_fmt']}: il Lettore multimediale di Windows e i telefoni non lo aprono (serve yuv420p)"
            )
        if v.get("codec") == "h264" and "4:4:4" in (v.get("profile") or ""):
            problems.append(f"Profilo H.264 {v['profile']} non riproducibile in Windows (serve High)")
    for x in a.get("integrity") or []:
        problems.append(f"File video rovinato, nel lettore si vede nero: {x}")
    if expected.get("audio_required") and v and not au:
        problems.append("Il film non ha audio: mancano voce narrante e musica")
    dur = a.get("duration_s", 0)
    for b in a.get("black", []):
        at_edges = b["start"] < 1.0 or b["end"] > dur - 1.0
        if b["duration"] >= 3 and not at_edges:
            problems.append(f"Nero di {b['duration']:.1f} s a {b['start']:.1f} s")
        elif not at_edges:
            warnings.append(f"Nero di {b['duration']:.1f} s a {b['start']:.1f} s (voluto? es. dissolvenza al nero)")
    black_total = sum(b["duration"] for b in a.get("black", []))
    if dur and black_total >= 0.5 * dur:
        problems.append(f"Video quasi tutto nero ({black_total:.0f} s su {dur:.0f} s): le immagini non sono state montate")
    for f in a.get("freeze", []):
        (problems if f["duration"] >= 4 else warnings).append(
            f"Immagine ferma per {f['duration']:.1f} s da {f['start']:.1f} s"
        )
    if au and v:
        diff = abs(au["duration_s"] - v["duration_s"])
        off = abs(au["start_s"] - v["start_s"])
        if diff > 1.0:
            problems.append(f"Audio e video hanno durate diverse di {diff:.2f} s")
        elif diff > 0.2:
            warnings.append(f"Audio e video differiscono di {diff:.2f} s in durata")
        if off > 0.1:
            warnings.append(f"Audio sfasato di {off * 1000:.0f} ms rispetto al video all'inizio")
        for s in a.get("silence", []):
            if s["duration"] >= 5:
                warnings.append(f"Silenzio di {s['duration']:.1f} s da {s['start']:.1f} s")
        ln = a.get("loudness") or {}
        if p and ln.get("integrated_lufs") is not None:
            if abs(ln["integrated_lufs"] - p["lufs"]) > 2:
                warnings.append(f"Loudness {ln['integrated_lufs']} LUFS, obiettivo {p['lufs']}")
            if (ln.get("true_peak_dbtp") or -99) > p["tp"] + 0.5:
                problems.append(f"True peak {ln['true_peak_dbtp']} dBTP oltre {p['tp']}")
    elif v and not au:
        warnings.append("Il video non ha audio")
    status = "failed" if problems else "warning" if warnings else "passed"
    return {"status": status, "preset": preset, "problems": problems, "warnings": warnings}


def run(pid, path: Path, preset="web1080", deliverable_id=None, expected: dict | None = None) -> dict:
    a = analyze(Path(path))
    c = check(a, preset, expected)
    core.exec(
        "INSERT INTO video_qc VALUES(?,?,?,?,?,?,?)",
        (core.uid(), pid, deliverable_id, preset, c["status"], json.dumps({**a, **c}), core.now()),
    )
    return {**c, "analysis": a}


def latest(pid):
    r = core.one("SELECT * FROM video_qc WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (pid,))
    if r:
        r["details"] = json.loads(r.pop("details_json") or "{}")
    return r
