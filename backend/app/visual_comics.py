"""Generazione delle vignette tramite ComfyUI (Provider Layer + libreria workflow)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import assets, core, dependencies, personalization, providers, settings, story, workflow_library
from .errors import InvalidInput, NotFound
from .providers import set_path  # noqa: F401  (compatibilita API v1.20)

NEGATIVE = "text, watermark, logo, signature, low quality, blurry, duplicate person, inconsistent face, malformed hands, extra fingers"


def save_workflow(pid, name, kind, workflow, bindings):
    if not isinstance(workflow, dict) or not workflow:
        raise InvalidInput("Il workflow deve essere un oggetto JSON in formato API di ComfyUI")
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO visual_workflows VALUES(?,?,?,?,?,?,?,?,?)",
        (i, pid, name, kind, json.dumps(workflow), json.dumps(bindings), 1, t, t),
    )
    return core.one("SELECT * FROM visual_workflows WHERE id=?", (i,))


def workflows(pid):
    return core.rows(
        "SELECT id,project_id,name,kind,enabled,bindings_json,created_at FROM visual_workflows "
        "WHERE project_id IS NULL OR project_id=? ORDER BY project_id IS NULL, created_at DESC",
        (pid,),
    )


def _mentioned(text, characters):
    t = (text or "").lower()
    hit = [c for c in characters if c["name"].lower() in t]
    return hit or characters[:1]


def build_prompt(pid, panel, staging=None):
    p = core.project(pid)
    s = story.get(pid)
    pers = personalization.get(pid)
    context = " ".join([panel.get("prompt") or "", panel.get("caption") or "", panel.get("dialogue_json") or ""])
    chars = _mentioned(context, s["characters"])
    from . import comic_pro, comic_staging

    style_pos, style_neg = comic_pro.style_lock(p)
    from . import comic_pro as _cp

    # 1.45: "cinematic composition" spingeva verso la fotografia; anche dal prompt della vignetta si tolgono le parole
    # da foto (lo stile resta quello del volume)
    bits = [style_pos, _cp.PHOTO_WORDS.sub("", panel["prompt"] or ""), "dynamic comic book composition"]
    on = [x for x in (staging or []) if x["position"] in comic_staging.POSITIONS]
    if len(on) > 1:  # chi sta dove: ogni personaggio ha anche la sua area nel disegno (comic_staging.regionalize)
        bits.append(", ".join(f"{x['name']} on the {x['position']} of the frame" for x in on))
    if json.loads(panel.get("dialogue_json") or "[]"):  # spazio libero per i balloon, chi parla si vede in volto
        bits.append("characters in the lower part of the frame with empty headroom above them, speaking characters face "
                    "visible")
    if pers:
        bits.append(f"protagonist {pers['display_name']}")
    regional = {x["name"].lower() for x in on} if len(on) > 1 else set()
    for c in chars:
        if c["name"].lower() in regional:
            continue  # l'aspetto e gia nella sua area: nel prompt globale mescolerebbe i volti
        vi = json.loads(c.get("visual_identity_json") or "{}")
        look = vi.get("prompt") or vi.get("appearance") or c["description"]
        bits.append(f"{c['name']}: {look}")
    for vi in core.rows("SELECT identity_prompt FROM visual_identities WHERE project_id=? AND approved=1", (pid,)):
        if vi["identity_prompt"]:
            bits.append(vi["identity_prompt"])
    # 1.46: il sesso dei personaggi va tenuto fermo. Sul PC di Stefano Enialys (uomo, mezzo drow e mezzo elfo) e uscito
    # donna in una vignetta e con un viso ambiguo in un'altra: nei prompt c'era solo "he/his", che il modello segue poco.
    looks_txt = " ".join(
        (json.loads(c.get("visual_identity_json") or "{}").get("prompt") or c.get("description") or "") for c in chars
    ).lower()
    male = bool(re.search(r"\b(man|male|boy|uomo|ragazzo|maschio)\b", looks_txt))
    female = bool(re.search(r"\b(woman|female|girl|donna|ragazza|femmina)\b", looks_txt))
    sex_neg = ""
    if chars and male and not female:
        bits.insert(1, "male character" if len(chars) == 1 else "male characters")
        sex_neg = "woman, female, feminine face, breasts"
    elif chars and female and not male:
        bits.insert(1, "female character" if len(chars) == 1 else "female characters")
        sex_neg = "man, male, beard, masculine face"
    # 1.47: quante persone si vedono. Con IP-Adapter vero (CI 26 dic) a volte compariva un personaggio in piu: il numero
    # della regia va detto anche al modello, salvo scene di folla scritte nella vignetta
    count_neg = ""
    crowd = re.search(r"\b(crowd|people|villagers|soldiers|army|audience|group|family|friends|folla|gente)\b",
                      (panel.get("prompt") or "").lower())
    if on and not crowd and len(on) <= 3:
        bits.insert(1, {1: "solo, one person", 2: "two people", 3: "three people"}[len(on)])
        count_neg = {1: "two people, extra person, duplicate character, twins",
                     2: "three people, extra person, duplicate character",
                     3: "four people, extra person, duplicate character"}[len(on)]
    # 1.49: l'eta. Erik (fumetto del 30 dic) e un bambino di circa 9 anni, ma nelle vignette usciva ragazzo o adulto:
    # come per il sesso, l'eta scritta nell'aspetto o nella descrizione va detta al modello e bloccata nel negativo
    age_neg = ""
    ages = {c["name"]: _age(c, pers) for c in chars}
    known = [a for a in ages.values() if a is not None]
    if chars and len(known) == len(chars) and max(known) < 13:  # in scena solo bambini
        kid = "girl" if female and not male else "boy" if male and not female else "child"
        many = len(chars) > 1
        # 1.51: peso in piu sull'eta; senza, DreamShaper disegnava Erik (9 anni) da ragazzino di 14 (1 gen)
        bits.insert(1, (f"{'children' if many else kid}, ({min(known)} year old {kid}{'s' if many else ''}:1.3), "
                        "(young child:1.2), small kid, childlike chubby round face, short child body proportions"))
        age_neg = ("adult, (teenager:1.3), adolescent, 14 years old, 16 years old, handsome young man, man, woman, "
                   "mature face, beard, stubble, muscular, tall, shirtless")
    elif chars and len(known) == len(chars) and min(known) >= 13 and max(known) < 18:
        bits.insert(1, "teenager")
        age_neg = "adult, mature face, beard, elderly, small child"
    else:  # bambini insieme ad adulti: l'eta di ognuno nel testo, senza negativo comune
        for n, a in ages.items():
            if a is not None and a < 13:
                bits.append(f"{n} is a small {a} year old child")
    negs = [NEGATIVE, style_neg, sex_neg, count_neg, age_neg] + [
        v["negative_prompt"]
        for v in core.rows("SELECT negative_prompt FROM visual_identities WHERE project_id=? AND approved=1", (pid,))
        if v["negative_prompt"]
    ]
    return ", ".join(x for x in bits if x), ", ".join(x for x in negs if x), chars


AGE_RE = re.compile(r"\b(\d{1,2})\s*(?:-\s*)?(?:anni|anno|years?[\s-]*old|year[\s-]*old|yo)\b", re.I)


def _age(c, pers) -> int | None:
    """Eta di un personaggio se scritta: "9 anni", "9 year old", "9-year-old" (aspetto, descrizione o, per il
    protagonista di un regalo, i tratti della pagina Regalo)."""
    vi = json.loads(c.get("visual_identity_json") or "{}")
    texts = [vi.get("prompt") or "", vi.get("appearance") or "", c.get("description") or ""]
    if pers and comic_staging_same(c["name"], pers["display_name"]):
        texts += json.loads(pers.get("traits_json") or "[]")
        p = core.one("SELECT concept FROM projects WHERE id=?", (pers["project_id"],)) if pers.get("project_id") else None
        texts.append((p or {}).get("concept") or "")  # "Storia personalizzata con protagonista Erik, 9 anni"
    for t in texts:
        m = AGE_RE.search(str(t))
        if m and 1 <= int(m.group(1)) <= 99:
            return int(m.group(1))
    return None


def comic_staging_same(a, b) -> bool:
    from . import comic_staging

    return comic_staging._same(a, b)


def upload_reference(path):
    return providers.comfyui().upload_image(path)


def generate_panel(pid, panel_id, workflow_id=None, timeout=900, values=None):
    panel = core.one(
        "SELECT p.*,g.project_id,g.id page_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id "
        "WHERE p.id=? AND g.project_id=?",
        (panel_id, pid),
    )
    if not panel:
        raise NotFound("Vignetta non trovata")
    from . import comic_batch

    wf = comic_batch.panel_workflow(pid, workflow_id)  # mai un workflow video/musica per una vignetta
    if values is None:
        values, timeout = comic_batch.panel_values(timeout)
    from . import comic_pro

    values = comic_pro.fit_values(wf, comic_pro.size_for(comic_pro.panel_aspect(pid, panel_id), values))
    from . import comic_staging

    staging = comic_staging.for_panel(pid, panel)
    prompt, negative, chars = build_prompt(pid, panel, staging)
    bindings = json.loads(wf["bindings_json"] or "{}")
    graph = json.loads(wf["workflow_json"])
    applied = apply_identity_controls(pid, graph, bindings)
    width = int(values.get("width") or bindings.get("width_value") or 896)
    height = int(values.get("height") or bindings.get("height_value") or 1152)
    looks = {c["name"]: comic_pro.look(c) or c["description"] for c in story.get(pid)["characters"]}
    looks = {x["name"]: next((v for k, v in looks.items() if comic_staging._same(k, x["name"])), "") for x in staging}
    graph = comic_staging.regionalize(graph, staging, looks, panel["prompt"], comic_pro.style_lock(core.project(pid))[0],
                                      width, height, _reference_name(pid),
                                      headroom=bool(json.loads(panel.get("dialogue_json") or "[]")),
                                      extra_refs=_secondary_refs(pid, staging))
    _tame_identity(graph, len([x for x in staging if x["position"] in comic_staging.POSITIONS]),
                   real="ipadapter" in applied and real_person(pid))
    graph = comic_staging.with_upscale(graph)
    if "reference_image" in bindings:
        vi = core.one(
            "SELECT * FROM visual_identities WHERE project_id=? AND approved=1 ORDER BY created_at DESC LIMIT 1", (pid,)
        )
        ids = json.loads(vi["reference_asset_ids_json"]) if vi else []
        if ids:
            a = core.one("SELECT * FROM assets WHERE id=?", (ids[0],))
            if a:
                set_path(graph, bindings["reference_image"], upload_reference(core.resolve(a["path"])))
    wf = {**wf, "workflow_json": json.dumps(graph)}
    gid = core.uid()
    core.exec(
        "INSERT INTO visual_generations VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            gid,
            pid,
            panel["page_id"],
            panel_id,
            wf["id"],
            "running",
            prompt,
            negative,
            None,
            None,
            None,
            None,
            core.now(),
            None,
        ),
    )
    try:
        for attempt in range(2):
            r = workflow_library.run(
                pid,
                wf,
                {**values, "prompt": prompt, "negative_prompt": negative, **({"seed": None} if attempt else {})},
                timeout=timeout,
                asset_name=f"vignetta_p{panel['page_id'][:4]}_{panel['panel_no']}",
                extra_meta={"panel_id": panel_id, "identity_controls": applied, "attempt": attempt + 1},
            )
            # 1.43: se il modello ha disegnato due vignette in una, si rifa una volta con un altro seme
            try:
                split = comic_staging.looks_split(core.resolve(r["assets"][0]["path"]))
            except Exception:  # noqa: BLE001 - il controllo non deve mai fermare la vignetta
                split = False
            if not split:
                break
            negative = negative + ", split panel, two panels, multiple panels, panel border, gutter, comic page layout"
    except Exception as e:
        core.exec(
            "UPDATE visual_generations SET status='failed',error=?,finished_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), gid),
        )
        raise
    a = r["assets"][0]
    try:  # 1.43: volti dei personaggi ridisegnati piu grandi e rimessi al loro posto
        from . import comic_faces

        a = comic_faces.refine(pid, panel, a, staging, looks, timeout) or a
    except Exception:  # noqa: BLE001 - senza ritocco resta la vignetta com'e
        pass
    core.exec(
        "UPDATE comic_panels SET asset_id=?,status='generated',updated_at=? WHERE id=?", (a["id"], core.now(), panel_id)
    )
    core.exec(
        "UPDATE visual_generations SET status='completed',seed=?,comfy_prompt_id=?,output_asset_id=?,finished_at=? WHERE id=?",
        (r["seed"], r["prompt_id"], a["id"], core.now(), gid),
    )
    dependencies.clear_target(pid, "comic_panel", panel_id)
    for c in chars:
        dependencies.link(pid, "character", c["id"], "comic_panel", panel_id, aspect="visual")
    dependencies.refreshed(pid, "comic_panel", panel_id)
    return {"generation_id": gid, "asset": a, "prompt_id": r["prompt_id"], "seed": r["seed"]}


IDENTITY_START = 0.3  # il riferimento entra dopo i primi passi: la composizione la decide la scena, non la scheda
IDENTITY_WEIGHT_MULTI = 0.5


REAL_FACE_WEIGHT = 0.8  # 1.52: volto vero, solo nella zona della testa (attn_mask): piu forza e da prima
REAL_FACE_START = 0.15


def _tame_identity(graph: dict, characters: int, real: bool = False) -> None:
    """1.43.1: con IP-Adapter vero (CI 26 dic) la scheda a figura intera imponeva la sua composizione: un personaggio
    gigante in mezzo alla vignetta e lo sfondo sparito. Il riferimento ora agisce solo dopo che la scena e impostata
    e, con piu personaggi, con meno forza."""
    for v in graph.values():
        if "IPAdapter" in v.get("class_type", "") and "weight" in v.get("inputs", {}):
            if real and characters == 1 and v["inputs"].get("attn_mask"):
                # la maschera tiene il volto sulla testa: la composizione non si rovina anche se entra prima
                v["inputs"]["start_at"] = REAL_FACE_START
                v["inputs"]["weight"] = max(float(v["inputs"]["weight"]), REAL_FACE_WEIGHT)
                continue
            v["inputs"]["start_at"] = max(float(v["inputs"].get("start_at") or 0), IDENTITY_START)
            if characters > 1:
                v["inputs"]["weight"] = min(float(v["inputs"]["weight"]), IDENTITY_WEIGHT_MULTI)


def face_crop(path) -> Path:
    """Parte alta della scheda (testa e spalle) come riferimento: si passa il volto, non la posa a figura intera."""
    import tempfile

    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        side = min(w, h, int(w * 0.8))
        x0 = (w - side) // 2
        crop = im.crop((x0, 0, x0 + side, side))
    out = Path(tempfile.mkdtemp()) / f"volto_{Path(path).stem}.png"
    crop.save(out)
    return out


def _secondary_refs(pid, staging) -> dict:
    """Schede dei comprimari in scena, caricate su ComfyUI: {nome: file}."""
    from . import comic_pro, comic_staging

    out = {}
    names = [x["name"] for x in staging if x["position"] in comic_staging.POSITIONS]
    if len(names) < 2:
        return out
    for c in core.rows("SELECT id,name FROM story_characters WHERE project_id=?", (pid,)):
        if not any(comic_staging._same(c["name"], n) for n in names):
            continue
        aid = comic_pro.sheet_asset(pid, c["id"])
        a = core.one("SELECT path FROM assets WHERE id=?", (aid,)) if aid else None
        if a:
            try:
                out[c["name"]] = upload_reference(face_crop(core.resolve(a["path"])))
            except Exception:  # noqa: BLE001 - senza scheda il comprimario resta dalla descrizione
                pass
    return out


def _reference_name(pid) -> str | None:
    """Personaggio della scheda IP-Adapter (comic_pro.model_sheet): il riferimento vale solo dove c'e lui."""
    r = core.one("SELECT settings_json FROM identity_presets WHERE project_id=? AND mode='ipadapter' AND enabled=1 "
                 "AND reference_asset_id IS NOT NULL ORDER BY rowid DESC LIMIT 1", (pid,))
    cid = json.loads(r["settings_json"] or "{}").get("character_id") if r else None
    c = core.one("SELECT name FROM story_characters WHERE id=?", (cid,)) if cid else None
    return c["name"] if c else None


