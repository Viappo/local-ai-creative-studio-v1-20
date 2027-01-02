"""Fumetto di qualita professionale (1.41.0).

Il fumetto di Stefano (12 dic) aveva belle immagini ma non era un fumetto: nessun balloon, protagonista diverso in
ogni vignetta, colore e bianco e nero mescolati, la stessa griglia 2x2 su ogni tavola, nessuna copertina. Qui:

- stile bloccato per tutto il volume (colore pieno o bianco e nero, deciso una volta dallo stile del progetto);
- aspetto fisso dei personaggi principali (descrizione visiva in inglese scritta una volta e riusata in ogni vignetta);
- scheda del protagonista disegnata prima delle vignette e usata come riferimento IP-Adapter in tutte;
- regia di tavola: layout diversi tavola per tavola, vignette disegnate nella proporzione della loro cornice;
- lettering automatico (didascalie e balloon dalla sceneggiatura) prima di impaginare;
- copertina illustrata davanti al PDF e al CBZ.
"""

from __future__ import annotations

import json
import re

from . import ai, core, identity_control

MONO_WORDS = ("bianco e nero", "b/n", "bn ", "noir", "manga", "inchiostro", "black and white", "monocrom", "seinen")

# regia di tavola: la prima tavola si apre con una vignetta grande, poi layout che cambiano col ritmo
PAGE_PRESETS = ("hero_top", "conversation", "widescreen", "manga_5", "grid_2x2", "hero_bottom", "action_slant")


# 1.42: con "page art" il modello disegnava una pagina intera (due vignette nella stessa immagine, personaggio doppio)
PANEL_NEG = ("multiple panels, comic page layout, panel borders, gutter, split image, collage, grid, two images, "
             "duplicate character, same person twice")


def is_mono(p) -> bool:
    s = f" {p.get('style') or ''} {p.get('concept') or ''} ".lower()
    return any(w in s for w in MONO_WORDS)


PHOTO_WORDS = re.compile(
    r"\b(foto ?realistic[oaie]*|photo ?realistic|photorealism|realistic[oaie]*|realism|realismo|cinematic|cinematografic[oaie]*|"
    r"photograph(y|ic)?|fotografic[oaie]*|live action|hyper ?real\w*|iper ?realistic\w*|8k|uhd|dslr)\b",
    re.I,
)
PHOTO_NEG = ("photo, photograph, photorealistic, realistic skin texture, live action, dslr, bokeh, film grain, "
             "3d render, cgi, ")


def style_lock(p) -> tuple[str, str]:
    """(positivo, negativo) uguali per tutte le vignette e la copertina del volume."""
    genre = (p.get("style") or "").strip()
    if p.get("kind") == "film":  # film: fotografia cinematografica, mai fumetto o cartone
        return (f"cinematic film still, {genre}, photographic, anamorphic lens, natural motivated lighting, "
                "professional color grading, consistent look across shots",
                "cartoon, comic, illustration, drawing, anime, 3d render, text, watermark, storyboard, sketch")
    if p.get("kind") == "animation":  # animazione: look da lungometraggio animato, uguale in ogni inquadratura
        return (f"3D animated feature film still, {genre}, stylized expressive characters, soft global illumination, "
                "rich cinematic colors, consistent character design",
                "photo, live action, comic panel, speech bubble, text, sketch, storyboard, line art, watermark")
    # 1.45: sul PC di Stefano le vignette uscivano come fotografie: DreamShaper XL tende al fotorealismo e uno stile
    # di progetto come "realistico" o "cinematografico" lo spingeva ancora di piu. Nel fumetto quelle parole si tolgono
    # e il disegno e chiesto con peso maggiore, la fotografia esclusa nel negativo.
    genre = PHOTO_WORDS.sub("", genre).strip(" ,;")
    if is_mono(p):
        pos = (f"(black and white comic book art:1.3), {genre}, high contrast india ink, screentone shading, "
               "clean confident line art, single comic panel illustration, one continuous scene")
        neg = "color, colored, colour, sepia, " + PHOTO_NEG + PANEL_NEG
    else:
        pos = (f"(full color comic book illustration:1.3), {genre}, hand drawn, vibrant flat colors with cel shading, bold clean ink "
               "outlines, consistent art style, single comic panel illustration, one continuous scene, detailed background")
        neg = ("monochrome, grayscale, black and white, sketch, unfinished, uncolored, line art only, " + PHOTO_NEG
               + PANEL_NEG)
    return pos, neg


