"""Revisione editoriale (sez. 15): continuity check, developmental edit, style edit, copy edit, proofreading.

Le passate che modificano il testo NON lo sovrascrivono: producono una proposta con diff parola per parola.
L'autore accetta (nuova versione del capitolo) o rifiuta. I testi lunghi sono lavorati a blocchi di paragrafi,
cosi il modello non riassume ne tronca; una proposta che cambia troppo il testo viene segnalata.
"""

from __future__ import annotations

import json
import re

from . import ai, book, core, review_notes, writer
from .errors import Conflict, InvalidInput, NotFound

REWRITE = {
    "style": (
        "Sei un editor di stile per la narrativa italiana.",
        "Rendi lo stile coerente con il resto del romanzo e con il tono indicato: ritmo, varieta delle frasi, "
        "dialoghi naturali, eliminazione di ripetizioni e cliche. NON cambiare trama, eventi, fatti, nomi o punto di vista.",
        0.45,
    ),
    "copy": (
        "Sei un redattore (copy editor) professionista.",
        "Correggi grammatica, sintassi, punteggiatura, concordanze, coerenza di nomi, numeri, maiuscole e tempi verbali. "
        "Interventi minimi: non riscrivere frasi corrette, non cambiare lo stile ne il contenuto.",
        0.2,
    ),
    "proofread": (
        "Sei un correttore di bozze.",
        "Correggi SOLO refusi, errori di battitura, spazi, apostrofi, accenti e punteggiatura evidente. "
        "Non modificare nient'altro.",
        0.1,
    ),
}
MAX_CHANGE = {"style": 0.45, "copy": 0.2, "proofread": 0.08}


def _chunks(text, max_words=900):
    out, cur, n = [], [], 0
    for p in book._paras(text):
        w = book.words(p)
        if cur and n + w > max_words:
            out.append(cur)
            cur, n = [], 0
        cur.append(p)
        n += w
    if cur:
        out.append(cur)
    return out


def _latest_version(node_id):
    r = core.one("SELECT MAX(version) v FROM chapter_versions WHERE node_id=?", (node_id,))
    return r["v"] if r else None


def rewrite_pass(pid, node_id, kind, model=None):
    if kind not in REWRITE:
        raise InvalidInput("Passata non valida: style, copy, proofread")
    ch = book.chapter(pid, node_id)
    if not ch["text"].strip():
        raise InvalidInput("Il capitolo non ha ancora testo")
    m = book.meta(pid)
    system, instr, temp = REWRITE[kind]
    out = []
    for block in _chunks(ch["text"]):
        src = "\n\n".join(block)
        res = ai.text(
            system,
            f"{instr}\nTono e genere del libro: {m['genre']} - punto di vista {book.POV_MODES.get(m['pov_mode'])}, tempo {m['tense']}.\n"
            "Restituisci SOLO il testo revisionato, con gli stessi paragrafi separati da una riga vuota.\n\n"
            f"TESTO DA REVISIONARE:\n{src}",
            project_id=pid,
            model=model,
            temperature=temp,
            timeout=1800,
        ).strip()
        if book.words(res) < 0.5 * book.words(src):  # risposta troncata o riassunto: si mantiene l'originale del blocco
            res = src
        out.append(res)
    new = "\n\n".join(out)
    d = book.diff(ch["text"], new)
    warn = d["changed_ratio"] > MAX_CHANGE[kind]
    pid_ = core.uid()
    core.exec(
        "INSERT INTO edit_passes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            pid_,
            pid,
            node_id,
            kind,
            "proposed",
            _latest_version(node_id),
            new,
            json.dumps({k: v for k, v in d.items() if k != "chunks"} | {"warning_large_change": warn}),
            "[]",
            core.now(),
            None,
        ),
    )
    return {
        "pass_id": pid_,
        "kind": kind,
        "diff": d,
        "warning": "La proposta cambia il testo piu del previsto: controlla bene" if warn else None,
    }