def generate_page(pid, page_id, workflow_id=None):
    out = []
    for p in core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,)):
        try:
            out.append(generate_panel(pid, p["id"], workflow_id))
        except Exception as e:  # noqa: BLE001 - il risultato per vignetta riporta l'errore
            out.append({"panel_id": p["id"], "error": getattr(e, "message", str(e))})
    return out


def apply_identity_controls(pid, graph, bindings):
    from . import identity_control

    applied = []
    for mode in ("ipadapter", "controlnet", "faceid"):
        preset = identity_control.bindings_for(pid, mode)
        cfg = bindings.get(mode)
        if not preset or not isinstance(cfg, dict):
            continue
        if preset.get("reference_asset_id") and isinstance(cfg.get("image"), list):
            a = core.one("SELECT * FROM assets WHERE id=?", (preset["reference_asset_id"],))
            if a:
                ref = core.resolve(a["path"])
                meta = a.get("metadata_json") or ""
                if "character_sheet" in meta:
                    ref = face_crop(ref)  # scheda del personaggio: solo il volto (le foto dei regali restano intere)
                names = [upload_reference(ref)]
                if mode == "ipadapter":
                    # 1.50: i volti segnati sulle foto (piu foto per la stessa persona). Con la foto come riferimento
                    # vanno i soli volti; con il ritratto disegnato dalla foto, ritratto + fino a 3 volti veri
                    faces = [upload_reference(f) for f in photo_faces(pid)]
                    if faces and ('"gift_photo": true' in meta or "from_photo" in meta):
                        # 1.52: con i volti segnati le vignette prendono SOLO i volti veri. Il ritratto disegnato dalla
                        # foto e un volto inventato dal modello: mediato con i volti veri li annacquava (Stefano, 2 gen:
                        # "non assomiglia per nulla ad Erik")
                        names = faces
                set_path(graph, cfg["image"], names[0])
                if len(names) > 1:
                    batch_reference(graph, str(cfg["image"][0]), names)
        if isinstance(cfg.get("strength"), list):
            set_path(graph, cfg["strength"], preset["strength"])
        settings_ = json.loads(preset["settings_json"])
        for key, path in cfg.get("settings", {}).items():
            if key in settings_:
                set_path(graph, path, settings_[key])
        applied.append(mode)
    if "ipadapter" in applied and real_person(pid):
        use_face_model(graph)
    return applied


