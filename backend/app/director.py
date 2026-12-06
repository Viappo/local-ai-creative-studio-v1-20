"""Regia unica: una chat in italiano che coordina tutti gli studi.

Flusso: richiesta ("nel film allunga la scena del faro e fai la musica piu triste")
-> piano di azioni sugli studi esistenti, con anteprima dell'impatto e del lavoro GPU
-> conferma dell'utente -> applicazione in coda (worker) con stato per azione
-> aggiornamento dei derivati (montaggio, anteprima video, elementi "da aggiornare")
-> annullamento dell'intero piano se il risultato non piace.

Il modello locale sceglie SOLO tra gli strumenti del catalogo e SOLO su riferimenti brevi (S2, M1, P3...)
che il modulo traduce negli id reali: niente id inventati, niente azioni fuori catalogo.
Se il modello non e disponibile, un pianificatore a regole capisce le richieste piu comuni.
"""

from __future__ import annotations

import json
import re

from . import ai, core
from .errors import EngineNotInstalled, InvalidInput, NotFound, ProviderUnavailable, StudioError

QUEUE = "director"
MAX_ACTIONS = 8

# --------------------------------------------------------------------------- catalogo degli strumenti
# target: tipo di riferimento atteso (None = nessun bersaglio). gpu: minuti stimati di lavoro GPU per azione.
TOOLS = {
    "book_revise_chapter": {
        "label": "Riscrivi un capitolo",
        "target": "chapter",
        "gpu": 2,
        "help": "riscrive il capitolo seguendo le istruzioni (tono, ritmo, contenuto); nuova versione, la vecchia resta",
    },
    "character_update": {
        "label": "Modifica un personaggio",
        "target": "character",
        "gpu": 0,
        "help": "text = nuova descrizione completa del personaggio; le vignette, inquadrature e voci che lo usano "
        "diventano 'da aggiornare'",
    },
    "film_scene_extend": {
        "label": "Allunga una scena del film",
        "target": "scene|shot",
        "gpu": 6,
        "help": "seconds = secondi da aggiungere; allunga l'ultima inquadratura (max 10 s) e se serve ne aggiunge "
        "una di continuazione, rigenera e aggiorna il montaggio",
    },
    "film_scene_shorten": {
        "label": "Accorcia una scena del film",
        "target": "scene|shot",
        "gpu": 4,
        "help": "seconds = secondi da togliere; accorcia le inquadrature (minimo 1 s ciascuna) e aggiorna il montaggio",
    },
    "film_shot_edit": {
        "label": "Modifica un'inquadratura",
        "target": "shot",
        "gpu": 3,
        "help": "text = nuovo prompt visivo in inglese (oppure vuoto: le istruzioni vengono aggiunte al prompt); "
        "rigenera e aggiorna il montaggio",
    },
    "music_restyle": {
        "label": "Nuova versione di un brano",
        "target": "track",
        "gpu": 4,
        "help": "text = stile/umore completo in inglese per il generatore (es. 'melancholic, slow, minor key, "
        "solo piano'); stessa durata e testo; sostituisce il brano nel montaggio",
    },
    "music_replace_section": {
        "label": "Rifai una sezione del brano",
        "target": "track",
        "gpu": 3,
        "help": "section = nome della sezione (es. ritornello, intro); text = stile per quella sezione",
    },
    "music_extend": {
        "label": "Allunga un brano",
        "target": "track",
        "gpu": 3,
        "help": "seconds = secondi da aggiungere in coda",
    },
    "comic_panel_edit": {
        "label": "Modifica una vignetta",
        "target": "panel",
        "gpu": 1,
        "help": "text = nuovo prompt visivo (vuoto: istruzioni aggiunte al prompt); caption = nuova didascalia; "
        "rigenera l'immagine",
    },
    "game_entity_edit": {
        "label": "Modifica un elemento del gioco",
        "target": "game",
        "gpu": 0,
        "help": "text = nuova descrizione dell'elemento (personaggio, oggetto, nemico, missione)",
    },
    "regenerate_stale": {
        "label": "Aggiorna i derivati",
        "target": None,
        "gpu": 5,
        "help": "rigenera tutto cio che e segnato 'da aggiornare' dopo le modifiche",
    },
    "film_render_preview": {
        "label": "Anteprima del film",
        "target": None,
        "gpu": 0,
        "help": "rimonta l'anteprima video veloce (360p) con le modifiche",
    },
}
# descrizione per l'utente (la pagina della regia), diversa dalle istruzioni tecniche per il modello
UI_HELP = {
    "book_revise_chapter": "Libro: riscrive un capitolo con il tono o i contenuti che chiedi; la versione precedente resta.",
    "character_update": "Personaggi: cambia la descrizione; vignette, inquadrature e voci collegate diventano da aggiornare.",
    "film_scene_extend": "Film: allunga una scena, aggiunge inquadrature se serve e aggiorna il montaggio.",
    "film_scene_shorten": "Film: accorcia una scena e aggiorna il montaggio.",
    "film_shot_edit": "Film: cambia cosa si vede in un'inquadratura e la rigenera.",
    "music_restyle": "Musica: nuova versione di un brano con un altro umore o stile, sostituita nel film.",
    "music_replace_section": "Musica: rifà solo una sezione (intro, ritornello...).",
    "music_extend": "Musica: allunga un brano.",
    "comic_panel_edit": "Fumetto: modifica e rigenera una vignetta o la sua didascalia.",
    "game_entity_edit": "Gioco: modifica personaggi, oggetti, nemici e missioni.",
    "regenerate_stale": "Rigenera tutto ciò che è rimasto da aggiornare dopo le modifiche.",
    "film_render_preview": "Rifà l'anteprima del film (automatica dopo modifiche a film o musica).",
}
FILM_TOOLS = {"film_scene_extend", "film_scene_shorten", "film_shot_edit"}
MUSIC_TOOLS = {"music_restyle", "music_replace_section", "music_extend"}
REF_PREFIX = {"chapter": "C", "scene": "S", "shot": "I", "track": "M", "character": "P", "panel": "F", "game": "G"}
PREFIX_TYPE = {v: k for k, v in REF_PREFIX.items()}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "clarification": {"type": "string"},
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tool": {"type": "string", "enum": list(TOOLS)},
                    "target": {"type": "string"},
                    "instructions": {"type": "string"},
                    "text": {"type": "string"},
                    "caption": {"type": "string"},
                    "section": {"type": "string"},
                    "seconds": {"type": "number"},
                },
                "required": ["tool", "target", "instructions"],
            },
        },
    },
    "required": ["summary", "actions", "clarification"],
}

