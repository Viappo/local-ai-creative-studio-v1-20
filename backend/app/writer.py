"""Scrittura reale dei contenuti con LLM locale (P1 Libro, sceneggiature, script fumetto).

Il contesto inviato al modello include Story Bible, personaggi, luoghi, fatti canonici e
il riassunto dei capitoli precedenti, per mantenere la continuita (sez. 8-10).
"""

from __future__ import annotations

import json
import re

from . import ai, core, dependencies, memory, personalization, story
from .errors import InvalidInput

FORMS = {
    "book": "capitolo di romanzo in prosa",
    "film": "scena di sceneggiatura cinematografica (intestazione INT./EST., azione, dialoghi)",
    "animation": "scena di sceneggiatura per animazione (azione visiva, dialoghi, indicazioni di inquadratura)",
    "videogame": "descrizione di livello/missione di videogioco con obiettivi, dialoghi NPC e scelte",
    "audio": "copione audio/podcast con indicazioni di voce",
    "music": "testo e struttura di un brano (strofe, ritornelli, bridge)",
}


def total_words(project) -> int | None:
    """Lunghezza complessiva in parole da target_length ('200 pagine', '30000 parole'); None se non indicata."""
    t = (project.get("target_length") or "").lower()
    m = re.search(r"(\d[\d.]*)\s*(pagin|parol|word|cartell)", t)
    if not m:
        return None
    n = float(m.group(1).replace(".", ""))
    return int(max(2000, min(150000, n * 280 if m.group(2).startswith(("pagin", "cartell")) else n)))


def target_words(project, units: int) -> int:
    """Parole per unita dedotte da target_length ('20 pagine', '60000 parole', '90 minuti')."""
    t = (project.get("target_length") or "").lower()
    m = re.search(r"(\d[\d.]*)\s*(pagin|parol|word|min|cartell)", t)
    if not m:
        return 1500
    n = float(m.group(1).replace(".", ""))
    unit = m.group(2)
    total = (
        n * 280 if unit.startswith("pagin") or unit.startswith("cartell") else n * 150 if unit.startswith("min") else n
    )
    return int(max(400, min(5000, total / max(1, units))))


def canon_context(pid, query: str = "") -> str:
    s = story.get(pid)
    lines = []
    if s["bible"]:
        b = s["bible"]
        lines.append(
            f"CANONE: {b['canon_summary']}\nTONO: {b['tone']}\nTEMI: {b['themes_json']}\nREGOLE: {b['rules_json']}"
        )
    for c in s["characters"]:
        try:
            pers = json.loads(c.get("personality_json") or "{}")
        except (TypeError, ValueError):
            pers = {}
        pers = pers if isinstance(pers, dict) else {}
        lines.append(
            f"PERSONAGGIO {c['name']} ({c['role']}): {c['description']}. Motivazione: {c['motivation']}. "
            + (f"Come parla: {pers['voice']}. " if pers.get("voice") else "")
            + (f"Segreto (rivelalo solo quando la scaletta lo prevede): {pers['secret']}. " if pers.get("secret") else "")
            + f"Regole di continuita: {c['continuity_rules_json']}"
        )
    for l in s["locations"]:
        lines.append(f"LUOGO {l['name']}: {l['description']}")
    for f in s["facts"]:
        lines.append(f"FATTO [{f['category']}] {f['fact_key']} = {f['fact_value']}")
    if query:
        hits = memory.search(pid, query, 6)
        if hits:
            lines.append("MEMORIA RILEVANTE:\n" + "\n".join("- " + h["content"][:400] for h in hits))
    return "\n".join(lines)


def _units(pid, kind):
    nodes = [n for n in core.nodes(pid) if n["status"] not in ("stale", "archived")]
    leaf = {
        "book": "chapter",
        "film": "scene",
        "animation": "scene",
        "videogame": "quest",
        "audio": "scene",
        "music": "scene",
    }[kind]
    parents = {n["id"]: n for n in nodes}
    units = [n for n in nodes if n["type"] == leaf]
    units.sort(key=lambda n: (parents.get(n["parent_id"], {}).get("ordinal", 0), n["ordinal"]))
    return units


