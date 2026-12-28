"""P1 Libro: Story Architect, gestione capitoli, versioni, archi, sottotrame, scrittura per beat.

Pipeline (sez. 15): IDEA -> STORY ARCHITECT -> OUTLINE -> SCENE/BEAT -> CHAPTER WRITER -> CONTINUITY CHECK
-> DEVELOPMENTAL / STYLE / COPY EDIT -> PROOFREAD -> BOOK EDITOR -> EXPORT
"""

from __future__ import annotations

import difflib
import json
import re

from . import ai, book_style, core, dependencies, memory, settings, story
from .errors import Conflict, InvalidInput, NotFound

ACTIVE = "status NOT IN ('stale','archived')"
STRUCTURES = {
    "three_act": "struttura in tre atti (setup ~25%, confronto ~50%, risoluzione ~25%) con punti di svolta chiari",
    "hero_journey": "viaggio dell'eroe (mondo ordinario, chiamata, soglia, prove, crisi, ricompensa, ritorno)",
    "save_the_cat": "beat sheet Save the Cat (immagine d'apertura, catalizzatore, punto di non ritorno, midpoint, tutto e perduto, finale)",
    "kishotenketsu": "kishotenketsu (introduzione, sviluppo, svolta, conclusione) senza conflitto centrale forzato",
    "free": "struttura libera scelta dall'autore",
}
POV_MODES = {
    "first": "prima persona",
    "third_limited": "terza persona limitata",
    "third_omniscient": "terza persona onnisciente",
    "multiple": "punti di vista multipli (terza persona limitata, un POV per capitolo)",
    "second": "seconda persona",
}
TRIM_SIZES = {
    "15x21": (150, 210),
    "A5": (148, 210),
    "14x21": (140, 210),
    "13x20": (130, 200),
    "17x24": (170, 240),
    "5x8in": (127, 203.2),
    "5.5x8.5in": (139.7, 215.9),
    "6x9in": (152.4, 228.6),
}


def words(text: str) -> int:
    return len(re.findall(r"\w+", text or "", re.UNICODE))


# --------------------------------------------------------------------------- metadati
META_FIELDS = (
    "logline",
    "premise",
    "structure",
    "pov_mode",
    "tense",
    "target_words",
    "audience",
    "genre",
    "subtitle",
    "author",
    "publisher",
    "isbn",
    "edition",
    "copyright_text",
    "dedication",
    "synopsis",
    "trim_size",
    "body_font_size",
    "paper",
)


def meta(pid):
    m = core.one("SELECT * FROM book_meta WHERE project_id=?", (pid,))
    if not m:
        p = core.require_project(pid)
        core.exec(
            "INSERT INTO book_meta(project_id,premise,author,updated_at) VALUES(?,?,?,?)",
            (pid, p["concept"], settings.get("author") or "", core.now()),
        )
        m = core.one("SELECT * FROM book_meta WHERE project_id=?", (pid,))
    return m


def save_meta(pid, x):
    meta(pid)
    vals = {k: v for k, v in x.items() if k in META_FIELDS and v is not None}
    if "structure" in vals and vals["structure"] not in STRUCTURES:
        raise InvalidInput("Struttura non valida: " + ", ".join(STRUCTURES))
    if "pov_mode" in vals and vals["pov_mode"] not in POV_MODES:
        raise InvalidInput("Punto di vista non valido: " + ", ".join(POV_MODES))
    if "trim_size" in vals and vals["trim_size"] not in TRIM_SIZES:
        raise InvalidInput("Formato non valido: " + ", ".join(TRIM_SIZES))
    if "isbn" in vals and vals["isbn"] and not valid_isbn(vals["isbn"]):
        raise InvalidInput("ISBN non valido (cifra di controllo errata)")
    if vals:
        before = meta(pid)
        sets = ",".join(f"{k}=?" for k in vals)
        core.exec(f"UPDATE book_meta SET {sets},updated_at=? WHERE project_id=?", (*vals.values(), core.now(), pid))
        on_cover = [k for k in ("subtitle", "author") if k in vals and before.get(k) != vals[k]]
        if on_cover:  # la copertina stampa sottotitolo e autore
            dependencies.invalidate(
                pid, "book_meta", [pid], ["text"], "dati di copertina cambiati: " + ", ".join(on_cover)
            )
    return meta(pid)


def valid_isbn(isbn: str) -> bool:
    d = re.sub(r"[^0-9Xx]", "", isbn)
    if len(d) == 13 and d.isdigit():
        s = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(d[:12]))
        return (10 - s % 10) % 10 == int(d[12])
    if len(d) == 10:
        s = sum((10 - i) * (10 if c in "Xx" else int(c)) for i, c in enumerate(d))
        return s % 11 == 0
    return False


# --------------------------------------------------------------------------- struttura
def _content(n):
    return json.loads(n["content_json"] or "{}")


def parts(pid):
    return core.rows(
        f"SELECT * FROM narrative_nodes WHERE project_id=? AND type='part' AND {ACTIVE} ORDER BY ordinal", (pid,)
    )


def chapters(pid, with_text=False):
    out = []
    for part in parts(pid):
        for n in core.rows(
            f"SELECT * FROM narrative_nodes WHERE project_id=? AND type='chapter' AND parent_id=? AND {ACTIVE} "
            "ORDER BY ordinal",
            (pid, part["id"]),
        ):
            out.append(_chapter_view(n, part, with_text))
    orphans = core.rows(
        f"SELECT * FROM narrative_nodes WHERE project_id=? AND type='chapter' AND {ACTIVE} AND "
        "(parent_id IS NULL OR parent_id NOT IN (SELECT id FROM narrative_nodes WHERE type='part')) ORDER BY ordinal",
        (pid,),
    )
    out += [_chapter_view(n, None, with_text) for n in orphans]
    for i, c in enumerate(out, 1):
        c["number"] = i
    return out


