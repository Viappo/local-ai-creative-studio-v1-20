"""1.47: regia visiva dei fumetti regalo. La persona vera resta riconoscibile (volto dal ritratto disegnato dalla
foto), ma ogni situazione ha il suo abito, la sua azione e il suo luogo.

Prova vera del 28 dicembre con qwen3:8b: anche chiedendo "abiti diversi" la sceneggiatura metteva "felpa blu" in tutte
e quattro le vignette (campo, aula, albergo, aeroporto) e scriveva i prompt in italiano. Qui un secondo passaggio
chiede per ogni vignetta inquadratura, abito, azione e luogo in inglese, e il codice controlla: se il luogo cambia e
l'abito no, l'abito si cambia con uno adatto al luogo."""

from __future__ import annotations

import re

from . import ai, personalization

CLOTHES_EN = re.compile(
    r"\b(wearing|wears|dressed|hoodie|shirt|t-shirt|jacket|coat|dress|jeans|trousers|pants|sweater|jumper|boots|"
    r"shoes|sneakers|hat|cap|scarf|uniform|suit|skirt|armou?r|cloak|outfit|clothes|clothing|robe|vest|apron|shorts)\b",
    re.I,
)

# il volto deve restare visibile: e la persona vera che riceve il regalo
HIDES_FACE = re.compile(r",?\s*\b(sunglasses|mask|balaclava|visor|helmet)\b", re.I)

# abito adatto al luogo: (parole del luogo, abito)
BY_PLACE = [
    (r"home|house|kitchen|living room|sofa|couch|bedroom|garden|breakfast", "comfortable home clothes, soft knitted sweater"),
    (r"office|work|meeting|desk|bank|studio", "smart shirt and dark trousers"),
    (r"school|classroom|university|library|lesson", "casual shirt and jeans with a satchel"),
    (r"beach|sea|island|harbou?r|boat|ship|pool|tropical", "light summer shirt, shorts and sandals"),
    (r"snow|ice|mountain|alps|arctic|winter|glacier|ski", "padded winter parka, woolly hat and gloves"),
    (r"desert|dune|pyramid|egypt|sahara|camel", "light linen shirt and wide-brimmed explorer hat"),
    (r"airport|station|train|plane|travel|suitcase|departure|road", "travel jacket with a backpack"),
    (r"party|restaurant|gala|wedding|theat(re|er)|dinner|ball|concert", "elegant evening outfit"),
    (r"forest|jungle|cave|ruins|temple|wild|safari|adventure", "explorer outfit, khaki shirt, cargo trousers, boots"),
    (r"balloon|sky|clouds|flight|pilot|cockpit|basket", "vintage aviator jacket, scarf and flying goggles"),
    (r"rain|storm|night street|city street", "hooded rain jacket"),
    (r"stadium|race|rally|pitch|gym|match|marathon|bike", "sportswear and sneakers"),
    (r"space|rocket|moon|planet|station", "white space suit"),
    (r"castle|medieval|knight|dragon|fantasy", "adventurer tunic, leather belt and travelling cloak"),
]
CYCLE = ["casual t-shirt and jeans", "travel jacket with a backpack", "explorer outfit, khaki shirt and boots",
         "light summer shirt and shorts", "warm coat and scarf", "elegant evening outfit", "sportswear and sneakers"]
IT_WORDS = {"il", "lo", "la", "gli", "le", "di", "del", "della", "che", "con", "un", "una", "nel", "nella", "sul",
            "sulla", "mentre", "guarda", "tiene", "felpa", "luce", "ambiente", "campo", "si", "alla", "dal", "dalla"}


def strip_clothes(look: str) -> str:
    """Toglie da una descrizione fissa (in inglese) abiti e azioni: per la persona vera cambiano con la scena."""
    keep = [x.strip() for x in look.split(",") if x.strip() and not CLOTHES_EN.search(x)
            and not x.strip().lower().startswith(("always", "often", "usually", "holding"))]
    return ", ".join(keep)


def italian(text: str) -> bool:
    w = re.findall(r"[a-zàèéìòù]+", (text or "").lower())
    return bool(w) and sum(x in IT_WORDS for x in w) / len(w) > 0.12


def _words(t: str) -> set[str]:
    return {x for x in re.findall(r"[a-z]+", (t or "").lower()) if len(x) > 2}


def same(a: str, b: str) -> bool:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return (a or "").strip().lower() == (b or "").strip().lower()
    return len(wa & wb) / len(wa | wb) >= 0.5


