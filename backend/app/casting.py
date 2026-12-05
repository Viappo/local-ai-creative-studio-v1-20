"""Voice casting (sez. 16): audizioni a confronto, proposta dell'LLM dal carattere del personaggio, scelta finale.

Un'audizione e una battuta di prova letta da un candidato (motore + voce + stile). Le audizioni di un
personaggio si ascoltano affiancate con le misure (intonazione, velocita, timbro); quella scelta diventa la voce
del personaggio nel Voice Registry.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from . import ai, assets, audio_analysis, core, settings, voice
from .errors import InvalidInput, NotFound

DEFAULT_LINE = "Non so chi abbia lasciato quella lettera, ma stanotte scopriro la verita."


def _character(pid, character_id):
    c = core.one("SELECT * FROM story_characters WHERE id=? AND project_id=?", (character_id, pid))
    if not c:
        raise NotFound("Personaggio non trovato")
    return c


def candidates(pid) -> list[dict]:
    """Candidati possibili: voci Piper installate, Chatterbox predefinita, voci del progetto (anche clonate)."""
    out = [
        {"label": m["label"], "engine": m["engine"], "voice_model": m["id"], "language": m.get("language")}
        for m in voice.available_models()
    ]
    for v in voice.list_voices(pid):
        out.append(
            {
                "label": f"Progetto · {v['name']}",
                "engine": v["engine"],
                "voice_model": v["voice_model"],
                "reference_asset_id": v["reference_asset_id"],
                "voice_id": v["id"],
                "style": v["style"],
                "language": v["language"],
            }
        )
    return out


def audition(pid, character_id, text=None, cands: list[dict] | None = None) -> list[dict]:
    """Fa leggere la stessa battuta a ogni candidato e salva le audizioni con le misure della voce."""
    c = _character(pid, character_id) if character_id else None
    text = (text or "").strip() or DEFAULT_LINE
    cands = cands or candidates(pid)[:4]
    if not cands:
        raise InvalidInput("Nessuna voce disponibile per il provino", hint="Installa il profilo AUDIO")
    out = []
    tmp = Path(tempfile.mkdtemp(dir=settings.path("cache")))
    try:
        for i, cand in enumerate(cands):
            v = {
                "engine": cand.get("engine", "piper"),
                "voice_model": cand.get("voice_model") or settings.get("models", "piper_voice"),
                "reference_asset_id": cand.get("reference_asset_id"),
                "language": cand.get("language") if cand.get("language") not in (None, "multi") else "it",
                "style_json": json.dumps(cand.get("style") or {}),
                "length_scale": cand.get("length_scale", 1.0),
                "sentence_silence": 0.3,
                "speaker": cand.get("speaker"),
            }
            if v["language"] and "_" in v["language"]:
                v["language"] = v["language"].split("_")[0]
            d = tmp / str(i)
            d.mkdir()
            wav = voice.render_lines(pid, v, [text], d)[0]
            feat = audio_analysis.voice_features(wav, text)
            a = assets.ingest(
                pid,
                f"provino_{(c or {}).get('name', 'voce')}_{i + 1}.wav",
                wav.read_bytes(),
                "audio/wav",
                "generated-local",
                {"engine": v["engine"], "audition": True},
            )
            aid = core.uid()
            label = cand.get("label") or f"{v['engine']} · {v['voice_model']}"
            params = {
                k: cand[k]
                for k in ("engine", "voice_model", "reference_asset_id", "style", "length_scale", "speaker", "language")
                if cand.get(k) is not None
            }
            core.exec(
                "INSERT INTO voice_auditions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    aid,
                    pid,
                    character_id,
                    label,
                    v["engine"],
                    json.dumps(params),
                    text,
                    a["id"],
                    json.dumps(feat),
                    0,
                    core.now(),
                ),
            )
            out.append(get(pid, aid))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def get(pid, aid):
    a = core.one("SELECT * FROM voice_auditions WHERE id=? AND project_id=?", (aid, pid))
    if not a:
        raise NotFound("Provino non trovato")
    a["params"] = json.loads(a["params_json"])
    a["analysis"] = json.loads(a["analysis_json"])
    return a


def list_(pid, character_id=None):
    q = (
        "SELECT id FROM voice_auditions WHERE project_id=?"
        + (" AND character_id=?" if character_id else "")
        + " ORDER BY created_at DESC"
    )
    return [get(pid, r["id"]) for r in core.rows(q, (pid, character_id) if character_id else (pid,))]


def choose(pid, aid, name=None) -> dict:
    """La voce del provino scelto diventa la voce del personaggio nel registro."""
    a = get(pid, aid)
    c = _character(pid, a["character_id"]) if a["character_id"] else None
    p = a["params"]
    x = {
        "name": name or (c["name"] if c else a["label"]),
        "engine": p.get("engine", "piper"),
        "voice_model": p.get("voice_model"),
        "character_id": a["character_id"],
        "length_scale": p.get("length_scale", 1.0),
        "style": p.get("style") or {},
        "language": p.get("language") if p.get("language") not in (None, "multi") else "it",
    }
    if x["language"] and "_" in x["language"]:
        x["language"] = x["language"].split("_")[0]
    if p.get("reference_asset_id"):
        x["reference_asset_id"] = p["reference_asset_id"]
        src = core.one(
            "SELECT consent_json FROM voices WHERE project_id=? AND reference_asset_id=? LIMIT 1",
            (pid, p["reference_asset_id"]),
        )
        x["consent"] = json.loads(src["consent_json"]) if src else {}
    v = voice.save_voice(pid, x)
    core.exec(
        "UPDATE voice_auditions SET chosen=CASE WHEN id=? THEN 1 ELSE 0 END WHERE project_id=? AND COALESCE(character_id,'')=?",
        (aid, pid, a["character_id"] or ""),
    )
    core.audit(pid, "casting.chosen", {"audition": aid, "voice": v["id"]})
    return v


SUGGEST_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "candidate": {"type": "integer"},
                    "reason": {"type": "string"},
                    "exaggeration": {"type": "number"},
                    "speed": {"type": "number"},
                },
                "required": ["candidate", "reason"],
            },
        }
    },
    "required": ["picks"],
}


def suggest(pid, character_id) -> dict:
    """L'LLM locale propone fino a 3 candidati e l'interpretazione (espressivita, velocita) per il personaggio."""
    c = _character(pid, character_id)
    cands = candidates(pid)
    if not cands:
        raise InvalidInput("Nessuna voce disponibile", hint="Installa il profilo AUDIO")
    listing = "\n".join(
        f"{i}. {x['label']} (motore {x['engine']}, lingua {x.get('language') or '?'})" for i, x in enumerate(cands)
    )
    user = (
        f"Personaggio: {c['name']} ({c['role']}).\nDescrizione: {c['description']}\nMotivazione: {c['motivation']}\n\n"
        f"Voci disponibili:\n{listing}\n\nScegli fino a 3 candidati adatti (indice), con una motivazione breve in italiano. "
        "exaggeration 0.25-1.0 (espressivita, solo Chatterbox), speed 0.8-1.2 (velocita di lettura)."
    )
    r = ai.structured(
        "Sei un direttore del doppiaggio. Rispondi solo in JSON.", user, SUGGEST_SCHEMA, project_id=pid, temperature=0.3
    )
    out = []
    for p in r.get("picks", [])[:3]:
        i = p.get("candidate")
        if not isinstance(i, int) or not 0 <= i < len(cands):
            continue
        cand = dict(cands[i])
        style = dict(cand.get("style") or {})
        if p.get("exaggeration") is not None and cand["engine"] == "chatterbox":
            style["exaggeration"] = round(min(1.0, max(0.25, float(p["exaggeration"]))), 2)
        cand["style"] = style
        if p.get("speed"):
            cand["length_scale"] = round(1 / min(1.2, max(0.8, float(p["speed"]))), 2)
        cand["reason"] = p.get("reason", "")
        out.append(cand)
    return {"character": c["name"], "candidates": out}
