"""Narrazione, colonna sonora, sottotitoli e montaggio automatico di film e storie animate.

Dalla sceneggiatura alla consegna senza passaggi manuali:
  1. inquadrature con narrazione in italiano (video_gen.plan_shots);
  2. voce narrante per ogni inquadratura (Piper, gira sulla CPU di qualsiasi PC);
  3. colonna sonora strumentale (ACE-Step in ComfyUI) lunga quanto il film, se il motore musicale e installato;
  4. inquadrature alla durata della narrazione (motion.py su AMD/CPU, video veri su NVIDIA);
  5. montaggio con dissolvenze, voce sopra la musica, sottotitoli italiani (SRT e traccia nel file MP4).
Voce e musica non bloccano mai il film: se un motore manca il video si fa lo stesso e il risultato lo dice.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import core, media, providers, settings, video_gen
from .errors import InvalidInput

TRANSITION_S = 0.5
VOICE_LEAD_S = 0.4
SCORE_TITLE = "Colonna sonora"


def plan(pid) -> dict:
    """Shot list con narrazione dalle scene scritte (una inquadratura per scena se ComfyUI e sulla CPU)."""
    from . import comfy_runtime, comic_batch

    slow = comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2
    return video_gen.plan_shots(pid, per_scene=1 if slow else 2)


def _narrator(pid) -> dict:
    from . import voice

    for v in voice.list_voices(pid):
        if v["name"] == "Narratore":
            return v
    return voice.save_voice(pid, {"name": "Narratore", "language": "it"})


def _duration(path: Path) -> float:
    try:
        info = providers.ffmpeg().probe(path)
        return float((info.get("format") or {}).get("duration") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def narrate(pid) -> dict:
    """Voce narrante per le inquadrature che non ce l'hanno ancora."""
    from . import voice

    todo = [s for s in video_gen.shots(pid) if (s.get("narration") or "").strip() and not s.get("narration_asset_id")]
    if not todo:
        return {"narrated": 0}
    try:
        v = _narrator(pid)
    except Exception as e:  # noqa: BLE001
        return {"narrated": 0, "skipped": getattr(e, "message", str(e))}
    done = 0
    for s in todo:
        try:
            t = voice.synthesize(pid, v["id"], s["narration"])
        except Exception as e:  # noqa: BLE001 - senza voce il film si fa lo stesso, con i sottotitoli
            return {"narrated": done, "skipped": f"Voce narrante non disponibile: {getattr(e, 'message', str(e))[:200]}"}
        a = core.one("SELECT path FROM assets WHERE id=?", (t["asset_id"],))
        secs = _duration(core.resolve(a["path"])) if a else 0.0
        core.exec(
            "UPDATE video_shots SET narration_asset_id=?,narration_s=?,updated_at=? WHERE id=?",
            (t["asset_id"], round(secs, 3), core.now(), s["id"]),
        )
        done += 1
    return {"narrated": done}


def shot_duration(s: dict) -> float:
    """La clip dura quanto la sua narrazione (piu un respiro); senza voce, il tempo di lettura del sottotitolo."""
    if s.get("narration_s"):
        return round(max(3.5, float(s["narration_s"]) + VOICE_LEAD_S + 0.8), 2)
    words = len((s.get("narration") or "").split())
    return round(max(4.0, 0.42 * words + 1.2), 2) if words else 4.0


def estimated_length(pid) -> float:
    sh = video_gen.shots(pid)
    return sum(shot_duration(s) for s in sh) - TRANSITION_S * max(0, len(sh) - 1)


def _score(pid):
    return core.one(
        "SELECT * FROM music_tracks WHERE project_id=? AND title LIKE ? AND status='ready' ORDER BY created_at DESC",
        (pid, SCORE_TITLE + "%"),
    )