def plan_presets(page_count: int) -> list[str]:
    return [PAGE_PRESETS[i % len(PAGE_PRESETS)] for i in range(page_count)]


def _main_characters(pid, limit=4) -> list[dict]:
    rows = core.rows("SELECT * FROM story_characters WHERE project_id=? AND status='active' ORDER BY rowid", (pid,))
    prot = [c for c in rows if "protag" in (c["role"] or "").lower()]
    return (prot + [c for c in rows if c not in prot])[:limit]


def look(c) -> str:
    vi = json.loads(c.get("visual_identity_json") or "{}")
    return (vi.get("prompt") or vi.get("appearance") or "").strip()


def ensure_cast(pid) -> int:
    """Personaggi principali con aspetto fisso, se il progetto non ne ha ancora (il fumetto parte spesso dalla sola
    idea): servono prima della sceneggiatura, che li chiama per nome, e prima delle vignette, che li disegnano."""
    from . import story

    if core.one("SELECT id FROM story_characters WHERE project_id=? AND status='active' LIMIT 1", (pid,)):
        return 0
    p = core.require_project(pid)
    schema = {
        "type": "object",
        "properties": {
            "cast": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "role": {"type": "string"},
                                   "description": {"type": "string"}, "look_en": {"type": "string"}},
                    "required": ["name", "role", "description", "look_en"],
                },
            }
        },
        "required": ["cast"],
    }
    data = ai.structured(
        "Sei un autore e character designer di fumetti professionista.",
        f"FUMETTO: {p['title']}\nIDEA: {p['concept']}\nSTILE: {p['style']}\n\n"
        "Crea da 2 a 4 personaggi principali (il primo e il protagonista). Per ognuno: name, role (protagonista, "
        "antagonista, alleato...), description in italiano (chi e, cosa vuole), look_en = descrizione visiva FISSA "
        "in inglese, una riga: sesso, eta apparente, carnagione, capelli, occhi, corporatura, abito con i colori, "
        "un dettaglio riconoscibile."
        + " RISPETTA ALLA LETTERA quello che l'idea dice di ogni personaggio: sesso ('nato', 'lui', 'figlio' = maschio), razza ed eta; per le razze fantasy scrivi i tratti visibili (per esempio mezzo drow e mezzo elfo: pelle grigio cenere, capelli bianco argento, orecchie a punta). ",
        schema,
        project_id=pid,
    )
    n = 0
    for x in (data.get("cast") or [])[:4]:
        if (x.get("name") or "").strip():
            story.upsert_character(pid, {"name": x["name"].strip(), "role": x.get("role", ""),
                                         "description": x.get("description", ""),
                                         "visual_identity": {"prompt": (x.get("look_en") or "").strip()[:400]}})
            n += 1
    return n


