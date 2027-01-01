"""Regia dei personaggi nella vignetta (1.42.0).

Stefano (20 dic): "se a parlare sono i personaggi, le vignette devono puntare a loro e non a caso". Prima la coda del
balloon andava verso il centro della vignetta, ovunque fosse il personaggio. Ora:

- la sceneggiatura dice chi e in scena e dove (sinistra, centro, destra) e chi parla fuori campo;
- chi parla per primo sta dal lato da cui si comincia a leggere (a sinistra, a destra nei manga), come nei fumetti
  professionali: i balloon si leggono nell'ordine giusto e le code non si incrociano;
- il disegno mette davvero ogni personaggio nel suo posto (ComfyUI: condizionamento per area, nodi standard), e il
  riferimento IP-Adapter del protagonista vale solo nella sua area, cosi gli altri non prendono la sua faccia;
- il lettering mette ogni balloon sopra chi parla e la coda punta alla sua testa, fermandosi prima del viso;
- l'immagine finita passa da un ingranditore (Real-ESRGAN anime, se installato) per una stampa nitida.
"""

from __future__ import annotations

import json

from . import core, settings

POSITIONS = ("left", "center", "right")
OFF = "off"  # fuori campo: la coda va verso il bordo della vignetta

# fascia orizzontale (x, larghezza) in cui il personaggio viene disegnato, per numero di personaggi in scena
_SLOTS = {
    1: {"left": (0.0, 0.62), "center": (0.2, 0.6), "right": (0.38, 0.62)},
    2: {"left": (0.0, 0.52), "center": (0.24, 0.52), "right": (0.48, 0.52)},
    3: {"left": (0.0, 0.4), "center": (0.3, 0.4), "right": (0.6, 0.4)},
}

# dove sta la testa (centro, in frazioni della vignetta) e quanto e grande, per tipo di inquadratura
_HEAD = {
    "extreme": (0.5, 0.3),
    "close": (0.42, 0.2),
    "medium": (0.3, 0.09),
    "full": (0.27, 0.055),
    "wide": (0.42, 0.035),
}

# con i dialoghi i personaggi si disegnano piu in basso: la fascia alta della vignetta resta ai balloon (headroom),
# come fa il disegnatore che sa dove andra il lettering
HEADROOM = 0.22

UPSCALE_MODEL = "upscale_models/RealESRGAN_x4plus_anime_6B.pth"


def shot_type(prompt: str) -> str:
    t = (prompt or "").lower()[:80]
    if "extreme close" in t:
        return "extreme"
    if "close" in t:
        return "close"
    if "medium" in t or "cowboy" in t or "over the shoulder" in t or "over-the-shoulder" in t:
        return "medium"
    if "full shot" in t or "full body" in t or "full figure" in t:
        return "full"
    if "wide" in t or "establishing" in t or "long shot" in t or "aerial" in t or "panoram" in t:
        return "wide"
    return "medium"


# --------------------------------------------------------------------------- dati
def get(panel_id) -> list[dict]:
    r = core.one("SELECT staging_json FROM comic_panel_staging WHERE panel_id=?", (panel_id,))
    return json.loads(r["staging_json"]) if r else []


def save(panel_id, staging: list[dict]) -> None:
    core.exec(
        "INSERT INTO comic_panel_staging(panel_id,staging_json,updated_at) VALUES(?,?,?) "
        "ON CONFLICT(panel_id) DO UPDATE SET staging_json=excluded.staging_json,updated_at=excluded.updated_at",
        (panel_id, json.dumps(staging, ensure_ascii=False), core.now()),
    )


def _speakers(dialogue) -> list[str]:
    out = []
    for d in dialogue or []:
        s = (d.get("speaker") if isinstance(d, dict) else "") or ""
        if s.strip() and s.strip() not in out:
            out.append(s.strip())
    return out


def _same(a: str, b: str) -> bool:
    a, b = (a or "").strip().lower(), (b or "").strip().lower()
    return bool(a) and bool(b) and (a == b or a.split()[0] == b.split()[0])