SYSTEM = (
    "Sei la REGIA di uno studio creativo locale. Trasformi le richieste dell'autore, scritte in italiano, in un "
    "piano di azioni sugli studi (libro, fumetto, film, musica, personaggi, gioco). Usa SOLO gli strumenti elencati "
    "e SOLO i riferimenti presenti nel contesto (C1, S2, I3, M1, P1, F1.2, G4...). Per gli strumenti senza "
    "bersaglio usa target vuoto. Non aggiungere azioni non richieste: le conseguenze (montaggio, anteprima, "
    "elementi da aggiornare) le gestisce il sistema. Se la richiesta e ambigua o il bersaglio non esiste, "
    "lascia actions vuoto e scrivi in clarification una domanda breve. summary: una frase in italiano che "
    "descrive cosa farai. I prompt visivi e gli stili musicali (campo text) vanno scritti in inglese."
)


# --------------------------------------------------------------------------- contesto con riferimenti brevi
def _short(s, n=110):
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001 - uno studio non configurato non blocca la regia
        return default


def _timeline_assets(pid, track):
    return {
        r["asset_id"]
        for r in core.rows(
            "SELECT c.asset_id FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
            "WHERE t.project_id=? AND c.track=?",
            (pid, track),
        )
        if r["asset_id"]
    }


def context(pid) -> tuple[str, dict]:
    """Descrizione compatta del progetto per il modello, e mappa riferimento -> elemento reale."""
    p = core.require_project(pid)
    refs: dict[str, dict] = {}
    lines = [f"PROGETTO: {p['title']} ({p['kind']}) - {_short(p['concept'], 200)}"]

    def add(ref, typ, iid, label, **extra):
        refs[ref] = {"type": typ, "id": iid, "label": label, **extra}

    from . import book

    chs = _safe(lambda: book.chapters(pid), [])
    if chs:
        lines.append("CAPITOLI:")
        for i, c in enumerate(chs[:40], 1):
            add(f"C{i}", "chapter", c["id"], f"Capitolo {i}: {c['title']}")
            lines.append(f"  C{i} {c['title']} - {_short(c['summary'] or c['brief'], 90)} ({c['words']} parole)")

    scenes = core.rows("SELECT * FROM screenplay_scenes WHERE project_id=? ORDER BY ordinal", (pid,))
    shots = core.rows("SELECT * FROM video_shots WHERE project_id=? ORDER BY ordinal", (pid,))
    on_tl = _timeline_assets(pid, "video")
    shot_ref = {}
    for i, s in enumerate(shots[:80], 1):
        shot_ref[s["id"]] = f"I{i}"
        add(f"I{i}", "shot", s["id"], f"Inquadratura {i}")
    if scenes or shots:
        lines.append("FILM - SCENE E INQUADRATURE (durata in secondi):")
    for i, sc in enumerate(scenes[:40], 1):
        head = f"{sc['int_ext']} {sc['location'].upper()} - {sc['time_of_day'].upper()}"
        mine = [s for s in shots if s["screenplay_id"] == sc["id"]]
        tot = round(sum(float(s["duration_s"] or 0) for s in mine), 1)
        add(f"S{i}", "scene", sc["id"], f"Scena {i}: {head}")
        lines.append(f"  S{i} {head} - {_short(sc['synopsis'], 100)} [{len(mine)} inquadrature, {tot} s]")
        for s in mine:
            lines.append(
                f"    {shot_ref.get(s['id'], '?')} {s['duration_s']} s {s['status']} - {_short(s['prompt'], 90)}"
            )
    loose = [s for s in shots if not s["screenplay_id"] or s["screenplay_id"] not in {x["id"] for x in scenes}]
    for s in loose[:40]:
        lines.append(f"  {shot_ref.get(s['id'], '?')} {s['duration_s']} s {s['status']} - {_short(s['prompt'], 90)}")
    if on_tl:
        lines.append(f"  (montaggio: {len(on_tl)} clip video)")

    tracks = core.rows(
        "SELECT * FROM music_tracks WHERE project_id=? AND status='ready' ORDER BY created_at DESC LIMIT 12", (pid,)
    )
    mus_tl = _timeline_assets(pid, "music")
    if tracks:
        lines.append("MUSICA:")
    for i, t in enumerate(tracks, 1):
        used = " [nel montaggio]" if t["asset_id"] in mus_tl else ""
        fav = " [preferito]" if t.get("favorite") else ""
        add(f"M{i}", "track", t["id"], f"Brano {t['title']}")
        lines.append(f"  M{i} {t['title']} - stile: {_short(t['style'], 80)} - {round(t['duration'])} s{used}{fav}")

    chars = core.rows("SELECT * FROM story_characters WHERE project_id=? ORDER BY name LIMIT 30", (pid,))
    if chars:
        lines.append("PERSONAGGI:")
    for i, c in enumerate(chars, 1):
        add(f"P{i}", "character", c["id"], f"Personaggio {c['name']}")
        lines.append(f"  P{i} {c['name']} ({c['role']}) - {_short(c['description'], 100)}")

    panels = core.rows(
        "SELECT p.*,g.page_no FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE g.project_id=? "
        "ORDER BY g.page_no,p.panel_no LIMIT 60",
        (pid,),
    )
    if panels:
        lines.append("FUMETTO - VIGNETTE (pagina.vignetta):")
    for r in panels:
        ref = f"F{r['page_no']}.{r['panel_no']}"
        add(ref, "panel", r["id"], f"Vignetta {r['page_no']}.{r['panel_no']}")
        lines.append(f"  {ref} {_short(r['prompt'], 80)} | didascalia: {_short(r['caption'], 50)}")

    ents = _safe(
        lambda: core.rows(
            "SELECT * FROM game_entities WHERE project_id=? AND kind!='level' ORDER BY kind,ordinal,name LIMIT 40",
            (pid,),
        ),
        [],
    )
    if ents:
        lines.append("GIOCO:")
    for i, e in enumerate(ents, 1):
        d = json.loads(e["data_json"] or "{}")
        add(f"G{i}", "game", e["id"], f"{e['kind']} {e['name']}", kind=e["kind"])
        lines.append(f"  G{i} {e['kind']} {e['name']} - {_short(d.get('description', ''), 80)}")

    from . import dependencies

    stale = _safe(lambda: len(dependencies.stale_items(pid)), 0)
    if stale:
        lines.append(f"ELEMENTI DA AGGIORNARE: {stale}")
    text = "\n".join(lines)
    return (text if len(text) < 9000 else text[:9000] + "\n…"), refs