def ensure_cast(pid, model=None) -> list[dict]:
    """Personaggi principali nella Story Bible se il progetto non ne ha: servono a scrittura coerente, Animation Studio,
    casting delle voci e immagini (prima film e animazioni partivano senza personaggi)."""
    from . import story

    if core.one("SELECT id FROM story_characters WHERE project_id=? LIMIT 1", (pid,)):
        return []
    p = core.require_project(pid)
    schema = {
        "type": "object",
        "properties": {
            "cast": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "role": {"type": "string"},
                        "description": {"type": "string"},
                        "motivation": {"type": "string"},
                        "look_en": {"type": "string"},
                    },
                    "required": ["name", "role", "description"],
                },
            }
        },
        "required": ["cast"],
    }
    try:
        data = ai.structured(
            "Sei uno story editor. Rispondi solo in JSON.",
            f"OPERA: {p['title']}\nIDEA: {p['concept']}\nSTILE: {p['style']}\n\n"
            "Crea da 2 a 5 personaggi principali coerenti con l'idea (nomi italiani o adatti al mondo della storia): "
            "ruolo (protagonista, antagonista, mentore, comprimario), descrizione in italiano di aspetto e carattere, "
            "motivazione, e in look_en una descrizione visiva breve in inglese per le immagini.",
            schema,
            project_id=pid,
            model=model,
            temperature=0.7,
        )
    except Exception:  # noqa: BLE001 - senza personaggi si scrive lo stesso
        return []
    out = []
    for c in (data.get("cast") or [])[:5]:
        if not (c.get("name") or "").strip():
            continue
        out.append(
            story.upsert_character(
                pid,
                {
                    "name": c["name"].strip()[:80],
                    "role": c.get("role", ""),
                    "description": c.get("description", ""),
                    "motivation": c.get("motivation", ""),
                    "visual_identity": {"look_en": c.get("look_en", "")} if c.get("look_en") else {},
                },
            )
        )
    return out


def write_units(pid, only_missing=True, limit=None, model=None) -> dict:
    p = core.require_project(pid)
    if p["kind"] == "comic":
        return write_comic_script(pid, only_missing=only_missing, model=model)
    if p["kind"] == "book":
        from . import book

        m = book.meta(pid)
        if not m["logline"] and not any(c["words"] for c in book.chapters(pid)):
            # libro nuovo: prima la struttura (logline, personaggi, scaletta con i beat), poi i capitoli
            total = total_words(p)
            if total:
                book.save_meta(pid, {"target_words": total})
            book.architect(pid, model=model)
        r = book.write_missing(pid, limit=limit, model=model)
        return {"written": r["written"], "total_units": r["total"], "chapters": r["chapters"]}
    units = _units(pid, p["kind"])
    if not units:
        raise InvalidInput("Il progetto non ha unita narrative da scrivere")
    if p["kind"] in ("film", "animation", "audio"):
        ensure_cast(pid, model=model)
    words = target_words(p, len(units))
    form = FORMS[p["kind"]]
    previous = []
    written = 0
    for i, n in enumerate(units):
        c = json.loads(n["content_json"] or "{}")
        if c.get("text") and only_missing:
            previous.append(f"{c.get('title') or n['title']}: {c.get('summary', '')}")
            continue
        if limit is not None and written >= limit:
            break
        core.step(i, len(units), f"testo {i + 1} di {len(units)}")
        schema = {
            "type": "object",
            "properties": {"title": {"type": "string"}, "text": {"type": "string"}, "summary": {"type": "string"}},
            "required": ["title", "text", "summary"],
        }
        prompt = (
            f"OPERA: {p['title']}\nIDEA: {p['concept']}\nSTILE: {p['style']}\n"
            f"UNITA: {i + 1} di {len(units)} - {form}\nTRACCIA DELL'UNITA: {c.get('brief') or n['title']}\n\n"
            f"{canon_context(pid, c.get('brief') or p['concept'])}\n\n"
            "RIASSUNTO DELLE UNITA PRECEDENTI:\n" + ("\n".join(previous[-8:]) or "(e la prima)") + "\n\n"
            f"Scrivi l'unita completa di circa {words} parole, in italiano, rispettando rigorosamente canone, "
            "personaggi e fatti. Non ripetere eventi gia avvenuti. Restituisci un titolo, il testo e un riassunto di 2-3 frasi."
        )
        data = ai.structured(
            "Sei uno scrittore professionista e un editor attento alla continuita.",
            prompt,
            schema,
            project_id=pid,
            model=model,
            temperature=0.8,
            timeout=1800,
        )
        content = {
            **c,
            "title": data["title"].strip(),
            "text": data["text"].strip(),
            "summary": data["summary"].strip(),
            "words": len(data["text"].split()),
        }
        core.exec(
            "UPDATE narrative_nodes SET content_json=?,status='written',updated_at=? WHERE id=?",
            (json.dumps(content, ensure_ascii=False), core.now(), n["id"]),
        )
        for ch in story.get(pid)["characters"]:
            if ch["name"].lower() in content["text"].lower():
                dependencies.link(pid, "character", ch["id"], "narrative_node", n["id"], "review", "text")
        previous.append(f"{content['title']}: {content['summary']}")
        written += 1
    memory.rebuild(pid)
    core.audit(pid, "writer.units_written", {"count": written})
    return {"written": written, "total_units": len(units), "words_per_unit": words}