def _chapter_view(n, part, with_text):
    c = _content(n)
    v = {
        "id": n["id"],
        "part_id": part["id"] if part else None,
        "part_title": part["title"] if part else "",
        "ordinal": n["ordinal"],
        "title": c.get("title") or n["title"],
        "status": n["status"],
        "pov": c.get("pov", ""),
        "goal": c.get("goal", ""),
        "conflict": c.get("conflict", ""),
        "outcome": c.get("outcome", ""),
        "brief": c.get("brief", ""),
        "beats": c.get("beats", []),
        "reveal": c.get("reveal") or "",
        "hook": c.get("hook") or "",
        "location": c.get("location") or "",
        "clue": c.get("clue") or "",
        "time_label": c.get("time_label", ""),
        "summary": c.get("summary", ""),
        "words": words(c.get("text", "")),
        "target_words": c.get("target_words") or 0,
        "subplots": c.get("subplots", []),
    }
    if c.get("illustration_asset_id"):  # libro illustrato (es. regalo personalizzato): un'immagine per capitolo
        a = core.one("SELECT path FROM assets WHERE id=?", (c["illustration_asset_id"],))
        if a:
            v["illustration_asset_id"] = c["illustration_asset_id"]
            v["illustration_path"] = str(core.resolve(a["path"]))
    if with_text:
        v["text"] = c.get("text", "")
    return v


def chapter(pid, node_id, with_text=True):
    n = core.one("SELECT * FROM narrative_nodes WHERE id=? AND project_id=? AND type='chapter'", (node_id, pid))
    if not n:
        raise NotFound("Capitolo non trovato")
    part = core.one("SELECT * FROM narrative_nodes WHERE id=?", (n["parent_id"],)) if n["parent_id"] else None
    v = _chapter_view(n, part, with_text)
    v["versions"] = versions(pid, node_id)
    return v


def _set_content(node_id, content, status=None):
    if status:
        core.exec(
            "UPDATE narrative_nodes SET content_json=?,status=?,updated_at=? WHERE id=?",
            (json.dumps(content, ensure_ascii=False), status, core.now(), node_id),
        )
    else:
        core.exec(
            "UPDATE narrative_nodes SET content_json=?,updated_at=? WHERE id=?",
            (json.dumps(content, ensure_ascii=False), core.now(), node_id),
        )
    core.exec(
        "UPDATE narrative_nodes SET title=? WHERE id=? AND ?!=''",
        (content.get("title", ""), node_id, content.get("title", "")),
    )


CHAPTER_FIELDS = (
    "title",
    "pov",
    "goal",
    "conflict",
    "outcome",
    "brief",
    "beats",
    "time_label",
    "target_words",
    "subplots",
    "reveal",
    "hook",
)


def update_chapter(pid, node_id, x):
    n = core.one("SELECT * FROM narrative_nodes WHERE id=? AND project_id=? AND type='chapter'", (node_id, pid))
    if not n:
        raise NotFound("Capitolo non trovato")
    c = _content(n)
    for k in CHAPTER_FIELDS:
        if k in x and x[k] is not None:
            c[k] = x[k]
    _set_content(node_id, c)
    if "text" in x and x["text"] is not None and x["text"] != c.get("text", ""):
        save_text(pid, node_id, x["text"], source="manual", note=x.get("note", ""))
    return chapter(pid, node_id)


def add_part(pid, title):
    n = core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM narrative_nodes WHERE project_id=? AND type='part'", (pid,))[
        "n"
    ]
    i = core.uid()
    core.exec(
        "INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)",
        (i, pid, None, "part", n, title or f"Parte {n}", "draft", "{}", core.now(), core.now()),
    )
    return i


def add_chapter(pid, part_id=None, after_id=None, title="Nuovo capitolo", brief=""):
    core.require_project(pid)
    if not part_id and after_id:
        ref = core.one("SELECT parent_id FROM narrative_nodes WHERE id=? AND project_id=?", (after_id, pid))
        part_id = ref["parent_id"] if ref else None
    if not part_id:
        ps = parts(pid)
        part_id = ps[-1]["id"] if ps else add_part(pid, "Parte 1")
    siblings = core.rows(
        f"SELECT id,ordinal FROM narrative_nodes WHERE parent_id=? AND type='chapter' AND {ACTIVE} ORDER BY ordinal",
        (part_id,),
    )
    pos = len(siblings)
    if after_id:
        ids = [s["id"] for s in siblings]
        if after_id in ids:
            pos = ids.index(after_id) + 1
    i = core.uid()
    core.exec(
        "INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            pid,
            part_id,
            "chapter",
            0,
            title,
            "draft",
            json.dumps({"title": title, "brief": brief}, ensure_ascii=False),
            core.now(),
            core.now(),
        ),
    )
    order = [s["id"] for s in siblings]
    order.insert(pos, i)
    _renumber(order)
    return chapter(pid, i)


def _renumber(ids):
    for k, nid in enumerate(ids, 1):
        core.exec("UPDATE narrative_nodes SET ordinal=? WHERE id=?", (k, nid))


def reorder(pid, layout):
    """layout = [{part_id, chapters:[id,...]}] nell'ordine voluto (anche spostamenti tra parti)."""
    known = {c["id"] for c in chapters(pid)}
    seen = [cid for p in layout for cid in p["chapters"]]
    if set(seen) != known or len(seen) != len(known):
        raise InvalidInput("Il nuovo ordine deve contenere ogni capitolo attivo esattamente una volta")
    part_ids = {p["id"] for p in parts(pid)}
    for k, p in enumerate(layout, 1):
        if p["part_id"] not in part_ids:
            raise InvalidInput("Parte inesistente nel nuovo ordine")
        core.exec("UPDATE narrative_nodes SET ordinal=? WHERE id=?", (k, p["part_id"]))
        for j, cid in enumerate(p["chapters"], 1):
            core.exec("UPDATE narrative_nodes SET parent_id=?,ordinal=? WHERE id=?", (p["part_id"], j, cid))
    core.audit(pid, "book.reordered", {"chapters": len(seen)})
    return chapters(pid)


