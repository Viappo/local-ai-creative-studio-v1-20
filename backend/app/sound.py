"""Effetti sonori, Foley e ambienze (sez. 16).

- Generazione locale con Stable Audio 3 Small SFX via ComfyUI (prompt in inglese, varianti, durata fino a 2 minuti).
- Importazione di suoni propri (con licenza dichiarata) nella stessa libreria.
- Loop senza stacco per le ambienze (dissolvenza incrociata tra coda e testa).
- Cue sheet: l'LLM legge le scene e propone gli effetti e le ambienze da collocare, con l'ancora nel testo.
Nessun suono viene simulato: senza motore la generazione si ferma con il motivo.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from . import ai, assets, audio_analysis, core, providers, settings, workflow_library
from .errors import InvalidInput, NotFound

CATEGORIES = {
    "sfx": ("Effetto sonoro", "isolated sound effect, clean recording, no music, no speech"),
    "foley": ("Foley", "foley recording, close-miked, dry studio sound, no music, no speech"),
    "ambience": ("Ambienza", "continuous ambient background soundscape, steady texture, no music, no speech"),
    "music_bed": ("Tappeto musicale", "instrumental background music bed, unobtrusive"),
    "voice": ("Voce", ""),
    "other": ("Altro", ""),
}
NEGATIVE = {
    "sfx": "music, speech, voice, singing",
    "foley": "music, speech, voice, reverb",
    "ambience": "music, speech, voice, sudden loud sounds",
}
MAX_SECONDS = 120


def _row(s):
    s["tags"] = json.loads(s.pop("tags_json") or "[]")
    s["qc"] = json.loads(s.pop("qc_json") or "{}")
    return s


def library(pid, category=None, q=None):
    sql, args = "SELECT * FROM sounds WHERE project_id=?", [pid]
    if category:
        sql, args = sql + " AND category=?", args + [category]
    if q:
        sql, args = sql + " AND (name LIKE ? OR prompt LIKE ? OR tags_json LIKE ?)", args + [f"%{q}%"] * 3
    return [_row(s) for s in core.rows(sql + " ORDER BY created_at DESC", tuple(args))]


def get(pid, sid):
    s = core.one("SELECT * FROM sounds WHERE id=? AND project_id=?", (sid, pid))
    if not s:
        raise NotFound("Suono non trovato")
    return _row(s)


def _insert(pid, **kw):
    sid = core.uid()
    cols = {"id": sid, "project_id": pid, "created_at": core.now(), **kw}
    for k in ("tags_json", "qc_json"):
        if k in cols and not isinstance(cols[k], str):
            cols[k] = json.dumps(cols[k], ensure_ascii=False)
    core.exec(f"INSERT INTO sounds({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values()))
    return get(pid, sid)


def _qc(path: Path) -> dict:
    try:
        a = audio_analysis.analyze(path)
        return {
            **{
                k: a.get(k)
                for k in (
                    "duration_s",
                    "peak_dbfs",
                    "integrated_lufs",
                    "true_peak_dbtp",
                    "clipped_runs",
                    "head_silence_s",
                    "tail_silence_s",
                    "empty",
                )
            },
            "check": audio_analysis.check(a, "raw"),
        }
    except Exception as e:  # noqa: BLE001
        return {"error": getattr(e, "message", str(e))}


def generate(pid, x) -> list[dict]:
    category = x.get("category", "sfx")
    if category not in ("sfx", "foley", "ambience"):
        raise InvalidInput("Categoria generabile: sfx, foley, ambience")
    prompt = (x.get("prompt") or "").strip()
    if not prompt:
        raise InvalidInput("Descrivi il suono (in inglese rende meglio, es. 'heavy wooden door creaks open slowly')")
    duration = float(x.get("duration", 6 if category != "ambience" else 30))
    if not 1 <= duration <= MAX_SECONDS:
        raise InvalidInput(f"Durata ammessa: 1-{MAX_SECONDS} secondi")
    variants = max(1, min(4, int(x.get("variants", 2))))
    wf = workflow_library.default_for("sound_effect", pid)
    full = f"{prompt}. {CATEGORIES[category][1]}"
    name = (x.get("name") or prompt[:40]).strip()
    out = []
    for v in range(variants):
        r = workflow_library.run(
            pid,
            wf,
            {
                "prompt": full,
                "negative_prompt": NEGATIVE.get(category, ""),
                "seconds": duration,
                "seed": x.get("seed") if variants == 1 else None,
                "steps": x.get("steps"),
                "cfg": x.get("cfg"),
            },
            timeout=int(x.get("timeout", 900)),
            asset_name=f"{category}_{name}_v{v + 1}",
            extra_meta={"kind": category},
        )
        a = r["assets"][0]
        s = _insert(
            pid,
            category=category,
            name=f"{name} (v{v + 1})",
            prompt=prompt,
            tags_json=x.get("tags") or [category],
            duration=duration,
            seed=r["seed"],
            asset_id=a["id"],
            source="generated",
            license=a.get("license") or "",
            qc_json=_qc(core.resolve(a["path"])),
        )
        if category == "ambience" and x.get("loop", True):
            s = make_loop(pid, s["id"])
        out.append(s)
    return out


def import_sound(pid, x) -> dict:
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (x.get("asset_id"), pid))
    if not a:
        raise NotFound("File audio non trovato tra gli asset del progetto")
    if a["type"] != "audio":
        raise InvalidInput("Il file non e audio")
    category = x.get("category", "sfx")
    if category not in CATEGORIES:
        raise InvalidInput("Categoria: " + ", ".join(CATEGORIES))
    lic = (x.get("license") or "").strip()
    if not lic:
        raise InvalidInput("Indica la licenza del suono (es. CC0, CC-BY 4.0 con autore, registrazione propria)")
    qc = _qc(core.resolve(a["path"]))
    return _insert(
        pid,
        category=category,
        name=x.get("name") or a["name"],
        prompt="",
        tags_json=x.get("tags") or [category],
        duration=qc.get("duration_s"),
        asset_id=a["id"],
        source="imported",
        license=lic,
        qc_json=qc,
        loop=int(bool(x.get("loop"))),
    )


def make_loop(pid, sid, xfade=None) -> dict:
    """Loop senza stacco: la coda sfuma sulla testa (equal power), cosi il file si ripete senza click."""
    s = get(pid, sid)
    a = core.one("SELECT * FROM assets WHERE id=?", (s["asset_id"],))
    src = core.resolve(a["path"])
    dur = audio_analysis.analyze(src, loudness=False).get("duration_s", 0)
    xf = float(xfade or min(2.0, max(0.3, dur * 0.15)))
    if dur < 2 * xf + 0.5:
        raise InvalidInput("Suono troppo corto per un loop")
    tmp = Path(tempfile.mkdtemp(dir=settings.path("cache")))
    try:
        out = tmp / "loop.wav"
        body = dur - xf
        providers.ffmpeg().run(
            {
                "capability": "audio.edit",
                "args": [
                    "-y",
                    "-i",
                    str(src),
                    "-filter_complex",
                    f"[0:a]asplit=2[a][b];[a]atrim=start={xf}:end={body},asetpts=PTS-STARTPTS[mid];"
                    f"[b]asplit=2[c][d];[c]atrim=start={body},asetpts=PTS-STARTPTS,afade=t=out:d={xf}:curve=qsin[tail];"
                    f"[d]atrim=end={xf},asetpts=PTS-STARTPTS,afade=t=in:d={xf}:curve=qsin[head];"
                    f"[tail][head]amix=inputs=2:normalize=0[seam];[seam][mid]concat=n=2:v=0:a=1[out]",
                    "-map",
                    "[out]",
                    "-ar",
                    "48000",
                    str(out),
                ],
            },
            project_id=pid,
        )
        na = assets.ingest(
            pid,
            f"loop_{s['name']}.wav",
            out.read_bytes(),
            "audio/wav",
            s["license"] or "generated-local",
            {"loop_of": s["id"], "crossfade_s": xf},
        )
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    core.exec(
        "UPDATE sounds SET asset_id=?,loop=1,duration=?,qc_json=? WHERE id=?",
        (na["id"], round(dur - xf, 3), json.dumps(_qc(core.resolve(na["path"]))), sid),
    )
    return get(pid, sid)


def delete(pid, sid):
    get(pid, sid)
    core.exec("DELETE FROM sounds WHERE id=?", (sid,))
    core.exec("UPDATE sound_cues SET sound_id=NULL,status='planned' WHERE sound_id=?", (sid,))
    return True


# --------------------------------------------------------------------------- cue sheet dalle scene
CUE_SCHEMA = {
    "type": "object",
    "properties": {
        "cues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": ["sfx", "foley", "ambience"]},
                    "description": {"type": "string"},
                    "prompt_en": {"type": "string"},
                    "anchor_text": {"type": "string"},
                    "duration": {"type": "number"},
                },
                "required": ["category", "description", "prompt_en", "anchor_text", "duration"],
            },
        }
    },
    "required": ["cues"],
}


def cue_sheet(pid, node_ids=None, replace=True) -> list[dict]:
    """Per ogni scena scritta: un'ambienza continua e gli effetti/Foley ancorati a una frase del testo."""
    nodes = [n for n in core.nodes(pid) if (not node_ids or n["id"] in node_ids)]
    nodes = [n for n in nodes if json.loads(n["content_json"] or "{}").get("text")]
    if not nodes:
        raise InvalidInput("Nessuna scena scritta da cui ricavare gli effetti")
    out = []
    for n in nodes:
        text = json.loads(n["content_json"])["text"]
        user = (
            f"Scena: {n['title']}\n\n{text[:6000]}\n\nProponi il sound design: UNA ambienza continua per la scena e fino a 6 "
            "effetti o Foley puntuali. description in italiano; prompt_en in inglese, concreto e fisico (materiale, azione, "
            "spazio); anchor_text = frase ESATTA del testo dove il suono avviene (per l'ambienza la prima frase); duration in "
            "secondi (ambienza 20-60, effetti 1-8)."
        )
        r = ai.structured(
            "Sei un sound designer per audiolibri e cinema. Rispondi solo in JSON.",
            user,
            CUE_SCHEMA,
            project_id=pid,
            temperature=0.4,
        )
        if replace:
            core.exec("DELETE FROM sound_cues WHERE project_id=? AND node_id=? AND status='planned'", (pid, n["id"]))
        for i, c in enumerate(r.get("cues", [])[:8]):
            if c.get("category") not in ("sfx", "foley", "ambience") or not c.get("prompt_en"):
                continue
            dur = float(c.get("duration") or 4)
            dur = min(max(dur, 1.0), 60.0 if c["category"] == "ambience" else 12.0)
            cid = core.uid()
            core.exec(
                "INSERT INTO sound_cues VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    cid,
                    pid,
                    n["id"],
                    i,
                    c["category"],
                    c["description"],
                    c["prompt_en"],
                    c.get("anchor_text", ""),
                    dur,
                    None,
                    "planned",
                    core.now(),
                ),
            )
            out.append(core.one("SELECT * FROM sound_cues WHERE id=?", (cid,)))
    return out