def ensure_looks(pid) -> int:
    """Descrizione visiva fissa (in inglese) dei personaggi principali che non ce l'hanno ancora."""
    p = core.require_project(pid)
    def raw(c):  # 1.47: aspetto del regalo scritto in italiano nella pagina Regalo: va riscritto in inglese
        vi = json.loads(c.get("visual_identity_json") or "{}")
        return bool(vi.get("appearance")) and vi.get("appearance") == vi.get("prompt")

    todo = [c for c in _main_characters(pid) if not look(c) or raw(c)]
    if not todo:
        return 0
    schema = {
        "type": "object",
        "properties": {
            "looks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "look_en": {"type": "string"}},
                    "required": ["name", "look_en"],
                },
            }
        },
        "required": ["looks"],
    }
    from . import personalization

    pr = personalization.get(pid)
    real = (pr or {}).get("display_name") or ""
    photo = bool(real) and bool(gift_photo(pid))

    def note(c):  # 1.47: la persona vera di un regalo non ha una divisa, e se c'e la foto il viso viene da li
        if not real or c["name"].strip().lower() != real.strip().lower():
            return ""
        return (" [PERSONA VERA DEL REGALO: nel look_en NIENTE abiti, cambiano con la scena"
                + ("; c'e la sua foto: scrivi solo sesso, eta apparente e i tratti che la descrizione dice (tradotti), il viso lo prende il disegnatore dalla foto"
                   if photo else "") + "]")

    who = "\n".join(f"- {c['name']} ({c['role']}): {c['description']}{note(c)}" for c in todo)
    data = ai.structured(
        "Sei un character designer di fumetti professionista.",
        f"FUMETTO: {p['title']}\nIDEA: {p['concept']}\nSTILE: {p['style']}\nPERSONAGGI:\n{who}\n\n"
        "Per ogni personaggio scrivi look_en: descrizione visiva FISSA in inglese, una riga, che un disegnatore "
        "ripetera identica in ogni vignetta: sesso, eta apparente, carnagione, capelli (colore, taglio), occhi, "
        "corporatura, abito con i colori principali, un dettaglio riconoscibile. Niente azioni, niente sfondo."
        + " RISPETTA ALLA LETTERA quello che l'idea dice di ogni personaggio: sesso ('nato', 'lui', 'figlio' = maschio), razza ed eta; per le razze fantasy scrivi i tratti visibili (per esempio mezzo drow e mezzo elfo: pelle grigio cenere, capelli bianco argento, orecchie a punta). ",
        schema,
        project_id=pid,
    )
    n = 0
    by_name = {c["name"].lower(): c for c in todo}
    for x in data.get("looks") or []:
        c = by_name.get((x.get("name") or "").strip().lower())
        if c and (x.get("look_en") or "").strip():
            vi = json.loads(c.get("visual_identity_json") or "{}")
            vi["prompt"] = x["look_en"].strip()[:400]
            if note(c):  # persona vera: niente divisa (il modello a volte la scrive lo stesso)
                from . import gift_wardrobe

                vi["prompt"] = gift_wardrobe.strip_clothes(vi["prompt"]) or vi["prompt"]
            core.exec("UPDATE story_characters SET visual_identity_json=?,updated_at=? WHERE id=?",
                      (json.dumps(vi, ensure_ascii=False), core.now(), c["id"]))
            n += 1
    return n


def has_sheet(pid) -> bool:
    return bool(core.one("SELECT id FROM identity_presets WHERE project_id=? AND mode='ipadapter' AND enabled=1 "
                         "AND reference_asset_id IS NOT NULL LIMIT 1", (pid,)))


def sheet_asset(pid, character_id) -> str | None:
    r = core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE ? ORDER BY created_at DESC LIMIT 1",
                 (pid, f'%"character_sheet"%"character_id": "{character_id}"%'))
    return r["id"] if r else None


SECONDARY_SHEETS = 2  # 1.43: anche i comprimari principali hanno la loro scheda (volto fisso nella loro area)