def decide(pid, pass_id, accept: bool):
    p = core.one("SELECT * FROM edit_passes WHERE id=? AND project_id=?", (pass_id, pid))
    if not p:
        raise NotFound("Proposta di revisione non trovata")
    if p["status"] != "proposed":
        raise Conflict(f"Proposta gia {p['status']}")
    if accept:
        if p["base_version"] is not None and _latest_version(p["node_id"]) != p["base_version"]:
            raise Conflict("Il capitolo e stato modificato dopo la proposta: ripeti la passata sulla versione attuale")
        v = book.save_text(pid, p["node_id"], p["output_text"], source=p["kind"], note=f"Passata {p['kind']} accettata")
        core.exec("UPDATE edit_passes SET status='accepted',decided_at=? WHERE id=?", (core.now(), pass_id))
        return {"accepted": True, "version": v}
    core.exec("UPDATE edit_passes SET status='rejected',decided_at=? WHERE id=?", (core.now(), pass_id))
    return {"accepted": False}


def passes(pid, node_id=None):
    sql = "SELECT id,node_id,kind,status,base_version,stats_json,notes_json,created_at,decided_at FROM edit_passes WHERE project_id=?"
    args = [pid]
    if node_id:
        sql += " AND node_id=?"
        args.append(node_id)
    return core.rows(sql + " ORDER BY created_at DESC", tuple(args))


def pass_detail(pid, pass_id):
    p = core.one("SELECT * FROM edit_passes WHERE id=? AND project_id=?", (pass_id, pid))
    if not p:
        raise NotFound("Proposta non trovata")
    if p["node_id"] and p["output_text"] is not None:
        base = core.one(
            "SELECT text FROM chapter_versions WHERE node_id=? AND version=?", (p["node_id"], p["base_version"])
        )
        p["diff"] = book.diff(base["text"] if base else "", p["output_text"])
    return p


ISSUES_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": [
                            "personaggio",
                            "timeline",
                            "luogo",
                            "oggetto",
                            "fatto",
                            "pov",
                            "tempo_verbale",
                            "altro",
                        ],
                    },
                    "severity": {"type": "string", "enum": ["alta", "media", "bassa"]},
                    "quote": {"type": "string"},
                    "explanation": {"type": "string"},
                    "suggestion": {"type": "string"},
                },
                "required": ["type", "severity", "quote", "explanation", "suggestion"],
            },
        }
    },
    "required": ["issues"],
}
SEV = {"alta": 10, "media": 50, "bassa": 90}


def continuity_check(pid, node_id, model=None):
    """Confronta il capitolo con canone, fatti, timeline e capitoli precedenti; i problemi diventano note di revisione."""
    chs = book.chapters(pid, with_text=True)
    idx = next((i for i, c in enumerate(chs) if c["id"] == node_id), None)
    if idx is None:
        raise NotFound("Capitolo non trovato")
    ch = chs[idx]
    if not ch["text"]:
        raise InvalidInput("Il capitolo non ha ancora testo")
    m = book.meta(pid)
    prev = "\n".join(f"Cap. {c['number']}: {c['summary']}" for c in chs[:idx] if c["summary"])[-4000:]
    data = ai.structured(
        "Sei il Continuity Supervisor: trovi solo incongruenze reali e verificabili, con la citazione esatta.",
        f"{writer.canon_context(pid, ch['title'])}\nPUNTO DI VISTA DEL LIBRO: {book.POV_MODES.get(m['pov_mode'])}; POV del capitolo: {ch['pov']}; "
        f"TEMPO VERBALE: {m['tense']}\nRIASSUNTI PRECEDENTI:\n{prev or '(nessuno)'}\n\nCAPITOLO {ch['number']} - {ch['title']}:\n{ch['text'][:14000]}\n\n"
        "Elenca le incongruenze con canone, fatti, timeline, luoghi, oggetti, punto di vista e tempo verbale. Se non ce ne sono, lista vuota.",
        ISSUES_SCHEMA,
        project_id=pid,
        model=model,
        temperature=0.1,
        timeout=1800,
    )
    issues = [i for i in data["issues"] if i.get("explanation")]
    for i in issues:
        review_notes.add(
            pid,
            {
                "subject_type": "narrative_node",
                "subject_id": node_id,
                "category": "continuita",
                "priority": SEV.get(i["severity"], 50),
                "note": f"[{i['type']}] {i['explanation']} - \"{i['quote'][:160]}\" -> {i['suggestion']}",
            },
        )
    pid_ = core.uid()
    core.exec(
        "INSERT INTO edit_passes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            pid_,
            pid,
            node_id,
            "continuity",
            "info",
            _latest_version(node_id),
            None,
            json.dumps({"issues": len(issues)}),
            json.dumps(issues, ensure_ascii=False),
            core.now(),
            core.now(),
        ),
    )
    return {"pass_id": pid_, "issues": issues}