def archive_chapter(pid, node_id):
    ch = chapter(pid, node_id, with_text=False)
    core.exec("UPDATE narrative_nodes SET status='archived',updated_at=? WHERE id=?", (core.now(), node_id))
    core.audit(pid, "book.chapter_archived", {"node": node_id, "title": ch["title"]})
    return {"archived": node_id}


def split_chapter(pid, node_id, at_paragraph: int, new_title="Nuovo capitolo"):
    ch = chapter(pid, node_id)
    paras = _paras(ch["text"])
    if not 0 < at_paragraph < len(paras):
        raise InvalidInput(f"Indica un paragrafo tra 1 e {len(paras) - 1}")
    save_text(pid, node_id, "\n\n".join(paras[:at_paragraph]), source="split", note="Divisione capitolo")
    new = add_chapter(pid, ch["part_id"], node_id, new_title, "Seconda parte di: " + ch["title"])
    save_text(pid, new["id"], "\n\n".join(paras[at_paragraph:]), source="split", note="Da divisione di " + ch["title"])
    return {"first": chapter(pid, node_id, False), "second": chapter(pid, new["id"], False)}


def merge_with_next(pid, node_id):
    chs = chapters(pid, with_text=True)
    ids = [c["id"] for c in chs]
    if node_id not in ids:
        raise NotFound("Capitolo non trovato")
    k = ids.index(node_id)
    if k == len(ids) - 1:
        raise InvalidInput("E l'ultimo capitolo: non c'e un capitolo successivo da unire")
    a, b = chs[k], chs[k + 1]
    save_text(
        pid,
        a["id"],
        (a["text"].rstrip() + "\n\n* * *\n\n" + b["text"].lstrip()).strip(),
        source="merge",
        note="Unione con " + b["title"],
    )
    archive_chapter(pid, b["id"])
    return chapter(pid, a["id"], False)


def _paras(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


# --------------------------------------------------------------------------- versioni
def versions(pid, node_id):
    return core.rows(
        "SELECT id,version,title,words,source,note,created_at FROM chapter_versions WHERE project_id=? AND node_id=? "
        "ORDER BY version DESC",
        (pid, node_id),
    )


def save_text(pid, node_id, text, source="manual", note="", summary=None, title=None):
    n = core.one("SELECT * FROM narrative_nodes WHERE id=? AND project_id=?", (node_id, pid))
    if not n:
        raise NotFound("Capitolo non trovato")
    c = _content(n)
    c["text"] = text
    c["words"] = words(text)
    if summary is not None:
        c["summary"] = summary
    if title:
        c["title"] = title
    v = core.one("SELECT COALESCE(MAX(version),0)+1 v FROM chapter_versions WHERE node_id=?", (node_id,))["v"]
    core.exec(
        "INSERT INTO chapter_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            core.uid(),
            pid,
            node_id,
            v,
            c.get("title") or n["title"],
            text,
            c.get("summary", ""),
            c["words"],
            source,
            note,
            core.now(),
        ),
    )
    _set_content(node_id, c, status="written" if text.strip() else "draft")
    # i contenuti derivati (es. take vocali, riprese) che dipendono dal capitolo diventano da rivedere
    dependencies.invalidate(pid, "narrative_node", [node_id])
    return v


def version_text(pid, node_id, version):
    r = core.one(
        "SELECT * FROM chapter_versions WHERE project_id=? AND node_id=? AND version=?", (pid, node_id, version)
    )
    if not r:
        raise NotFound("Versione non trovata")
    return r


def restore_version(pid, node_id, version):
    r = version_text(pid, node_id, version)
    v = save_text(
        pid, node_id, r["text"], source="restore", note=f"Ripristino della versione {version}", summary=r["summary"]
    )
    return {"version": v}


def diff(old: str, new: str, context=2) -> dict:
    """Confronto per parole: blocchi modificati e percentuale di cambiamento."""
    a, b = re.findall(r"\S+|\n", old or ""), re.findall(r"\S+|\n", new or "")
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    chunks = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        chunks.append(
            {
                "op": tag,
                "before": " ".join(a[i1:i2]).replace(" \n ", "\n"),
                "after": " ".join(b[j1:j2]).replace(" \n ", "\n"),
                "context": " ".join(a[max(0, i1 - 8) : i1]),
            }
        )
    return {
        "changed_ratio": round(1 - sm.ratio(), 4),
        "changes": len(chunks),
        "chunks": chunks[:400],
        "words_before": len([x for x in a if x != "\n"]),
        "words_after": len([x for x in b if x != "\n"]),
    }


def diff_versions(pid, node_id, v1, v2):
    return diff(version_text(pid, node_id, v1)["text"], version_text(pid, node_id, v2)["text"])


# --------------------------------------------------------------------------- archi e sottotrame
def arcs(pid):
    return core.rows(
        "SELECT a.*,c.name character_name FROM character_arcs a JOIN story_characters c ON c.id=a.character_id "
        "WHERE a.project_id=? ORDER BY c.name",
        (pid,),
    )