def catalog_text() -> str:
    return "\n".join(
        f"- {k} (bersaglio: {v['target'] or 'nessuno'}): {v['label']}; {v['help']}" for k, v in TOOLS.items()
    )


# --------------------------------------------------------------------------- pianificazione
def _resolve(target: str, refs: dict, kinds: list[str]):
    t = (target or "").strip()
    m = re.match(r"^\s*([A-Z]\d+(?:\.\d+)?)\b", t.upper())
    if m and m.group(1) in refs and refs[m.group(1)]["type"] in kinds:
        return m.group(1)
    low = t.lower()
    if low:  # il modello ha scritto un nome invece del riferimento: si cerca tra le etichette
        hits = [r for r, v in refs.items() if v["type"] in kinds and low in v["label"].lower()]
        if len(hits) == 1:
            return hits[0]
    return None


def validate(actions: list, refs: dict) -> tuple[list, list]:
    out, notes = [], []
    for a in actions or []:
        tool = a.get("tool")
        spec = TOOLS.get(tool)
        if not spec:
            notes.append(f"Azione sconosciuta ignorata: {tool}")
            continue
        act = {
            "tool": tool,
            "label": spec["label"],
            "instructions": _short(a.get("instructions", ""), 600),
            "text": (a.get("text") or "").strip()[:1200],
            "caption": (a.get("caption") or "").strip()[:300],
            "section": (a.get("section") or "").strip()[:60],
            "seconds": None,
            "target": None,
            "target_label": "",
            "status": "pending",
        }
        if a.get("seconds") not in (None, ""):
            try:
                act["seconds"] = max(0.5, min(60.0, float(a["seconds"])))
            except (TypeError, ValueError):
                pass
        if spec["target"]:
            ref = _resolve(a.get("target", ""), refs, spec["target"].split("|"))
            if not ref:
                notes.append(
                    f"{spec['label']}: bersaglio '{a.get('target', '')}' non trovato nel progetto, azione esclusa"
                )
                continue
            act["target"] = ref
            act["target_id"] = refs[ref]["id"]
            act["target_type"] = refs[ref]["type"]
            act["target_label"] = refs[ref]["label"]
        if any(x["tool"] == act["tool"] and x["target"] == act["target"] for x in out):
            continue
        out.append(act)
    if len(out) > MAX_ACTIONS:
        notes.append(f"Piano limitato alle prime {MAX_ACTIONS} azioni")
        out = out[:MAX_ACTIONS]
    return out, notes


MOODS = {  # espressione regolare sulla richiesta -> stile per il generatore musicale
    r"trist": "sad, melancholic, slow tempo, minor key, soft piano and strings",
    r"malincon": "melancholic, nostalgic, minor key, slow, warm strings",
    r"cup[aoie]": "dark, ominous, low drones, minor key, slow",
    r"allegr": "happy, upbeat, major key, bright, lively",
    r"felic|gioios": "happy, joyful, major key, bright",
    r"epic": "epic, orchestral, powerful drums, heroic brass",
    r"tes[aoie]\b|tension|suspense": "tense, suspenseful, pulsing low strings, ticking percussion",
    r"calm|rilassa|tranquill": "calm, ambient, gentle, slow, soft pads",
    r"romantic": "romantic, tender, warm piano, gentle strings",
    r"energic|grint|veloce": "energetic, driving rhythm, fast tempo",
}


def _seconds_in(text, default):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:s\b|sec|secondi)", text)
    return float(m.group(1).replace(",", ".")) if m else default


def _match_refs(text, refs, kinds):
    """Riferimenti le cui etichette (o righe di contesto) condividono parole significative con la richiesta."""
    words = {w for w in re.findall(r"[a-zà-ù]{4,}", text.lower())} - {
        "scena",
        "film",
        "nella",
        "della",
        "dello",
        "fai",
        "allunga",
        "accorcia",
        "musica",
        "brano",
        "piu",
        "più",
    }
    hits = []
    for r, v in refs.items():
        if v["type"] in kinds and words & set(re.findall(r"[a-zà-ù]{4,}", v.get("search", v["label"]).lower())):
            hits.append(r)
    return hits


def rule_plan(request: str, refs: dict) -> dict:
    """Pianificatore di riserva (modello non disponibile): verbi e nomi piu comuni, nient'altro."""
    t = request.lower()
    acts, clar = [], ""
    if re.search(r"allung|prolung|piu lung|più lung", t):
        tgt = _match_refs(t, refs, ["scene"]) or _match_refs(t, refs, ["shot"])
        if tgt:
            acts.append(
                {"tool": "film_scene_extend", "target": tgt[0], "instructions": request, "seconds": _seconds_in(t, 3)}
            )
        else:
            clar = "Quale scena vuoi allungare? Indicala con il luogo o il numero (es. S2)."
    if re.search(r"accorc|tagli|piu brev|più brev", t):
        tgt = _match_refs(t, refs, ["scene"]) or _match_refs(t, refs, ["shot"])
        if tgt:
            acts.append(
                {"tool": "film_scene_shorten", "target": tgt[0], "instructions": request, "seconds": _seconds_in(t, 2)}
            )
    if re.search(r"music|brano|colonna sonora|canzone", t):
        mood = next((v for k, v in MOODS.items() if re.search(r"\b(?:" + k + ")", t)), None)
        tracks = [r for r, v in refs.items() if v["type"] == "track"]
        used = [r for r in tracks if refs[r].get("on_timeline")] or tracks
        if mood and used:
            acts.append({"tool": "music_restyle", "target": used[0], "instructions": request, "text": mood})
        elif not used:
            clar = clar or "Nel progetto non c'e ancora un brano da modificare: crealo prima nello studio Musica."
    if re.search(r"aggiorna tutto|rigenera (tutto|i derivati)|da aggiornare", t):
        acts.append({"tool": "regenerate_stale", "target": "", "instructions": request})
    if not acts and not clar:
        clar = (
            "Non ho capito cosa modificare senza il modello linguistico locale. Prova con frasi come "
            '"allunga la scena del faro di 4 secondi" o "fai la musica piu triste", oppure avvia Ollama.'
        )
    return {
        "summary": "Piano ricavato dalle regole di base (modello locale non disponibile).",
        "actions": acts,
        "clarification": clar,
    }


