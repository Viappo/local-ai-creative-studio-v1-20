"""Descrizione del movimento per i modelli video (LTX-Video, Wan) - 1.43.0.

I modelli image-to-video rendono il movimento realistico solo se il prompt lo racconta: un paragrafo in inglese, in
ordine cronologico, con l'azione principale, i gesti, come si muovono personaggi, capelli, vestiti e ambiente, il
movimento della camera e la luce (guida di LTX-Video). Prima ricevevano un elenco di parole chiave ("cinematic
motion, characters move naturally"): il movimento era vago, lento o innaturale.
"""

from __future__ import annotations

from . import ai, core, video_gen

CAMERA = {
    "static": "The camera stays still on a tripod",
    "pan": "The camera pans slowly and smoothly to the side",
    "tilt": "The camera tilts slowly",
    "dolly_in": "The camera slowly pushes in toward the subject",
    "dolly_out": "The camera slowly pulls back, revealing more of the scene",
    "tracking": "The camera tracks sideways, following the subject",
    "handheld": "The handheld camera moves with slight natural shake",
    "crane": "The camera rises slowly like a crane shot",
    "zoom_in": "The camera slowly zooms in",
    "orbit": "The camera slowly orbits around the subject",
}
NEGATIVE = ("worst quality, low quality, inconsistent motion, jittery, flickering, morphing, distorted body, "
            "deformed face, extra limbs, blurry, frozen, static image, slideshow, watermark, text, subtitles")


# 1.44: per i film d'animazione i principi dell'animazione da lungometraggio invece del realismo fotografico
ANIMATED = ("Feature animation quality: clear anticipation and follow-through in every gesture, appealing expressive "
            "faces with readable emotions, smooth fluid motion, squash and stretch kept subtle, consistent character "
            "design and proportions, soft cinematic lighting.")


def _animated(style: str) -> bool:
    return any(w in (style or "").lower() for w in ("animat", "cartoon", "pixar", "cel shad"))


def template(shot: dict, style: str = "") -> str:
    """Senza LLM: frase costruita dalla grammatica dell'inquadratura."""
    what = (shot.get("prompt") or shot.get("description") or "").strip().rstrip(".")
    frame = ", ".join(x for x in (video_gen.SIZES.get(shot.get("shot_size"), ("", ""))[1],
                                  video_gen.ANGLES.get(shot.get("angle"), ("", ""))[1],
                                  f"{shot['lens']} lens" if shot.get("lens") else "") if x)
    head = f"{frame}: {what}" if frame else what
    # 1.43.1: anche l'azione della descrizione (in CI LTX-Video vero recita i gesti descritti: si gira, alza la mano)
    act = (shot.get("description") or "").strip().rstrip(".") if shot.get("prompt") else ""
    bits = [
        f"{head[:1].upper() + head[1:]}.",
        f"{act[:1].upper() + act[1:]}." if act and act.lower() not in what.lower() else "",
        "The characters move naturally and continuously: they breathe, shift their weight, turn their heads and "
        "gesture as they act; hair and clothes move with their motion and the air.",
        (CAMERA.get(shot.get("movement") or "", "The camera moves slowly and smoothly") + "."),
        f"{style.strip().rstrip('.')}." if style.strip() else "",
        ANIMATED if _animated(style) else
        "Realistic motion and physics, consistent faces and proportions, cinematic lighting.",
    ]
    return " ".join(b for b in bits if b)


def for_shot(pid, shot: dict, style: str = "") -> str:
    """Paragrafo del movimento per l'inquadratura (scritto dall'LLM locale; se non risponde, dal modello fisso)."""
    schema = {"type": "object", "properties": {"motion_en": {"type": "string"}}, "required": ["motion_en"]}
    camera = CAMERA.get(shot.get("movement") or "", "")
    try:
        d = ai.structured(
            "You write prompts for an image-to-video AI model (LTX-Video / Wan) that animate a still frame.",
            f"SHOT: {shot.get('prompt') or ''}\nDESCRIPTION: {shot.get('description') or ''}\n"
            f"DIALOGUE: {shot.get('dialogue') or ''}\nFRAMING: {video_gen.grammar(shot)}\nSTYLE: {style}\n\n"
            "Write ONE paragraph in English, 60-120 words, in chronological order, present tense: start with the main "
            "action in one sentence, then the specific movements and gestures of each character (body, head, hands, "
            "facial expression, lips if they speak), how hair, clothes and the environment move (wind, light, "
            f"particles), then the camera: '{camera or 'slow smooth camera move'}'. Describe only what happens in "
            "these 4 seconds starting from the frame. "
            + ("Feature-animation acting: anticipation, follow-through, expressive faces. " if _animated(style)
               else "Realistic, natural motion. ")
            + "No lists, no text on screen.",
            schema,
            project_id=pid,
            timeout=180,  # e solo un aiuto: se il modello e lento si usa il modello fisso, senza fermare il film
        )
        text = " ".join((d.get("motion_en") or "").split())
    except Exception:  # noqa: BLE001 - senza LLM il modello fisso va bene lo stesso
        text = ""
    if len(text) < 40:
        return template(shot, style)
    text += f" {style.strip().rstrip('.')}." if style.strip() and style.strip()[:30] not in text else ""
    return text + (f" {ANIMATED}" if _animated(style) and "Feature animation" not in text else "")


def cached(pid, shot: dict, style: str = "") -> str:
    """Una volta per inquadratura (si riusa nei pezzi successivi e nei RIFAI); si riscrive se l'inquadratura cambia."""
    keys = ("prompt", "description", "dialogue", "movement", "shot_size", "angle", "lens")
    src = "|".join(str(shot.get(k) or "") for k in keys) + style
    r = core.one("SELECT text,src FROM shot_motion_prompts WHERE shot_id=?", (shot["id"],))
    if r and r["src"] == src:
        return r["text"]
    text = for_shot(pid, shot, style)
    if core.one("SELECT id FROM video_shots WHERE id=?", (shot["id"],)):
        core.exec("INSERT OR REPLACE INTO shot_motion_prompts(shot_id,text,src,created_at) VALUES(?,?,?,?)",
                  (shot["id"], text, src, core.now()))
    return text
