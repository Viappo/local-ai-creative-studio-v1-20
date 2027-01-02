"""Regalo personalizzato: fumetto o libro illustrato con protagonista una persona vera.

Come i libri e i fumetti personalizzati da regalare: nome, eta, carattere, manie, passioni, occasione e una foto.
Lo Studio crea il progetto con il profilo della persona, la mette come protagonista nella bibbia della storia e usa la
foto come riferimento di somiglianza (IP-Adapter) per tutti i disegni e la copertina; poi avvia la pipeline.
  - "fumetto": avventura a fumetti (PDF, CBZ, PDF di stampa);
  - "libro": libro illustrato, un'immagine per capitolo (DOCX, PDF di stampa, EPUB, copertina, audiolibro).
Tutto resta sul PC: la foto non esce mai dalla cartella dello Studio.
"""

from __future__ import annotations

import json

from . import ai, assets, book, comfy_runtime, comic_batch, core, identity_control, personalization, story
from . import workflow_library
from .errors import InvalidInput, NotFound

FORMATS = {"fumetto": "comic", "libro": "book"}
STYLES = {
    "acquerello": "children's picture book illustration, soft watercolor and gouache, warm colors, whimsical",
    "cartoon": "colorful cartoon illustration, clean lines, expressive, family animated movie look",
    "fumetto": "modern comic book art, bold ink lines, vibrant flat colors",
    "realistico": "detailed digital painting, cinematic lighting, realistic proportions",
}
NEGATIVE = "text, letters, watermark, logo, signature, deformed, extra limbs, blurry, lowres, nsfw"


CLOTHES = ("vestit", "abit", "maglia", "maglion", "felpa", "giacc", "giubbott", "impermeabil", "cappott",
           "camicia", "t-shirt", "pantalon", "jeans", "gonna", "scarp", "stival", "cappell", "berretto", "divisa",
           "tuta", "sciarpa", "costume")


def split_look(look: str) -> tuple[str, str]:
    """1.47: l'aspetto del regalo diviso in tratti fissi (capelli, occhi, occhiali) e abiti. Solo i tratti fissi
    vanno in ogni vignetta: gli abiti preferiti diventano un'idea per qualche scena, non una divisa."""
    body, clothes = [], []
    for part in [x.strip() for x in look.replace(";", ",").split(",") if x.strip()]:
        (clothes if any(w in part.lower() for w in CLOTHES) else body).append(part)
    return ", ".join(body), ", ".join(clothes)


def _list(v) -> list[str]:
    if isinstance(v, str):
        return [x.strip() for x in v.replace(";", ",").split(",") if x.strip()]
    return [str(x).strip() for x in (v or []) if str(x).strip()]


