"""Music Create Studio (sez. 17): Simple/Custom, varianti, libreria ed editor locale.

Generazione: ACE-Step (Apache-2.0) tramite workflow ComfyUI.
Editor: crop, fade, split, loudness/master, export con FFmpeg; stems con Demucs.
P4: analisi (BPM, tonalita, struttura), timeline per sezioni, Replace di una parte e Extend (prima o dopo) con
ACE-Step in modalita repaint (maschera temporale sul latente) e cucitura a dissolvenza incrociata, mix degli stems
nel mixer multitraccia, versioni con lineage e confronto A/B a loudness pareggiata.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from . import assets, core, exporters, providers, settings, workflow_library, writer
from .errors import InvalidInput, NotFound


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
        core.step(v, variants, f"brano {v + 1} di {variants}")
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
    if op == "extend":
        return extend(pid, tid, x)
    if op in ("replace", "replace_section"):
        return replace_section(pid, tid, x)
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
    core.exec(
        "UPDATE music_tracks SET stems_json=?,mix_session_id=NULL WHERE id=?",
        (json.dumps({_stem_name(a): a["id"] for a in out}), t["id"]),
    )
    return {"stems": out}


def _stem_name(a):
    m = json.loads(a.get("metadata_json") or "{}")
    return m.get("stem") or a["name"].rsplit("_stem_", 1)[-1].split(".")[0]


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


# =========================================================================== P4: analisi, sezioni, Replace, Extend, mix
MAX_SECONDS = 240


def _duration(t) -> float:
    from . import mixer

    return mixer.duration_of(t["asset_id"])


def analyze(pid, tid, reset_sections=False) -> dict:
    """BPM, tonalita e struttura; le sezioni stimate si creano se non ce ne sono (o su richiesta)."""
    from . import music_analysis

    t = track(pid, tid)
    a = music_analysis.analyze(_src(pid, t), t["lyrics"] if t["lyrics"] != "[instrumental]" else "")
    secs = a.pop("sections", [])
    core.exec("UPDATE music_tracks SET analysis_json=? WHERE id=?", (json.dumps(a), tid))
    if reset_sections or not core.one("SELECT id FROM music_sections WHERE track_id=? LIMIT 1", (tid,)):
        _write_sections(tid, secs)
    return {**a, "sections": sections(pid, tid)}


def sections(pid, tid) -> list[dict]:
    track(pid, tid)
    return core.rows("SELECT * FROM music_sections WHERE track_id=? ORDER BY ordinal", (tid,))


def _write_sections(tid, items):
    core.exec("DELETE FROM music_sections WHERE track_id=?", (tid,))
    for i, s in enumerate(items):
        core.exec(
            "INSERT INTO music_sections VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (
                core.uid(),
                tid,
                i + 1,
                s.get("kind", "other"),
                s.get("label") or f"Sezione {i + 1}",
                round(float(s["start_s"]), 3),
                round(float(s["end_s"]), 3),
                s.get("lyrics", ""),
                s.get("style", ""),
                int(bool(s.get("estimated", False))),
                core.now(),
            ),
        )


def save_sections(pid, tid, items: list[dict]) -> list[dict]:
    """Timeline modificata a mano: sezioni ordinate, senza sovrapposizioni, dentro la durata del brano."""
    from .music_analysis import SECTION_KINDS

    t = track(pid, tid)
    dur = _duration(t)
    items = sorted(items, key=lambda s: float(s["start_s"]))
    prev = 0.0
    for s in items:
        a, b = float(s["start_s"]), float(s["end_s"])
        if a < prev - 0.01 or b <= a or b > dur + 0.05:
            raise InvalidInput(
                f"Sezione '{s.get('label', '?')}' non valida: le sezioni vanno in ordine, senza sovrapporsi, entro {dur:.1f} s"
            )
        if s.get("kind", "other") not in SECTION_KINDS:
            raise InvalidInput("Tipo di sezione: " + ", ".join(SECTION_KINDS))
        prev = b
    _write_sections(tid, [{**s, "estimated": False} for s in items])
    return sections(pid, tid)


def _upload(path: Path) -> str:
    return providers.comfyui().upload_image(path)


def _envelope(kind, a, b, x):
    """Peso della parte generata nel tempo (espressione FFmpeg, valutata per frame)."""
    if kind == "window":
        return f"min(1,max(0,min((t-{a:.3f})/{x:.3f},({b:.3f}-t)/{x:.3f})))"
    if kind == "after":
        return f"min(1,max(0,(t-{a:.3f})/{x:.3f}))"
    return f"min(1,max(0,({b:.3f}-t)/{x:.3f}))"  # before


def _splice(pid, base: Path, gen: Path, w: str, length: float, dst: Path):
    flt = (
        f"[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{length:.3f},"
        f"volume='1-({w})':eval=frame[a];"
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{length:.3f},"
        f"volume='{w}':eval=frame[b];[a][b]amix=inputs=2:normalize=0:duration=first[o]"
    )
    providers.ffmpeg().run(
        {
            "capability": "audio.edit",
            "args": [
                "-y",
                "-i",
                str(base),
                "-i",
                str(gen),
                "-filter_complex",
                flt,
                "-map",
                "[o]",
                "-c:a",
                "flac",
                str(dst),
            ],
        },
        project_id=pid,
    )


def _repaint(
    pid,
    t,
    base: Path,
    total: float,
    win: tuple[float, float],
    weight: str,
    *,
    tags,
    lyrics,
    strength,
    variants,
    operation,
    title_suffix,
    edit,
    section_fn,
    seed=None,
):
    wf = workflow_library.default_for("music_repaint", pid)
    name = _upload(base)
    x0 = max(0, int(round(win[0] / total * 1000)))
    wdt = max(1, min(1000 - x0, int(round((win[1] - win[0]) / total * 1000))))
    adv = json.loads(t["params_json"] or "{}")
    out = []
    for v in range(variants):
        r = workflow_library.run(
            pid,
            wf,
            {
                "source_audio": name,
                "mask_x": x0,
                "mask_width": wdt,
                "denoise": strength,
                "tags": tags,
                "lyrics": lyrics,
                "seed": seed if variants == 1 else None,
                "steps": adv.get("steps"),
                "cfg": adv.get("cfg"),
                "lyrics_strength": adv.get("lyrics_strength"),
            },
            timeout=int(adv.get("timeout", 1800)),
            asset_name=f"{t['title']}_{operation}_raw_v{v + 1}",
            extra_meta={"kind": "music", "raw": True},
        )
        raw = core.resolve(r["assets"][0]["path"])
        with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
            dst = Path(tmp) / "out.flac"
            _splice(pid, base, raw, weight, total, dst)
            a = assets.ingest(
                pid,
                f"{t['title']}_{operation}_v{v + 1}.flac",
                dst.read_bytes(),
                None,
                "generated-local",
                {"operation": operation, "parent_track": t["id"], **edit},
            )
        assets.lineage(pid, t["asset_id"], a["id"], operation)
        nt = _insert(
            pid,
            title=f"{t['title']}{title_suffix} (v{v + 1})",
            mode=t["mode"],
            prompt=t["prompt"],
            style=tags,
            lyrics=lyrics,
            instrumental=t["instrumental"],
            duration=round(total, 3),
            seed=r["seed"],
            params_json=t["params_json"],
            asset_id=a["id"],
            parent_id=t["id"],
            operation=operation,
            status="ready",
            edit_json=json.dumps(edit),
        )
        _write_sections(nt["id"], section_fn())
        out.append(nt)
    return out


def replace_section(pid, tid, x) -> list[dict]:
    """Rigenera solo la finestra indicata (una sezione o un intervallo) mantenendo il resto del brano."""
    t = track(pid, tid)
    dur = _duration(t)
    sec = None
    if x.get("section_id"):
        sec = core.one("SELECT * FROM music_sections WHERE id=? AND track_id=?", (x["section_id"], tid))
        if not sec:
            raise NotFound("Sezione non trovata")
        start, end = sec["start_s"], sec["end_s"]
    else:
        start, end = float(x.get("start", 0)), float(x.get("end", 0))
    if not (0 <= start < end <= dur + 0.05) or end - start < 1:
        raise InvalidInput(f"Intervallo non valido: almeno 1 secondo dentro 0-{dur:.1f} s")
    xf = float(x.get("crossfade", 0.6))
    lyrics = t["lyrics"]
    new_lyrics = (x.get("lyrics") or "").strip()
    if new_lyrics and sec and sec["lyrics"] and sec["lyrics"] in lyrics:
        lyrics = lyrics.replace(sec["lyrics"], new_lyrics, 1)
    elif new_lyrics:
        lyrics = new_lyrics if t["instrumental"] else lyrics + "\n" + new_lyrics
    tags = ", ".join(p for p in [t["style"], (x.get("style") or "").strip()] if p)
    strength = float(x.get("strength", 0.9))
    if not 0.3 <= strength <= 1.0:
        raise InvalidInput("Intensita tra 0.3 (variazione leggera) e 1.0 (parte nuova)")
    old = sections(pid, tid)

    def secs():
        out = [dict(s) for s in old]
        for s in out:
            if sec and s["id"] == sec["id"]:
                s["lyrics"] = new_lyrics or s["lyrics"]
                s["style"] = x.get("style") or s["style"]
        return out

    return _repaint(
        pid,
        t,
        _src(pid, t),
        dur,
        (max(0, start - xf), min(dur, end + xf)),
        _envelope("window", start - xf / 2, end + xf / 2, xf),
        tags=tags,
        lyrics=lyrics,
        strength=strength,
        variants=max(1, min(4, int(x.get("variants", 2)))),
        operation="replace",
        title_suffix=" [replace]",
        edit={"start": round(start, 3), "end": round(end, 3), "section": sec["label"] if sec else None},
        section_fn=secs,
        seed=x.get("seed"),
    )


def extend(pid, tid, x) -> list[dict]:
    """Continua il brano (dopo) o aggiunge un'apertura (prima): la parte nuova nasce dal contesto del brano."""
    t = track(pid, tid)
    dur = _duration(t)
    ext = float(x.get("seconds", 30))
    where = x.get("where", "end")
    if where not in ("end", "start"):
        raise InvalidInput("Dove estendere: end (dopo) o start (prima)")
    if not 5 <= ext <= 120 or dur + ext > MAX_SECONDS:
        raise InvalidInput(f"Estensione tra 5 e 120 secondi, durata totale massima {MAX_SECONDS} s")
    kind = x.get("kind") or ("outro" if where == "end" else "intro")
    from .music_analysis import SECTION_KINDS

    label = x.get("label") or SECTION_KINDS.get(kind, "Sezione")
    new_lyrics = (x.get("lyrics") or "").strip()
    block = f"[{kind.replace('_', '-')}]\n{new_lyrics}" if new_lyrics else f"[{kind.replace('_', '-')}]"
    lyrics = (
        t["lyrics"]
        if t["instrumental"]
        else (t["lyrics"] + "\n\n" + block if where == "end" else block + "\n\n" + t["lyrics"])
    )
    tags = ", ".join(p for p in [t["style"], (x.get("style") or "").strip()] if p)
    total = dur + ext
    ov, xf = 2.0, 1.0
    old = sections(pid, tid)
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        padded = Path(tmp) / f"{t['id']}_padded.flac"
        af = f"apad=pad_dur={ext}" if where == "end" else f"adelay={int(ext * 1000)}:all=1"
        providers.ffmpeg().run(
            {
                "capability": "audio.edit",
                "args": ["-y", "-i", str(_src(pid, t)), "-af", af, "-ar", "44100", "-c:a", "flac", str(padded)],
            },
            project_id=pid,
        )
        if where == "end":
            win, w = (dur - ov, total), _envelope("after", dur - 1.5, 0, xf)
            new = {
                "kind": kind,
                "label": label,
                "start_s": dur,
                "end_s": total,
                "lyrics": new_lyrics,
                "style": x.get("style", ""),
            }

            def secs():
                return [*[dict(s) for s in old], new]

        else:
            win, w = (0.0, ext + ov), _envelope("before", 0, ext + 1.5, xf)
            new = {
                "kind": kind,
                "label": label,
                "start_s": 0.0,
                "end_s": ext,
                "lyrics": new_lyrics,
                "style": x.get("style", ""),
            }

            def secs():
                return [new, *[{**dict(s), "start_s": s["start_s"] + ext, "end_s": s["end_s"] + ext} for s in old]]

        return _repaint(
            pid,
            t,
            padded,
            total,
            win,
            w,
            tags=tags,
            lyrics=lyrics,
            strength=1.0,
            variants=max(1, min(4, int(x.get("variants", 2)))),
            operation="extend",
            title_suffix=" [extend]",
            edit={"where": where, "seconds": ext},
            section_fn=secs,
            seed=x.get("seed"),
        )