def save_arc(pid, x):
    ch = core.one(
        "SELECT id FROM story_characters WHERE project_id=? AND (id=? OR name=?)",
        (pid, x.get("character_id"), x.get("character")),
    )
    if not ch:
        raise NotFound("Personaggio non trovato")
    t = core.now()
    core.exec(
        "INSERT INTO character_arcs VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,character_id) DO UPDATE SET "
        "start_state=excluded.start_state,end_state=excluded.end_state,arc=excluded.arc,beats_json=excluded.beats_json,updated_at=excluded.updated_at",
        (
            core.uid(),
            pid,
            ch["id"],
            x.get("start_state", ""),
            x.get("end_state", ""),
            x.get("arc", ""),
            json.dumps(x.get("beats", []), ensure_ascii=False),
            t,
            t,
        ),
    )
    return arcs(pid)


def subplots(pid):
    return core.rows("SELECT * FROM subplots WHERE project_id=? ORDER BY created_at", (pid,))


def _subplot_chapters(sp) -> list:
    try:
        return list(json.loads(sp.get("chapters_json") or "[]"))
    except (TypeError, ValueError):
        return []


def save_subplot(pid, x):
    t = core.now()
    status = x.get("status", "open")
    if status not in ("open", "resolved", "dropped"):
        raise InvalidInput("Stato sottotrama: open, resolved, dropped")
    core.exec(
        "INSERT INTO subplots VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,name) DO UPDATE SET description=excluded.description,"
        "status=excluded.status,chapters_json=excluded.chapters_json,resolution_node_id=excluded.resolution_node_id,updated_at=excluded.updated_at",
        (
            core.uid(),
            pid,
            x["name"],
            x.get("description", ""),
            status,
            json.dumps(x.get("chapters", [])),
            x.get("resolution_node_id"),
            t,
            t,
        ),
    )
    return subplots(pid)


# --------------------------------------------------------------------------- Story Architect
ARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "logline": {"type": "string"},
        "premise": {"type": "string"},
        "central_question": {"type": "string"},
        "characters": {
            "type": "array",
            "maxItems": 6,
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "role": {"type": "string"},
                    "description": {"type": "string"},
                    "motivation": {"type": "string"},
                    "start_state": {"type": "string"},
                    "end_state": {"type": "string"},
                    "arc": {"type": "string"},
                    "voice": {"type": "string"},
                    "secret": {"type": "string"},
                },
                "required": ["name", "role", "description", "motivation", "start_state", "end_state", "arc", "voice",
                             "secret"],
            },
        },
        "locations": {
            "type": "array",
            "maxItems": 6,
            "items": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "description": {"type": "string"}},
                "required": ["name", "description"],
            },
        },
        "subplots": {
            "type": "array",
            "maxItems": 5,
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "resolution_chapter": {"type": "integer"},
                },
                "required": ["name", "description", "resolution_chapter"],
            },
        },
        "parts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "chapters": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "pov": {"type": "string"},
                                "goal": {"type": "string"},
                                "conflict": {"type": "string"},
                                "outcome": {"type": "string"},
                                "time_label": {"type": "string"},
                                "location": {"type": "string"},
                                "clue": {"type": "string"},
                                "beats": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
                                "reveal": {"type": "string"},
                                "hook": {"type": "string"},
                                "subplots": {"type": "array", "items": {"type": "string"}},
                                "arc_moments": {
                                    "type": "array",
                                    "items": {
                                        "type": "object",
                                        "properties": {"character": {"type": "string"}, "change": {"type": "string"}},
                                        "required": ["character", "change"],
                                    },
                                },
                            },
                            "required": [
                                "title",
                                "pov",
                                "goal",
                                "conflict",
                                "outcome",
                                "time_label",
                                "location",
                                "clue",
                                "beats",
                                "reveal",
                                "hook",
                                "subplots",
                                "arc_moments",
                            ],
                        },
                    },
                },
                "required": ["title", "chapters"],
            },
        },
    },
    "required": ["logline", "premise", "central_question", "characters", "locations", "subplots", "parts"],
}


