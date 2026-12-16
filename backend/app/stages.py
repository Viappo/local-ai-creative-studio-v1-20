"""Gestori reali delle fasi di pipeline. Una fase senza motore o non ancora implementata
viene marcata 'blocked' con il motivo: mai 'completed' senza lavoro (sez. 43)."""

from __future__ import annotations

from . import comic_batch, core, exporters, quality, voice, workflow_library, writer
from .errors import EngineNotInstalled, NotImplementedYet


def _text(p):
    out = writer.write_units(p["id"])
    if p["kind"] in ("film", "animation"):
        # la sceneggiatura nel Film Studio (scene, dialoghi, PDF Courier, Fountain) si fa anche in automatico
        from . import screenplay

        try:
            out = {**(out if isinstance(out, dict) else {"written": out}), "screenplay_scenes": len(screenplay.from_narrative(p["id"]))}
        except Exception as e:  # noqa: BLE001 - la sceneggiatura non deve fermare il film
            out = {**(out if isinstance(out, dict) else {"written": out}), "screenplay_note": getattr(e, "message", str(e))[:200]}
    return out


def _image(p):
    if p["kind"] != "comic":
        raise NotImplementedYet(f"La generazione immagini automatica per '{p['kind']}' e prevista nelle fasi P5-P7")
    if not core.one("SELECT id FROM comic_pages WHERE project_id=? LIMIT 1", (p["id"],)):
        from . import comics

        comics.plan(p["id"], comics.pages_for(p), 4)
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


STYLE_HINT = {
    "animation": "3D animated feature film still, stylized expressive characters, soft global illumination, "
    "vibrant colors, family movie look",
    "film": "cinematic film still, photographic, natural light, shallow depth of field",
}


def _real_video_possible(pid) -> bool:
    """Video veri (Wan) solo con ComfyUI su CUDA in modalita normale e risorse sufficienti; altrimenti fotogrammi animati."""
    from . import comfy_runtime, comic_batch, resources
    from .errors import InsufficientResources

    if comic_batch.comfy_backend() in ("cpu", "rocm", "directml") or comfy_runtime.level() > 0:
        return False
    try:
        wf = workflow_library.default_for("video_shot", pid)
        if workflow_library.missing_models(wf):
            return False
        resources.preflight(wf["name"], workflow_library.required_models(wf))
    except (InsufficientResources, Exception):  # noqa: BLE001 - es. GPU AMD: serve CUDA
        return False
    return True


def _video(p):
    if p["kind"] not in ("film", "animation"):
        raise NotImplementedYet(f"Video non previsto per '{p['kind']}'")
    from . import comfy_runtime, motion, providers, soundtrack, video_gen

    pid = p["id"]
    if not video_gen.shots(pid):
        soundtrack.plan(pid)
    if not comfy_runtime.ensure_running():
        h = providers.comfyui().health()
        raise EngineNotInstalled(
            "ComfyUI non e attivo: le inquadrature non possono essere disegnate"
            + (f" ({h['error']})" if h.get("error") else ""),
            hint="Controlla Sistema > Motori > ComfyUI, poi premi RIPROVA: le inquadrature gia fatte restano.",
        )
    sb = workflow_library.default_for("comic_panel", pid)
    missing = workflow_library.missing_models(sb)
    if missing:
        raise EngineNotInstalled("Modelli immagine mancanti: " + ", ".join(missing), hint="Profilo COMIC in AGGIORNA.bat")
    real = _real_video_possible(pid)
    from . import ltx_video

    ltx = not real and ltx_video.available(pid)  # senza CUDA: video AI con LTX-Video (AMD/ROCm o CPU)
    ltx_note = None
    hint = STYLE_HINT.get(p["kind"], "") + (f", {p['style']}" if p.get("style") else "")
    done, motion_done, ltx_done, errors = 0, 0, 0, []
    all_shots = video_gen.shots(pid)
    for i, s in enumerate(all_shots):
        if s["status"] == "generated" and s["asset_id"]:
            continue
        core.step(i, len(all_shots), f"inquadratura {i + 1} di {len(all_shots)}")
        if not comfy_runtime.ensure_running():
            errors.append({"shot": s["ordinal"], "error": "ComfyUI non risponde"})
            break
        dur = soundtrack.shot_duration(s)
        if real:
            try:
                video_gen.generate(pid, s["id"])
                done += 1
                continue
            except Exception as e:  # noqa: BLE001 - la ripresa video non riesce: fotogramma animato
                if comfy_runtime.is_gpu_crash(getattr(e, "message", str(e))):
                    real = False  # la GPU non regge i modelli video: il resto del film con i fotogrammi animati
        if ltx:
            try:
                r = ltx_video.make_shot(pid, video_gen.get_shot(pid, s["id"]), dur, hint)
                done += 1
                ltx_done += 1
                if r["seconds"] > ltx_video.SLOW_LIMIT_S:
                    ltx = False
                    ltx_note = (f"LTX-Video troppo lento su questo PC ({r['seconds'] / 60:.0f} min per inquadratura): "
                                "le altre inquadrature con i fotogrammi chiave animati")
                continue
            except Exception as e:  # noqa: BLE001 - LTX-Video non regge: il resto del film con i fotogrammi chiave
                ltx = False
                ltx_note = f"LTX-Video non disponibile ({getattr(e, 'message', str(e))[:160]}): fotogrammi chiave animati"
                if comfy_runtime.is_gpu_crash(ltx_note):
                    comfy_runtime.ensure_running()
        try:
            motion.make_shot(pid, video_gen.get_shot(pid, s["id"]), dur, hint)
            done += 1
            motion_done += 1
        except Exception as e:  # noqa: BLE001
            msg = getattr(e, "message", str(e))
            core.exec("UPDATE video_shots SET status='failed',error=?,updated_at=? WHERE id=?", (msg, core.now(), s["id"]))
            errors.append({"shot": s["ordinal"], "error": msg})
            if len(errors) >= 3 and not done:
                break
    if errors:
        missing_n = sum(1 for s in video_gen.shots(pid) if s["status"] != "generated")
        raise EngineNotInstalled(
            f"{missing_n} inquadrature non sono state generate. Primo errore: {errors[0]['error'][:300]}",
            hint="Premi RIPROVA: vengono rifatte solo le inquadrature mancanti.",
        )
    out = {"generated": done, "animated_stills": motion_done, "real_video": real, "ltx_video": ltx_done}
    if ltx_note:
        out["note"] = ltx_note
    return out