def cues(pid, node_id=None):
    sql = "SELECT c.*,n.title node_title FROM sound_cues c LEFT JOIN narrative_nodes n ON n.id=c.node_id WHERE c.project_id=?"
    return core.rows(
        sql + (" AND c.node_id=?" if node_id else "") + " ORDER BY n.ordinal,c.ordinal",
        (pid, node_id) if node_id else (pid,),
    )


def update_cue(pid, cid, x):
    c = core.one("SELECT * FROM sound_cues WHERE id=? AND project_id=?", (cid, pid))
    if not c:
        raise NotFound("Cue non trovato")
    vals = {
        k: x[k]
        for k in ("category", "description", "prompt_en", "anchor_text", "duration", "sound_id", "status")
        if k in x
    }
    if vals:
        core.exec(f"UPDATE sound_cues SET {','.join(k + '=?' for k in vals)} WHERE id=?", (*vals.values(), cid))
    return core.one("SELECT * FROM sound_cues WHERE id=?", (cid,))


def generate_cues(pid, only_planned=True) -> dict:
    """Genera i suoni dei cue (una variante ciascuno) e li collega."""
    done, failed = 0, []
    for c in cues(pid):
        if only_planned and c["status"] != "planned":
            continue
        try:
            s = generate(
                pid,
                {
                    "category": c["category"],
                    "prompt": c["prompt_en"],
                    "duration": c["duration"],
                    "variants": 1,
                    "name": c["description"][:40],
                },
            )[0]
        except Exception as e:  # noqa: BLE001 - il primo errore di motore ferma il lotto con il motivo
            failed.append({"cue": c["id"], "error": getattr(e, "message", str(e))})
            if getattr(e, "status", 0) in (501, 503) or type(e).__name__ in (
                "EngineNotInstalled",
                "ProviderUnavailable",
            ):
                break
            continue
        update_cue(pid, c["id"], {"sound_id": s["id"], "status": "generated"})
        done += 1
    return {"generated": done, "failed": failed}