def outfit_for(setting: str, avoid: list[str]) -> str:
    s = (setting or "").lower()
    for pat, outfit in BY_PLACE:
        if re.search(pat, s) and not any(same(outfit, x) for x in avoid[-2:]):
            return outfit
    for outfit in CYCLE:
        if not any(same(outfit, x) for x in avoid[-2:]):
            return outfit
    return CYCLE[0]


SCHEMA = {
    "type": "object",
    "properties": {
        "wardrobe": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "shot_en": {"type": "string"},
                    "outfit_en": {"type": "string"},
                    "action_en": {"type": "string"},
                    "setting_en": {"type": "string"},
                },
                "required": ["shot_en", "outfit_en", "action_en", "setting_en"],
            },
        }
    },
    "required": ["wardrobe"],
}


def apply(pid, panels: list[dict], state: dict, model=None) -> list[dict]:
    """Riscrive visual_prompt_en delle vignette di una tavola. state porta l'ultimo abito e luogo alla tavola dopo."""
    pr = personalization.get(pid)
    if not pr or not panels:
        return panels
    name = pr["display_name"]
    favorite = state.get("favorite", "")  # abiti preferiti scritti nella pagina Regalo (in italiano)
    listing = "\n".join(
        f"{i + 1}. didascalia: {d.get('caption') or '-'} | battute: "
        + " / ".join(f"{x.get('speaker')}: {x.get('text')}" for x in d.get("dialogue") or [])
        + f" | bozza: {d.get('visual_prompt_en') or ''}"
        for i, d in enumerate(panels)
    )
    try:
        rows = ai.structured(
            "Sei il costumista e il regista di un fumetto regalo.",
            f"Protagonista: {name}, una persona vera."
            + (f" Abiti preferiti (solo per una scena a casa o nel tempo libero): {favorite}." if favorite else "")
            + f"\nVignette della tavola:\n{listing}\n\n"
            f"Per ognuna delle {len(panels)} vignette scrivi IN INGLESE: shot_en (wide shot, medium shot, close-up, "
            "low angle...), outfit_en (cosa indossa " + name + " in QUEL momento: adatto al luogo, al tempo e "
            "all'attivita; cambia quando cambiano luogo o giorno, resta uguale solo nella stessa scena), action_en "
            "(cosa fa con il corpo e che espressione ha) e setting_en (il luogo preciso, la luce). Niente nomi di "
            "altri luoghi dove non serve, niente testo.",
            SCHEMA,
            project_id=pid,
            model=model,
            temperature=0.5,
        ).get("wardrobe") or []
    except Exception:  # noqa: BLE001 - senza il modello di testo resta la bozza, con l'abito scelto dal codice
        rows = []
    worn: list[str] = state.setdefault("worn", [])  # abito di ogni vignetta
    scenes: list[str] = state.setdefault("scenes", [])  # abito di ogni scena (luogo)
    last_setting = state.get("setting", "")
    for i, d in enumerate(panels):
        w = rows[i] if i < len(rows) and isinstance(rows[i], dict) else {}
        draft = d.get("visual_prompt_en") or ""
        setting = (w.get("setting_en") or "").strip()
        if italian(setting):
            setting = ""
        outfit = HIDES_FACE.sub("", (w.get("outfit_en") or "")).strip(" ,")
        if italian(outfit):
            outfit = ""
        where = setting or draft
        new_scene = not last_setting or not same(where, last_setting) or i == 0 and not setting
        if new_scene and outfit and any(same(outfit, x) for x in scenes[-2:]):
            outfit = outfit_for(where, scenes)  # luogo nuovo, abito di una scena appena vista: si cambia
        if not outfit:
            outfit = worn[-1] if worn and not new_scene else outfit_for(where, scenes)
        if new_scene or not scenes:
            scenes.append(outfit)
        shot = (w.get("shot_en") or "").strip()
        action = (w.get("action_en") or "").strip()
        if setting and not italian(shot + " " + action):
            d["visual_prompt_en"] = ", ".join(x for x in [shot, f"{name} wearing {outfit}", action, setting] if x)
        else:
            base = CLOTHES_EN.sub("", draft) if not italian(draft) else ""
            d["visual_prompt_en"] = ", ".join(x for x in [base.strip(" ,"), f"{name} wearing {outfit}"] if x)
        worn.append(outfit)
        last_setting = where
    state["setting"] = last_setting
    return panels

