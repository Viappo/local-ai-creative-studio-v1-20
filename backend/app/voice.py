"""Voice Registry, take e retake, dizionario pronunce, QC e coerenza della voce (sez. 16, 22).

Motori: Piper (veloce, leggero, CPU) e Chatterbox Multilingual (espressivo, clonazione da un campione con
consenso registrato). Ogni take viene analizzata (loudness, true peak, clipping, silenzi, intonazione, velocita,
timbro) e confrontata con il profilo della voce costruito dalle take approvate.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

from . import assets, audio_analysis, core, dependencies, exporters, providers, settings
from .errors import InvalidInput, NotFound

ENGINES = ("piper", "chatterbox")
CHATTERBOX_DEFAULT = "chatterbox:default"  # voce predefinita del modello (senza campione)


def list_voices(pid):
    out = core.rows("SELECT * FROM voices WHERE project_id=? ORDER BY name", (pid,))
    for v in out:
        for k in ("consent_json", "style_json", "profile_json"):
            v[k.replace("_json", "")] = json.loads(v.get(k) or "{}")
    return out


def get_voice(pid, voice_id):
    v = core.one("SELECT * FROM voices WHERE id=? AND project_id=?", (voice_id, pid))
    if not v:
        raise NotFound("Voce non trovata")
    return v


def available_models():
    """Catalogo dei motori e delle voci installate (per il casting)."""
    out = [
        {"engine": "piper", "id": v["id"], "label": f"Piper · {v['id']}", "language": v.get("language"), **v}
        for v in providers.piper().voices()
    ]
    out.append(
        {
            "engine": "chatterbox",
            "id": CHATTERBOX_DEFAULT,
            "label": "Chatterbox · voce predefinita",
            "language": "multi",
            "clone": True,
        }
    )
    return out


def _consent(x, existing=None):
    """La clonazione richiede una dichiarazione esplicita di diritto all'uso della voce di riferimento."""
    c = x.get("consent") or {}
    if not c.get("granted"):
        if existing and json.loads(existing.get("consent_json") or "{}").get("granted"):
            return json.loads(existing["consent_json"])
        raise InvalidInput(
            "Per clonare una voce serve la dichiarazione di consenso",
            hint="Conferma che la voce e tua o che hai l'autorizzazione scritta della persona registrata.",
        )
    return {
        "granted": True,
        "speaker": c.get("speaker", ""),
        "statement": c.get("statement", "Autorizzazione all'uso della voce"),
        "by": c.get("by") or settings.get("author") or "",
        "at": core.now(),
    }