def create(x: dict, photo=None, start: bool = True, photos: list | None = None) -> dict:
    """photo: (nome, byte, mime) come prima; photos (1.50): piu foto, con x["face_boxes"] allineato (riquadro del viso
    in frazioni [x0, y0, x1, y1] o null per una foto che serve solo per abiti e costume)."""
    name = (x.get("name") or "").strip()
    if not name:
        raise InvalidInput("Scrivi il nome del protagonista")
    fmt = x.get("format") or "libro"
    if fmt not in FORMATS:
        raise InvalidInput("Formato: fumetto o libro")
    style_key = x.get("style") if x.get("style") in STYLES else ("fumetto" if fmt == "fumetto" else "acquerello")
    traits, quirks, passions = _list(x.get("traits")), _list(x.get("quirks")), _list(x.get("passions"))
    occasion = (x.get("occasion") or "").strip()
    giver = (x.get("from_name") or "").strip()
    age = str(x.get("age") or "").strip()
    look, fav_clothes = split_look((x.get("appearance") or "").strip())
    theme = (x.get("theme") or "").strip() or "una grande avventura"
    title = (x.get("title") or "").strip() or (
        f"{name} e {theme}" if (x.get("theme") or "").strip() else f"La grande avventura di {name}"
    )
    concept = (
        f"Storia personalizzata con protagonista {name}"
        + (f", {age} anni" if age else "")
        + f". Tema: {theme}."
        + (f" Carattere: {', '.join(traits)}." if traits else "")
        + (f" Piccole manie e abitudini da citare con affetto: {', '.join(quirks)}." if quirks else "")
        + (f" Passioni: {', '.join(passions)}." if passions else "")
        + (f" Occasione: {occasion}." if occasion else "")
        + (f" Regalo di {giver}." if giver else "")
        + (f" Note: {x['notes'].strip()}." if (x.get("notes") or "").strip() else "")
        + f" {name} e l'eroe della storia: i dettagli veri della sua vita diventano momenti della trama, con "
        "tono affettuoso e divertente, mai offensivo."
    )
    kind = FORMATS[fmt]
    pages = int(x.get("pages") or (24 if kind == "comic" else 40))
    p = core.create_project(
        {
            "kind": kind,
            "title": title[:120],
            "concept": concept,
            "style": STYLES[style_key],
            "target_length": f"{pages} pagine",
        }
    )
    pid = p["id"]
    personalization.save(
        pid,
        {
            "display_name": name,
            "traits": traits + ([f"{age} anni"] if age else []),
            "quirks": quirks,
            "occasions": [occasion] if occasion else [],
            "relationship_notes": (x.get("relationship") or "").strip(),
            "cover_title": title[:120],
            "cover_subtitle": f"Una storia per {name}" + (f", da {giver}" if giver else ""),
        },
    )
    story.upsert_character(
        pid,
        {
            "name": name,
            "role": "protagonista",
            "description": ", ".join(x for x in [f"{age} anni" if age else "", look, *traits] if x) or "protagonista",
            "motivation": theme,
            "visual_identity": {"prompt": look, "appearance": look, "favorite_clothes": fav_clothes},
            # 1.47: lo stesso volto, ma abiti, pose e luoghi che cambiano con la storia (prima "stessi abiti in ogni
            # immagine" faceva ripetere la foto in tutte le vignette)
            "continuity_rules": ["stesso viso, capelli ed eta in ogni immagine",
                                 "abiti, pose, espressioni e luoghi diversi secondo la scena"],
        },
    )
    char = core.one("SELECT id FROM story_characters WHERE project_id=? AND name=?", (pid, name))
    photo_id = None
    all_photos = ([photo] if photo else []) + list(photos or [])
    if all_photos:
        boxes = x.get("face_boxes") or []
        ids = add_photos(pid, name, all_photos, list(boxes), rebind=False)  # face_boxes nell'ordine delle foto
        photo_id = primary_photo(pid) or ids[0]
        identity_control.save(pid, {"name": name, "mode": "ipadapter", "reference_asset_id": photo_id, "strength": 0.65})
        personalization.visual_identity(
            pid,
            {
                "character_id": char["id"] if char else None,
                "name": name,
                "reference_asset_ids": [photo_id],
                "identity_prompt": look,
                "approved": True,
            },
        )
    if kind == "book":
        dedication = (x.get("dedication") or "").strip() or (
            f"Per {name}" + (f", con affetto da {giver}" if giver else "") + (f". Buon {occasion.lower()}!" if occasion else ".")
        )
        book.save_meta(
            pid,
            {
                "dedication": dedication,
                "audience": "bambini" if age.isdigit() and int(age) < 12 else "tutti",
                "genre": f"libro illustrato personalizzato, {theme}",
                "subtitle": f"Una storia per {name}",
                "author": giver or None,
                "trim_size": "17x24",
            },
        )
    core.audit(pid, "gift.created", {"format": fmt, "photo": bool(photo_id)})
    run = None
    if start:
        from . import pipelines

        run = pipelines.start(pid)["run_id"]
    return {"project": core.project(pid), "photo_asset_id": photo_id, "pipeline_run": run}


MAX_PHOTOS = 12


def _box(b):
    try:
        b = [float(v) for v in b]
    except (TypeError, ValueError):
        return None
    if len(b) != 4:
        return None
    x0, y0, x1, y1 = (max(0.0, min(1.0, v)) for v in b)
    if x1 - x0 < 0.02 or y1 - y0 < 0.02:
        return None
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


def photos_of(pid) -> list[dict]:
    out = []
    for a in core.rows("SELECT id,name,metadata_json FROM assets WHERE project_id=? AND metadata_json LIKE "
                       "'%\"gift_photo\": true%' ORDER BY created_at", (pid,)):
        m = json.loads(a["metadata_json"] or "{}")
        out.append({"id": a["id"], "name": a["name"], "face_box": m.get("face_box"),
                    "url": f"/api/assets/{a['id']}/download"})
    return out


def primary_photo(pid) -> str | None:
    ph = photos_of(pid)
    return next((p["id"] for p in ph if p["face_box"]), ph[0]["id"] if ph else None)