def architect(pid, chapters_count: int | None = None, parts_count: int = 3, force=False, model=None):
    p = core.require_project(pid)
    if p["kind"] != "book":
        raise InvalidInput("Lo Story Architect del libro vale per i progetti di tipo Libro")
    written = [c for c in chapters(pid) if c["words"] > 0]
    if written and not force:
        raise Conflict(
            f"{len(written)} capitoli contengono gia testo: la nuova struttura li sostituirebbe.",
            hint="Usa force=true (viene creato prima un backup) oppure modifica la struttura a mano.",
        )
    m = meta(pid)
    n = chapters_count or max(6, min(40, round((m["target_words"] or 60000) / 2500)))
    s = story.get(pid)
    known = "; ".join(f"{c['name']} ({c['role']}): {c['description']}" for c in s["characters"]) or "(da creare)"
    prompt = (
        f"TITOLO: {p['title']}\nIDEA: {p['concept']}\nGENERE: {m['genre'] or p['style']}\nPUBBLICO: {m['audience']}\n"
        f"STRUTTURA: {STRUCTURES[m['structure']]}\nPUNTO DI VISTA: {POV_MODES[m['pov_mode']]}\nTEMPO VERBALE: {m['tense']}\n"
        f"LUNGHEZZA: circa {m['target_words']} parole, {n} capitoli in {parts_count} parti.\n"
        f"CANONE ESISTENTE: {(s['bible'] or {}).get('canon_summary', '')}\nPERSONAGGI NOTI: {known}\n\n"
        f"Progetta il romanzo: logline, premessa, personaggi principali con arco (stato iniziale e finale), voce (come "
        f"parla) e segreto, i luoghi principali con dettagli concreti per i sensi, sottotrame "
        f"(ognuna con il numero del capitolo, da 1 a {n}, in cui si risolve), e la scaletta di esattamente {n} capitoli "
        "distribuiti nelle parti. Per ogni capitolo: titolo, POV (nome del personaggio), obiettivo, conflitto, esito, "
        "collocazione temporale, luogo, 3-6 beat concreti (scene con un'azione precisa, non riassunti), un indizio "
        "seminato per il lettore, la rivelazione del capitolo "
        "(che cosa scopre il lettore), il gancio finale, sottotrame toccate, momenti d'arco. Indica anche la domanda "
        f"centrale del romanzo. {book_style.ARCH_RULES} {book_style.CONCISE} Tutto in italiano."
    )
    system = (
        "Sei uno Story Architect editoriale esperto di struttura narrativa e di romanzi commerciali di successo "
        "(thriller, avventura, fantasy): trame intriganti, colpi di scena preparati, ritmo serrato."
    )
    planner = model or plan_model()

    def plan(m):
        # il modello della trama, se diverso da quello della prosa, si scarica subito: insieme non entrano in memoria
        # (in CI con gpt-oss:20b e qwen3:8b caricati insieme la macchina si e spenta)
        ka = 0 if m != settings.get("models", "llm") else None
        if n <= BATCH:
            d = ai.structured(system, prompt, ARCH_SCHEMA, project_id=pid, model=m, temperature=0.7,
                              timeout=900 + 450 * n, keep_alive=ka)
        else:
            d = _architect_batched(pid, prompt, system, n, parts_count, m, ka)
        return _trim_chapters(_complete_chapters(pid, d, prompt, system, n, m, ka), n)

    try:
        data = plan(planner)
    except Exception:  # noqa: BLE001 - il modello grande non entra o e troppo lento: si progetta con quello normale
        if model or planner == settings.get("models", "llm"):
            raise
        core.audit(pid, "book.architect_fallback", {"from": planner})
        planner = settings.get("models", "llm")
        data = plan(planner)
    total = sum(len(pt["chapters"]) for pt in data["parts"])
    if total == 0:
        raise InvalidInput("Il modello non ha prodotto capitoli: riprova o riduci la lunghezza")
    if written:
        from . import backup

        backup.create(kind="pre_architect", project_id=pid, include_assets=False)
    _apply_architecture(pid, data)
    premise = data["premise"]
    if (data.get("central_question") or "").strip():
        premise = f"{premise}\n\nDomanda centrale: {data['central_question'].strip()}"
    save_meta(pid, {"logline": data["logline"], "premise": premise})
    memory.rebuild(pid)
    core.audit(pid, "book.architect", {"chapters": total, "parts": len(data["parts"])})
    return {"logline": data["logline"], "chapters": chapters(pid), "subplots": subplots(pid), "arcs": arcs(pid)}


def plan_model() -> str:
    """1.44: la trama la progetta gpt-oss:20b se e installato (tra i modelli ammessi e il piu bravo a costruire
    misteri e colpi di scena; in prova vera qwen3:8b ripeteva gli stessi beat); la prosa resta al modello normale."""
    chosen = (settings.get("models", "plan") or "").strip() if isinstance(settings.get("models"), dict) else ""
    if chosen in settings.ALLOWED_OLLAMA_MODELS:
        return chosen
    from . import providers

    try:
        if any(m.startswith("gpt-oss:20b") for m in providers.ollama().installed_models()):
            return "gpt-oss:20b"
    except Exception:  # noqa: BLE001
        pass
    return settings.get("models", "llm")