def write_comic_script(pid, only_missing=True, model=None) -> dict:
    """Sceneggiatura delle tavole: per ogni vignetta descrizione visiva (prompt in inglese), didascalia, dialoghi."""
    from . import comics

    p = core.require_project(pid)
    pages = comics.pages(pid)
    if not pages:
        from . import comic_pro

        n = comics.pages_for(core.require_project(pid))
        comics.plan(pid, n, 4, comic_pro.plan_presets(n))
        pages = comics.pages(pid)
    schema = {
        "type": "object",
        "properties": {
            "panels": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "visual_prompt_en": {"type": "string"},
                        "staging": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "name": {"type": "string"},
                                    "position": {"type": "string", "enum": ["left", "center", "right", "off"]},
                                    "action_en": {"type": "string"},
                                },
                                "required": ["name", "position"],
                            },
                        },
                        "caption": {"type": "string"},
                        "dialogue": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {"speaker": {"type": "string"}, "text": {"type": "string"}},
                                "required": ["speaker", "text"],
                            },
                        },
                    },
                    "required": ["visual_prompt_en", "caption", "dialogue"],
                },
            }
        },
        "required": ["panels"],
    }
    done = 0
    previous = []
    c0 = core.one("SELECT visual_identity_json FROM story_characters WHERE project_id=? AND role='protagonista' "
                  "ORDER BY rowid LIMIT 1", (pid,))
    wardrobe = {"favorite": json.loads((c0 or {}).get("visual_identity_json") or "{}").get("favorite_clothes", "")}
    for pg in pages:
        need = [x for x in pg["panels"] if not only_missing or x["status"] in ("draft", "stale") and not x["caption"]]
        if not need:
            continue
        # 1.47: fumetto regalo dalla foto. Ogni vignetta deve raccontare un momento diverso: luogo, azione e abito
        # cambiano con la scena (prima tutte le vignette ripetevano la foto, stessa posa e stessi vestiti)
        gift_rule = (
            " FUMETTO REGALO: il protagonista e una persona vera, ma ogni vignetta e un momento diverso della storia. "
            "Nel visual_prompt_en scrivi sempre l'abito che indossa in quella scena (cambia con la situazione: a "
            "casa, a scuola o al lavoro, in viaggio, in costume da avventura), cosa fa con il corpo (corre, salta, "
            "ride, si arrampica, guida...) e dove si trova; mai lo stesso luogo, la stessa posa o lo stesso abito in "
            "due vignette di fila, e mai il protagonista in posa da fototessera."
            if personalization.get(pid) else ""
        )
        prompt = (
            f"FUMETTO: {p['title']}\nIDEA: {p['concept']}\nSTILE: {p['style']}\n{canon_context(pid, p['concept'])}\n"
            f"TAVOLE PRECEDENTI:\n{chr(10).join(previous[-5:]) or '(prima tavola)'}\n\n"
            f"Scrivi la tavola {pg['page_no']} di {len(pages)} con esattamente {len(pg['panels'])} vignette. "
            "La tavola deve far avanzare la storia: azione e reazione da una vignetta all'altra, e l'ultima vignetta "
            "chiude con un piccolo gancio. Varia le inquadrature come un disegnatore professionista: la prima vignetta "
            "della tavola di solito e un campo lungo che mostra dove siamo, poi campi medi, primi piani sulle emozioni, "
            "dettagli e angoli dal basso o dall'alto nei momenti forti. "
            "Per ogni vignetta: visual_prompt_en = descrizione visiva IN INGLESE per un generatore di immagini: inizia "
            "con il tipo di inquadratura (wide establishing shot, medium shot, close-up, extreme close-up, low angle...), "
            "poi chi c'e (solo il NOME dei personaggi, l'aspetto lo aggiunge il sistema), cosa fa, espressione, "
            "ambientazione, luce; niente testo nell'immagine. "
            "staging = chi si vede nella vignetta (massimo 3 personaggi) e dove sta: position left, center o right "
            "nell'inquadratura, oppure off se parla fuori campo; action_en = posa ed espressione in inglese. "
            "Chi parla per primo sta a sinistra (si legge da sinistra), chi risponde a destra; chi parla deve "
            "essere in scena con il viso visibile, oppure off. "
            "caption = didascalia narrativa breve in italiano (vuota se non serve), al presente, che aggiunge cio che "
            "l'immagine non mostra (tempo, luogo, pensiero) e non descrive cio che si vede. "
            "dialogue = battute in italiano parlato naturale, massimo 2 per vignetta e 15 parole per battuta, con il "
            "nome di chi parla: ogni personaggio ha la sua voce (carattere, eta, motivazione), sottotesto invece di "
            "spiegazioni, niente frasi che riassumono la trama o dicono cose che l'altro sa gia, punti esclamativi "
            "solo quando servono davvero. Se la vignetta e muta lascia dialogue vuoto."
            + gift_rule
        )
        data = ai.structured(
            "Sei uno sceneggiatore di fumetti professionista (scuola Bonelli e graphic novel franco-belga): regia "
            "chiara, dialoghi asciutti e credibili, ogni vignetta un momento preciso.",
            prompt,
            schema,
            project_id=pid,
            model=model,
        )
        data = polish_comic_page(pid, p, pg, data, model=model)
        from . import gift_wardrobe

        if gift_rule:  # 1.47: abito, azione e luogo diversi per situazione, prompt in inglese (gift_wardrobe)
            data["panels"] = gift_wardrobe.apply(pid, data["panels"], wardrobe, model=model)
        else:
            data["panels"] = english_prompts(pid, data["panels"], model=model)
        from . import comic_layout, comic_staging

        rtl = comic_layout.meta(pid)["reading_direction"] == "rtl"
        for panel, d in zip(pg["panels"], data["panels"]):
            comic_staging.save(panel["id"], comic_staging.normalize(d.get("staging") or [], d["dialogue"], rtl))
            core.exec(
                "UPDATE comic_panels SET prompt=?,caption=?,dialogue_json=?,status='scripted',updated_at=? WHERE id=?",
                (
                    d["visual_prompt_en"],
                    d["caption"],
                    json.dumps(d["dialogue"], ensure_ascii=False),
                    core.now(),
                    panel["id"],
                ),
            )
            done += 1
        previous.append(
            f"Tavola {pg['page_no']}: " + " / ".join(d["caption"] for d in data["panels"] if d["caption"])[:400]
        )
    core.audit(pid, "writer.comic_script", {"panels": done})
    return {"written": done, "pages": len(pages)}