def add_photos(pid, name, files, boxes=None, rebind=True) -> list[str]:
    """1.50: piu foto della stessa persona (Stefano, 31 dic: "mi devi permettere di caricare piu foto e non solo una").
    Le foto restano sul PC, tra i file del progetto."""
    boxes = list(boxes or [])
    if len(photos_of(pid)) + len(files) > MAX_PHOTOS:
        raise InvalidInput(f"Al massimo {MAX_PHOTOS} foto per persona")
    ids = []
    for i, (fname, data, mime) in enumerate(files):
        if not (mime or "").startswith("image/"):
            raise InvalidInput("Le foto devono essere immagini (JPG o PNG)")
        meta = {"gift_photo": True, "person": name, "face_box": _box(boxes[i]) if i < len(boxes) else None}
        a = assets.ingest(pid, fname or "foto.jpg", data, mime, "user-provided", meta)
        if a["metadata_json"] and json.loads(a["metadata_json"]).get("face_box") != meta["face_box"] and meta["face_box"]:
            set_face_box(pid, a["id"], meta["face_box"])  # stessa foto caricata di nuovo: vale il riquadro nuovo
        ids.append(a["id"])
    if rebind:
        _rebind(pid, name)
    return ids


def age_of(pid) -> str:
    from . import visual_comics

    pers = personalization.get(pid)
    c = core.one("SELECT * FROM story_characters WHERE project_id=? AND role='protagonista' ORDER BY rowid LIMIT 1",
                 (pid,))
    a = visual_comics._age(c, pers) if c else None
    if a is None and pers:
        for t in json.loads(pers.get("traits_json") or "[]"):
            m = visual_comics.AGE_RE.search(str(t))
            if m:
                return m.group(1)
    return str(a) if a is not None else ""


def set_age(pid, age) -> dict:
    """1.51: l'eta della persona del regalo si puo scrivere anche dopo (pulsante FOTO): senza, il disegno non sa che
    Erik ha 9 anni e lo fa ragazzino."""
    from . import visual_comics

    age = str(age or "").strip()
    if age and not (age.isdigit() and 1 <= int(age) <= 99):
        raise InvalidInput("Eta: un numero di anni")
    pers = personalization.get(pid)
    if not pers:
        raise NotFound("Regalo non trovato")
    traits = [t for t in json.loads(pers.get("traits_json") or "[]") if not visual_comics.AGE_RE.search(str(t))]
    if age:
        traits.append(f"{age} anni")
    core.exec("UPDATE personalization_profiles SET traits_json=?,updated_at=? WHERE project_id=?",
              (json.dumps(traits, ensure_ascii=False), core.now(), pid))
    return {"age": age}


def set_face_box(pid, aid, box) -> dict:
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (aid, pid))
    if not a or '"gift_photo": true' not in (a["metadata_json"] or ""):
        raise NotFound("Foto non trovata")
    m = json.loads(a["metadata_json"])
    m["face_box"] = _box(box) if box else None
    core.exec("UPDATE assets SET metadata_json=? WHERE id=?", (json.dumps(m, ensure_ascii=False), aid))
    return {"id": aid, "face_box": m["face_box"]}


def remove_photo(pid, aid) -> dict:
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (aid, pid))
    if not a or '"gift_photo": true' not in (a["metadata_json"] or ""):
        raise NotFound("Foto non trovata")
    m = json.loads(a["metadata_json"])
    m["gift_photo"] = False
    m["removed_gift_photo"] = True
    core.exec("UPDATE assets SET metadata_json=? WHERE id=?", (json.dumps(m, ensure_ascii=False), aid))
    pers = personalization.get(pid)
    _rebind(pid, pers["display_name"] if pers else "")
    return {"ok": True}


def _rebind(pid, name):
    """Il riferimento del volto e la foto principale (la prima con il viso segnato), finche non c'e il ritratto."""
    pr = identity_control.bindings_for(pid, "ipadapter")
    main = primary_photo(pid)
    if not main:
        return
    cur = core.one("SELECT metadata_json FROM assets WHERE id=?", (pr["reference_asset_id"],)) if (
        pr and pr.get("reference_asset_id")) else None
    if cur and "character_sheet" in (cur["metadata_json"] or ""):
        return  # c'e gia il ritratto: si rifa con RIFAI
    if not pr or pr.get("reference_asset_id") != main:
        identity_control.save(pid, {"name": name or "Foto", "mode": "ipadapter", "reference_asset_id": main,
                                    "strength": 0.65})
        char = core.one("SELECT id FROM story_characters WHERE project_id=? AND name=?", (pid, name))
        if not core.one("SELECT id FROM visual_identities WHERE project_id=? LIMIT 1", (pid,)):
            personalization.visual_identity(pid, {"character_id": char["id"] if char else None, "name": name,
                                                  "reference_asset_ids": [main], "identity_prompt": "",
                                                  "approved": True})