def save_voice(pid, x):
    engine = x.get("engine") or "piper"
    if engine not in ENGINES:
        raise InvalidInput("Motore vocale: " + ", ".join(ENGINES))
    if not (x.get("name") or "").strip():
        raise InvalidInput("Dai un nome alla voce")
    ex = core.one("SELECT * FROM voices WHERE project_id=? AND name=?", (pid, x["name"]))
    model = x.get("voice_model") or (
        CHATTERBOX_DEFAULT if engine == "chatterbox" else settings.get("models", "piper_voice")
    )
    ref = x.get("reference_asset_id")
    consent = json.loads(ex["consent_json"]) if ex else {}
    if ref:
        a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (ref, pid))
        if not a:
            raise NotFound("Campione di riferimento non trovato")
        from .providers.chatterbox import check_reference

        problems = check_reference(
            core.resolve(a["path"]), audio_analysis.analyze(core.resolve(a["path"]), loudness=False)
        )
        if problems:
            raise InvalidInput("Campione di riferimento non adatto: " + "; ".join(problems))
        consent = _consent(x, ex)
        engine = "chatterbox"
    if x.get("language"):
        from .providers.chatterbox import validate_language

        if engine == "chatterbox":
            validate_language(x["language"])
    style = {k: x[k] for k in ("exaggeration", "cfg_weight", "temperature", "seed") if x.get(k) is not None}
    style = {**(json.loads(ex["style_json"]) if ex else {}), **style, **(x.get("style") or {})}
    t = core.now()
    vals = {
        "character_id": x.get("character_id"),
        "engine": engine,
        "voice_model": model,
        "speaker": x.get("speaker"),
        "length_scale": float(x.get("length_scale", 1.0)),
        "noise_scale": x.get("noise_scale"),
        "noise_w": x.get("noise_w"),
        "sentence_silence": float(x.get("sentence_silence", 0.3)),
        "notes": x.get("notes", ""),
        "language": x.get("language") or (ex["language"] if ex else "it"),
        "reference_asset_id": ref or (ex["reference_asset_id"] if ex else None),
        "consent_json": json.dumps(consent, ensure_ascii=False),
        "style_json": json.dumps(style),
    }
    if ex:
        core.exec(
            f"UPDATE voices SET {','.join(k + '=?' for k in vals)},updated_at=? WHERE id=?",
            (*vals.values(), t, ex["id"]),
        )
        vid = ex["id"]
        sound = (
            "engine",
            "voice_model",
            "speaker",
            "length_scale",
            "noise_scale",
            "noise_w",
            "sentence_silence",
            "language",
            "reference_asset_id",
            "style_json",
        )
        changed = [k for k in sound if str(ex.get(k)) != str(vals.get(k))]
        if changed:  # le take gia registrate non suonano piu come la voce attuale
            dependencies.invalidate(pid, "voice", [vid], ["audio"], f"voce {ex['name']}: cambiati {', '.join(changed)}")
    else:
        vid = core.uid()
        cols = {"id": vid, "project_id": pid, "name": x["name"], **vals, "created_at": t, "updated_at": t}
        core.exec(f"INSERT INTO voices({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values()))
    return next(v for v in list_voices(pid) if v["id"] == vid)


def set_pronunciation(pid, term, spoken):
    old = core.one("SELECT spoken FROM pronunciations WHERE project_id=? AND term=?", (pid, term.strip()))
    core.exec(
        "INSERT INTO pronunciations VALUES(?,?,?,?,?) ON CONFLICT(project_id,term) DO UPDATE SET spoken=excluded.spoken",
        (core.uid(), pid, term.strip(), spoken.strip(), core.now()),
    )
    if not old or old["spoken"] != spoken.strip():
        _takes_with_term(pid, term.strip(), f"pronuncia di '{term.strip()}' cambiata")
    return pronunciations(pid)


def delete_pronunciation(pid, term):
    core.exec("DELETE FROM pronunciations WHERE project_id=? AND term=?", (pid, term))
    _takes_with_term(pid, term, f"pronuncia di '{term}' tolta")
    return pronunciations(pid)


def _takes_with_term(pid, term, reason):
    """Solo le take che contengono il termine vanno rifatte: le altre restano valide."""
    rx = re.compile(r"\b" + re.escape(term) + r"\b", re.I)
    hit = [
        ("voice_take", t["id"])
        for t in core.rows(
            "SELECT id,text FROM voice_takes WHERE project_id=? AND status NOT IN ('stale','superseded')", (pid,)
        )
        if rx.search(t["text"])
    ]
    return dependencies.mark_items(pid, hit, "pronunciation", term, reason) if hit else []


def pronunciations(pid):
    return core.rows("SELECT * FROM pronunciations WHERE project_id=? ORDER BY term", (pid,))


def apply_pronunciations(pid, text):
    for p in pronunciations(pid):
        text = re.sub(r"\b" + re.escape(p["term"]) + r"\b", p["spoken"], text, flags=re.I)
    return text


# --------------------------------------------------------------------------- sintesi
def render_lines(pid, voice: dict, texts: list[str], workdir: Path, overrides: dict | None = None) -> list[Path]:
    """Sintetizza una o piu battute con la voce data. Restituisce i WAV prodotti (stesso ordine)."""
    spoken = [re.sub(r"\s*\n+\s*", " ", apply_pronunciations(pid, t)).strip() for t in texts]
    if any(not s for s in spoken):
        raise InvalidInput("Testo vuoto")
    outs = [workdir / f"line_{i:04}.wav" for i in range(len(spoken))]
    engine = voice.get("engine") or "piper"
    if engine == "chatterbox":
        style = {**json.loads(voice.get("style_json") or "{}"), **(overrides or {})}
        ref = None
        if voice.get("reference_asset_id"):
            a = core.one("SELECT path FROM assets WHERE id=?", (voice["reference_asset_id"],))
            ref = str(core.resolve(a["path"])) if a else None
        items = [
            {
                "text": s,
                "output": str(o),
                "reference": ref,
                **{k: style[k] for k in ("exaggeration", "cfg_weight", "temperature", "seed") if k in style},
            }
            for s, o in zip(spoken, outs)
        ]
        providers.chatterbox().run(
            {
                "capability": "audio.voice_clone" if ref else "audio.tts",
                "language": voice.get("language") or "it",
                "items": items,
                "model": "chatterbox-multilingual",
                "seed": style.get("seed"),
            },
            project_id=pid,
        )
    else:
        for s, o in zip(spoken, outs):
            providers.piper().run(
                {
                    "capability": "audio.tts",
                    "voice": voice["voice_model"],
                    "text": s,
                    "output": str(o),
                    "speaker": voice.get("speaker"),
                    "length_scale": (overrides or {}).get("length_scale", voice.get("length_scale")),
                    "noise_scale": voice.get("noise_scale"),
                    "noise_w": voice.get("noise_w"),
                    "sentence_silence": voice.get("sentence_silence"),
                    "model": voice["voice_model"],
                },
                project_id=pid,
            )
    return outs


def analyze_take(path: Path, text: str, profile: dict) -> dict:
    qc = {}
    try:
        tech = audio_analysis.analyze(path)
        qc = {**tech, "check": audio_analysis.check(tech, "raw")}
        feat = audio_analysis.voice_features(path, text)
        qc["features"] = feat
        qc["consistency"] = audio_analysis.consistency(profile, feat)
        # compatibilita con i campi della v1.21 (lista take, quality gate)
        qc["clipping_risk"] = bool(tech.get("clipped_runs")) or (tech.get("true_peak_dbtp") or -99) > -1.0
    except Exception as e:  # noqa: BLE001 - il QC e informativo; la take resta valida
        qc = {"error": getattr(e, "message", str(e))}
    return qc


def synthesize(pid, voice_id, text, node_id=None, overrides=None):
    v = get_voice(pid, voice_id)
    if not (text or "").strip():
        raise InvalidInput("Testo vuoto")
    tmp = Path(tempfile.mkdtemp(dir=settings.path("cache")))
    try:
        wav = render_lines(pid, v, [text], tmp, overrides)[0]
        return _store_take(pid, v, text, wav, node_id)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _store_take(pid, v, text, wav: Path, node_id=None, line_no=None):
    qc = analyze_take(wav, text, json.loads(v.get("profile_json") or "{}"))
    if line_no is not None:
        qc["line_no"] = line_no
    n = core.one(
        "SELECT COALESCE(MAX(take_no),0)+1 n FROM voice_takes WHERE project_id=? AND voice_id=? AND COALESCE(node_id,'')=?",
        (pid, v["id"], node_id or ""),
    )["n"]
    a = assets.ingest(
        pid,
        f"voce_{v['name']}_take{n}.wav",
        wav.read_bytes(),
        "audio/wav",
        "generated-local",
        {
            "engine": v.get("engine") or "piper",
            "voice": v["voice_model"],
            "take": n,
            "cloned": bool(v.get("reference_asset_id")),
        },
    )
    tid = core.uid()
    core.exec(
        "INSERT INTO voice_takes VALUES(?,?,?,?,?,?,?,?,?,?)",
        (tid, pid, v["id"], node_id, n, text, a["id"], json.dumps(qc), "draft", core.now()),
    )
    if node_id:
        dependencies.link(pid, "narrative_node", node_id, "voice_take", tid, aspect="text")
    dependencies.link(pid, "voice", v["id"], "voice_take", tid, aspect="audio")
    t = core.one("SELECT * FROM voice_takes WHERE id=?", (tid,))
    t["qc"] = qc
    return t


def takes(pid, node_id=None, voice_id=None):
    q, args = "SELECT * FROM voice_takes WHERE project_id=?", [pid]
    if node_id:
        q, args = q + " AND node_id=?", args + [node_id]
    if voice_id:
        q, args = q + " AND voice_id=?", args + [voice_id]
    rows = core.rows(q + (" ORDER BY take_no DESC" if node_id else " ORDER BY created_at DESC"), tuple(args))
    for r in rows:
        r["qc"] = json.loads(r.get("qc_json") or "{}")
    return rows


def approve_take(pid, take_id):
    t = core.one("SELECT * FROM voice_takes WHERE id=? AND project_id=?", (take_id, pid))
    if not t:
        raise NotFound("Take non trovata")
    core.exec(
        "UPDATE voice_takes SET status='draft' WHERE project_id=? AND COALESCE(node_id,'')=? AND voice_id=? AND status='approved'",
        (pid, t["node_id"] or "", t["voice_id"]),
    )
    core.exec("UPDATE voice_takes SET status='approved' WHERE id=?", (take_id,))
    update_profile(pid, t["voice_id"])
    return core.one("SELECT * FROM voice_takes WHERE id=?", (take_id,))


def update_profile(pid, voice_id) -> dict:
    """Profilo di riferimento della voce = mediana delle take approvate (base del controllo di coerenza)."""
    feats = [
        json.loads(t["qc_json"] or "{}").get("features")
        for t in core.rows(
            "SELECT qc_json FROM voice_takes WHERE project_id=? AND voice_id=? AND status='approved'", (pid, voice_id)
        )
    ]
    prof = audio_analysis.profile_from([f for f in feats if f])
    core.exec("UPDATE voices SET profile_json=?,updated_at=? WHERE id=?", (json.dumps(prof), core.now(), voice_id))
    return prof


def consistency_report(pid, voice_id) -> dict:
    """Ricalcola la coerenza di tutte le take della voce rispetto al profilo attuale."""
    v = get_voice(pid, voice_id)
    prof = json.loads(v["profile_json"] or "{}")
    out = []
    for t in takes(pid, voice_id=voice_id):
        f = t["qc"].get("features")
        if not f:
            continue
        c = audio_analysis.consistency(prof, f)
        t["qc"]["consistency"] = c
        core.exec("UPDATE voice_takes SET qc_json=? WHERE id=?", (json.dumps(t["qc"]), t["id"]))
        out.append({"take_id": t["id"], "take_no": t["take_no"], "status": t["status"], "node_id": t["node_id"], **c})
    warn = [x for x in out if x["status"] == "warning"]
    return {
        "voice": v["name"],
        "profile": prof,
        "takes": out,
        "outliers": len(warn),
        "status": "skipped" if not prof.get("takes") else "warning" if warn else "passed",
    }


def narrate_project(pid, voice_id=None):
    """Narrazione delle unita scritte con la prima voce del progetto (o quella indicata)."""
    voices = list_voices(pid)
    if not voices and not voice_id:
        voices = [save_voice(pid, {"name": "Narratore"})]
    vid = voice_id or voices[0]["id"]
    done = 0
    nodes = core.nodes(pid)
    for i, n in enumerate(nodes):
        c = json.loads(n["content_json"] or "{}")
        if not c.get("text") or n["status"] == "stale":
            continue
        core.step(i, len(nodes), f"lettura {i + 1} di {len(nodes)}")
        if core.one("SELECT id FROM voice_takes WHERE node_id=? AND status IN ('approved','draft')", (n["id"],)):
            continue
        synthesize(pid, vid, c["text"], n["id"])
        done += 1
    return {"takes": done}


def best_takes(pid) -> list[dict]:
    """Per ogni unita narrativa: la take approvata, altrimenti l'ultima; in ordine narrativo."""
    order = {n["id"]: i for i, n in enumerate(core.nodes(pid))}
    best = {}
    for t in takes(pid):
        if not t["node_id"] or t["status"] == "stale" or t["qc"].get("line_no") is not None:
            continue
        cur = best.get(t["node_id"])
        if cur is None or (t["status"] == "approved" and cur["status"] != "approved"):
            best[t["node_id"]] = t
    return sorted(best.values(), key=lambda t: order.get(t["node_id"], 0))


def export_program(pid, target_lufs=-16.0, preset=None):
    """Programma parlato: take migliori in ordine narrativo, normalizzate al preset (WAV + MP3) con QC."""
    seq = best_takes(pid)
    if not seq:
        raise InvalidInput("Nessuna take vocale disponibile", hint="Genera le take dalla sezione Voce")
    if preset:
        p = audio_analysis.PRESETS[preset]
        target_lufs, tp = p["lufs"] or target_lufs, p["tp"]
    else:
        tp = -1.5
    ff = providers.ffmpeg()
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    lst = out / "program_concat.txt"
    lst.write_text(
        "\n".join(
            "file '"
            + str(core.resolve(core.one("SELECT path FROM assets WHERE id=?", (t["asset_id"],))["path"])).replace(
                "'", "'\\''"
            )
            + "'"
            for t in seq
        ),
        encoding="utf-8",
    )
    wav = out / "programma_master.wav"
    mp3 = out / "programma_master.mp3"
    ff.run(
        {
            "capability": "audio.edit",
            "args": [
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(lst),
                "-af",
                f"loudnorm=I={target_lufs}:TP={tp}:LRA=11",
                "-ar",
                "48000",
                str(wav),
            ],
        },
        project_id=pid,
    )
    ff.run(
        {
            "capability": "audio.edit",
            "args": ["-y", "-i", str(wav), "-codec:a", "libmp3lame", "-b:a", "192k", str(mp3)],
        },
        project_id=pid,
    )
    qc = ff.loudness(wav)
    if preset:
        qc["check"] = audio_analysis.check(audio_analysis.analyze(wav), preset)
    exporters.register(pid, "audio_master_wav", "Master audio WAV", wav, {"takes": len(seq), "qc": qc})
    return exporters.register(
        pid, "audio_master_mp3", "Master audio MP3", mp3, {"takes": len(seq), "qc": qc, "target_lufs": target_lufs}
    )