def model_sheet(pid, timeout=1800) -> dict | None:
    """Schede dei personaggi: un ritratto pulito per il protagonista (riferimento IP-Adapter di tutte le vignette) e,
    dalla 1.43, per i due comprimari principali (riferimento nella loro area della vignetta)."""
    from . import workflow_library

    chars = _main_characters(pid, 1 + SECONDARY_SHEETS)
    if not chars:
        return None
    photo = gift_photo(pid)
    if photo and not sheet_asset(pid, chars[0]["id"]):
        # 1.47: regalo con la foto. Prima la foto intera era il riferimento di ogni vignetta e il modello la ricopiava
        # (stessa posa, stessi abiti, stesso sfondo: il regalo fumetto di Stefano del 28 dicembre). Ora dalla foto si
        # disegna una volta il ritratto del protagonista nello stile del fumetto, e le vignette prendono da li solo
        # il volto: pose, abiti e luoghi li decide la storia.
        return photo_sheet(pid, chars[0], photo, timeout)
    todo = [(i, c) for i, c in enumerate(chars) if not (has_sheet(pid) if i == 0 else sheet_asset(pid, c["id"]))]
    if not todo:
        return None
    p = core.require_project(pid)
    pos, neg = style_lock(p)
    # 1.43.1: basta una delle due varianti IP-Adapter (prima si guardava solo quella SDXL base: con il solo
    # DreamShaper XL Turbo installato la scheda veniva saltata e i volti restavano incoerenti)
    usable = False
    for name in (workflow_library.PRO_IDENTITY_WORKFLOW, workflow_library.IDENTITY_WORKFLOW):
        try:
            if not workflow_library.missing_models(workflow_library.get(name, pid)):
                usable = True
                break
        except Exception:  # noqa: BLE001
            continue
    if not usable:
        return {"skipped": "IP-Adapter non installato (profilo COMIC): personaggi solo dalla descrizione"}
    wf = workflow_library.plain_for("comic_panel", pid)  # txt2img: la scheda non ha riferimento
    out = None
    for i, c in todo:
        try:
            r = run_safe(
                pid,
                wf,
                lambda vals, c=c: {"width": 832, "height": 1216, **vals,
                                   "prompt": f"{pos}, character reference sheet, single character, {c['name']}, "
                                             f"{look(c) or c['description']}, full figure front view standing, neutral "
                                             "pose, calm expression, face clearly visible, plain light grey background, "
                                             "even studio lighting",
                                   "negative_prompt": f"{neg}, text, watermark, multiple people, crowd, cropped head, "
                                                      "busy background"},
                timeout=timeout,
                asset_name=f"scheda_{c['name']}",
                extra_meta={"kind": "character_sheet", "character_id": c["id"]},
            )
        except Exception:  # noqa: BLE001
            if i == 0:
                raise
            continue  # la scheda di un comprimario non deve fermare il fumetto
        a = r["assets"][0]
        if i == 0:
            identity_control.save(pid, {"name": f"Scheda di {c['name']}", "mode": "ipadapter",
                                        "reference_asset_id": a["id"], "strength": 0.6,
                                        "settings": {"character_id": c["id"]}})
            out = {"character": c["name"], "asset_id": a["id"]}
    return out or {"character": todo[0][1]["name"], "asset_id": None, "secondary": True}


def gift_photo(pid) -> dict | None:
    """Preset IP-Adapter in uso se il riferimento e la foto di un regalo (non ancora trasformata in scheda)."""
    pr = identity_control.bindings_for(pid, "ipadapter")
    if not pr or not pr.get("reference_asset_id"):
        return None
    a = core.one("SELECT license,metadata_json FROM assets WHERE id=?", (pr["reference_asset_id"],))
    if not a:
        return None
    meta = a["metadata_json"] or ""
    # 1.49: anche una foto caricata a mano come riferimento (non solo dalla pagina Regalo)
    photo = '"gift_photo": true' in meta or (a["license"] == "user-provided" and "character_sheet" not in meta
                                             and "from_photo" not in meta)
    return pr if photo else None


PHOTO_SHEET_WEIGHT = 0.6  # somiglianza dal viso della foto, ma disegnato: a 0,85 ricopiava la foto
PHOTO_SHEET_START = 0.35  # 1.51.1: CI 2 gen, a 0,3 il ritratto usciva ancora fotografico


def reset_photo_sheet(pid) -> bool:
    """1.49.1: RIFAI STORIA E VIGNETTE rifa anche il ritratto disegnato dalla foto. Prima restava quello vecchio (fatto
    senza il modello dei volti e senza l'eta): le vignette nuove prendevano il volto da li e somigliavano poco."""
    sheets = core.rows("SELECT id,metadata_json FROM assets WHERE project_id=? AND metadata_json LIKE "
                       "'%\"character_sheet\"%' AND metadata_json LIKE '%from_photo%'", (pid,))
    if not sheets:
        return False
    from . import gifts

    photo_id = gifts.primary_photo(pid) or json.loads(sheets[0]["metadata_json"]).get("from_photo")
    if not photo_id or not core.one("SELECT id FROM assets WHERE id=?", (photo_id,)):
        return False
    ids = [a["id"] for a in sheets]
    for a in sheets:  # il ritratto vecchio resta nell'archivio, ma non e piu la scheda
        meta = json.loads(a["metadata_json"])
        meta["kind"] = "character_sheet_old"
        core.exec("UPDATE assets SET metadata_json=? WHERE id=?", (json.dumps(meta, ensure_ascii=False), a["id"]))
    for pr in core.rows("SELECT id,reference_asset_id FROM identity_presets WHERE project_id=? AND mode='ipadapter' "
                        "AND enabled=1", (pid,)):
        if pr["reference_asset_id"] in ids:
            core.exec("UPDATE identity_presets SET enabled=0 WHERE id=?", (pr["id"],))
    cur = identity_control.bindings_for(pid, "ipadapter")
    if not cur or cur.get("reference_asset_id") != photo_id:
        identity_control.save(pid, {"name": "Foto del regalo", "mode": "ipadapter", "reference_asset_id": photo_id,
                                    "strength": PHOTO_SHEET_WEIGHT})
    for vi in core.rows("SELECT id,reference_asset_ids_json FROM visual_identities WHERE project_id=?", (pid,)):
        if any(i in (vi["reference_asset_ids_json"] or "") for i in ids):
            core.exec("UPDATE visual_identities SET reference_asset_ids_json=?,updated_at=? WHERE id=?",
                      (json.dumps([photo_id]), core.now(), vi["id"]))
    core.audit(pid, "comic.photo_sheet_reset", {"photo": photo_id})
    return True