def english_prompts(pid, panels, model=None) -> list[dict]:
    """1.47: qwen3:8b a volte scrive visual_prompt_en in italiano (prova vera del 28 dic), e il disegnatore SDXL capisce
    male l'italiano. Le descrizioni in italiano si traducono in una sola chiamata; se non riesce restano come sono."""
    from . import gift_wardrobe

    todo = [i for i, d in enumerate(panels) if gift_wardrobe.italian(d.get("visual_prompt_en") or "")]
    if not todo:
        return panels
    schema = {"type": "object", "properties": {"prompts": {"type": "array", "items": {"type": "string"}}},
              "required": ["prompts"]}
    src = "\n".join(f"{k + 1}. {panels[i]['visual_prompt_en']}" for k, i in enumerate(todo))
    try:
        out = ai.structured(
            "Traduci descrizioni di vignette per un generatore di immagini.",
            f"Traduci in inglese, una per riga e nello stesso ordine, queste {len(todo)} descrizioni. Tieni il tipo di "
            f"inquadratura all'inizio e i nomi propri come sono, niente aggiunte:\n{src}",
            schema, project_id=pid, model=model, temperature=0.2,
        ).get("prompts") or []
    except Exception:  # noqa: BLE001
        return panels
    if len(out) == len(todo):
        for i, t in zip(todo, out):
            if t and t.strip() and not gift_wardrobe.italian(t):
                panels[i]["visual_prompt_en"] = t.strip()
    return panels