def lineage(pid, tid) -> dict:
    """Versioni: catena dei genitori fino alla creazione e versioni derivate."""
    t = track(pid, tid)
    chain, cur = [], t
    while cur and cur["parent_id"]:
        cur = core.one("SELECT * FROM music_tracks WHERE id=?", (cur["parent_id"],))
        if cur:
            chain.append(cur)
    children = core.rows("SELECT * FROM music_tracks WHERE parent_id=? ORDER BY created_at", (tid,))
    return {"track": t, "ancestors": chain, "children": children}


def set_favorite(pid, tid, value=True):
    track(pid, tid)
    core.exec("UPDATE music_tracks SET favorite=? WHERE id=?", (int(bool(value)), tid))
    return track(pid, tid)


def compare(pid, a_id, b_id) -> dict:
    """Confronto A/B: loudness di entrambe e guadagno per ascoltarle allo stesso livello."""
    from . import audio_analysis

    out = {}
    for k, tid in (("a", a_id), ("b", b_id)):
        t = track(pid, tid)
        an = audio_analysis.analyze(_src(pid, t))
        out[k] = {
            "track_id": tid,
            "title": t["title"],
            "integrated_lufs": an.get("integrated_lufs"),
            "duration_s": an.get("duration_s"),
            "true_peak_dbtp": an.get("true_peak_dbtp"),
        }
    la, lb = out["a"]["integrated_lufs"], out["b"]["integrated_lufs"]
    if la is not None and lb is not None:
        quieter = min(la, lb)
        out["a"]["match_gain_db"] = round(quieter - la, 2)
        out["b"]["match_gain_db"] = round(quieter - lb, 2)
    return out