def photo_sheet(pid, c, photo: dict, timeout=1800) -> dict:
    """Ritratto del protagonista di un regalo, disegnato dalla foto nello stile del volume (testa e spalle, sfondo
    neutro, espressione serena), che diventa il riferimento delle vignette al posto della foto."""
    from . import personalization, visual_comics, workflow_library

    p = core.require_project(pid)
    pos, neg = style_lock(p)
    wf = workflow_library.default_for("comic_panel", pid)  # con un riferimento: la variante IP-Adapter
    graph = json.loads(wf["workflow_json"])
    bindings = json.loads(wf["bindings_json"] or "{}")
    applied = visual_comics.apply_identity_controls(pid, graph, bindings)
    # Prova vera del 28 dic: con la foto intera a forza 0,85 il "ritratto" era la foto ricopiata (stesso divano, stessa
    # maglietta, fotografico). Ora al modello va solo il viso ritagliato dalla foto, con forza minore: il resto lo
    # disegna lo stile del volume.
    a = core.one("SELECT path FROM assets WHERE id=?", (photo["reference_asset_id"],))
    cfg = bindings.get("ipadapter") or {}
    if a and isinstance(cfg.get("image"), list):
        # 1.50: con piu foto, i volti segnati su ognuna (somiglianza da piu angoli e luci); se nessun volto e segnato,
        # la parte alta della foto principale come prima
        faces = visual_comics.photo_faces(pid) or [visual_comics.face_crop(core.resolve(a["path"]))]
        names = [visual_comics.upload_reference(f) for f in faces]
        visual_comics.set_path(graph, cfg["image"], names[0])
        if len(names) > 1:
            visual_comics.batch_reference(graph, str(cfg["image"][0]), names)
    for v in graph.values():
        if "IPAdapter" in v.get("class_type", "") and "weight" in v.get("inputs", {}):
            v["inputs"]["weight"] = PHOTO_SHEET_WEIGHT
            # seconda prova vera (29 dic): anche con il solo viso, se il riferimento agisce dal primo passo il ritratto
            # esce fotografico (lo stile della foto passa con il volto). Come nelle vignette, che escono disegnate, il
            # volto entra dopo che stile e composizione sono impostati
            v["inputs"]["start_at"] = PHOTO_SHEET_START
    wf = {**wf, "workflow_json": json.dumps(graph)}
    face = look(c) or c["description"]
    age = visual_comics._age(c, personalization.get(pid))
    if age is not None and age < 13:  # 1.49.1: Erik e un bambino, il ritratto lo faceva ragazzo
        face = f"({age} year old child:1.3), (young child:1.2), childlike chubby round face, {face}"
        neg = f"{neg}, adult, (teenager:1.3), adolescent, handsome young man, man, woman, mature face, beard, stubble"
    r = run_safe(
        pid,
        wf,
        lambda vals: {**vals, "width": 1024, "height": 1024,
                      "prompt": f"{pos}, (hand-drawn comic book illustration:1.4), (bold ink outlines, cel shading, flat colors:1.3), character portrait of {c['name']}, {face}, head and shoulders, looking at "
                                "the viewer, friendly calm expression, face clearly visible, plain light grey "
                                "background, even soft lighting, same face as the reference photo",
                      "negative_prompt": f"{neg}, (photo, photograph, photorealistic:1.4), (realistic skin, skin pores, 3d render:1.2), sofa, room interior, text, watermark, multiple people, cropped head, "
                                         "busy background, sunglasses, hat covering the face"},
        timeout=timeout,
        asset_name=f"scheda_{c['name']}",
        extra_meta={"kind": "character_sheet", "character_id": c["id"], "from_photo": photo["reference_asset_id"],
                    "identity_controls": applied},
    )
    a = r["assets"][0]
    identity_control.save(pid, {"name": f"Scheda di {c['name']} (dalla foto)", "mode": "ipadapter",
                                "reference_asset_id": a["id"], "strength": 0.5,  # volto, non la posa del ritratto
                                "settings": {"character_id": c["id"]}})
    for vi in core.rows("SELECT id,reference_asset_ids_json FROM visual_identities WHERE project_id=?", (pid,)):
        if photo["reference_asset_id"] in (vi["reference_asset_ids_json"] or ""):
            core.exec("UPDATE visual_identities SET reference_asset_ids_json=?,updated_at=? WHERE id=?",
                      (json.dumps([a["id"]]), core.now(), vi["id"]))
    core.audit(pid, "comic.photo_sheet", {"character": c["name"], "asset_id": a["id"]})
    return {"character": c["name"], "asset_id": a["id"], "from_photo": True}