def _enrich_refs(pid, refs):
    """Testo di ricerca per il pianificatore a regole e indicazione dei brani nel montaggio."""
    mus = _timeline_assets(pid, "music")
    for r, v in refs.items():
        if v["type"] == "scene":
            s = core.one("SELECT location,synopsis FROM screenplay_scenes WHERE id=?", (v["id"],)) or {}
            v["search"] = f"{v['label']} {s.get('location', '')} {s.get('synopsis', '')}"
        elif v["type"] == "track":
            a = core.one("SELECT asset_id FROM music_tracks WHERE id=?", (v["id"],))
            v["on_timeline"] = bool(a and a["asset_id"] in mus)


def _impact(pid, act) -> dict:
    from . import dependencies

    src = {"character": "character", "chapter": "narrative_node", "panel": "comic_panel"}.get(act.get("target_type"))
    if not src:
        return {}
    try:
        pv = dependencies.preview(pid, src, [act["target_id"]])
        return {
            "total": len(pv["items"]),
            "by_type": [{"label": b["label"], "count": b["count"]} for b in pv["by_type"]],
        }
    except Exception:  # noqa: BLE001
        return {}


def _describe(act) -> str:
    t, tgt, s = act["tool"], act["target_label"], act.get("seconds")
    if t == "film_scene_extend":
        return f"{tgt}: +{s or 3:g} s, rigenerazione delle inquadrature toccate e aggiornamento del montaggio"
    if t == "film_scene_shorten":
        return f"{tgt}: -{s or 2:g} s accorciando le inquadrature, montaggio aggiornato"
    if t == "film_shot_edit":
        return f"{tgt}: nuovo prompt visivo e rigenerazione" + (f" ({_short(act['text'], 80)})" if act["text"] else "")
    if t == "music_restyle":
        return f"{tgt}: nuova versione con stile \"{_short(act['text'] or act['instructions'], 90)}\", sostituita nel montaggio"
    if t == "music_replace_section":
        return f"{tgt}: rifatta la sezione {act['section'] or 'indicata'}"
    if t == "music_extend":
        return f"{tgt}: +{s or 30:g} s in coda"
    if t == "book_revise_chapter":
        return f"{tgt}: riscrittura ({_short(act['instructions'], 90)}); la versione attuale resta ripristinabile"
    if t == "character_update":
        return f"{tgt}: nuova descrizione ({_short(act['text'] or act['instructions'], 90)})"
    if t == "comic_panel_edit":
        return f"{tgt}: vignetta aggiornata e rigenerata"
    if t == "game_entity_edit":
        return f"{tgt}: descrizione aggiornata"
    if t == "regenerate_stale":
        return "Rigenera gli elementi segnati 'da aggiornare'"
    return "Rimonta l'anteprima video (360p) con le modifiche"


def _finalize(pid, actions):
    """Conseguenze automatiche: anteprima del film dopo modifiche a inquadrature o musica nel montaggio."""
    tools = {a["tool"] for a in actions}
    has_tl = bool(_timeline_assets(pid, "video"))
    if has_tl and tools & (FILM_TOOLS | MUSIC_TOOLS) and "film_render_preview" not in tools:
        actions.append(
            {
                "tool": "film_render_preview",
                "label": TOOLS["film_render_preview"]["label"],
                "instructions": "",
                "text": "",
                "caption": "",
                "section": "",
                "seconds": None,
                "target": None,
                "target_label": "",
                "status": "pending",
                "auto": True,
            }
        )
    for a in actions:
        a["description"] = _describe(a)
        a["gpu_minutes"] = TOOLS[a["tool"]]["gpu"]
        a["impact"] = _impact(pid, a) if a.get("target") else {}
    return actions


def _row(p):
    if not p:
        return None
    d = dict(p)
    d["actions"] = json.loads(d.pop("actions_json") or "[]")
    d["notes"] = json.loads(d.pop("notes_json") or "[]")
    d["gpu_minutes"] = sum(a.get("gpu_minutes", 0) for a in d["actions"] if a.get("status") != "skipped")
    d["impact_total"] = sum((a.get("impact") or {}).get("total", 0) for a in d["actions"])
    return d


def _msg(pid, role, content, plan_id=None):
    core.exec(
        "INSERT INTO director_messages VALUES(?,?,?,?,?,?)", (core.uid(), pid, role, content, plan_id, core.now())
    )