# 1.44: un romanzo lungo si progetta a pezzi. In una sola risposta (24 capitoli con beat, rivelazioni e ganci) il
# modello locale scrive 15-20 mila token: sulla CPU supera il tempo massimo e anche sulla GPU e fragile.
BATCH = 6
_CH_SCHEMA = ARCH_SCHEMA["properties"]["parts"]["items"]["properties"]["chapters"]
BIBLE_SCHEMA = {
    "type": "object",
    "properties": {
        **{k: v for k, v in ARCH_SCHEMA["properties"].items() if k != "parts"},
        "part_titles": {"type": "array", "items": {"type": "string"}},
        "plot_by_act": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["logline", "premise", "central_question", "characters", "locations", "subplots", "part_titles",
                 "plot_by_act"],
}
CHAPTERS_SCHEMA = {"type": "object", "properties": {"chapters": _CH_SCHEMA}, "required": ["chapters"]}


def _architect_batched(pid, prompt, system, n, parts_count, model, keep_alive=None):
    bible = ai.structured(
        system,
        prompt.split("Progetta il romanzo:")[0]
        + f"Progetta il romanzo (la scaletta dei {n} capitoli la scriverai dopo): logline, premessa, domanda centrale, "
        f"personaggi principali con arco (stato iniziale e finale), voce (come parla: lessico, ritmo, un modo di dire) e un "
        f"segreto che pesa sulla trama, i luoghi principali (ognuno con dettagli concreti per vista, suoni e odori), sottotrame (ognuna con il numero del capitolo, da 1 a "
        f"{n}, in cui si risolve), i titoli delle {parts_count} parti e la trama atto per atto (inizio, colpo di scena a "
        f"meta, crisi, finale) in poche frasi ciascuno. {book_style.ARCH_RULES} {book_style.CONCISE} Tutto in italiano.",
        BIBLE_SCHEMA,
        project_id=pid,
        model=model,
        temperature=0.7,
        timeout=1800,
        keep_alive=keep_alive,
    )
    chs = _plan_chapters(pid, prompt, system, bible, [], n, model, keep_alive)
    titles = list(bible.get("part_titles") or [])[:parts_count] or ["Parte prima"]
    k = len(titles)
    size = -(-len(chs) // k)
    parts_out = [{"title": t, "chapters": chs[i * size : (i + 1) * size]} for i, t in enumerate(titles)]
    return {**{x: bible[x] for x in ("logline", "premise", "characters", "subplots")},
            "locations": bible.get("locations") or [],
            "central_question": bible.get("central_question", ""),
            "parts": [pt for pt in parts_out if pt["chapters"]]}


def _trim_chapters(data, n):
    """1.45: in prova vera gpt-oss:20b ha consegnato 6 capitoli invece di 3: si tengono i primi n, le parti vuote
    spariscono (una sottotrama che si chiudeva oltre resta aperta e il controllo del libro la segnala)."""
    left = n
    for pt in data.get("parts") or []:
        pt["chapters"] = list(pt.get("chapters") or [])[: max(0, left)]
        left -= len(pt["chapters"])
    data["parts"] = [pt for pt in data.get("parts") or [] if pt["chapters"]]
    return data


def _complete_chapters(pid, data, prompt, system, n, model, keep_alive=None):
    """Il modello a volte consegna meno capitoli di quelli chiesti (in CI gpt-oss:20b: 1 capitolo su 3, con tutte le
    7.500 parole): i mancanti si progettano a parte, in coda a quelli gia fatti."""
    have = [ch for _, ch in _iter_chapters(data)]
    if len(have) >= n or not data.get("parts"):
        return data
    more = _plan_chapters(pid, prompt, system, data, have, n, model, keep_alive)[len(have):]
    data["parts"][-1]["chapters"] = list(data["parts"][-1]["chapters"]) + more
    core.audit(pid, "book.architect_completed", {"had": len(have), "added": len(more)})
    return data


def _plan_chapters(pid, prompt, system, bible, chs, n, model, keep_alive=None):
    names = ", ".join(c["name"] for c in bible["characters"])
    subs = "; ".join(f"{x['name']} (si risolve al cap. {x['resolution_chapter']})" for x in bible["subplots"])
    plot = "\n".join(f"- {x}" for x in bible.get("plot_by_act") or [])
    places = ", ".join(x.get("name", "") for x in bible.get("locations") or [] if x.get("name"))
    chs = list(chs)
    tries = -(-n // BATCH) + 3
    while len(chs) < n and tries > 0:
        tries -= 1
        start = len(chs) + 1
        end = min(n, start + BATCH - 1)
        done = "\n".join(f"{i}. {c['title']}: {c['outcome']} (gancio: {c.get('hook', '')})" for i, c in enumerate(chs, 1))
        got = ai.structured(
            system,
            prompt.split("Progetta il romanzo:")[0]
            + f"LOGLINE: {bible['logline']}\nDOMANDA CENTRALE: {bible.get('central_question', '')}\n"
            f"PERSONAGGI: {names}\nLUOGHI: {places or '(a tua scelta)'}\nSOTTOTRAME: {subs}\nTRAMA PER ATTI:\n{plot}\n\n"
            f"CAPITOLI GIA PROGETTATI:\n{done or '(nessuno)'}\n\n"
            f"Scrivi la scaletta di esattamente {end - start + 1} capitoli, dal capitolo {start} al {end} di {n}, che "
            "continuano quelli gia progettati. Per ogni capitolo: titolo, POV (nome del personaggio), obiettivo, "
            "conflitto, esito, collocazione temporale, luogo, 3-6 beat concreti (scene con un'azione precisa, non "
            "riassunti), un indizio seminato, la rivelazione del capitolo, il gancio finale, sottotrame toccate, momenti "
            "d'arco. "
            f"{book_style.ARCH_RULES} {book_style.CONCISE} Tutto in italiano.",
            CHAPTERS_SCHEMA,
            project_id=pid,
            model=model,
            temperature=0.7,
            timeout=900 + 450 * (end - start + 1),
            keep_alive=keep_alive,
        )
        new = list(got.get("chapters") or [])[: end - start + 1]
        if not new:
            break
        chs += new  # se il modello ne consegna meno, il giro dopo riparte dal primo che manca
        core.step(len(chs), n + 1, f"scaletta: capitoli {start}-{len(chs)} di {n}")
    return chs


def _apply_architecture(pid, data):
    for n in core.rows(
        "SELECT id FROM narrative_nodes WHERE project_id=? AND type IN ('part','chapter') AND status!='archived'",
        (pid,),
    ):
        core.exec("UPDATE narrative_nodes SET status='archived' WHERE id=?", (n["id"],))
    m = meta(pid)
    total = sum(len(pt["chapters"]) for pt in data["parts"])
    per = max(500, int((m["target_words"] or 60000) / max(1, total)))
    for c in data["characters"]:
        # 1.45: voce e segreto entrano nel canone, cosi ogni scena fa parlare ognuno a modo suo
        story.upsert_character(
            pid,
            {
                "name": c["name"],
                "role": c["role"],
                "description": c["description"],
                "motivation": c["motivation"],
                "personality": {k: c[k] for k in ("voice", "secret") if c.get(k)},
            },
        )
    for loc in data.get("locations") or []:
        if loc.get("name"):
            story.upsert_location(pid, {"name": loc["name"], "description": loc.get("description", "")})
    ids_by_index = {}
    k = 0
    for pi, pt in enumerate(data["parts"], 1):
        part_id = core.uid()
        core.exec(
            "INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)",
            (part_id, pid, None, "part", pi, pt["title"], "draft", "{}", core.now(), core.now()),
        )
        for ci, ch in enumerate(pt["chapters"], 1):
            k += 1
            nid = core.uid()
            content = {
                **{
                    f: ch.get(f)
                    for f in ("title", "pov", "goal", "conflict", "outcome", "time_label", "beats", "subplots", "reveal", "hook",
                              "location", "clue")
                },
                "brief": f"{ch['goal']} / {ch['conflict']} / {ch['outcome']}",
                "target_words": per,
                "arc_moments": ch.get("arc_moments", []),
            }
            core.exec(
                "INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    nid,
                    pid,
                    part_id,
                    "chapter",
                    ci,
                    ch["title"],
                    "draft",
                    json.dumps(content, ensure_ascii=False),
                    core.now(),
                    core.now(),
                ),
            )
            ids_by_index[k] = nid
            if ch.get("time_label"):
                story.timeline(
                    pid,
                    {
                        "ordinal": k,
                        "title": ch["title"],
                        "time_label": ch["time_label"],
                        "participants": [ch.get("pov")] if ch.get("pov") else [],
                    },
                )
    for sp in data["subplots"]:
        touched = [
            ids_by_index[i]
            for i, (_, ch) in enumerate(_iter_chapters(data), 1)
            if sp["name"] in (ch.get("subplots") or [])
        ]
        save_subplot(
            pid,
            {
                "name": sp["name"],
                "description": sp["description"],
                "chapters": touched,
                "resolution_node_id": ids_by_index.get(sp.get("resolution_chapter")),
            },
        )
    for c in data["characters"]:
        beats = [
            {"chapter_node_id": ids_by_index[i], "change": am["change"]}
            for i, (_, ch) in enumerate(_iter_chapters(data), 1)
            for am in ch.get("arc_moments", [])
            if am["character"] == c["name"]
        ]
        save_arc(
            pid,
            {
                "character": c["name"],
                "start_state": c["start_state"],
                "end_state": c["end_state"],
                "arc": c["arc"],
                "beats": beats,
            },
        )


def _iter_chapters(data):
    for pt in data["parts"]:
        for ch in pt["chapters"]:
            yield pt, ch


# --------------------------------------------------------------------------- scrittura per beat
FACTS_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"category": {"type": "string"}, "key": {"type": "string"}, "value": {"type": "string"}},
                "required": ["category", "key", "value"],
            },
        },
    },
    "required": ["summary", "facts"],
}


