"""1.47: descrizioni per i generatori di immagini e video sempre in inglese.

Prova vera del 28 dicembre: qwen3:8b, anche quando il campo si chiama visual_prompt_en, a volte scrive in italiano, e
SDXL, LTX-Video e i modelli audio capiscono male l'italiano. Qui si riconoscono i testi in italiano e si traducono in
una sola chiamata al modello di testo; se non riesce restano come sono."""

from __future__ import annotations

import re

from . import ai

IT_WORDS = {"il", "lo", "la", "gli", "le", "di", "del", "della", "dei", "che", "con", "un", "una", "nel", "nella",
            "sul", "sulla", "mentre", "guarda", "tiene", "luce", "ambiente", "campo", "si", "alla", "dal", "dalla",
            "sotto", "sopra", "davanti", "dietro", "piano", "primo", "suo", "sua", "dove", "verso", "molto"}


def italian(text: str) -> bool:
    w = re.findall(r"[a-zàèéìòù]+", (text or "").lower())
    return bool(w) and sum(x in IT_WORDS for x in w) / len(w) > 0.12


def ensure(pid, texts: list[str], model=None) -> list[str]:
    todo = [i for i, t in enumerate(texts) if italian(t)]
    if not todo:
        return texts
    schema = {"type": "object", "properties": {"prompts": {"type": "array", "items": {"type": "string"}}},
              "required": ["prompts"]}
    src = "\n".join(f"{k + 1}. {texts[i]}" for k, i in enumerate(todo))
    try:
        out = ai.structured(
            "Traduci descrizioni visive per un generatore di immagini e video.",
            f"Traduci in inglese, nello stesso ordine, queste {len(todo)} descrizioni (una voce per descrizione). Tieni "
            f"il tipo di inquadratura all'inizio e i nomi propri come sono, niente aggiunte:\n{src}",
            schema, project_id=pid, model=model, temperature=0.2,
        ).get("prompts") or []
    except Exception:  # noqa: BLE001
        return texts
    res = list(texts)
    if len(out) == len(todo):
        for i, t in zip(todo, out):
            t = re.sub(r"^\d+\.\s*", "", (t or "").strip())
            if t and not italian(t):
                res[i] = t
    return res