def plan(pid, request: str, model=None) -> dict:
    request = (request or "").strip()
    if not request:
        raise InvalidInput("Scrivi cosa vuoi cambiare")
    if len(request) > 2000:
        raise InvalidInput("Richiesta troppo lunga (massimo 2000 caratteri)")
    ctx, refs = context(pid)
    _enrich_refs(pid, refs)
    history = core.rows(
        "SELECT role,content FROM director_messages WHERE project_id=? ORDER BY created_at DESC LIMIT 6", (pid,)
    )[::-1]
    planner, notes = "llm", []
    try:
        data = ai.structured(
            SYSTEM,
            f"STRUMENTI:\n{catalog_text()}\n\nCONTESTO DEL PROGETTO:\n{ctx}\n\n"
            + (
                "CONVERSAZIONE RECENTE:\n"
                + "\n".join(f"{h['role']}: {_short(h['content'], 200)}" for h in history)
                + "\n\n"
                if history
                else ""
            )
            + f"RICHIESTA DELLA REGIA:\n{request}",
            PLAN_SCHEMA,
            project_id=pid,
            model=model,
            temperature=0.1,
            timeout=600,
        )
    except (ProviderUnavailable, EngineNotInstalled):
        data, planner = rule_plan(request, refs), "regole"
        notes.append("Modello linguistico locale non raggiungibile: piano ricavato dalle regole di base.")
    actions, more = validate(data.get("actions") or [], refs)
    notes += more
    clar = (data.get("clarification") or "").strip()
    actions = _finalize(pid, actions) if actions else []
    status = "proposed" if actions else "question"
    summary = (data.get("summary") or "").strip() if actions else (clar or "Non ho trovato modifiche applicabili.")
    if not actions and notes and not clar:
        summary = "Non ho trovato modifiche applicabili: " + "; ".join(notes)
    pl = core.uid()
    _msg(pid, "user", request)
    core.exec(
        "INSERT INTO director_plans(id,project_id,request,summary,planner,actions_json,notes_json,status,created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (
            pl,
            pid,
            request,
            summary,
            planner,
            json.dumps(actions, ensure_ascii=False),
            json.dumps(notes, ensure_ascii=False),
            status,
            core.now(),
        ),
    )
    _msg(pid, "assistant", summary, pl)
    core.audit(pid, "director.planned", {"plan": pl, "actions": [a["tool"] for a in actions]})
    return get_plan(pid, pl)


def get_plan(pid, plan_id) -> dict:
    p = core.one("SELECT * FROM director_plans WHERE id=? AND project_id=?", (plan_id, pid))
    if not p:
        raise NotFound("Piano della regia non trovato")
    return _row(p)


def overview(pid) -> dict:
    core.require_project(pid)
    return {
        "messages": core.rows(
            "SELECT * FROM director_messages WHERE project_id=? ORDER BY created_at, rowid LIMIT 400", (pid,)
        ),
        "plans": [
            _row(p)
            for p in core.rows(
                "SELECT * FROM director_plans WHERE project_id=? ORDER BY created_at DESC, rowid DESC LIMIT 50", (pid,)
            )
        ],
        "tools": [{"name": k, "label": v["label"], "help": UI_HELP[k]} for k, v in TOOLS.items()],
    }


def _save(plan_id, actions, **fields):
    sets = ["actions_json=?"] + [f"{k}=?" for k in fields]
    core.exec(
        f"UPDATE director_plans SET {','.join(sets)} WHERE id=?",
        (json.dumps(actions, ensure_ascii=False, default=str), *fields.values(), plan_id),
    )


def apply(pid, plan_id, skip: list[int] | None = None) -> dict:
    """Conferma dell'utente: le azioni (tranne quelle escluse) vanno in coda al worker."""
    p = get_plan(pid, plan_id)
    if p["status"] != "proposed":
        raise InvalidInput(f"Il piano e in stato '{p['status']}' e non puo essere applicato")
    acts = p["actions"]
    for i in skip or []:
        if 0 <= int(i) < len(acts):
            acts[int(i)]["status"] = "skipped"
    if all(a["status"] == "skipped" for a in acts):
        raise InvalidInput("Hai escluso tutte le azioni")
    job = core.enqueue(pid, QUEUE, "director.apply", {"plan_id": plan_id}, priority=50)
    _save(plan_id, acts, status="queued", job_id=job["id"])
    _msg(pid, "assistant", "Confermato: modifiche in coda.", plan_id)
    return get_plan(pid, plan_id)


def discard(pid, plan_id) -> dict:
    p = get_plan(pid, plan_id)
    if p["status"] not in ("proposed", "question"):
        raise InvalidInput(f"Il piano e in stato '{p['status']}'")
    core.exec("UPDATE director_plans SET status='discarded' WHERE id=?", (plan_id,))
    _msg(pid, "assistant", "Piano scartato, nessuna modifica.", plan_id)
    return get_plan(pid, plan_id)


# --------------------------------------------------------------------------- esecuzione
def run_job(job: dict) -> dict:
    payload = json.loads(job["payload_json"] or "{}")
    return execute(job["project_id"], payload["plan_id"])


def execute(pid, plan_id) -> dict:
    p = get_plan(pid, plan_id)
    if p["status"] not in ("queued", "running"):
        return {"skipped": True, "status": p["status"]}
    acts = p["actions"]
    core.exec("UPDATE director_plans SET status='running',error=NULL WHERE id=?", (plan_id,))
    done = failed = 0
    for a in acts:
        if a["status"] in ("skipped", "done"):
            continue
        a["status"] = "running"
        _save(plan_id, acts)
        try:
            res = HANDLERS[a["tool"]](pid, a) or {}
            a["status"], a["result"] = "done", res.get("message", "")
            a["undo"] = res.get("undo")
            done += 1
        except StudioError as e:
            a["status"], a["result"] = "failed", e.message + (f" - {e.hint}" if e.hint else "")
            failed += 1
        except Exception as e:  # noqa: BLE001 - errore inatteso su una azione: le altre proseguono
            a["status"], a["result"] = "failed", f"Errore interno: {type(e).__name__}: {e}"
            failed += 1
        _save(plan_id, acts)
    status = "applied" if not failed else ("partial" if done else "failed")
    _save(plan_id, acts, status=status, applied_at=core.now())
    msg = {
        "applied": "Fatto: tutte le modifiche sono state applicate.",
        "partial": f"Applicate {done} modifiche, {failed} non riuscite (dettagli nel piano).",
        "failed": "Nessuna modifica riuscita (dettagli nel piano).",
    }[status]
    _msg(pid, "assistant", msg, plan_id)
    core.audit(pid, "director.applied", {"plan": plan_id, "done": done, "failed": failed})
    return {"plan_id": plan_id, "status": status, "done": done, "failed": failed}


