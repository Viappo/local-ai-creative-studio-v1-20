"""Gestori reali delle fasi di pipeline. Una fase senza motore o non ancora implementata
viene marcata 'blocked' con il motivo: mai 'completed' senza lavoro (sez. 43)."""

from __future__ import annotations

from . import comic_batch, core, exporters, quality, voice, workflow_library, writer
from .errors import EngineNotInstalled, NotImplementedYet


def _text(p):
    return writer.write_units(p["id"])


def _image(p):
    if p["kind"] != "comic":
        raise NotImplementedYet(f"La generazione immagini automatica per '{p['kind']}' e prevista nelle fasi P5-P7")
    if not core.one("SELECT id FROM comic_pages WHERE project_id=? LIMIT 1", (p["id"],)):
        from . import comics

        comics.plan(p["id"], 8, 4)
        writer.write_comic_script(p["id"])
    from . import comfy_runtime, providers

    if not comfy_runtime.ensure_running():
        # ComfyUI spento e non riavviabile (riavvio, modalita sicura e CPU provati): ci si ferma qui con il motivo
        h = providers.comfyui().health()
        raise EngineNotInstalled(
            "ComfyUI non e attivo: le vignette non possono essere disegnate"
            + (f" ({h['error']})" if h.get("error") else ""),
            hint="Controlla Sistema > Motori > ComfyUI. Quando ComfyUI e attivo premi RIPROVA o AVVIA PIPELINE: "
            "testi e vignette gia fatti non vengono rifatti.",
        )
    wf = workflow_library.default_for("comic_panel", p["id"])
    missing = workflow_library.missing_models(wf)
    if missing:
        raise EngineNotInstalled(
            "Modelli immagine mancanti: " + ", ".join(missing), hint="Profilo COMIC in AGGIORNA.bat"
        )
    b = comic_batch.reuse_or_create(p["id"], wf["id"], {"skip_generated": True})
    return {"batch_id": b["id"], "panels": b["total_panels"], "note": "Batch in coda: avanzamento nella pagina Batch"}


def _video(p):
    if p["kind"] not in ("film", "animation"):
        raise NotImplementedYet(f"Video non previsto per '{p['kind']}'")
    from . import resources, video_gen
    from .errors import InsufficientResources

    wf = workflow_library.default_for("video_shot", p["id"])
    try:
        resources.preflight(wf["name"], workflow_library.required_models(wf))
    except InsufficientResources as e:
        # es. Wan su GPU AMD: serve CUDA (NVIDIA). Meglio dirlo subito che fallire ripresa per ripresa.
        raise EngineNotInstalled(
            "I video non si possono generare su questo PC: " + e.message.split(": ", 1)[-1],
            hint="La generazione video richiede una GPU NVIDIA. Testi, storyboard e montaggio restano disponibili.",
        ) from e
    plan = video_gen.plan_shots(p["id"])
    gen = video_gen.generate_all(p["id"])
    tl = video_gen.to_timeline(p["id"])
    if gen["errors"] and not gen["generated"]:
        first = gen["errors"][0]["error"]
        raise EngineNotInstalled("Nessuna ripresa generata: " + first)
    return {"shots_planned": plan["created"], **gen, **tl}


def _audio(p):
    if p["kind"] == "music":
        from . import music

        return {
            "tracks": len(
                music.create(p["id"], {"mode": "simple", "prompt": p["concept"], "style": p["style"], "variants": 2})
            )
        }
    if p["kind"] == "audio":
        return voice.narrate_project(p["id"])
    raise NotImplementedYet(f"Colonna sonora automatica per '{p['kind']}' prevista nelle fasi P3-P5")


def _render(p):
    if p["kind"] == "comic":
        prob = comic_batch.drawing_problem(p["id"])
        if prob:
            # impaginare, controllare e consegnare un fumetto senza disegni non serve: ci si ferma qui e si dice perche
            raise EngineNotInstalled(
                f"{prob['missing']} vignette su {prob['total']} non sono state disegnate"
                + (f". Errore di ComfyUI: {prob['error'][:300]}" if prob["error"] else ""),
                hint="Apri GENERA FUMETTO BATCH per i dettagli. Risolto il problema premi RIPRENDI nel batch "
                "(rifa solo le vignette mancanti), poi RIPROVA qui.",
            )
        comic_batch.compose_all(p["id"])
        return {"composed": True}
    if p["kind"] in ("film", "animation"):
        from . import media

        return media.render(p["id"])
    raise NotImplementedYet(f"Render non previsto per '{p['kind']}'")


def _qc(p):
    return quality.run(p["id"])


def _export(p):
    return {"deliverables": [d["id"] for d in exporters.run(p["id"])]}


HANDLERS = {
    "text-high": _text,
    "image-gpu": _image,
    "video-gpu": _video,
    "audio-gpu": _audio,
    "render-cpu": _render,
    "quality-control": _qc,
    "export": _export,
}


def handle(job: dict, project: dict):
    if job["queue"] == "director":  # regia unica: il piano confermato dall'utente
        from . import director

        return director.run_job(job)
    if job["queue"] == "acceptance":  # collaudo P12: scenari automatici con i motori reali
        from . import acceptance

        return acceptance.run_job(job)
    h = HANDLERS.get(job["queue"])
    if not h:
        raise NotImplementedYet(f"Coda '{job['queue']}' senza gestore")
    return h(project)
