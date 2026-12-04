"""Voice Registry, take, dizionario pronunce, QC loudness (sez. 16, 22)."""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from . import assets, core, dependencies, exporters, providers, settings
from .errors import InvalidInput, NotFound


def list_voices(pid):
    return core.rows("SELECT * FROM voices WHERE project_id=? ORDER BY name", (pid,))


def available_models():
    return providers.piper().voices()


def save_voice(pid, x):
    model = x.get("voice_model") or settings.get("models", "piper_voice")
    t = core.now()
    ex = core.one("SELECT id FROM voices WHERE project_id=? AND name=?", (pid, x["name"]))
    vals = (
        x.get("character_id"),
        model,
        x.get("speaker"),
        float(x.get("length_scale", 1.0)),
        x.get("noise_scale"),
        x.get("noise_w"),
        float(x.get("sentence_silence", 0.3)),
        x.get("notes", ""),
    )
    if ex:
        core.exec(
            "UPDATE voices SET character_id=?,voice_model=?,speaker=?,length_scale=?,noise_scale=?,noise_w=?,"
            "sentence_silence=?,notes=?,updated_at=? WHERE id=?",
            (*vals, t, ex["id"]),
        )
        vid = ex["id"]
    else:
        vid = core.uid()
        core.exec(
            "INSERT INTO voices(id,project_id,character_id,name,voice_model,speaker,length_scale,noise_scale,noise_w,"
            "sentence_silence,notes,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                vid,
                pid,
                x.get("character_id"),
                x["name"],
                model,
                x.get("speaker"),
                float(x.get("length_scale", 1.0)),
                x.get("noise_scale"),
                x.get("noise_w"),
                float(x.get("sentence_silence", 0.3)),
                x.get("notes", ""),
                t,
                t,
            ),
        )
    return core.one("SELECT * FROM voices WHERE id=?", (vid,))


def set_pronunciation(pid, term, spoken):
    core.exec(
        "INSERT INTO pronunciations VALUES(?,?,?,?,?) ON CONFLICT(project_id,term) DO UPDATE SET spoken=excluded.spoken",
        (core.uid(), pid, term.strip(), spoken.strip(), core.now()),
    )
    return pronunciations(pid)


def pronunciations(pid):
    return core.rows("SELECT * FROM pronunciations WHERE project_id=? ORDER BY term", (pid,))


def apply_pronunciations(pid, text):
    for p in pronunciations(pid):
        text = re.sub(r"\b" + re.escape(p["term"]) + r"\b", p["spoken"], text, flags=re.I)
    return text


def synthesize(pid, voice_id, text, node_id=None):
    v = core.one("SELECT * FROM voices WHERE id=? AND project_id=?", (voice_id, pid))
    if not v:
        raise NotFound("Voce non trovata")
    if not (text or "").strip():
        raise InvalidInput("Testo vuoto")
    spoken = re.sub(r"\s*\n+\s*", " ", apply_pronunciations(pid, text)).strip()
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        wav = Path(tmp) / "take.wav"
        providers.piper().run(
            {
                "capability": "audio.tts",
                "voice": v["voice_model"],
                "text": spoken,
                "output": str(wav),
                "speaker": v["speaker"],
                "length_scale": v["length_scale"],
                "noise_scale": v["noise_scale"],
                "noise_w": v["noise_w"],
                "sentence_silence": v["sentence_silence"],
                "model": v["voice_model"],
            },
            project_id=pid,
        )
        qc = {}
        try:
            qc = providers.ffmpeg().loudness(wav)
        except Exception as e:  # noqa: BLE001 - il QC e informativo; la take resta valida
            qc = {"error": getattr(e, "message", str(e))}
        n = core.one(
            "SELECT COALESCE(MAX(take_no),0)+1 n FROM voice_takes WHERE project_id=? AND voice_id=? AND COALESCE(node_id,'')=?",
            (pid, voice_id, node_id or ""),
        )["n"]
        a = assets.ingest(
            pid,
            f"voce_{v['name']}_take{n}.wav",
            wav.read_bytes(),
            "audio/wav",
            "generated-local",
            {"engine": "Piper", "voice": v["voice_model"], "take": n},
        )
    tid = core.uid()
    core.exec(
        "INSERT INTO voice_takes VALUES(?,?,?,?,?,?,?,?,?,?)",
        (tid, pid, voice_id, node_id, n, text, a["id"], json.dumps(qc), "draft", core.now()),
    )
    if node_id:
        dependencies.link(pid, "narrative_node", node_id, "voice_take", tid)
    return core.one("SELECT * FROM voice_takes WHERE id=?", (tid,))


def takes(pid, node_id=None):
    if node_id:
        return core.rows(
            "SELECT * FROM voice_takes WHERE project_id=? AND node_id=? ORDER BY take_no DESC", (pid, node_id)
        )
    return core.rows("SELECT * FROM voice_takes WHERE project_id=? ORDER BY created_at DESC", (pid,))


def approve_take(pid, take_id):
    t = core.one("SELECT * FROM voice_takes WHERE id=? AND project_id=?", (take_id, pid))
    if not t:
        raise NotFound("Take non trovata")
    core.exec(
        "UPDATE voice_takes SET status='draft' WHERE project_id=? AND COALESCE(node_id,'')=? AND voice_id=? AND status='approved'",
        (pid, t["node_id"] or "", t["voice_id"]),
    )
    core.exec("UPDATE voice_takes SET status='approved' WHERE id=?", (take_id,))
    return core.one("SELECT * FROM voice_takes WHERE id=?", (take_id,))


def narrate_project(pid, voice_id=None):
    """Narrazione delle unita scritte con la prima voce del progetto (o quella indicata)."""
    voices = list_voices(pid)
    if not voices and not voice_id:
        voices = [save_voice(pid, {"name": "Narratore"})]
    vid = voice_id or voices[0]["id"]
    done = 0
    for n in core.nodes(pid):
        c = json.loads(n["content_json"] or "{}")
        if not c.get("text") or n["status"] == "stale":
            continue
        if core.one("SELECT id FROM voice_takes WHERE node_id=? AND status IN ('approved','draft')", (n["id"],)):
            continue
        synthesize(pid, vid, c["text"], n["id"])
        done += 1
    return {"takes": done}


def export_program(pid, target_lufs=-16.0):
    """Unisce le take approvate (o le ultime) nell'ordine narrativo, normalizza a target LUFS, MP3 + WAV."""
    order = {n["id"]: i for i, n in enumerate(core.nodes(pid))}
    best = {}
    for t in takes(pid):
        if not t["node_id"] or t["status"] == "stale":
            continue
        cur = best.get(t["node_id"])
        if cur is None or (t["status"] == "approved" and cur["status"] != "approved"):
            best[t["node_id"]] = t
    seq = sorted(best.values(), key=lambda t: order.get(t["node_id"], 0))
    if not seq:
        raise InvalidInput("Nessuna take vocale disponibile", hint="Genera le take dalla sezione Voce")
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
                f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11",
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
    exporters.register(pid, "audio_master_wav", "Master audio WAV", wav, {"takes": len(seq), "qc": qc})
    return exporters.register(
        pid, "audio_master_mp3", "Master audio MP3", mp3, {"takes": len(seq), "qc": qc, "target_lufs": target_lufs}
    )