def prepare(pid) -> dict:
    """Prima delle vignette: aspetto dei personaggi e scheda del protagonista. Se qualcosa manca si prosegue."""
    out, notes = {}, []
    try:  # 1.48: l'ingranditore delle vignette (18 MB) si scarica da solo: senza, le vignette sono troppo piccole per
        # la stampa e il controllo qualita fermava la consegna (Erik e Il Samurai Calciatore, 29 dic)
        from . import model_manager

        from . import visual_comics

        model_manager.ensure(["realesrgan-anime"] + (["ipadapter-plus-face-sdxl"] if visual_comics.real_person(pid)
                                                     else []), timeout_s=1800)
    except Exception:  # noqa: BLE001
        pass
    try:
        out["cast"] = ensure_cast(pid)
        out["looks"] = ensure_looks(pid)
    except Exception as e:  # noqa: BLE001
        notes.append(f"aspetto personaggi: {getattr(e, 'message', str(e))[:120]}")
    try:
        s = model_sheet(pid)
        if s:
            out["sheet"] = s
            if s.get("skipped"):
                notes.append(s["skipped"])
    except Exception as e:  # noqa: BLE001
        notes.append(f"scheda personaggio non disegnata: {getattr(e, 'message', str(e))[:160]}")
    if notes:
        out["note"] = "; ".join(notes)
    return out


def run_safe(pid, wf, build, **kw) -> dict:
    """workflow_library.run con lo stesso ripiego delle vignette: se la GPU si blocca (RX 6600, hipErrorLaunchFailure)
    ComfyUI riparte in modalita piu sicura e si riprova; build(values, timeout) da i valori per la modalita attuale."""
    from . import comfy_runtime, comic_batch, workflow_library

    timeout = kw.pop("timeout", 1800)
    for _ in range(3):
        vals, tmo = comic_batch.panel_values(timeout)
        try:
            return workflow_library.run(pid, wf, build(fit_values(wf, vals)), timeout=tmo, **kw)
        except Exception as e:  # noqa: BLE001
            err = getattr(e, "message", None) or str(e)
            if not (comfy_runtime.is_gpu_crash(err) and comfy_runtime.level() < 2 and comfy_runtime.can_restart()):
                raise
            comfy_runtime.degrade(err)
            comfy_runtime.ensure_running()
    raise RuntimeError("ComfyUI si e bloccato anche in modalita sicura")


def fit_values(wf: dict, values: dict) -> dict:
    """I modelli Turbo lavorano a 8 passi anche sulla CPU: i passi ridotti per SDXL base non servono."""
    from . import workflow_library

    if workflow_library.is_turbo(wf):
        return {k: v for k, v in values.items() if k not in ("steps", "cfg")}
    return values