def _music_seconds(p) -> int:
    """Durata del brano dalla lunghezza indicata nel progetto ('3 minuti', '90 secondi'); 60 s se non indicata."""
    import re

    t = (p.get("target_length") or "").lower().replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(min|sec|s\b|\')", t)
    if not m:
        return 60
    n = float(m.group(1)) * (60 if m.group(2).startswith(("min", "'")) else 1)
    return int(max(10, min(240, n)))


def _audio(p):
    if p["kind"] == "music":
        from . import music

        return {
            "tracks": len(
                music.create(
                    p["id"],
                    {
                        "mode": "simple",
                        "prompt": p["concept"],
                        "style": p["style"],
                        "variants": 2,
                        "duration": _music_seconds(p),
                    },
                )
            )
        }
    if p["kind"] == "audio":
        return voice.narrate_project(p["id"])
    if p["kind"] in ("film", "animation"):
        from . import soundtrack

        return soundtrack.prepare(p["id"])
    if p["kind"] == "book":
        return _book_extras(p)
    raise NotImplementedYet(f"Colonna sonora automatica per '{p['kind']}' prevista nelle fasi P3-P5")


def _book_extras(p):
    """Copertina illustrata (ComfyUI) e audiolibro (voce narrante Piper): se un motore manca il libro esce lo stesso."""
    from . import comfy_runtime, comic_batch, cover, gifts, providers

    pid, out, notes = p["id"], {}, []
    if gifts.is_illustrated(pid):
        # libro illustrato personalizzato: le illustrazioni sono il cuore del regalo, senza ComfyUI ci si ferma qui
        if not comfy_runtime.ensure_running():
            h = providers.comfyui().health()
            raise EngineNotInstalled(
                "ComfyUI non e attivo: le illustrazioni del libro non possono essere disegnate"
                + (f" ({h['error']})" if h.get("error") else ""),
                hint="Controlla Sistema > Motori > ComfyUI, poi premi RIPROVA: i capitoli gia scritti restano.",
            )
        out.update(gifts.illustrate_chapters(pid))
        if not core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE '%cover_art%' LIMIT 1", (pid,)):
            out["cover_art"] = gifts.cover_art(pid)["id"]
    if core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE '%cover_art%' LIMIT 1", (pid,)):
        out["cover_art"] = "presente"
    else:
        try:
            wf = workflow_library.default_for("comic_panel", pid)
            if workflow_library.missing_models(wf):
                notes.append("copertina tipografica: modello immagini non installato")
            elif not comfy_runtime.ensure_running():
                notes.append("copertina tipografica: ComfyUI non attivo")
            else:
                cpu = comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2
                values = {"width": 640, "height": 960, "steps": 20} if cpu else {}
                out["cover_art"] = cover.generate_art(pid, timeout=3600 if cpu else 1200, values=values)["id"]
        except Exception as e:  # noqa: BLE001
            notes.append(f"copertina tipografica: {getattr(e, 'message', str(e))[:160]}")
    try:
        out["audiobook_takes"] = voice.narrate_project(pid)["takes"]
    except Exception as e:  # noqa: BLE001
        notes.append(f"audiolibro non creato: {getattr(e, 'message', str(e))[:160]}")
    if notes:
        out["note"] = "; ".join(notes)
    return out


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
        from . import soundtrack

        return soundtrack.render_final(p["id"])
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