def is_illustrated(pid) -> bool:
    return bool(personalization.get(pid))


def _values(base_w, base_h):
    if comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2:
        return {"width": 768, "height": 576, "steps": 18}, 3600
    return {"width": base_w, "height": base_h}, 1800 if comfy_runtime.level() == 1 else 900


def draw(pid, prompt: str, asset_name: str, meta: dict, size=(1152, 896)) -> dict:
    """Un'immagine con il workflow immagini del progetto (con la foto di riferimento se c'e), scendendo di livello
    se la GPU si blocca."""
    from . import comic_pro, visual_comics

    photo = comic_pro.gift_photo(pid)
    if photo:  # 1.47: anche nel libro illustrato il riferimento e il ritratto disegnato dalla foto, non la foto intera
        c = core.one("SELECT * FROM story_characters WHERE project_id=? AND role='protagonista' ORDER BY rowid LIMIT 1",
                     (pid,))
        if c:
            try:
                comic_pro.photo_sheet(pid, c, photo)
            except Exception:  # noqa: BLE001 - senza ritratto si disegna con la foto come prima
                pass
    last = None
    for _ in range(3):
        wf = workflow_library.default_for("comic_panel", pid)
        graph = json.loads(wf["workflow_json"])
        bindings = json.loads(wf["bindings_json"] or "{}")
        applied = visual_comics.apply_identity_controls(pid, graph, bindings)
        visual_comics._tame_identity(graph, 1)  # 1.47: il volto dal riferimento, la composizione dalla scena
        values, timeout = _values(*size)
        try:
            r = workflow_library.run(
                pid,
                {**wf, "workflow_json": json.dumps(graph)},
                {"prompt": prompt, "negative_prompt": NEGATIVE, **values},
                timeout=timeout,
                asset_name=asset_name,
                extra_meta={**meta, "identity_controls": applied},
            )
            return r["assets"][0]
        except Exception as e:  # noqa: BLE001
            msg = getattr(e, "message", str(e))
            last = e
            if comfy_runtime.is_gpu_crash(msg) and comfy_runtime.level() < 2 and comfy_runtime.degrade(msg)["ok"]:
                continue
            raise
    raise last  # type: ignore[misc]


def _look(pid) -> str:
    pr = personalization.get(pid)
    if not pr:
        return ""
    c = core.one("SELECT * FROM story_characters WHERE project_id=? AND name=?", (pid, pr["display_name"]))
    vi = json.loads((c or {}).get("visual_identity_json") or "{}")
    return vi.get("prompt") or ""


