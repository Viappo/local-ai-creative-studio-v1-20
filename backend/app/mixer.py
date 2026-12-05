"""Mixer multitraccia (sez. 16): sessioni con tracce (voce, musica, effetti, Foley, ambienze) e clip posizionate
nel tempo; guadagno, pan, fade, loop, mute/solo, ducking della musica e delle ambienze sotto la voce;
mastering a due passaggi sul preset di consegna, stems per traccia e QC del master.

Il rendering e un unico grafo FFmpeg (filter_complex), quindi riproducibile e senza dipendenze aggiuntive.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import tempfile
from pathlib import Path

from . import audio_analysis, core, dialogue, exporters, providers, settings, voice
from .errors import InvalidInput, NotFound

TRACK_KINDS = ("voice", "music", "sfx", "foley", "ambience", "other")
DEFAULT_GAIN = {"voice": 0.0, "music": -10.0, "sfx": -4.0, "foley": -6.0, "ambience": -16.0, "other": 0.0}


# --------------------------------------------------------------------------- dati
def _session_row(pid, sid):
    s = core.one("SELECT * FROM mix_sessions WHERE id=? AND project_id=?", (sid, pid))
    if not s:
        raise NotFound("Sessione di mix non trovata")
    return s


def sessions(pid):
    return core.rows("SELECT * FROM mix_sessions WHERE project_id=? ORDER BY updated_at DESC", (pid,))


def get(pid, sid) -> dict:
    s = _session_row(pid, sid)
    s["settings"] = json.loads(s.pop("settings_json") or "{}")
    s["last_render"] = json.loads(s.pop("last_render_json") or "{}")
    s["tracks"] = core.rows("SELECT * FROM mix_tracks WHERE session_id=? ORDER BY ordinal", (sid,))
    end = 0.0
    for t in s["tracks"]:
        t["clips"] = core.rows(
            "SELECT c.*,a.name asset_name FROM mix_clips c LEFT JOIN assets a ON a.id=c.asset_id "
            "WHERE c.track_id=? ORDER BY c.start_s",
            (t["id"],),
        )
        for c in t["clips"]:
            end = max(end, c["start_s"] + (c["duration_s"] or 0))
    s["duration_s"] = round(end, 3)
    s["presets"] = {k: v["label"] for k, v in audio_analysis.PRESETS.items()}
    return s


def create_session(pid, name="Mix", preset="podcast", duck_db=-12.0) -> dict:
    core.require_project(pid)
    if preset not in audio_analysis.PRESETS:
        raise InvalidInput("Preset: " + ", ".join(audio_analysis.PRESETS))
    sid, t = core.uid(), core.now()
    core.exec(
        "INSERT INTO mix_sessions(id,project_id,name,preset,master_gain_db,duck_db,settings_json,last_render_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (sid, pid, name, preset, 0.0, float(duck_db), "{}", "{}", t, t),
    )
    return get(pid, sid)


def update_session(pid, sid, x) -> dict:
    _session_row(pid, sid)
    vals = {k: x[k] for k in ("name", "preset", "master_gain_db", "duck_db") if x.get(k) is not None}
    if "preset" in vals and vals["preset"] not in audio_analysis.PRESETS:
        raise InvalidInput("Preset: " + ", ".join(audio_analysis.PRESETS))
    if vals:
        core.exec(
            f"UPDATE mix_sessions SET {','.join(k + '=?' for k in vals)},updated_at=? WHERE id=?",
            (*vals.values(), core.now(), sid),
        )
    return get(pid, sid)


def delete_session(pid, sid):
    _session_row(pid, sid)
    core.exec("DELETE FROM mix_sessions WHERE id=?", (sid,))
    return True


def _touch(sid):
    core.exec("UPDATE mix_sessions SET updated_at=? WHERE id=?", (core.now(), sid))


def add_track(pid, sid, name, kind="other", **kw) -> dict:
    _session_row(pid, sid)
    if kind not in TRACK_KINDS:
        raise InvalidInput("Tipo traccia: " + ", ".join(TRACK_KINDS))
    n = core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM mix_tracks WHERE session_id=?", (sid,))["n"]
    tid = core.uid()
    duck = kw.get("duck", 1 if kind in ("music", "ambience") else 0)
    core.exec(
        "INSERT INTO mix_tracks VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            tid,
            sid,
            name,
            kind,
            n,
            float(kw.get("gain_db", DEFAULT_GAIN[kind])),
            float(kw.get("pan", 0)),
            0,
            0,
            int(duck),
            "{}",
            core.now(),
        ),
    )
    _touch(sid)
    return core.one("SELECT * FROM mix_tracks WHERE id=?", (tid,))


def _track(pid, tid):
    t = core.one(
        "SELECT t.* FROM mix_tracks t JOIN mix_sessions s ON s.id=t.session_id WHERE t.id=? AND s.project_id=?",
        (tid, pid),
    )
    if not t:
        raise NotFound("Traccia non trovata")
    return t


def update_track(pid, tid, x) -> dict:
    t = _track(pid, tid)
    vals = {k: x[k] for k in ("name", "gain_db", "pan", "mute", "solo", "duck", "ordinal") if x.get(k) is not None}
    if "pan" in vals and not -1 <= float(vals["pan"]) <= 1:
        raise InvalidInput("Pan tra -1 (sinistra) e 1 (destra)")
    if "gain_db" in vals and not -60 <= float(vals["gain_db"]) <= 12:
        raise InvalidInput("Guadagno tra -60 e +12 dB")
    for k in ("mute", "solo", "duck"):
        if k in vals:
            vals[k] = int(bool(vals[k]))
    if vals:
        core.exec(f"UPDATE mix_tracks SET {','.join(k + '=?' for k in vals)} WHERE id=?", (*vals.values(), tid))
        _touch(t["session_id"])
    return core.one("SELECT * FROM mix_tracks WHERE id=?", (tid,))


def delete_track(pid, tid):
    t = _track(pid, tid)
    core.exec("DELETE FROM mix_tracks WHERE id=?", (tid,))
    _touch(t["session_id"])
    return True


_dur_cache: dict = {}


def duration_of(asset_id) -> float:
    a = core.one("SELECT path,sha256 FROM assets WHERE id=?", (asset_id,))
    if not a:
        raise NotFound("File audio non trovato")
    if a["sha256"] in _dur_cache:
        return _dur_cache[a["sha256"]]
    path = core.resolve(a["path"])
    d = None
    pr = providers.ffmpeg().probe(path)
    try:
        d = float((pr.get("format") or {}).get("duration"))
    except (TypeError, ValueError):
        d = None
    if not d:
        x = audio_analysis.decode(path, sr=8000, mono=True)
        d = x.shape[1] / 8000
    _dur_cache[a["sha256"]] = round(d, 3)
    return _dur_cache[a["sha256"]]


def add_clip(pid, tid, asset_id, start_s=0.0, **kw) -> dict:
    t = _track(pid, tid)
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (asset_id, pid))
    if not a:
        raise NotFound("File non trovato tra gli asset del progetto")
    if a["type"] not in ("audio", "video"):
        raise InvalidInput("Nel mixer vanno file audio (o video, se ne usa l'audio)")
    full = duration_of(asset_id)
    offset = float(kw.get("offset_s", 0))
    dur = kw.get("duration_s")
    loop = bool(kw.get("loop"))
    if dur is None:
        dur = full - offset
    dur = float(dur)
    if not loop and offset + dur > full + 0.01:
        dur = max(0.05, full - offset)
    if start_s < 0 or dur <= 0:
        raise InvalidInput("Posizione o durata non valide")
    cid = core.uid()
    core.exec(
        "INSERT INTO mix_clips VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            cid,
            tid,
            asset_id,
            kw.get("label") or a["name"],
            round(float(start_s), 3),
            round(offset, 3),
            round(dur, 3),
            float(kw.get("gain_db", 0)),
            float(kw.get("fade_in_s", 0)),
            float(kw.get("fade_out_s", 0)),
            int(loop),
            core.now(),
        ),
    )
    _touch(t["session_id"])
    return core.one("SELECT * FROM mix_clips WHERE id=?", (cid,))


def _clip(pid, cid):
    c = core.one(
        "SELECT c.*,t.session_id FROM mix_clips c JOIN mix_tracks t ON t.id=c.track_id JOIN mix_sessions s ON s.id=t.session_id "
        "WHERE c.id=? AND s.project_id=?",
        (cid, pid),
    )
    if not c:
        raise NotFound("Clip non trovata")
    return c


def update_clip(pid, cid, x) -> dict:
    c = _clip(pid, cid)
    vals = {
        k: x[k]
        for k in (
            "track_id",
            "label",
            "start_s",
            "offset_s",
            "duration_s",
            "gain_db",
            "fade_in_s",
            "fade_out_s",
            "loop",
        )
        if x.get(k) is not None
    }
    if "track_id" in vals:
        nt = _track(pid, vals["track_id"])
        if nt["session_id"] != c["session_id"]:
            raise InvalidInput("La traccia appartiene a un'altra sessione")
    if float(vals.get("start_s", c["start_s"])) < 0 or float(vals.get("duration_s", c["duration_s"] or 1)) <= 0:
        raise InvalidInput("Posizione o durata non valide")
    if "loop" in vals:
        vals["loop"] = int(bool(vals["loop"]))
    if vals:
        core.exec(f"UPDATE mix_clips SET {','.join(k + '=?' for k in vals)} WHERE id=?", (*vals.values(), cid))
        _touch(c["session_id"])
    return core.one("SELECT * FROM mix_clips WHERE id=?", (cid,))


def delete_clip(pid, cid):
    c = _clip(pid, cid)
    core.exec("DELETE FROM mix_clips WHERE id=?", (cid,))
    _touch(c["session_id"])
    return True


# --------------------------------------------------------------------------- sessione automatica dal progetto
def build_from_project(
    pid, name="Mix del progetto", preset=None, music_asset_id=None, gap_s=0.35, scene_gap_s=1.5
) -> dict:
    """Voce (narratore o battute per personaggio) in ordine narrativo, ambienze in loop per scena,
    effetti/Foley ai punti indicati dal cue sheet, tappeto musicale opzionale (in ducking)."""
    p = core.require_project(pid)
    preset = preset or ("audiobook" if p["kind"] in ("audio", "book") else "podcast")
    s = create_session(pid, name, preset)
    sid = s["id"]
    voice_tracks: dict[str, dict] = {}

    def vtrack(label):
        if label not in voice_tracks:
            voice_tracks[label] = add_track(pid, sid, f"Voce · {label}", "voice", pan=0.0)
        return voice_tracks[label]

    amb = sfx = None
    cursor = 1.0  # testa: 1 s di silenzio (richiesto dagli audiolibri)
    placed = 0
    best = {t["node_id"]: t for t in voice.best_takes(pid)}
    cue_rows = core.rows(
        "SELECT * FROM sound_cues WHERE project_id=? AND sound_id IS NOT NULL ORDER BY ordinal", (pid,)
    )
    for n in core.nodes(pid):
        text = json.loads(n["content_json"] or "{}").get("text") or ""
        lines = dialogue.scene_lines(pid, n["id"])
        node_start = cursor
        spans = []  # (testo, inizio, durata) per ancorare gli effetti
        if lines:
            for ln in lines:
                v = core.one("SELECT name FROM voices WHERE id=?", (ln["voice_id"],))
                d = duration_of(ln["asset_id"])
                add_clip(
                    pid, vtrack(v["name"] if v else "Narratore")["id"], ln["asset_id"], cursor, label=ln["text"][:40]
                )
                spans.append((ln["text"], cursor, d))
                cursor += d + gap_s
                placed += 1
        elif n["id"] in best:
            t = best[n["id"]]
            v = core.one("SELECT name FROM voices WHERE id=?", (t["voice_id"],))
            d = duration_of(t["asset_id"])
            add_clip(pid, vtrack(v["name"] if v else "Narratore")["id"], t["asset_id"], cursor, label=n["title"])
            spans.append((text, cursor, d))
            cursor += d
            placed += 1
        else:
            continue
        node_end = cursor
        for c in [c for c in cue_rows if c["node_id"] == n["id"]]:
            snd = core.one("SELECT * FROM sounds WHERE id=?", (c["sound_id"],))
            if not snd or not snd["asset_id"]:
                continue
            if c["category"] == "ambience":
                amb = amb or add_track(pid, sid, "Ambienze", "ambience")
                add_clip(
                    pid,
                    amb["id"],
                    snd["asset_id"],
                    max(0.0, node_start - 0.5),
                    duration_s=round(node_end - node_start + 1.5, 3),
                    loop=True,
                    fade_in_s=1.5,
                    fade_out_s=2.0,
                    label=c["description"][:40],
                )
            else:
                sfx = sfx or add_track(pid, sid, "Effetti e Foley", "sfx", duck=0)
                at = _anchor_time(c["anchor_text"], spans, node_start, node_end)
                add_clip(pid, sfx["id"], snd["asset_id"], at, label=c["description"][:40], fade_out_s=0.05)
        cursor += scene_gap_s
    if not placed:
        delete_session(pid, sid)
        raise InvalidInput("Nessuna voce da montare", hint="Genera la narrazione o i dialoghi delle scene")
    total = cursor - scene_gap_s + 2.0  # coda: 2 s di silenzio
    if music_asset_id:
        m = add_track(pid, sid, "Musica", "music")
        add_clip(
            pid,
            m["id"],
            music_asset_id,
            0.0,
            duration_s=round(total, 3),
            loop=True,
            fade_in_s=2.0,
            fade_out_s=4.0,
            label="Tappeto",
        )
    return get(pid, sid)


def _anchor_time(anchor, spans, start, end) -> float:
    anchor = (anchor or "").strip().lower()
    if anchor:
        key = anchor[:60]
        for text, t0, d in spans:
            i = text.lower().find(key)
            if i >= 0:
                return round(t0 + d * i / max(1, len(text)), 3)
        words = [w for w in re.findall(r"\w{4,}", anchor)][:4]
        for text, t0, d in spans:
            low = text.lower()
            if words and all(w in low for w in words):
                return round(t0 + d * low.find(words[0]) / max(1, len(low)), 3)
    return round(start + 0.5, 3)


# --------------------------------------------------------------------------- rendering
def _pan_filter(pan: float) -> str:
    left = min(1.0, 1.0 - pan)
    right = min(1.0, 1.0 + pan)
    return f"pan=stereo|c0={left:.3f}*c0|c1={right:.3f}*c1"


def _ratio(duck_db: float) -> float:
    return round(min(20.0, max(2.0, abs(duck_db) / 1.5)), 2)


def build_graph(s: dict) -> tuple[list[str], list[str], list[tuple[str, str]], float]:
    """Argomenti di input, filtri e uscite (etichetta, nome) del grafo FFmpeg della sessione."""
    tracks = [t for t in s["tracks"] if t["clips"]]
    if any(t["solo"] for t in tracks):
        tracks = [t for t in tracks if t["solo"]]
    tracks = [t for t in tracks if not t["mute"]]
    if not tracks:
        raise InvalidInput("Nessuna traccia attiva con clip")
    args, filters, idx = [], [], 0
    out_labels = {}
    total = 0.0
    for ti, t in enumerate(tracks):
        labels = []
        for c in t["clips"]:
            a = core.one("SELECT path FROM assets WHERE id=?", (c["asset_id"],))
            if c["loop"]:
                args += ["-stream_loop", "-1"]
            args += ["-i", str(core.resolve(a["path"]))]
            dur = float(c["duration_s"])
            ms = int(round(c["start_s"] * 1000))
            chain = (
                f"[{idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"atrim=start={c['offset_s']}:duration={dur},asetpts=PTS-STARTPTS"
            )
            if c["fade_in_s"]:
                chain += f",afade=t=in:st=0:d={min(c['fade_in_s'], dur / 2)}"
            if c["fade_out_s"]:
                fo = min(c["fade_out_s"], dur / 2)
                chain += f",afade=t=out:st={max(0.0, dur - fo):.3f}:d={fo}"
            if c["gain_db"]:
                chain += f",volume={c['gain_db']}dB"
            chain += f",adelay={ms}:all=1[c{idx}]"
            filters.append(chain)
            labels.append(f"[c{idx}]")
            total = max(total, c["start_s"] + dur)
            idx += 1
        mix = (
            f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,"
            if len(labels) > 1
            else f"{labels[0]}"
        )
        if len(labels) == 1:
            filters.append(f"{labels[0]}volume={t['gain_db']}dB,{_pan_filter(t['pan'])}[t{ti}]")
        else:
            filters.append(f"{mix}volume={t['gain_db']}dB,{_pan_filter(t['pan'])}[t{ti}]")
        out_labels[t["id"]] = f"t{ti}"
    voice_ids = [t["id"] for t in tracks if t["kind"] == "voice"]
    ducked = [t for t in tracks if t["duck"] and t["kind"] != "voice"]
    final = {}
    if voice_ids and ducked:
        vl = [out_labels[v] for v in voice_ids]
        # bus voce: una copia per il mix, una per ogni traccia in ducking
        if len(vl) > 1:
            filters.append("".join(f"[{v}]" for v in vl) + f"amix=inputs={len(vl)}:normalize=0:duration=longest[vbus]")
        else:
            filters.append(f"[{vl[0]}]anull[vbus]")
        filters.append(f"[vbus]asplit={len(ducked) + 1}" + "".join(f"[vb{i}]" for i in range(len(ducked) + 1)))
        final["__voicebus__"] = "vb0"
        for i, t in enumerate(ducked):
            filters.append(
                f"[{out_labels[t['id']]}][vb{i + 1}]sidechaincompress=threshold=0.02:ratio={_ratio(s['duck_db'])}:"
                f"attack=15:release=350:makeup=1[d{i}]"
            )
            final[t["id"]] = f"d{i}"
        for t in tracks:
            if t["id"] not in final and t["id"] not in voice_ids:
                final[t["id"]] = out_labels[t["id"]]
    else:
        final = {t["id"]: out_labels[t["id"]] for t in tracks}
    # ogni traccia (o bus voce) va sia al master sia allo stem
    outs = []
    master_in = []
    stem_sources = []
    if "__voicebus__" in final:
        vnames = [t["name"] for t in tracks if t["kind"] == "voice"]
        stem_sources.append(("__voicebus__", final.pop("__voicebus__"), vnames[0] if len(vnames) == 1 else "Voci"))
    for t in tracks:
        if t["id"] in final:
            stem_sources.append((t["id"], final[t["id"]], t["name"]))
    for k, (_, lab, name) in enumerate(stem_sources):
        filters.append(f"[{lab}]apad=whole_dur={total:.3f},asplit=2[m{k}][s{k}]")
        master_in.append(f"[m{k}]")
        outs.append((f"s{k}", name))
    filters.append(
        "".join(master_in)
        + f"amix=inputs={len(master_in)}:normalize=0:duration=longest,volume={s['master_gain_db']}dB[pre]"
    )
    return args, filters, outs, total


def _safe(name):
    return re.sub(r"[^\w.-]+", "_", name, flags=re.UNICODE).strip("_") or "traccia"


def render(pid, sid, stems=True) -> dict:
    s = get(pid, sid)
    args, filters, outs, total = build_graph(s)
    ff = providers.ffmpeg()
    p = audio_analysis.PRESETS[s["preset"]]
    out = settings.path("exports") / pid / "mix" / _safe(s["name"])
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=settings.path("cache")))
    try:
        pre = tmp / "premaster.wav"
        cmd = [
            "-y",
            *args,
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[pre]",
            "-c:a",
            "pcm_f32le",
            "-ar",
            "48000",
            str(pre),
        ]
        stem_files = []
        for lab, name in outs:
            if stems:
                f = out / f"stem_{_safe(name)}.wav"
                cmd += ["-map", f"[{lab}]", "-c:a", "pcm_s24le", "-ar", "48000", str(f)]
                stem_files.append(f)
            else:
                cmd += ["-map", f"[{lab}]", "-f", "null", "-"]
        ff.run({"capability": "audio.edit", "args": cmd, "timeout": 7200}, project_id=pid)
        # mastering a due passaggi: misura, poi normalizzazione lineare al preset con limite di true peak
        wav, mp3 = out / "master.wav", out / "master.mp3"
        if p["lufs"] is not None:
            meas = ff.loudness(pre)
            mi, mtp, mlra, mth = (meas.get(k) for k in ("integrated_lufs", "true_peak_dbtp", "lra", "threshold"))
            if mi is None or (mi is not None and mi < -70):
                af = f"alimiter=limit={10 ** (p['tp'] / 20):.4f}:level=disabled"
            else:
                af = (
                    f"loudnorm=I={p['lufs']}:TP={p['tp']}:LRA=20:measured_I={mi}:measured_TP={mtp}:measured_LRA={mlra}:"
                    f"measured_thresh={mth}:linear=true"
                )
        else:
            af = f"alimiter=limit={10 ** (p['tp'] / 20):.4f}:level=disabled"
        ff.run(
            {
                "capability": "audio.edit",
                "args": ["-y", "-i", str(pre), "-af", af, "-ar", "48000", "-c:a", "pcm_s24le", str(wav)],
            },
            project_id=pid,
        )
        ff.run(
            {
                "capability": "audio.edit",
                "args": ["-y", "-i", str(wav), "-codec:a", "libmp3lame", "-b:a", "256k", str(mp3)],
            },
            project_id=pid,
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    analysis = audio_analysis.analyze(wav)
    check = audio_analysis.check(analysis, s["preset"])
    core.exec(
        "INSERT INTO audio_qc VALUES(?,?,?,?,?,?,?,?)",
        (
            core.uid(),
            pid,
            "mix_session",
            sid,
            s["preset"],
            check["status"],
            json.dumps({**analysis, **check}),
            core.now(),
        ),
    )
    d_wav = exporters.register(
        pid,
        "mix_master_wav",
        f"Mix {s['name']} (WAV 24 bit)",
        wav,
        {"session": sid, "preset": s["preset"], "qc": check},
    )
    d_mp3 = exporters.register(
        pid, "mix_master_mp3", f"Mix {s['name']} (MP3)", mp3, {"session": sid, "preset": s["preset"]}
    )
    stems_d = [
        exporters.register(pid, "mix_stem", f"Stem {f.stem[5:]} (pre-master)", f, {"session": sid}) for f in stem_files
    ]
    info = {
        "wav": core.relpath(wav),
        "mp3": core.relpath(mp3),
        "stems": [core.relpath(f) for f in stem_files],
        "duration_s": round(total, 3),
        "analysis": analysis,
        "check": check,
        "deliverables": [d_wav["id"], d_mp3["id"]] + [x["id"] for x in stems_d],
        "rendered_at": core.now(),
    }
    core.exec("UPDATE mix_sessions SET last_render_json=? WHERE id=?", (json.dumps(info), sid))
    return info


def master_path(pid, sid, render_if_missing=True) -> Path:
    s = get(pid, sid)
    lr = s["last_render"]
    if lr.get("wav") and core.resolve(lr["wav"]).exists() and lr.get("rendered_at", "") >= s["updated_at"]:
        return core.resolve(lr["wav"])
    if not render_if_missing:
        raise InvalidInput("La sessione non e ancora stata renderizzata")
    return core.resolve(render(pid, sid, stems=False)["wav"])


def waveform(pid, asset_id, buckets=400) -> dict:
    a = core.one("SELECT path FROM assets WHERE id=? AND project_id=?", (asset_id, pid))
    if not a:
        raise NotFound("File non trovato")
    return {
        "asset_id": asset_id,
        "duration_s": duration_of(asset_id),
        "peaks": audio_analysis.peaks(core.resolve(a["path"]), buckets),
    }


def db_to_lin(db):
    return math.pow(10, db / 20)