def write_chapter(pid, node_id, model=None, extra_instructions=""):
    """Scrive un capitolo seguendo i beat, il POV e il tempo verbale; poi estrae riassunto e fatti canonici."""
    from . import writer

    p = core.require_project(pid)
    m = meta(pid)
    chs = chapters(pid, with_text=True)
    idx = next((i for i, c in enumerate(chs) if c["id"] == node_id), None)
    if idx is None:
        raise NotFound("Capitolo non trovato")
    ch = chs[idx]
    prev = [f"Cap. {c['number']} - {c['title']}: {c['summary']}" for c in chs[:idx] if c["summary"]][-10:]
    nxt = chs[idx + 1] if idx + 1 < len(chs) else None
    target = ch["target_words"] or max(800, int((m["target_words"] or 60000) / max(1, len(chs))))
    arc_lines = []
    for a in arcs(pid):
        for b in json.loads(a["beats_json"] or "[]"):
            if b.get("chapter_node_id") == node_id:
                arc_lines.append(f"{a['character_name']}: {b['change']}")
    sub_lines = [f"- {sp['name']}: {sp['description']}" for sp in subplots(pid) if node_id in _subplot_chapters(sp)]
    beat_list = [b for b in ch["beats"] if str(b).strip()] or [ch["brief"] or ch["title"]]
    beats = "\n".join(f"- {b}" for b in beat_list)
    header = (
        f"ROMANZO: {p['title']} - {m['logline'] or p['concept']}\nGENERE/STILE: {m['genre'] or p['style']}\n"
        f"PUNTO DI VISTA: {POV_MODES.get(m['pov_mode'])}{' - POV del capitolo: ' + ch['pov'] if ch['pov'] else ''}\n"
        f"TEMPO VERBALE: {m['tense']}\nPUBBLICO: {m['audience']}\n\n{writer.canon_context(pid, ch['brief'] or ch['title'])}\n\n"
        f"CAPITOLI PRECEDENTI:\n{chr(10).join(prev) or '(questo e il primo capitolo)'}\n\n"
        f"CAPITOLO {ch['number']} di {len(chs)}: {ch['title']}\nOBIETTIVO: {ch['goal']}\nCONFLITTO: {ch['conflict']}\nESITO: {ch['outcome']}\n"
        f"QUANDO: {ch['time_label']}\nBEAT DA COPRIRE IN ORDINE:\n{beats}\n"
        + (f"DOVE: {ch['location']}\n" if ch.get("location") else "")
        + (f"INDIZIO DA SEMINARE (senza sottolinearlo): {ch['clue']}\n" if ch.get("clue") else "")
        + (f"SOTTOTRAME DA FAR AVANZARE:\n{chr(10).join(sub_lines)}\n" if sub_lines else "")
        + (f"RIVELAZIONE DEL CAPITOLO: {ch['reveal']}\n" if ch.get("reveal") else "")
        + (f"GANCIO FINALE: {ch['hook']}\n" if ch.get("hook") else "")
        + (f"EVOLUZIONE DEI PERSONAGGI IN QUESTO CAPITOLO:\n{chr(10).join(arc_lines)}\n" if arc_lines else "")
        + (f"IL CAPITOLO SUCCESSIVO SARA: {nxt['title']} ({nxt['brief']}) - non anticiparlo.\n" if nxt else "")
        + f"\n{book_style.RULES}\n"
    )
    system = (
        "Sei un romanziere professionista di narrativa commerciale: scrivi storie avvincenti e scorrevoli, ricche di "
        "dettagli concreti, dialoghi vivi e tensione. Rispetti rigorosamente canone, POV e beat."
    )
    form = (
        "Solo prosa narrativa in italiano, paragrafi separati da una riga vuota, dialoghi con le virgolette caporali o "
        "i trattini secondo la convenzione italiana. Niente titoli, niente numeri di scena, niente commenti. "
    )
    # scena per scena: un modello locale scrive bene 500-900 parole alla volta, non un capitolo intero
    plan = book_style.scenes(beat_list, target)
    parts_out, reports = [], []
    for k, (beat, per) in enumerate(plan):
        last = k == len(plan) - 1
        so_far = "\n\n".join(parts_out)
        tail = so_far[-2500:]
        prompt = (
            header
            + (f"\nTESTO GIA SCRITTO DEL CAPITOLO (ultime righe, continua da qui senza ripeterle):\n{tail}\n" if tail else "")
            + f"\nORA SCRIVI LA SCENA {k + 1} di {len(plan)}: {beat}\n"
            + f"Circa {per} parole. "
            + ("Apri il capitolo nel vivo dell'azione. " if k == 0 else "")
            + (book_style.HOOK_RULE + " " if last else "Non concludere il capitolo: la storia continua nella scena seguente. ")
            + form
            + extra_instructions
        )
        scene = book_style.clean(
            ai.text(system, prompt, project_id=pid, model=model, temperature=0.85, timeout=2400, num_ctx=16384),
            previous=so_far,
        )
        if words(scene) < per * 0.5 and words(scene) >= 50:
            more = book_style.clean(
                ai.text(
                    system,
                    header
                    + f"\nSCENA {k + 1} di {len(plan)}: {beat}\nTESTO GIA SCRITTO DELLA SCENA:\n{scene[-2500:]}\n\n"
                    f"Continua la scena da dove si interrompe, circa {per - words(scene)} parole, con dialoghi e dettagli. "
                    + form,
                    project_id=pid,
                    model=model,
                    temperature=0.85,
                    timeout=2400,
                    num_ctx=16384,
                )
            )
            scene = scene + "\n\n" + more
        rep = book_style.check(scene)
        # 1.46: fino a 2 ripassi (impostazione book.revisions) finche la scena ha ancora problemi: nella prova vera del
        # 28 dicembre un solo ripasso lasciava ripetizioni e frasi spezzate in quasi tutte le scene
        rounds = max(0, int(settings.get("book", "revisions") or 2))
        while rounds > 0 and book_style.needs_revision(rep) and rep["score"] < 75 and words(scene) >= 150:
            rounds -= 1
            fixed = book_style.clean(
                ai.text(
                    "Sei un editor di narrativa commerciale: rendi la prosa piu viva e scorrevole senza cambiare la storia.",
                    header
                    + "\nCORREGGI SOLO QUESTI PROBLEMI:\n- "
                    + "\n- ".join(rep["problems"])
                    + "\nMantieni fatti, dialoghi importanti, ordine degli eventi e lunghezza. Restituisci solo il testo corretto.\n\n"
                    f"TESTO DA REVISIONARE:\n{scene}",
                    project_id=pid,
                    model=model,
                    temperature=0.6,
                    timeout=2400,
                    num_ctx=16384,
                )
            )
            rep2 = book_style.check(fixed)
            better = rep2["score"] > rep["score"]
            if words(fixed) >= 0.8 * words(scene) and rep2["score"] >= rep["score"]:
                scene, rep = fixed, rep2
            if not better:
                break  # il ripasso non migliora: un altro giro costerebbe tempo senza risultato
        reports.append(rep)
        parts_out.append(scene)
    text = "\n\n".join(x for x in parts_out if x)
    if words(text) < 50:
        from .errors import ProviderError

        raise ProviderError("Il modello ha restituito un testo troppo breve: riprova o usa un modello piu grande")
    style = book_style.check(text)
    meta_out = ai.structured(
        "Sei un editor attento alla continuita.",
        f"Capitolo:\n{text[:12000]}\n\nScrivi un riassunto di 3 frasi e i fatti canonici nuovi o confermati "
        "(luoghi, oggetti, relazioni, date, stati dei personaggi) come elenco categoria/chiave/valore.",
        FACTS_SCHEMA,
        project_id=pid,
        model=model,
        temperature=0.2,
    )
    v = save_text(
        pid,
        node_id,
        text,
        source="writer",
        note=f"Scritto da {model or settings.get('models', 'llm')}",
        summary=meta_out["summary"].strip(),
    )
    for f in meta_out["facts"][:30]:
        if f["key"].strip() and f["value"].strip():
            story.upsert_fact(
                pid,
                {
                    "category": f["category"][:40] or "generale",
                    "key": f["key"][:120],
                    "value": f["value"][:500],
                    "source_type": "narrative_node",
                    "source_id": node_id,
                },
            )
    for c in story.get(pid)["characters"]:
        if c["name"].lower() in text.lower():
            dependencies.link(pid, "character", c["id"], "narrative_node", node_id, "review", "text")
    return {
        "node_id": node_id,
        "version": v,
        "words": words(text),
        "target_words": target,
        "facts": len(meta_out["facts"]),
        "scenes": len(plan),
        "style": {k: style[k] for k in ("score", "problems", "avg_sentence_words", "dialogue_ratio")},
    }


def write_missing(pid, limit=None, model=None):
    done = []
    chs = chapters(pid)
    for i, c in enumerate(chs):
        if c["words"] > 0:
            continue
        core.step(i, len(chs), f"capitolo {i + 1} di {len(chs)}")
        if limit is not None and len(done) >= limit:
            break
        done.append(write_chapter(pid, c["id"], model=model))
    memory.rebuild(pid)
    return {"written": len(done), "chapters": done, "total": len(chapters(pid))}


def stats(pid):
    m = meta(pid)
    chs = chapters(pid)
    w = sum(c["words"] for c in chs)
    open_notes = core.one("SELECT COUNT(*) n FROM review_notes WHERE project_id=? AND status='open'", (pid,))["n"]
    return {
        "chapters": len(chs),
        "written": sum(1 for c in chs if c["words"]),
        "words": w,
        "target_words": m["target_words"],
        "progress": round(w / max(1, m["target_words"]), 3),
        "pages_estimate": max(1, round(w / 280)),
        "open_subplots": sum(1 for s in subplots(pid) if s["status"] == "open" and not s["resolution_node_id"]),
        "open_review_notes": open_notes,
    }