def normalize(staging, dialogue, rtl=False, known: list[str] | None = None) -> list[dict]:
    """Al massimo 3 personaggi in scena, posizioni valide e diverse; chi parla per primo dal lato di inizio lettura.
    Chi parla ma non e in scena (e non e indicato fuori campo) viene aggiunto in scena."""
    st = []
    for s in staging or []:
        name = (s.get("name") or "").strip()
        if not name or any(_same(name, x["name"]) for x in st):
            continue
        pos = (s.get("position") or "").strip().lower()
        st.append({"name": name, "position": pos if pos in POSITIONS + (OFF,) else "", "action_en": (s.get("action_en") or "").strip()})
    for sp in _speakers(dialogue):
        if not any(_same(sp, x["name"]) for x in st) and sp.lower() not in ("narratore", "voce", "voce fuori campo"):
            st.append({"name": sp, "position": "", "action_en": ""})
    if not st and known:
        st = [{"name": known[0], "position": "center", "action_en": ""}]
    onstage = [x for x in st if x["position"] != OFF][:3]
    off = [x for x in st if x["position"] == OFF]
    n = len(onstage)
    if n:
        # posizioni disponibili da sinistra a destra; i parlanti le prendono nell'ordine di lettura
        slots = {1: ["center"], 2: ["left", "right"], 3: ["left", "center", "right"]}[n]
        if n == 1 and onstage[0]["position"] in ("left", "right"):
            slots = [onstage[0]["position"]]
        order = list(slots) if not rtl else list(reversed(slots))
        speakers = _speakers(dialogue)
        ranked = sorted(
            onstage,
            key=lambda x: next((i for i, s in enumerate(speakers) if _same(s, x["name"])), 99 + onstage.index(x)),
        )
        for x, pos in zip(ranked, order):
            x["position"] = pos
    return onstage + off


def for_panel(pid, panel) -> list[dict]:
    """Regia della vignetta: quella scritta dallo sceneggiatore, oppure ricavata dai dialoghi (progetti vecchi)."""
    from . import comic_layout

    rtl = comic_layout.meta(pid)["reading_direction"] == "rtl"
    dialogue = json.loads(panel.get("dialogue_json") or "[]")
    names = [c["name"] for c in core.rows("SELECT name FROM story_characters WHERE project_id=? AND status='active'", (pid,))]
    st = get(panel["id"])
    if not st:
        text = f"{panel.get('prompt') or ''}".lower()
        st = [{"name": n, "position": "", "action_en": ""} for n in names if n.lower() in text]
    return normalize(st, dialogue, rtl, names if not dialogue else None)


def slot(staging: list[dict], name: str) -> tuple[float, float] | None:
    on = [x for x in staging if x["position"] in POSITIONS]
    for x in on:
        if _same(x["name"], name):
            return _SLOTS[max(1, min(3, len(on)))][x["position"]]
    return None


def _head(shot: str, headroom: bool) -> tuple[float, float]:
    hy, hr = _HEAD[shot]
    if headroom:  # il modello rispetta lo spazio in alto solo in parte (CI 20 dic): meta dello spostamento
        k = HEADROOM / 2
        hy, hr = k + (1 - k) * hy, hr * (1 - k)
    return hy, hr


def anchor(staging: list[dict], speaker: str, shot: str, headroom: bool = True) -> dict:
    """Testa di chi parla, in frazioni della vignetta: {'x','y','r'}; off=True se parla fuori campo."""
    for x in staging:
        if _same(x["name"], speaker) and x["position"] == OFF:
            return {"off": True}
    s = slot(staging, speaker)
    hy, hr = _head(shot, headroom)
    if not s:
        return {"off": True} if staging else {"x": 0.5, "y": hy, "r": hr}
    return {"x": s[0] + s[1] / 2, "y": hy, "r": hr}


