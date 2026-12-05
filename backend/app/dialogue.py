"""Dialoghi a piu voci (radiodramma, audiolibro con interpreti): la scena diventa una sequenza di battute,
ognuna letta dalla voce del suo personaggio; il resto e affidato al narratore.

Formati riconosciuti nel testo:
  NOME: battuta            (sceneggiatura)
  — Battuta, — disse Ada.  (dialogo all'italiana con trattino lungo: attribuito al personaggio citato nell'inciso)
  «Battuta» disse Ada.     (virgolette basse)
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

from . import core, settings, voice
from .errors import InvalidInput, NotFound

SCRIPT_LINE = re.compile(r"^\s*([A-ZÀ-Ý][\wÀ-ÿ' .-]{0,30}?)\s*:\s*(.+)$")
DASH_LINE = re.compile(r"^\s*[—–-]\s*(.+)$")
QUOTES = re.compile(r"«([^»]+)»")
SPEECH_VERBS = (
    r"(?:disse|dice|chiese|chiede|rispose|risponde|sussurr[oò]|grid[oò]|mormor[oò]|esclam[oò]|replic[oò]|aggiunse)"
)


def _speaker_in(text, names):
    m = re.search(SPEECH_VERBS + r"\s+([A-ZÀ-Ý][\wÀ-ÿ']+)", text)
    if m and m.group(1).lower() in names:
        return names[m.group(1).lower()]
    for low, real in names.items():
        if re.search(r"\b" + re.escape(low) + r"\b", text.lower()):
            return real
    return None


def parse(pid, text: str) -> list[dict]:
    """Restituisce [{speaker, text}] in ordine; speaker = nome del personaggio o 'Narratore'."""
    names = {
        c["name"].lower(): c["name"] for c in core.rows("SELECT name FROM story_characters WHERE project_id=?", (pid,))
    }
    for v in core.rows("SELECT name FROM voices WHERE project_id=?", (pid,)):
        names.setdefault(v["name"].lower(), v["name"])
    out = []

    def add(sp, t):
        t = t.strip()
        if not t:
            return
        if out and out[-1]["speaker"] == sp:
            out[-1]["text"] += " " + t
        else:
            out.append({"speaker": sp, "text": t})

    for para in [p for p in re.split(r"\n\s*\n|\n", text or "") if p.strip()]:
        m = SCRIPT_LINE.match(para)
        if m and (m.group(1).strip().lower() in names or m.group(1).isupper()):
            sp = names.get(m.group(1).strip().lower(), m.group(1).strip().title())
            add(sp, m.group(2))
            continue
        m = DASH_LINE.match(para)
        if m:
            parts = re.split(r"\s*[—–]\s*", m.group(1))
            spoken, incisi = parts[0::2], parts[1::2]
            sp = _speaker_in(" ".join(incisi), names) or "Narratore"
            for k, s in enumerate(spoken):
                add(sp, s)
                if k < len(incisi):
                    add("Narratore", incisi[k])
            continue
        if QUOTES.search(para):
            pos = 0
            sp = _speaker_in(QUOTES.sub(" ", para), names) or "Narratore"
            for q in QUOTES.finditer(para):
                add("Narratore", para[pos : q.start()])
                add(sp, q.group(1))
                pos = q.end()
            add("Narratore", para[pos:])
            continue
        add("Narratore", para)
    return out


def cast_map(pid, speakers) -> dict:
    """Voce per ogni interlocutore: voce del personaggio, poi voce con lo stesso nome, poi narratore."""
    voices = voice.list_voices(pid)
    if not voices:
        raise InvalidInput(
            "Nessuna voce nel progetto", hint="Crea almeno la voce del Narratore o fai il casting dei personaggi"
        )
    chars = {c["id"]: c["name"] for c in core.rows("SELECT id,name FROM story_characters WHERE project_id=?", (pid,))}
    by_char = {chars.get(v["character_id"], "").lower(): v for v in voices if v["character_id"]}
    by_name = {v["name"].lower(): v for v in voices}
    narrator = by_name.get("narratore") or voices[0]
    out, missing = {}, []
    for s in speakers:
        v = by_char.get(s.lower()) or by_name.get(s.lower())
        if not v:
            missing.append(s)
            v = narrator
        out[s] = v
    return {"voices": out, "fallback": missing}


def render_scene(pid, node_id) -> dict:
    """Sintetizza tutte le battute della scena (una take per battuta) raggruppando per voce."""
    n = core.one("SELECT * FROM narrative_nodes WHERE id=? AND project_id=?", (node_id, pid))
    if not n:
        raise NotFound("Scena non trovata")
    text = json.loads(n["content_json"] or "{}").get("text")
    if not text:
        raise InvalidInput("La scena non ha ancora testo")
    lines = parse(pid, text)
    cm = cast_map(pid, sorted({ln["speaker"] for ln in lines}))
    # le take precedenti delle battute di questa scena diventano obsolete
    core.exec(
        "UPDATE voice_takes SET status='stale' WHERE project_id=? AND node_id=? AND qc_json LIKE '%\"line_no\"%'",
        (pid, node_id),
    )
    tmp = Path(tempfile.mkdtemp(dir=settings.path("cache")))
    results = [None] * len(lines)
    try:
        groups: dict[str, list[int]] = {}
        for i, ln in enumerate(lines):
            groups.setdefault(cm["voices"][ln["speaker"]]["id"], []).append(i)
        for vid, idx in groups.items():
            v = voice.get_voice(pid, vid)
            d = tmp / vid
            d.mkdir()
            wavs = voice.render_lines(pid, v, [lines[i]["text"] for i in idx], d)
            for i, w in zip(idx, wavs):
                t = voice._store_take(pid, v, lines[i]["text"], w, node_id, line_no=i)
                results[i] = {
                    **lines[i],
                    "voice": v["name"],
                    "take_id": t["id"],
                    "asset_id": t["asset_id"],
                    "duration_s": t["qc"].get("duration_s"),
                }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"node_id": node_id, "title": n["title"], "lines": results, "fallback_to_narrator": cm["fallback"]}


def scene_lines(pid, node_id) -> list[dict]:
    """Ultime take per battuta della scena (non obsolete), in ordine."""
    rows = core.rows(
        "SELECT * FROM voice_takes WHERE project_id=? AND node_id=? AND status!='stale' ORDER BY created_at",
        (pid, node_id),
    )
    best = {}
    for t in rows:
        qc = json.loads(t["qc_json"] or "{}")
        if qc.get("line_no") is None:
            continue
        cur = best.get(qc["line_no"])
        if cur is None or t["status"] == "approved" or cur["status"] != "approved":
            best[qc["line_no"]] = {**t, "qc": qc}
    return [best[k] for k in sorted(best)]