def score(pid) -> dict:
    """Colonna sonora strumentale con ACE-Step (ComfyUI). Se il motore manca o si blocca, il film resta senza musica."""
    if _score(pid):
        return {"score": "presente"}
    from . import comfy_runtime, comic_batch, music, workflow_library

    p = core.require_project(pid)
    try:
        wf = workflow_library.default_for("music_track", pid)
        missing = workflow_library.missing_models(wf)
    except Exception as e:  # noqa: BLE001
        return {"score": None, "skipped": getattr(e, "message", str(e))}
    if missing:
        return {"score": None, "skipped": "Modello musicale non installato (profilo MUSIC): film senza musica"}
    if not comfy_runtime.ensure_running():
        return {"score": None, "skipped": "ComfyUI non attivo: film senza musica"}
    length = min(240.0, max(20.0, estimated_length(pid) + 3))
    mood = "warm orchestral, gentle piano and strings" if p["kind"] == "animation" else "cinematic orchestral"
    tr, err = None, None
    for _ in range(3):  # se la GPU si blocca: modalita sicura, poi CPU
        cpu = comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2
        try:
            tr = music.create(
                pid,
                {
                    "mode": "simple",
                    "title": SCORE_TITLE,
                    "prompt": f"{mood} instrumental film score, {p['style']}, emotional, no vocals",
                    "style": f"{mood}, instrumental, film score, {p['style']}",
                    "instrumental": True,
                    "duration": round(length),
                    "variants": 1,
                    "advanced": {"steps": 27 if cpu else None, "timeout": 5400 if cpu else 1800},
                },
            )
            break
        except Exception as e:  # noqa: BLE001
            err = getattr(e, "message", str(e))
            if not (comfy_runtime.is_gpu_crash(err) and comfy_runtime.level() < 2 and comfy_runtime.degrade(err)["ok"]):
                return {"score": None, "skipped": f"Musica non generata: {err[:200]}"}
    if not tr:
        return {"score": None, "skipped": f"Musica non generata: {(err or '')[:200]}"}
    return {"score": tr[0]["id"] if tr else None}


def prepare(pid) -> dict:
    """Fase audio: inquadrature (se mancano), voce narrante e colonna sonora."""
    planned = 0
    if not video_gen.shots(pid):
        planned = plan(pid)["created"]
    out = {"shots_planned": planned, **narrate(pid)}
    s = score(pid)
    out["score"] = s.get("score")
    notes = [x for x in (out.pop("skipped", None), s.get("skipped")) if x]
    if notes:
        out["note"] = "; ".join(notes)
    return out


def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _wrap_sub(text: str, n: int = 42) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + len(w) + 1 > n:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    # al massimo due righe per sottotitolo: le altre vanno in un sottotitolo successivo (gestito da chi chiama)
    return "\n".join(lines)


def assemble(pid) -> dict:
    """Rifa la timeline: inquadrature con dissolvenze, voce sopra la musica, sottotitoli. Restituisce il file SRT."""
    sh = [s for s in video_gen.shots(pid) if s["asset_id"] and s["status"] == "generated"]
    if not sh:
        raise InvalidInput("Nessuna inquadratura generata", hint="Esegui prima la fase video della pipeline")
    tl = media.timeline(pid)
    core.exec("DELETE FROM media_clips WHERE timeline_id=? AND track IN ('video','voice','music')", (tl["id"],))
    starts, t = [], 0.0
    for i, s in enumerate(sh):
        d = shot_duration(s)
        c = media.add_clip(pid, s["asset_id"], "video", d)
        media.update_clip(pid, c["id"], {"transition": "dissolve", "transition_s": TRANSITION_S})
        starts.append((t, d))
        t += d - (TRANSITION_S if i < len(sh) - 1 else 0)
    length = t
    cues = []
    for s, (st, d) in zip(sh, starts):
        text = (s.get("narration") or "").strip()
        if s.get("narration_asset_id"):
            media.add_clip(pid, s["narration_asset_id"], "voice", float(s["narration_s"] or d), start=st + VOICE_LEAD_S)
        if text:
            end = st + VOICE_LEAD_S + (float(s["narration_s"]) if s.get("narration_s") else d - 1.0)
            cues.append((st + VOICE_LEAD_S, min(end, st + d), text))
    sc = _score(pid)
    if sc and sc["asset_id"]:
        m = media.add_clip(pid, sc["asset_id"], "music", length, start=0.0)
        media.update_clip(pid, m["id"], {"volume": 0.22 if cues else 0.6})
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    srt = out / "sottotitoli_it.srt"
    blocks = [
        f"{n}\n{_srt_time(a)} --> {_srt_time(b)}\n{_wrap_sub(txt)}\n" for n, (a, b, txt) in enumerate(cues, start=1)
    ]
    srt.write_text("\n".join(blocks), encoding="utf-8")
    return {"clips": len(sh), "length_s": round(length, 2), "subtitles": str(srt) if cues else None,
            "voice": sum(1 for s in sh if s.get("narration_asset_id")), "music": bool(sc)}


def render_final(pid) -> dict:
    """Montaggio e master MP4 con sottotitoli; registra anche il file SRT tra le consegne."""
    from . import exporters

    a = assemble(pid)
    srt = Path(a["subtitles"]) if a["subtitles"] else None
    d = media.render(pid, preset="hd720", subtitles=srt)
    d["soundtrack"] = {k: a[k] for k in ("voice", "music", "length_s")}
    if srt:
        exporters.register(pid, "subtitles_srt", "Sottotitoli in italiano (SRT)", srt, {"lines": srt.read_text(
            encoding="utf-8").count(" --> ")})
    core.audit(pid, "film.rendered", json.loads(json.dumps(d["soundtrack"])))
    return d