STEM_KIND = {
    "vocals": ("Voce", "voice"),
    "drums": ("Batteria", "music"),
    "bass": ("Basso", "music"),
    "other": ("Altri strumenti", "music"),
    "no_vocals": ("Base strumentale", "music"),
    "guitar": ("Chitarra", "music"),
    "piano": ("Pianoforte", "music"),
}


def mix_session(pid, tid) -> dict:
    """Sessione del mixer con uno stem per traccia (allineati a 0): volume, pan, muto/solo, poi render."""
    from . import mixer

    t = track(pid, tid)
    if t["mix_session_id"] and core.one("SELECT id FROM mix_sessions WHERE id=?", (t["mix_session_id"],)):
        return mixer.get(pid, t["mix_session_id"])
    st = json.loads(t["stems_json"] or "{}")
    if not st:
        raise InvalidInput("Il brano non ha ancora gli stems", hint="Separa prima gli stems (Demucs)")
    s = mixer.create_session(pid, f"Mix stems · {t['title']}", "streaming", duck_db=0)
    order = ["vocals", "drums", "bass", "guitar", "piano", "other", "no_vocals"]
    for name in sorted(st, key=lambda n: order.index(n) if n in order else 99):
        label, kind = STEM_KIND.get(name, (name.title(), "music"))
        tr = mixer.add_track(pid, s["id"], label, kind, gain_db=0.0, duck=0)
        mixer.add_clip(pid, tr["id"], st[name], 0.0, label=label)
    core.exec("UPDATE music_tracks SET mix_session_id=? WHERE id=?", (s["id"], tid))
    return mixer.get(pid, s["id"])