def photo_faces(pid, limit: int = 6) -> list[Path]:
    """Volti ritagliati dalle foto del regalo in cui l'utente ha segnato il viso (face_box), quadrati e con un po' di
    margine: testa intera, capelli compresi."""
    import tempfile

    from PIL import Image, ImageOps

    out = []
    for a in core.rows("SELECT * FROM assets WHERE project_id=? AND metadata_json LIKE '%\"gift_photo\": true%' "
                       "ORDER BY created_at", (pid,)):
        box = json.loads(a["metadata_json"] or "{}").get("face_box")
        if not box or len(box) != 4:
            continue
        try:
            with Image.open(core.resolve(a["path"])) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
        except Exception:  # noqa: BLE001
            continue
        w, h = im.size
        x0, y0, x1, y1 = box[0] * w, box[1] * h, box[2] * w, box[3] * h
        side = max(x1 - x0, y1 - y0) * 1.35
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        crop = im.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)))
        crop = crop.resize((512, 512), Image.LANCZOS)
        f = Path(tempfile.mkdtemp()) / f"volto_{a['id'][:8]}.png"
        crop.save(f)
        out.append(f)
        if len(out) >= limit:
            break
    return out


def batch_reference(graph: dict, load_id: str, names: list[str]) -> None:
    """Piu immagini di riferimento per lo stesso IP-Adapter: LoadImage + ImageBatch in catena, embedding mediati."""
    last = [load_id, 0]
    for i, n in enumerate(names[1:]):
        li, bi = f"9{i}1", f"9{i}2"
        graph[li] = {"class_type": "LoadImage", "inputs": {"image": n}}
        graph[bi] = {"class_type": "ImageBatch", "inputs": {"image1": last, "image2": [li, 0]}}
        last = [bi, 0]
    for v in graph.values():
        if "IPAdapter" in v.get("class_type", "") and v.get("inputs", {}).get("image") == [load_id, 0]:
            v["inputs"]["image"] = last
            if "combine_embeds" in v["inputs"]:
                v["inputs"]["combine_embeds"] = "average"