# --------------------------------------------------------------------------- proporzioni della vignetta
def panel_aspect(pid, panel_id) -> float | None:
    """Larghezza/altezza della cornice della vignetta sulla tavola (in millimetri)."""
    from . import comic_layout

    row = core.one("SELECT p.panel_no,g.* FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE p.id=?",
                   (panel_id,))
    if not row:
        return None
    lay = comic_layout.page_layout(pid, row)
    i = row["panel_no"] - 1
    if i >= len(lay.get("panels") or []):
        return None
    W, H = comic_layout.page_size(pid)
    xs = [x for x, _ in lay["panels"][i]["poly"]]
    ys = [y for _, y in lay["panels"][i]["poly"]]
    w, h = (max(xs) - min(xs)) * W, (max(ys) - min(ys)) * H
    return w / h if h > 0 else None


# misure SDXL (multipli di 64, circa un megapixel): la vignetta si disegna gia nella forma della sua cornice
_BUCKETS = [(640, 1536), (768, 1344), (832, 1216), (896, 1152), (1024, 1024), (1152, 896), (1216, 832),
            (1344, 768), (1536, 640)]


def size_for(aspect: float | None, base: dict) -> dict:
    if not aspect:
        return base
    w, h = min(_BUCKETS, key=lambda b: abs(b[0] / b[1] - aspect))
    if base.get("width") and base.get("height"):  # CPU: stessa area ridotta delle impostazioni hardware
        k = ((base["width"] * base["height"]) / (w * h)) ** 0.5
        w, h = max(384, int(w * k) // 64 * 64), max(384, int(h * k) // 64 * 64)
    return {**base, "width": w, "height": h}


# --------------------------------------------------------------------------- lettering e copertina
LETTER_TYPES = ("speech", "thought", "caption", "narration")


def letter_all(pid) -> int:
    """Didascalie e balloon dalla sceneggiatura sulle tavole che non ne hanno ancora (quelli fatti a mano restano)."""
    from . import lettering

    n = 0
    for pg in core.rows("SELECT id FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,)):
        has = core.one("SELECT id FROM board_elements WHERE page_id=? AND element_type IN (?,?,?,?) LIMIT 1",
                       (pg["id"], *LETTER_TYPES))
        if not has:
            n += lettering.auto_letter(pid, pg["id"], replace=False)["created"]
    return n


def ensure_cover(pid) -> dict | None:
    """Copertina davanti al PDF e al CBZ: illustrazione dedicata se ComfyUI c'e, altrimenti la vignetta migliore."""
    from . import comic_export, comfy_runtime, workflow_library

    if core.one("SELECT id FROM covers WHERE project_id=? LIMIT 1", (pid,)):
        return None
    art = None
    try:
        a = core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE '%comic_cover_art%' LIMIT 1",
                     (pid,))
        if a:
            art = a["id"]
        elif comfy_runtime.ensure_running():
            p = core.require_project(pid)
            pos, neg = style_lock(p)
            prot = _main_characters(pid, 1)
            who = f"{prot[0]['name']}, {look(prot[0])}, " if prot else ""
            wf = workflow_library.default_for("comic_panel", pid)
            from . import visual_comics

            # 1.47: anche la copertina prende il volto dalla scheda (prima il workflow IP-Adapter partiva senza il
            # riferimento del progetto)
            graph = json.loads(wf["workflow_json"])
            visual_comics.apply_identity_controls(pid, graph, json.loads(wf["bindings_json"] or "{}"))
            visual_comics._tame_identity(graph, 1)
            wf = {**wf, "workflow_json": json.dumps(graph)}
            r = run_safe(
                pid, wf,
                lambda vals: {"width": 832, "height": 1216, **vals,
                              "prompt": f"{pos}, comic book cover art, heroic dynamic pose, {who}{p['concept']}, "
                                        "dramatic lighting, strong composition with empty space at the top for the title",
                              "negative_prompt": f"{neg}, text, letters, title, logo, watermark, signature, frame, border"},
                asset_name="copertina_fumetto", extra_meta={"kind": "comic_cover_art"},
            )
            art = r["assets"][0]["id"]
    except Exception:  # noqa: BLE001 - senza illustrazione dedicata si usa la prima vignetta
        art = None
    return comic_export.make_cover(pid, "ebook", art)