def render_mix(pid, tid) -> dict:
    """Ricompone il brano dal mix degli stems (master sul preset della sessione) come nuova versione."""
    from . import mixer

    t = track(pid, tid)
    if not t["mix_session_id"]:
        raise InvalidInput("Apri prima il mix degli stems")
    r = mixer.render(pid, t["mix_session_id"], stems=False)
    wav = core.resolve(r["wav"])
    a = assets.ingest(
        pid,
        f"{t['title']}_mix.wav",
        wav.read_bytes(),
        "audio/wav",
        "generated-local",
        {"operation": "mix", "parent_track": tid, "session": t["mix_session_id"]},
    )
    assets.lineage(pid, t["asset_id"], a["id"], "mix")
    nt = _insert(
        pid,
        title=t["title"] + " [mix]",
        mode=t["mode"],
        prompt=t["prompt"],
        style=t["style"],
        lyrics=t["lyrics"],
        instrumental=t["instrumental"],
        duration=r["duration_s"],
        seed=t["seed"],
        params_json=t["params_json"],
        asset_id=a["id"],
        parent_id=tid,
        operation="mix",
        status="ready",
        qc_json=json.dumps(r["check"]),
        edit_json=json.dumps({"session": t["mix_session_id"]}),
    )
    _write_sections(nt["id"], [dict(s) for s in sections(pid, tid)])
    return {"track": nt, "render": r}