DEV_SCHEMA = {
    "type": "object",
    "properties": {
        "assessment": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "issues": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "chapter": {"type": "integer"},
                    "area": {"type": "string"},
                    "problem": {"type": "string"},
                    "suggestion": {"type": "string"},
                    "priority": {"type": "string", "enum": ["alta", "media", "bassa"]},
                },
                "required": ["chapter", "area", "problem", "suggestion", "priority"],
            },
        },
    },
    "required": ["assessment", "strengths", "issues"],
}


def developmental_review(pid, model=None):
    """Valutazione strutturale del libro: ritmo, archi, sottotrame, tensione, coerenza della struttura scelta."""
    m = book.meta(pid)
    chs = book.chapters(pid)
    if not any(c["words"] for c in chs):
        raise InvalidInput("Servono capitoli scritti per la revisione strutturale")
    outline = "\n".join(
        f"{c['number']}. {c['title']} [POV {c['pov']}, {c['words']} parole] - {c['summary'] or c['brief']}" for c in chs
    )
    arcs = "\n".join(f"{a['character_name']}: da '{a['start_state']}' a '{a['end_state']}'" for a in book.arcs(pid))
    subs = "\n".join(f"{s['name']} ({s['status']}): {s['description']}" for s in book.subplots(pid))
    data = ai.structured(
        "Sei un editor di sviluppo (developmental editor) di una casa editrice.",
        f"LOGLINE: {m['logline']}\nSTRUTTURA PREVISTA: {book.STRUCTURES[m['structure']]}\nARCHI:\n{arcs or '-'}\nSOTTOTRAME:\n{subs or '-'}\n"
        f"SCALETTA CON RIASSUNTI:\n{outline}\n\nValuta struttura, ritmo, tensione, archi, sottotrame irrisolte, capitoli deboli o ridondanti. "
        "Indica i problemi per capitolo (numero) con suggerimenti concreti.",
        DEV_SCHEMA,
        project_id=pid,
        model=model,
        temperature=0.3,
        timeout=1800,
    )
    ids = {c["number"]: c["id"] for c in chs}
    for i in data["issues"]:
        review_notes.add(
            pid,
            {
                "subject_type": "narrative_node" if i["chapter"] in ids else "project",
                "subject_id": ids.get(i["chapter"], pid),
                "category": "sviluppo",
                "priority": SEV.get(i["priority"], 50),
                "note": f"[{i['area']}] {i['problem']} -> {i['suggestion']}",
            },
        )
    pid_ = core.uid()
    core.exec(
        "INSERT INTO edit_passes VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            pid_,
            pid,
            None,
            "developmental",
            "info",
            None,
            data["assessment"],
            json.dumps({"issues": len(data["issues"]), "strengths": data["strengths"]}, ensure_ascii=False),
            json.dumps(data["issues"], ensure_ascii=False),
            core.now(),
            core.now(),
        ),
    )
    return {"pass_id": pid_, **data}


def mechanical_checks(text: str) -> list[dict]:
    """Controlli deterministici da correttore di bozze, senza LLM."""
    out = []
    rules = [
        (r"[ \t]{2,}", "spazi doppi"),
        (r"\s+([,.;:!?])", "spazio prima della punteggiatura"),
        (r"\b(\w+) \1\b", "parola ripetuta"),
        (r"\bpo'\b|\bpò\b", "po' va scritto con l'apostrofo (po')"),
        (r"\b(qual'è)\b", "qual e si scrive senza apostrofo"),
        (r"\.{4,}", "piu di tre puntini"),
        (r"[«“][^»”]*$", "virgolette aperte e non chiuse nel paragrafo"),
    ]
    for para_no, p in enumerate(book._paras(text), 1):
        for pat, label in rules:
            for mm in re.finditer(pat, p, re.I | re.M):
                if label == "po' va scritto con l'apostrofo (po')" and mm.group(0) == "po'":
                    continue
                out.append(
                    {"paragraph": para_no, "issue": label, "excerpt": p[max(0, mm.start() - 20) : mm.end() + 20]}
                )
    return out[:200]