def undo(pid, plan_id) -> dict:
    """Annulla un piano applicato: ripristina testi, campi e clip del montaggio nello stato precedente.
    I file generati restano in libreria (nulla viene cancellato)."""
    p = get_plan(pid, plan_id)
    if p["status"] not in ("applied", "partial"):
        raise InvalidInput("Si possono annullare solo i piani applicati")
    later = core.one(
        "SELECT id FROM director_plans WHERE project_id=? AND status IN ('applied','partial','running','queued') "
        "AND created_at>? AND id!=?",
        (pid, p["created_at"], plan_id),
    )
    if later:
        raise InvalidInput("Annulla prima i piani applicati dopo questo", hint="Si torna indietro un piano alla volta")
    acts, undone, problems = p["actions"], 0, []
    for a in reversed(acts):
        if a.get("status") != "done" or not a.get("undo"):
            continue
        try:
            UNDO[a["undo"]["kind"]](pid, a["undo"])
            a["status"] = "undone"
            undone += 1
        except Exception as e:  # noqa: BLE001
            problems.append(f"{a['label']}: {getattr(e, 'message', str(e))}")
    _save(plan_id, acts, status="undone", undone_at=core.now())
    if any(x["tool"] == "film_render_preview" and x.get("status") == "done" for x in acts):
        try:
            _render_preview(pid, {})
        except Exception as e:  # noqa: BLE001
            problems.append(f"Anteprima: {getattr(e, 'message', str(e))}")
    msg = f"Annullato: {undone} modifiche ripristinate." + (" Problemi: " + "; ".join(problems) if problems else "")
    _msg(pid, "assistant", msg, plan_id)
    core.audit(pid, "director.undone", {"plan": plan_id, "undone": undone})
    return get_plan(pid, plan_id) | {"problems": problems}


# --------------------------------------------------------------------------- azioni: libro e personaggi
def _book_revise(pid, a):
    from . import book, editing

    ch = book.chapter(pid, a["target_id"])
    if not ch["text"].strip():
        raise InvalidInput(f"{a['target_label']} non ha ancora testo", hint="Scrivilo prima nello studio Libro")
    out = []
    for block in editing._chunks(ch["text"]):
        src = "\n\n".join(block)
        res = ai.text(
            "Sei un editor letterario italiano. Riscrivi il testo seguendo esattamente le indicazioni della regia, "
            "mantenendo trama, nomi e fatti dove non e chiesto di cambiarli.",
            f"INDICAZIONI DELLA REGIA: {a['instructions']}\n"
            "Restituisci SOLO il testo riscritto, con i paragrafi separati da una riga vuota.\n\n"
            f"TESTO DA REVISIONARE:\n{src}",
            project_id=pid,
            temperature=0.6,
            timeout=1800,
        ).strip()
        out.append(res if book.words(res) >= 0.3 * book.words(src) else src)
    new = "\n\n".join(out)
    v = book.save_text(pid, a["target_id"], new, source="director", note=_short(a["instructions"], 120))
    d = book.diff(ch["text"], new)
    return {
        "message": f"Nuova versione {v} ({round(d['changed_ratio'] * 100)}% del testo cambiato)",
        "undo": {"kind": "chapter", "node_id": a["target_id"], "text": ch["text"], "summary": ch["summary"]},
    }


def _undo_chapter(pid, u):
    from . import book

    book.save_text(pid, u["node_id"], u["text"], source="restore", note="Annullato dalla regia", summary=u["summary"])


CHAR_COLS = (
    "name",
    "role",
    "description",
    "personality_json",
    "motivation",
    "visual_identity_json",
    "continuity_rules_json",
)


def _char_payload(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "role": row["role"],
        "description": row["description"],
        "personality": json.loads(row["personality_json"] or "{}"),
        "motivation": row["motivation"],
        "visual_identity": json.loads(row["visual_identity_json"] or "{}"),
        "continuity_rules": json.loads(row["continuity_rules_json"] or "[]"),
    }


def _character(pid, a):
    from . import dependencies, story

    before = core.one("SELECT * FROM story_characters WHERE id=? AND project_id=?", (a["target_id"], pid))
    if not before:
        raise NotFound("Personaggio non trovato")
    desc = a["text"] or (before["description"] + ("\n" if before["description"] else "") + a["instructions"]).strip()
    after = story.upsert_character(pid, _char_payload(before) | {"description": desc})
    marked = dependencies.character_changed(pid, before, after)
    return {
        "message": f"Descrizione aggiornata; {len(marked)} elementi da aggiornare",
        "undo": {"kind": "character", "row": {k: before[k] for k in ("id", *CHAR_COLS)}},
    }


def _undo_character(pid, u):
    from . import dependencies, story

    cur = core.one("SELECT * FROM story_characters WHERE id=? AND project_id=?", (u["row"]["id"], pid))
    if not cur:
        raise NotFound("Personaggio non piu presente")
    after = story.upsert_character(pid, _char_payload(u["row"]))
    dependencies.character_changed(pid, cur, after)


# --------------------------------------------------------------------------- azioni: film
def _scene_shots(pid, a):
    if a["target_type"] == "shot":
        s = core.one("SELECT * FROM video_shots WHERE id=? AND project_id=?", (a["target_id"], pid))
        return [s] if s else []
    return core.rows(
        "SELECT * FROM video_shots WHERE project_id=? AND screenplay_id=? ORDER BY ordinal", (pid, a["target_id"])
    )


SHOT_KEEP = ("prompt", "duration_s", "frames", "fps", "asset_id", "status", "seed", "error")


def _shot_state(s):
    return {"id": s["id"], **{k: s[k] for k in SHOT_KEEP}}


def _clip_state(pid, asset_id):
    return [
        {"id": c["id"], "asset_id": c["asset_id"], "duration": c["duration_seconds"]}
        for c in core.rows(
            "SELECT c.* FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
            "WHERE t.project_id=? AND c.track='video' AND c.asset_id=?",
            (pid, asset_id),
        )
    ]


def _regenerate_shot(pid, sid, undo):
    """Rigenera l'inquadratura e sostituisce la clip nel montaggio mantenendo rifilature e transizioni."""
    from . import video_gen

    old = video_gen.get_shot(pid, sid)
    clips = _clip_state(pid, old["asset_id"]) if old["asset_id"] else []
    new = video_gen.generate(pid, sid)
    dur = round(new["frames"] / max(1, new["fps"]), 2)
    for c in clips:
        core.exec("UPDATE media_clips SET asset_id=?,duration_seconds=? WHERE id=?", (new["asset_id"], dur, c["id"]))
        undo["clips"].append(c)
    return new