# --------------------------------------------------------------------------- disegno (grafo ComfyUI)
def _mask(graph: dict, nid: int, s: tuple[float, float], width: int, height: int, top: float = 1.0) -> list:
    mx, mw = int(width * s[0]) // 8 * 8, int(width * s[1]) // 8 * 8
    mh = max(64, int(height * min(1.0, top)) // 8 * 8)
    graph[str(nid)] = {"class_type": "SolidMask", "inputs": {"value": 0.0, "width": width, "height": height}}
    graph[str(nid + 1)] = {"class_type": "SolidMask", "inputs": {"value": 1.0, "width": mw, "height": mh}}
    graph[str(nid + 2)] = {"class_type": "MaskComposite",
                           "inputs": {"destination": [str(nid), 0], "source": [str(nid + 1), 0], "x": mx, "y": 0,
                                      "operation": "add"}}
    return [str(nid + 2), 0]


def regionalize(graph: dict, staging: list[dict], looks: dict, shot_prompt: str, style: str, width: int, height: int,
                reference_name: str | None = None, headroom: bool = False, extra_refs: dict | None = None) -> dict:
    """Ogni personaggio in scena viene descritto nella sua fascia (ConditioningSetAreaPercentage); il riferimento
    IP-Adapter vale solo nella fascia del protagonista (attn_mask) o si spegne se il protagonista non c'e."""
    on = [x for x in staging if x["position"] in POSITIONS]
    k = next((i for i, v in graph.items() if v.get("class_type") in ("KSampler", "KSamplerAdvanced")), None)
    if not on or k is None:
        return graph
    pos_ref = graph[k]["inputs"].get("positive")
    enc = graph.get(str(pos_ref[0])) if isinstance(pos_ref, list) else None
    if not enc or enc.get("class_type") != "CLIPTextEncode":
        return graph
    clip = enc["inputs"]["clip"]
    shot = shot_prompt.split(",")[0].strip() if shot_prompt else ""
    cur, nid = pos_ref, 9300
    y0 = HEADROOM if headroom else 0.05
    if len(on) > 1 or headroom:
        for x in on:
            sx, sw = _SLOTS[len(on)][x["position"]]
            text = ", ".join(t for t in [style, shot, f"single character {x['name']}", looks.get(x["name"], ""),
                                         x.get("action_en", "")] if t)
            graph[str(nid)] = {"class_type": "CLIPTextEncode", "inputs": {"text": text, "clip": clip}}
            graph[str(nid + 1)] = {"class_type": "ConditioningSetAreaPercentage",
                                   "inputs": {"conditioning": [str(nid), 0], "width": sw, "height": round(1 - y0, 3),
                                              "x": sx, "y": y0, "strength": 1.0}}
            graph[str(nid + 2)] = {"class_type": "ConditioningCombine",
                                   "inputs": {"conditioning_1": cur, "conditioning_2": [str(nid + 1), 0]}}
            cur, nid = [str(nid + 2), 0], nid + 3
        graph[k]["inputs"]["positive"] = cur
    _fix_headcount(graph, k, enc, len(on), shot_prompt)
    ipa = next((i for i, v in graph.items() if v.get("class_type") in ("IPAdapterAdvanced", "IPAdapter")), None)
    if ipa and reference_name:
        s = slot(staging, reference_name)
        if s is None:
            # il protagonista non e in questa vignetta: la sua faccia non deve finire sugli altri
            graph[k]["inputs"]["model"] = graph[ipa]["inputs"]["model"]
        else:
            # 1.51: il volto vale solo dove puo stare la testa del protagonista (la sua fascia, dall'alto fino a poco
            # sotto il mento). Prima, con un solo personaggio, valeva su tutta la vignetta e il modello dei volti
            # disegnava facce anche sul petto, sui vestiti e sullo sfondo (Erik e il Portiere Samurai, 1 gen)
            st = shot_type(shot_prompt)
            hy, hr = _head(st, headroom)
            top = 1.0 if st in ("extreme", "close") else hy + hr * 3.2
            graph[ipa]["inputs"]["attn_mask"] = _mask(graph, 9390, s, width, height, top)
    if ipa and extra_refs and len(on) > 1 and settings.get("comic", "secondary_faces", False):
        # 1.43: i comprimari con la loro scheda hanno il loro volto, ciascuno solo nella sua area.
        # 1.44: spento di serie. Con i modelli veri, in tre prove, due riferimenti nella stessa vignetta hanno dato
        # tre difetti diversi (personaggio gigante, un uomo in piu, un volto enorme sullo sfondo); con il solo
        # protagonista la vignetta a due personaggi era venuta bene (CI 20 dic). I comprimari restano riconoscibili
        # dalla descrizione fissa e dal ritocco dei volti. Si riaccende con comic.secondary_faces = true.
        nid = 9500
        for x in on:
            ref = next((v for k, v in extra_refs.items() if _same(k, x["name"])), None)
            if not ref or (reference_name and _same(x["name"], reference_name)):
                continue
            graph[str(nid)] = {"class_type": "LoadImage", "inputs": {"image": ref}}
            inp = {**graph[ipa]["inputs"], "model": graph[k]["inputs"]["model"], "image": [str(nid), 0],
                   "attn_mask": _mask(graph, nid + 2, slot(staging, x["name"]), width, height)}
            graph[str(nid + 1)] = {"class_type": graph[ipa]["class_type"], "inputs": inp}
            graph[k]["inputs"]["model"] = [str(nid + 1), 0]
            nid += 10
    return graph


HEADCOUNT = {1: "solo, one person only", 2: "exactly two people, only two characters",
             3: "exactly three people, only three characters"}
EXTRA_NEG = "extra person, third person, extra people, background people, crowd, duplicate character, cloned face"
CROWD_WORDS = ("crowd", "people", "soldiers", "army", "villagers", "group", "folla", "gente", "market", "battle")


def _fix_headcount(graph: dict, k: str, enc: dict, n: int, shot_prompt: str) -> None:
    """Quanti personaggi ci sono, detto al modello: con due volti fissi in CI (26 dic) compariva un terzo uomo.
    Se la scena prevede una folla (mercato, battaglia...) non si tocca nulla."""
    if n not in HEADCOUNT or any(w in (shot_prompt or "").lower() for w in CROWD_WORDS):
        return
    t = enc["inputs"].get("text", "")
    if isinstance(t, str) and HEADCOUNT[n] not in t:
        enc["inputs"]["text"] = f"{HEADCOUNT[n]}, {t}"
    neg_ref = graph[k]["inputs"].get("negative")
    neg = graph.get(str(neg_ref[0])) if isinstance(neg_ref, list) else None
    if neg and neg.get("class_type") == "CLIPTextEncode" and isinstance(neg["inputs"].get("text"), str):
        if "extra person" not in neg["inputs"]["text"]:
            neg["inputs"]["text"] = f"{neg['inputs']['text']}, {EXTRA_NEG}".lstrip(", ")


def looks_split(path) -> bool:
    """True se l'immagine sembra due vignette in una: un bordo dritto e netto che attraversa quasi tutta la larghezza
    (o l'altezza) lontano dai margini. SDXL ogni tanto disegna una "pagina" invece di una vignetta (visto in CI il 20 e
    il 26 dic: Bran disegnato due volte); una scena vera non ha un taglio cosi dritto."""
    import numpy as np
    from PIL import Image

    with Image.open(path) as im:
        g = im.convert("L")
        g.thumbnail((640, 640))
        a = np.asarray(g, dtype=np.int16)
    for m in (a, a.T):
        n = m.shape[0]
        if n < 40:
            continue
        rows = (np.abs(m[4:] - m[:-4]) > 60).mean(1)
        if rows[int(n * 0.12):int(n * 0.88)].max() > SPLIT_EDGE:
            return True
    return False


SPLIT_EDGE = 0.5  # vignette buone in CI: 0.21-0.31; vignette doppie: 0.60-0.94


def upscale_available() -> bool:
    return (settings.path("models") / "comfyui" / UPSCALE_MODEL).exists()


def with_upscale(graph: dict, factor: float = 2.0) -> dict:
    """Dopo il disegno: Real-ESRGAN anime x4 e riduzione a 'factor' (linee nitide in stampa). Nodi standard di
    ComfyUI; senza il modello il grafo resta com'e."""
    if not upscale_available():
        return graph
    save = next((i for i, v in graph.items() if v.get("class_type") == "SaveImage"), None)
    if not save or "9400" in graph:
        return graph
    graph["9400"] = {"class_type": "UpscaleModelLoader", "inputs": {"model_name": UPSCALE_MODEL.split("/", 1)[1]}}
    graph["9401"] = {"class_type": "ImageUpscaleWithModel",
                     "inputs": {"upscale_model": ["9400", 0], "image": graph[save]["inputs"]["images"]}}
    graph["9402"] = {"class_type": "ImageScaleBy",
                     "inputs": {"image": ["9401", 0], "upscale_method": "lanczos", "scale_by": round(factor / 4, 3)}}
    graph[save]["inputs"]["images"] = ["9402", 0]
    return graph