FACE_MODEL = "ip-adapter-plus-face_sdxl_vit-h.safetensors"
FACE_WEIGHT = 0.65


def real_person(pid) -> bool:
    """Il progetto parte dalla foto di una persona vera (regalo o ritratto disegnato da una foto)."""
    if core.one("SELECT id FROM assets WHERE project_id=? AND (metadata_json LIKE '%\"gift_photo\": true%' "
                "OR metadata_json LIKE '%from_photo%') LIMIT 1", (pid,)):
        return True
    from . import identity_control

    pr = identity_control.bindings_for(pid, "ipadapter")  # foto caricata a mano come riferimento del volto
    ref = core.one("SELECT license,metadata_json FROM assets WHERE id=?", (pr["reference_asset_id"],)) if (
        pr and pr.get("reference_asset_id")) else None
    return bool(ref and ref["license"] == "user-provided" and "character_sheet" not in (ref["metadata_json"] or ""))


def use_face_model(graph: dict) -> bool:
    """1.49: con la foto di una persona vera si usa IP-Adapter Plus Face, addestrato sui soli volti: somiglia di piu
    e non porta con se posa, vestiti e luce della foto (fumetto di Erik: "somiglia poco alla foto")."""
    if not (settings.path("models") / "comfyui" / "ipadapter" / FACE_MODEL).exists():
        return False
    apply_nodes = [v for v in graph.values() if "IPAdapter" in v.get("class_type", "") and "weight" in v.get("inputs", {})]
    for v in graph.values():
        if v.get("class_type") == "IPAdapterModelLoader":
            v["inputs"]["ipadapter_file"] = FACE_MODEL
    if len(apply_nodes) == 1:  # con piu riferimenti il peso resta basso (personaggi in piu, 1.43.1)
        apply_nodes[0]["inputs"]["weight"] = max(float(apply_nodes[0]["inputs"]["weight"]), FACE_WEIGHT)
    return True


__all__ = [
    "save_workflow",
    "workflows",
    "build_prompt",
    "generate_panel",
    "generate_page",
    "apply_identity_controls",
    "upload_reference",
    "assets",
]
