"""Music Create Studio (sez. 17): Simple/Custom, varianti, libreria ed editor locale.

Generazione: ACE-Step (Apache-2.0) tramite workflow ComfyUI.
Editor: crop, fade, split, loudness/master, export con FFmpeg; stems con Demucs.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from . import assets, core, exporters, providers, settings, workflow_library, writer
from .errors import InvalidInput, NotFound, NotImplementedYet


def tracks(pid):
    return core.rows(
        "SELECT t.*,a.name file_name FROM music_tracks t LEFT JOIN assets a ON a.id=t.asset_id "
        "WHERE t.project_id=? ORDER BY t.created_at DESC",
        (pid,),
    )


def track(pid, tid):
    t = core.one("SELECT * FROM music_tracks WHERE id=? AND project_id=?", (tid, pid))
    if not t:
        raise NotFound("Brano non trovato")
    return t


def _insert(pid, **kw):
    tid = core.uid()
    cols = {"id": tid, "project_id": pid, "created_at": core.now(), **kw}
    core.exec(f"INSERT INTO music_tracks({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values()))
    return core.one("SELECT * FROM music_tracks WHERE id=?", (tid,))


def create(pid, x):
    """SIMPLE: prompt + instrumental. CUSTOM: titolo, testo (o genera), stile, parametri avanzati.
    Ogni richiesta produce N varianti (seed diversi) salvate in libreria."""
    mode = x.get("mode", "simple")
    prompt = (x.get("prompt") or "").strip()
    style = (x.get("style") or prompt).strip()
    if not style:
        raise InvalidInput("Descrivi il brano (prompt o stile)")
    instrumental = bool(x.get("instrumental"))
    lyrics = (x.get("lyrics") or "").strip()
    if instrumental:
        lyrics = "[instrumental]"
    elif not lyrics:
        # SIMPLE con voce e CUSTOM con "Generate Lyrics": testo scritto dall'LLM locale
        lyrics = writer.generate_lyrics(pid, prompt or style, style)
    duration = float(x.get("duration", 60))
    if not 10 <= duration <= 240:
        raise InvalidInput("Durata ammessa: 10-240 secondi")
    variants = max(1, min(4, int(x.get("variants", 2))))
    adv = x.get("advanced") or {}
    wf = workflow_library.default_for("music_track", pid)
    title = x.get("title") or (prompt[:40] or "Brano")
    out = []
    for v in range(variants):
        values = {
            "tags": style,
            "lyrics": lyrics,
            "seconds": duration,
            "seed": adv.get("seed") if variants == 1 else None,
            "steps": adv.get("steps"),
            "cfg": adv.get("cfg"),
            "lyrics_strength": adv.get("lyrics_strength"),
        }
        r = workflow_library.run(
            pid,
            wf,
            values,
            timeout=int(adv.get("timeout", 1800)),
            asset_name=f"{title}_v{v + 1}",
            extra_meta={"kind": "music"},
        )
        a = r["assets"][0]
        out.append(
            _insert(
                pid,
                title=f"{title} (v{v + 1})",
                mode=mode,
                prompt=prompt,
                style=style,
                lyrics=lyrics,
                instrumental=int(instrumental),
                duration=duration,
                seed=r["seed"],
                params_json=json.dumps(adv),
                asset_id=a["id"],
                operation="create",
                status="ready",
            )
        )
    return out


def _src(pid, t):
    if not t["asset_id"]:
        raise InvalidInput("Il brano non ha ancora un file audio")
    a = core.one("SELECT * FROM assets WHERE id=?", (t["asset_id"],))
    return core.resolve(a["path"])


def _derive(pid, t, operation, args_fn, suffix=".flac", title_suffix=""):
    ff = providers.ffmpeg()
    src = _src(pid, t)
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        dst = Path(tmp) / f"out{suffix}"
        ff.run({"capability": "audio.edit", "args": ["-y", "-i", str(src), *args_fn(dst)]}, project_id=pid)
        a = assets.ingest(
            pid,
            f"{t['title']}_{operation}{suffix}",
            dst.read_bytes(),
            None,
            "generated-local",
            {"operation": operation, "parent_track": t["id"]},
        )
    assets.lineage(pid, t["asset_id"], a["id"], operation)
    return _insert(
        pid,
        title=t["title"] + title_suffix,
        mode=t["mode"],
        prompt=t["prompt"],
        style=t["style"],
        lyrics=t["lyrics"],
        instrumental=t["instrumental"],
        duration=t["duration"],
        seed=t["seed"],
        params_json=t["params_json"],
        asset_id=a["id"],
        parent_id=t["id"],
        operation=operation,
        status="ready",
    )


def edit(pid, tid, op, x):
    t = track(pid, tid)
    if op == "crop":
        start, end = float(x.get("start", 0)), x.get("end")
        return _derive(
            pid,
            t,
            "crop",
            lambda d: ["-ss", str(start), *(["-to", str(end)] if end else []), d.as_posix()],
            title_suffix=" [crop]",
        )
    if op == "fade":
        fi, fo = float(x.get("fade_in", 0)), float(x.get("fade_out", 0))
        dur = float((providers.ffmpeg().probe(_src(pid, t)).get("format") or {}).get("duration") or t["duration"])
        flt = []
        if fi:
            flt.append(f"afade=t=in:st=0:d={fi}")
        if fo:
            flt.append(f"afade=t=out:st={max(0, dur - fo)}:d={fo}")
        if not flt:
            raise InvalidInput("Indica fade_in e/o fade_out in secondi")
        return _derive(pid, t, "fade", lambda d: ["-af", ",".join(flt), d.as_posix()], title_suffix=" [fade]")
    if op == "split":
        at = float(x.get("at", 0))
        if at <= 0:
            raise InvalidInput("Indica il punto di divisione 'at' in secondi")
        a = _derive(pid, t, "split_a", lambda d: ["-to", str(at), d.as_posix()], title_suffix=" [parte A]")
        b = _derive(pid, t, "split_b", lambda d: ["-ss", str(at), d.as_posix()], title_suffix=" [parte B]")
        return [a, b]
    if op == "master":
        lufs = float(x.get("lufs", -14))
        return _derive(
            pid,
            t,
            "master",
            lambda d: ["-af", f"loudnorm=I={lufs}:TP=-1.0:LRA=11", "-ar", "48000", d.as_posix()],
            title_suffix=" [master]",
        )
    if op == "regenerate":
        return create(
            pid,
            {
                "mode": t["mode"],
                "prompt": t["prompt"],
                "style": t["style"],
                "lyrics": t["lyrics"],
                "instrumental": bool(t["instrumental"]),
                "duration": t["duration"],
                "variants": 1,
                "title": t["title"] + " [rigenerato]",
                "advanced": json.loads(t["params_json"] or "{}"),
            },
        )
    if op == "stems":
        return stems(pid, t, two_stems=x.get("two_stems"))
    if op in ("extend", "replace_section"):
        raise NotImplementedYet("Extend e Replace di sezione richiedono il workflow ACE-Step repaint, previsto in P4")
    raise InvalidInput(f"Operazione non valida: {op}")


def stems(pid, t, two_stems=None):
    src = _src(pid, t)
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        r = providers.demucs().run(
            {"capability": "audio.stems", "input": str(src), "output_dir": tmp, "two_stems": two_stems}, project_id=pid
        )
        out = []
        for s in r["stems"]:
            p = Path(s)
            a = assets.ingest(
                pid,
                f"{t['title']}_stem_{p.stem}{p.suffix}",
                p.read_bytes(),
                None,
                "generated-local",
                {"operation": "stems", "stem": p.stem, "parent_track": t["id"]},
            )
            assets.lineage(pid, t["asset_id"], a["id"], "stem")
            out.append(a)
    return {"stems": out}


def qc(pid, tid):
    t = track(pid, tid)
    res = providers.ffmpeg().loudness(_src(pid, t))
    core.exec("UPDATE music_tracks SET qc_json=? WHERE id=?", (json.dumps(res), tid))
    return res


def export(pid, tid, fmt="mp3"):
    t = track(pid, tid)
    codec = {
        "mp3": ["-codec:a", "libmp3lame", "-b:a", "320k"],
        "wav": ["-codec:a", "pcm_s24le"],
        "flac": ["-codec:a", "flac"],
    }
    if fmt not in codec:
        raise InvalidInput("Formati: mp3, wav, flac")
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"{exporters.safe(t['title'])}.{fmt}"
    providers.ffmpeg().run(
        {"capability": "audio.edit", "args": ["-y", "-i", str(_src(pid, t)), *codec[fmt], str(f)]}, project_id=pid
    )
    return exporters.register(pid, f"music_{fmt}", f"Brano {fmt.upper()}", f, {"track": tid})


def export_album(pid):
    rows = [t for t in tracks(pid) if t["status"] == "ready" and t["asset_id"]]
    if not rows:
        raise InvalidInput("Nessun brano in libreria", hint="Crea un brano dalla sezione Musica")
    chosen = [t for t in rows if t["operation"] == "master"] or rows
    last = None
    for t in chosen:
        last = export(pid, t["id"], "mp3")
    return last
