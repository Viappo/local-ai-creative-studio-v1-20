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

        from . import comic_pro

        n = comics.pages_for(p)
        comics.plan(p["id"], n, 4, comic_pro.plan_presets(n))
        try:
            comic_pro.ensure_cast(p["id"])  # personaggi prima della sceneggiatura, che li chiama per nome
        except Exception:  # noqa: BLE001
            pass
        writer.write_comic_script(p["id"])
    elif core.one("SELECT x.id FROM comic_panels x JOIN comic_pages g ON g.id=x.page_id WHERE g.project_id=? AND "
                  "x.status='stale' AND x.prompt='' AND x.caption='' LIMIT 1", (p["id"],)):
        writer.write_comic_script(p["id"])  # 1.47: regalo da rifare (gifts.redo_comic): storia riscritta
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
    from . import comic_pro

    prep = comic_pro.prepare(p["id"])  # aspetto fisso dei personaggi e scheda del protagonista (riferimento)
    wf = workflow_library.default_for("comic_panel", p["id"])  # con la scheda: workflow IP-Adapter
    b = comic_batch.reuse_or_create(p["id"], wf["id"], {"skip_generated": True})
    out = {"batch_id": b["id"], "panels": b["total_panels"], "note": "Batch in coda: avanzamento nella pagina Batch"}
    if prep.get("sheet") and not prep["sheet"].get("skipped"):
        out["character_sheet"] = prep["sheet"]["character"]
    if prep.get("note"):
        out["note"] += " · " + prep["note"]
    return out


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


class ShotEngine:
    """Sceglie il motore per ogni inquadratura e ripiega da solo: Wan (NVIDIA con CUDA) -> LTX-Video (AMD/ROCm,
    NVIDIA senza Wan) -> fotogrammi chiave animati (sempre). Usato dalla pipeline e da RIFAI nel Film Studio."""

    def __init__(self, pid):
        from . import ltx_video

        self.pid = pid
        self.real = _real_video_possible(pid)
        if not self.real and ltx_video.workflow(pid) is None:
            core.step(0, 1, "scarico LTX-Video (una volta sola, circa 11 GB)")
            ltx_video.ensure_installed(pid)
        self.ltx = not self.real and ltx_video.available(pid)
        self.note = None if self.ltx or self.real else ltx_video.unavailable_reason(pid)
        self.counts = {"wan": 0, "ltx-video": 0, "keyframes": 0}

    def make(self, shot: dict, duration: float, hint: str) -> str:
        from . import comfy_runtime, ltx_video, motion, video_gen

        pid = self.pid
        if self.real:
            try:
                video_gen.generate(pid, shot["id"])
                self.counts["wan"] += 1
                return "wan"
            except Exception as e:  # noqa: BLE001 - la ripresa video non riesce: si passa al motore successivo
                if comfy_runtime.is_gpu_crash(getattr(e, "message", str(e))):
                    self.real = False
                    self.ltx = ltx_video.available(pid)
        if self.ltx and not (ltx_video._on_cpu() and establishing(shot)):
            try:
                r = ltx_video.make_shot(pid, video_gen.get_shot(pid, shot["id"]), duration, hint)
                self.counts["ltx-video"] += 1
                if r["seconds"] > ltx_video.limit_s():
                    self.ltx = False
                    self.note = (f"LTX-Video troppo lento su questo PC ({r['seconds'] / 60:.0f} min per inquadratura): "
                                 "le altre inquadrature con i fotogrammi chiave animati")
                return "ltx-video"
            except Exception as e:  # noqa: BLE001 - LTX-Video non regge: il resto del film con i fotogrammi chiave
                self.ltx = False
                msg = getattr(e, "message", str(e))
                self.note = f"LTX-Video non disponibile ({msg[:160]}): fotogrammi chiave animati"
                ltx_video.record_failure(msg)
                if comfy_runtime.is_gpu_crash(msg):
                    comfy_runtime.ensure_running()
        motion.make_shot(pid, video_gen.get_shot(pid, shot["id"]), duration, hint)
        self.counts["keyframes"] += 1
        return "keyframes"