def polish_comic_page(pid, p, pg, data, model=None) -> dict:
    """Passata del redattore sui testi della tavola: didascalie e battute piu incisive, stessi parlanti e stesso
    numero di battute (la regia e i balloon non cambiano). Se il modello non risponde bene resta la prima stesura."""
    panels = data.get("panels") or []
    if not any(d.get("caption") or d.get("dialogue") for d in panels):
        return data
    draft = json.dumps([{"caption": d.get("caption", ""), "dialogue": d.get("dialogue", [])} for d in panels],
                       ensure_ascii=False)
    schema = {
        "type": "object",
        "properties": {
            "revised": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "caption": {"type": "string"},
                        "dialogue": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {"speaker": {"type": "string"}, "text": {"type": "string"}},
                                "required": ["speaker", "text"],
                            },
                        },
                    },
                    "required": ["caption", "dialogue"],
                },
            }
        },
        "required": ["revised"],
    }
    try:
        out = ai.structured(
            "Sei il redattore dei testi di una casa editrice di fumetti italiana.",
            f"FUMETTO: {p['title']} ({p['style']})\nTAVOLA {pg['page_no']}.\nTESTI DA RIVEDERE (JSON, una voce per "
            f"vignetta):\n{draft}\n\nRiscrivi didascalie e battute in un italiano letterario e parlato credibile: "
            "piu brevi e incisive, ritmo da fumetto, nessuna ripetizione tra didascalia e battuta, niente spiegoni, "
            "punteggiatura curata (puntini di sospensione e punti esclamativi con misura). Stesso numero di vignette, "
            "stessi personaggi che parlano nello stesso ordine, massimo 15 parole per battuta. Didascalia vuota resta "
            "vuota.",
            schema,
            project_id=pid,
            model=model,
        )
        rev = out.get("revised") or []
    except Exception:  # noqa: BLE001 - la prima stesura e gia buona abbastanza
        return data
    if len(rev) != len(panels):
        return data
    for d, r in zip(panels, rev):
        old_sp = [x.get("speaker") for x in d.get("dialogue") or []]
        new_sp = [x.get("speaker") for x in r.get("dialogue") or []]
        if old_sp == new_sp and all((x.get("text") or "").strip() for x in r.get("dialogue") or []):
            d["dialogue"] = r["dialogue"]
        if bool((d.get("caption") or "").strip()) == bool((r.get("caption") or "").strip()):
            d["caption"] = r.get("caption", "")
    return data


def generate_lyrics(pid, prompt: str, style: str = "", language: str = "italiano", model=None) -> str:
    schema = {"type": "object", "properties": {"lyrics": {"type": "string"}}, "required": ["lyrics"]}
    data = ai.structured(
        "Sei un autore di testi musicali. Usa i tag di sezione [verse], [chorus], [bridge], [outro].",
        f"Scrivi il testo di un brano in {language}. Idea: {prompt}. Stile: {style}. 2 strofe, ritornello ripetuto, bridge.",
        schema,
        project_id=pid,
        model=model,
        temperature=0.9,
    )
    return data["lyrics"].strip()