def illustrate_chapters(pid) -> dict:
    """Un'illustrazione per capitolo scritto (libro illustrato), con il protagonista somigliante alla foto."""
    p = core.require_project(pid)
    chs = [c for c in book.chapters(pid, with_text=True) if c["text"].strip() and not c.get("illustration_asset_id")]
    if not chs:
        return {"illustrated": 0}
    schema = {
        "type": "object",
        "properties": {
            "illustrations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"chapter": {"type": "integer"}, "prompt_en": {"type": "string"}},
                    "required": ["chapter", "prompt_en"],
                },
            }
        },
        "required": ["illustrations"],
    }
    listing = "\n".join(f"{c['number']}. {c['title']}: {c['summary'] or c['text'][:400]}" for c in chs)
    try:
        data = ai.structured(
            "Sei un art director di libri illustrati.",
            f"Libro: {p['title']}\nProtagonista: {_look(pid) or 'il protagonista'}\n\nCapitoli:\n{listing}\n\n"
            "Per ogni capitolo descrivi in inglese UNA scena da illustrare (chi, cosa fa, dove, luce, atmosfera), "
            "40-60 parole, senza testo nell'immagine. Il protagonista e una persona vera: ogni scena lo mostra in un "
            "momento diverso, con l'abito adatto alla scena (scrivilo), un'azione con tutto il corpo e un luogo "
            "diverso; alterna campo lungo, campo medio e primo piano. Mai una posa da fototessera.",
            schema,
            project_id=pid,
            temperature=0.6,
        )
        from . import english

        ill = [i for i in data.get("illustrations", []) if isinstance(i, dict) and i.get("prompt_en")]
        prompts = {int(i["chapter"]): t for i, t in zip(ill, english.ensure(pid, [i["prompt_en"] for i in ill]))}
    except Exception:  # noqa: BLE001 - senza il modello di testo si usa il titolo del capitolo
        prompts = {}
    look = _look(pid)
    done = 0
    for i, c in enumerate(chs):
        core.step(i, len(chs), f"illustrazione {i + 1} di {len(chs)}")
        scene = prompts.get(c["number"]) or f"scene from the chapter '{c['title']}'"
        prompt = ", ".join(x for x in [scene, look, p["style"], "high detail, beautiful composition"] if x)
        a = draw(pid, prompt, f"illustrazione_cap{c['number']:02d}", {"chapter_id": c["id"], "kind": "illustration"})
        n = core.one("SELECT content_json FROM narrative_nodes WHERE id=?", (c["id"],))
        content = {**json.loads(n["content_json"] or "{}"), "illustration_asset_id": a["id"]}
        core.exec(
            "UPDATE narrative_nodes SET content_json=?,updated_at=? WHERE id=?",
            (json.dumps(content, ensure_ascii=False), core.now(), c["id"]),
        )
        done += 1
    return {"illustrated": done}


def cover_art(pid) -> dict:
    p = core.require_project(pid)
    look = _look(pid)
    prompt = ", ".join(
        x for x in [f"book cover illustration for '{p['title']}'", look, p["style"], "hero portrait, magical, no text"]
        if x
    )
    return draw(pid, prompt, "copertina_arte", {"kind": "cover_art"}, size=(896, 1152))


def listing() -> list[dict]:
    """Regali gia creati (fumetti e libri con persona vera), i piu recenti prima."""
    rows = core.rows(
        "SELECT p.id,p.title,p.kind,p.created_at,pp.display_name FROM projects p JOIN personalization_profiles pp "
        "ON pp.project_id=p.id ORDER BY p.created_at DESC LIMIT 50"
    )
    from . import comic_pro

    for r in rows:
        r["photo"] = bool(comic_pro.gift_photo(r["id"])) or bool(
            core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE '%from_photo%' LIMIT 1", (r["id"],)))
        r["photos"] = len(photos_of(r["id"]))
        r["age"] = age_of(r["id"])
        r["panels"] = core.one(
            "SELECT COUNT(*) n FROM comic_panels x JOIN comic_pages g ON g.id=x.page_id WHERE g.project_id=?", (r["id"],)
        )["n"]
    return rows


def redo_comic(pid) -> dict:
    """1.47: rifa un fumetto regalo gia fatto con la regola nuova (ritratto dalla foto, storia con abiti, pose e luoghi
    diversi). Le vignette vecchie restano nell'archivio del progetto; testi e disegni si rifanno nella pipeline."""
    p = core.require_project(pid)
    if p["kind"] != "comic":
        raise InvalidInput("Si possono rifare solo i fumetti")  # 1.48: anche i fumetti che non sono regali
    for b in core.rows("SELECT id FROM comic_batch_runs WHERE project_id=? AND status IN ('queued','running','paused')",
                       (pid,)):
        comic_batch.cancel(b["id"])
    pages = [r["id"] for r in core.rows("SELECT id FROM comic_pages WHERE project_id=?", (pid,))]
    for g in pages:
        core.exec("UPDATE comic_panels SET status='stale',prompt='',caption='',dialogue_json='[]',updated_at=? "
                  "WHERE page_id=?", (core.now(), g))
        core.exec("DELETE FROM board_elements WHERE page_id=? AND element_type IN "
                  "('speech','thought','caption','narration','sfx')", (g,))
    from . import comic_pro, pipelines, writer

    core.exec("DELETE FROM story_facts WHERE project_id=? AND category=?", (pid, writer.OUTLINE_CAT))  # storia nuova
    comic_pro.reset_photo_sheet(pid)  # 1.49.1: anche il ritratto dalla foto, con il modello dei volti e l'eta
    run = pipelines.start(pid)["run_id"]
    core.audit(pid, "gift.redo_comic", {"pages": len(pages)})
    return {"project": core.project(pid), "pages": len(pages), "pipeline_run": run}