def establishing(shot: dict) -> bool:
    """Campo lungo di ambientazione senza battute: sulla CPU basta la camera in profondita, il tempo di LTX-Video
    (15-20 minuti) va alle inquadrature dove i personaggi recitano."""
    return (shot.get("shot_size") in ("EWS", "WS", "INSERT")) and not (shot.get("dialogue") or "").strip()


def style_hint(p) -> str:
    return STYLE_HINT.get(p["kind"], "") + (f", {p['style']}" if p.get("style") else "")


def remake_shot(pid, shot_id) -> dict:
    """RIFAI dal Film Studio: rifa l'inquadratura con lo stesso motore che userebbe la pipeline su questo PC.
    Il film si rimonta alla prossima consegna (AVVIA PIPELINE o GENERA DELIVERABLE)."""
    from . import comfy_runtime, soundtrack, video_gen

    p = core.require_project(pid)
    s = video_gen.get_shot(pid, shot_id)
    if not comfy_runtime.ensure_running():
        raise EngineNotInstalled("ComfyUI non e attivo", hint="Controlla Sistema > Motori > ComfyUI")
    eng = ShotEngine(pid)
    used = eng.make(s, soundtrack.shot_duration(s), style_hint(p))
    return {"shot": video_gen.get_shot(pid, shot_id), "engine": used, "note": eng.note}


def _video(p):
    if p["kind"] == "music":
        from . import music_video

        r = music_video.make(p["id"])  # video musicale del brano preferito (o dell'ultimo)
        return {"music_video": r["asset"]["id"], "shots": r["shots"], "lyric_lines": r["lyric_lines"],
                **({"note": r["note"]} if r.get("note") else {})}
    if p["kind"] not in ("film", "animation"):
        raise NotImplementedYet(f"Video non previsto per '{p['kind']}'")
    from . import comfy_runtime, providers, soundtrack, video_gen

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
    from . import comic_pro

    # stessi personaggi in ogni inquadratura: aspetto fisso e scheda del protagonista (riferimento IP-Adapter)
    prep = comic_pro.prepare(pid)
    eng = ShotEngine(pid)
    hint = style_hint(p)
    done, errors = 0, []
    all_shots = video_gen.shots(pid)
    for i, s in enumerate(all_shots):
        if s["status"] == "generated" and s["asset_id"]:
            continue
        core.step(i, len(all_shots), f"inquadratura {i + 1} di {len(all_shots)}")
        if not comfy_runtime.ensure_running():
            errors.append({"shot": s["ordinal"], "error": "ComfyUI non risponde"})
            break
        try:
            eng.make(s, soundtrack.shot_duration(s), hint)
            done += 1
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
    out = {"generated": done, "animated_stills": eng.counts["keyframes"], "real_video": eng.counts["wan"] > 0,
           "ltx_video": eng.counts["ltx-video"], "engines": eng.counts}
    if prep.get("sheet") and not prep["sheet"].get("skipped"):
        out["character_sheet"] = prep["sheet"]["character"]
    notes = [x for x in (eng.note, prep.get("note")) if x]
    if notes:
        out["note"] = "; ".join(notes)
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
        # 1.48: prima del controllo qualita le vignette con difetti si riparano da sole (ingrandite o ridisegnate)
        from . import visual_qa

        try:
            fixed = visual_qa.repair(p["id"], redraw_limit=0)  # ridisegni solo da RIPARA VIGNETTE
        except Exception as e:  # noqa: BLE001
            fixed = {"errori": [getattr(e, "message", str(e))[:160]]}
        if fixed.get("ingrandite") or fixed.get("ridisegnate"):
            comic_batch.compose_all(p["id"])
        return {"composed": True, "riparate": fixed}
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


def _task_music_video(project, args):
    from . import music_video

    return music_video.make(project["id"], args.get("track_id"), args.get("images"))


# 1.43: lavori lunghi avviati da un pulsante (prima la pagina restava appesa per decine di minuti): nel lavoratore,
# con avanzamento e risultato nella coda lavori
TASKS = {"music_video": _task_music_video}


def handle(job: dict, project: dict):
    if job["queue"] == "studio-task":
        import json as _json

        payload = _json.loads(job.get("payload_json") or "{}")
        fn = TASKS.get(payload.get("task"))
        if not fn:
            raise NotImplementedYet(f"Lavoro '{payload.get('task')}' sconosciuto")
        return fn(project, payload.get("args") or {})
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