def _shot_changed(pid, sid, fields, undo):
    from . import video_gen

    s = video_gen.get_shot(pid, sid)
    undo["shots"].append(_shot_state(s))
    was_generated = s["status"] in ("generated", "stale") and s["asset_id"]
    video_gen.update_shot(pid, sid, fields)
    if was_generated:
        _regenerate_shot(pid, sid, undo)
        return True
    return False


def _extend(pid, a):
    from . import media, video_gen

    shots = _scene_shots(pid, a)
    if not shots:
        raise InvalidInput(f"{a['target_label']} non ha inquadrature", hint="Crea il decoupage nello studio Film")
    need = a.get("seconds") or 3.0
    undo = {"kind": "shots", "shots": [], "clips": [], "added_shots": [], "added_clips": []}
    last = shots[-1]
    cur = float(last["duration_s"] or 3)
    grow = round(min(10.0, cur + need) - cur, 2)
    regen = 0
    if grow > 0:
        regen += _shot_changed(pid, last["id"], {"duration_s": cur + grow}, undo)
    rest = round(need - grow, 2)
    added = 0
    while rest >= 1 and added < 3:  # inquadrature di continuazione, al massimo 3
        d = min(10.0, rest)
        base = video_gen.get_shot(pid, last["id"])
        n = video_gen.add_shot(
            pid,
            {
                "node_id": base["node_id"],
                "prompt": f"{base['prompt']}, continuation of the same moment, same framing and lighting",
                "negative_prompt": base["negative_prompt"],
                "width": base["width"],
                "height": base["height"],
                "fps": base["fps"],
                "duration_s": d,
                "mode": base["mode"] if base["mode"] in ("t2v", "ref") else "t2v",
            },
        )
        core.exec(
            "UPDATE video_shots SET screenplay_id=?,shot_size=?,angle=?,movement=?,lens=?,transition='cut' WHERE id=?",
            (base["screenplay_id"], base["shot_size"], base["angle"], base["movement"], base["lens"], n["id"]),
        )
        ids = [s["id"] for s in video_gen.shots(pid) if s["id"] != n["id"]]
        ids.insert(ids.index(base["id"]) + 1, n["id"])
        video_gen.reorder_shots(pid, ids)
        undo["added_shots"].append(n["id"])
        if base["status"] == "generated" and base["asset_id"]:
            g = video_gen.generate(pid, n["id"])
            regen += 1
            anchor = _clip_state(pid, base["asset_id"])
            if anchor:
                pos = core.one("SELECT ordinal FROM media_clips WHERE id=?", (anchor[0]["id"],))["ordinal"] + 1
                c = media.add_clip(pid, g["asset_id"], "video", round(g["frames"] / max(1, g["fps"]), 2), position=pos)
                undo["added_clips"].append(c["id"])
        last = video_gen.get_shot(pid, n["id"])
        added += 1
        rest = round(rest - d, 2)
    msg = f"Scena allungata di {need:g} s" + (f" ({added} inquadrature aggiunte)" if added else "")
    msg += f"; {regen} inquadrature rigenerate" if regen else "; inquadrature non ancora generate: aggiornato il piano"
    return {"message": msg, "undo": undo}


def _shorten(pid, a):
    shots = _scene_shots(pid, a)
    if not shots:
        raise InvalidInput(f"{a['target_label']} non ha inquadrature")
    need = a.get("seconds") or 2.0
    undo = {"kind": "shots", "shots": [], "clips": [], "added_shots": [], "added_clips": []}
    cut, regen = 0.0, 0
    for s in reversed(shots):
        if cut >= need:
            break
        cur = float(s["duration_s"] or 3)
        dec = round(min(cur - 1.0, need - cut), 2)
        if dec <= 0:
            continue
        regen += _shot_changed(pid, s["id"], {"duration_s": cur - dec}, undo)
        cut += dec
    if cut <= 0:
        raise InvalidInput("Le inquadrature sono gia alla durata minima (1 s)")
    msg = f"Scena accorciata di {cut:g} s" + (f" (richiesti {need:g})" if cut < need else "")
    return {"message": msg + (f"; {regen} inquadrature rigenerate" if regen else ""), "undo": undo}


def _shot_edit(pid, a):
    from . import video_gen

    s = video_gen.get_shot(pid, a["target_id"])
    prompt = a["text"] or f"{s['prompt']}, {a['instructions']}"
    undo = {"kind": "shots", "shots": [], "clips": [], "added_shots": [], "added_clips": []}
    regen = _shot_changed(pid, s["id"], {"prompt": prompt}, undo)
    return {"message": "Inquadratura aggiornata" + (" e rigenerata" if regen else ""), "undo": undo}


def _undo_shots(pid, u):
    for cid in u["added_clips"]:
        from . import media

        media.remove_clip(pid, cid)
    for sid in u["added_shots"]:
        core.exec("DELETE FROM video_shots WHERE id=? AND project_id=?", (sid, pid))
    for s in reversed(u["shots"]):  # il primo stato salvato e quello originale
        core.exec(
            f"UPDATE video_shots SET {','.join(k + '=?' for k in SHOT_KEEP)},updated_at=? WHERE id=? AND project_id=?",
            (*(s[k] for k in SHOT_KEEP), core.now(), s["id"], pid),
        )
    for c in reversed(u["clips"]):
        core.exec(
            "UPDATE media_clips SET asset_id=?,duration_seconds=? WHERE id=?", (c["asset_id"], c["duration"], c["id"])
        )
    rows = core.rows("SELECT id FROM video_shots WHERE project_id=? ORDER BY ordinal", (pid,))
    for i, r in enumerate(rows, 1):
        core.exec("UPDATE video_shots SET ordinal=? WHERE id=?", (i, r["id"]))


def _render_preview(pid, a):
    from . import media

    if not _timeline_assets(pid, "video"):
        return {"message": "Montaggio vuoto: nessuna anteprima da rifare"}
    r = media.render(pid, mode="preview")
    return {"message": "Anteprima del film aggiornata", "export_id": (r or {}).get("id")}


# --------------------------------------------------------------------------- azioni: musica
def _swap_music(pid, old_asset, new_asset):
    rows = core.rows(
        "SELECT c.id,c.asset_id FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
        "WHERE t.project_id=? AND c.track='music' AND c.asset_id=?",
        (pid, old_asset),
    )
    for r in rows:
        core.exec("UPDATE media_clips SET asset_id=? WHERE id=?", (new_asset, r["id"]))
    return [{"id": r["id"], "asset_id": old_asset} for r in rows]


def _music_result(pid, old, new, what):
    from . import music

    swapped = _swap_music(pid, old["asset_id"], new["asset_id"]) if old["asset_id"] and new["asset_id"] else []
    music.set_favorite(pid, new["id"], True)
    msg = f"{what}: \"{new['title']}\"" + (" sostituito nel montaggio" if swapped else " (in libreria)")
    return {
        "message": msg,
        "undo": {
            "kind": "music",
            "clips": swapped,
            "new_track": new["id"],
            "old_track": old["id"],
            "old_favorite": bool(old.get("favorite")),
        },
    }


def _music_restyle(pid, a):
    from . import music

    t = music.track(pid, a["target_id"])
    style = a["text"] or f"{t['style']}, {a['instructions']}"
    base = re.sub(r"\s*\(v\d+\)$", "", t["title"])
    x = {
        "mode": "custom",
        "title": f"{base} - regia",
        "prompt": t["prompt"],
        "style": style,
        "instrumental": bool(t["instrumental"]),
        "lyrics": "" if t["instrumental"] else t["lyrics"],
        "duration": max(10.0, min(240.0, float(t["duration"] or 60))),
        "variants": 1,
    }
    new = music.create(pid, x)[0]
    return _music_result(pid, t, new, "Nuova versione")


def _music_section(pid, a):
    from . import music

    t = music.track(pid, a["target_id"])
    secs = music.sections(pid, t["id"]) or music.analyze(pid, t["id"])["sections"]
    want = a["section"].lower()
    sec = next(
        (s for s in secs if want and (want in (s.get("label") or "").lower() or want in (s.get("kind") or ""))), None
    )
    if not sec:
        raise InvalidInput(
            f"Sezione '{a['section']}' non trovata nel brano",
            hint="Sezioni: " + ", ".join(s.get("label") or s.get("kind") or "?" for s in secs),
        )
    out = music.replace_section(
        pid, t["id"], {"section_id": sec["id"], "style": a["text"] or a["instructions"], "variants": 1}
    )
    return _music_result(pid, t, out[0], "Sezione rifatta")


def _music_extend(pid, a):
    from . import music

    t = music.track(pid, a["target_id"])
    out = music.extend(
        pid, t["id"], {"seconds": a.get("seconds") or 30, "where": "end", "variants": 1, "style": a["text"]}
    )
    return _music_result(pid, t, out[0], "Brano allungato")


def _undo_music(pid, u):
    from . import music

    for c in u["clips"]:
        core.exec("UPDATE media_clips SET asset_id=? WHERE id=?", (c["asset_id"], c["id"]))
    music.set_favorite(pid, u["new_track"], False)
    if u.get("old_favorite"):
        music.set_favorite(pid, u["old_track"], True)


# --------------------------------------------------------------------------- azioni: fumetto e gioco
def _panel(pid, a):
    from . import board_editor, visual_comics

    p = core.one("SELECT * FROM comic_panels WHERE id=?", (a["target_id"],))
    if not p:
        raise NotFound("Vignetta non trovata")
    x = {"prompt": a["text"] or f"{p['prompt']}, {a['instructions']}"}
    if a["caption"]:
        x["caption"] = a["caption"]
    board_editor.save_panel(pid, p["id"], x)
    visual_comics.generate_panel(pid, p["id"])
    return {
        "message": "Vignetta aggiornata e rigenerata",
        "undo": {"kind": "panel", "row": {k: p[k] for k in ("id", "prompt", "caption", "asset_id", "status")}},
    }


def _undo_panel(pid, u):
    r = u["row"]
    core.exec(
        "UPDATE comic_panels SET prompt=?,caption=?,asset_id=?,status=?,updated_at=? WHERE id=?",
        (r["prompt"], r["caption"], r["asset_id"], r["status"], core.now(), r["id"]),
    )


def _game(pid, a):
    from . import game_design

    e = game_design.get(pid, a["target_id"])
    before = {k: v for k, v in e.items() if k not in ("id", "kind", "ordinal", "updated_at")}
    desc = a["text"] or f"{e.get('description', '')} {a['instructions']}".strip()
    game_design.save(pid, e["kind"], before | {"description": desc}, eid=e["id"])
    return {
        "message": "Elemento aggiornato",
        "undo": {"kind": "game", "id": e["id"], "entity_kind": e["kind"], "data": before},
    }


def _undo_game(pid, u):
    from . import game_design

    game_design.save(pid, u["entity_kind"], u["data"], eid=u["id"])


def _regen_stale(pid, a):
    from . import dependencies

    r = dependencies.regenerate(pid)
    n, e = len(r["regenerated"]), len(r["errors"])
    return {"message": f"{n} elementi rigenerati" + (f", {e} con errori" if e else "")}


HANDLERS = {
    "book_revise_chapter": _book_revise,
    "character_update": _character,
    "film_scene_extend": _extend,
    "film_scene_shorten": _shorten,
    "film_shot_edit": _shot_edit,
    "music_restyle": _music_restyle,
    "music_replace_section": _music_section,
    "music_extend": _music_extend,
    "comic_panel_edit": _panel,
    "game_entity_edit": _game,
    "regenerate_stale": _regen_stale,
    "film_render_preview": _render_preview,
}
UNDO = {
    "chapter": _undo_chapter,
    "character": _undo_character,
    "shots": _undo_shots,
    "music": _undo_music,
    "panel": _undo_panel,
    "game": _undo_game,
}
assert set(HANDLERS) == set(TOOLS)
