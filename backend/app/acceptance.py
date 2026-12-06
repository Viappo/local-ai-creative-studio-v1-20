"""Collaudo di accettazione (P12, sez. 30 e 44.1): prove end-to-end sui PC reali.

Ogni banco di prova (portatile MSI, desktop Ryzen, PC terzo) esegue una serie di scenari:
- automatici: producono un risultato vero con i motori installati (libro, fumetto, audio, musica, film, animazione,
  gioco, regia, dipendenze, modelli e hardware) e ne verificano i file (PDF, EPUB, DOCX, CBZ, immagini, audio,
  video) con misure oggettive; i lavori creativi vanno poi giudicati dall'utente (qualita professionale, sez. 45);
- guidati: passi che solo una persona puo fare (staccare la rete, scollegare il disco esterno, chiudere l'app,
  installare e disinstallare), ciascuno con un controllo automatico dove possibile.

Esiti: superato, non superato, bloccato (motore o modello mancante: va installato), limite dichiarato (l'hardware
non e adatto e la compatibilita lo dice: accettabile per la sez. 45), saltato.
Il rapporto (JSON + PDF + campioni ridotti + diagnostica senza dati personali) si esporta in uno zip da inviare;
i rapporti degli altri PC si importano qui, e la matrice dice quali fasi hanno superato il gradino E2E.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import core, settings
from .errors import InvalidInput, NotFound, StudioError

QUEUE = "acceptance"
REPORT_FORMAT = 1
MIN_CONTRAST = 2.0  # deviazione standard minima della luminanza: sotto, l'immagine e vuota o di un solo colore
MIN_GEN_PX = 512  # lato minimo delle immagini generate (vignette, model sheet) per considerarle utilizzabili

BENCHES = {
    "msi": {
        "label": "Portatile MSI (NVIDIA)",
        "about": "Sviluppo e regressione, GPU NVIDIA 8 GB: tutti i vertical con i motori reali, offline, disco esterno.",
    },
    "ryzen": {
        "label": "Desktop Ryzen / RX 6600 (AMD)",
        "about": "Compatibilita AMD: backend disponibili, ripieghi, limiti dichiarati e prestazioni.",
    },
    "terzo": {
        "label": "PC terzo",
        "about": "Installazione pulita, rilevamento hardware, primo avvio, aggiornamento e disinstallazione.",
    },
}
STATUS_LABEL = {
    "pending": "da eseguire",
    "queued": "in coda",
    "running": "in corso",
    "passed": "superato",
    "failed": "non superato",
    "blocked": "bloccato",
    "declared": "limite dichiarato",
    "skipped": "saltato",
}
OK_STATUSES = ("passed", "declared")
REVIEW_LABEL = {"approved": "approvato", "rejected": "da rifare"}
PHASES = {
    "P0": "Core, regressione, freeze",
    "P1": "Libro",
    "P2": "Fumetto",
    "P3": "Voce e audio",
    "P4": "Music Create Studio",
    "P5": "Film e video",
    "P6": "Animazione",
    "P7": "Videogioco",
    "P8": "Dependency Engine e QC",
    "P9": "UI, Model e Hardware Manager",
    "P10": "Applicazione desktop",
    "P11": "Installer, storage, offline",
}


class Blocked(Exception):
    def __init__(self, message, status="blocked"):
        super().__init__(message)
        self.message, self.status = message, status


def _need(cond, message):
    if not cond:
        raise Blocked(message)


def _fail(message):
    raise Blocked(message, "failed")


# ------------------------------------------------------------------------------------------------- contesto
class Ctx:
    """Stato di un'esecuzione: progetti di prova (restano finche non si eliminano, per poterli giudicare),
    file prodotti con le verifiche, misure."""

    def __init__(self, run_id):
        self.run_id = run_id
        self.outputs: list[dict] = []
        self.metrics: dict = {}

    def project(self, kind, title, concept="Prova di collaudo con i motori reali"):
        tag = f"[Collaudo] {title}"
        old = core.one(
            "SELECT p.id FROM projects p JOIN acceptance_projects a ON a.project_id=p.id "
            "WHERE a.run_id=? AND p.title=?",
            (self.run_id, tag),
        )
        if old:
            return core.require_project(old["id"])
        p = core.create_project(
            {"kind": kind, "title": tag, "concept": concept, "style": "cinematico, curato", "target_length": "breve"}
        )
        core.exec("INSERT INTO acceptance_projects VALUES(?,?)", (self.run_id, p["id"]))
        return p

    def shared(self, key):
        r = core.one("SELECT project_id FROM acceptance_shared WHERE run_id=? AND key=?", (self.run_id, key))
        return r["project_id"] if r else None

    def share(self, key, pid):
        core.exec("INSERT OR REPLACE INTO acceptance_shared VALUES(?,?,?)", (self.run_id, key, pid))

    def output(self, label, path, kind, **checks):
        p = Path(path)
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        self.outputs.append(
            {
                "label": label,
                "path": str(p),
                "kind": kind,
                "bytes": p.stat().st_size,
                "sha256": h.hexdigest(),
                "checks": checks,
            }
        )


# ------------------------------------------------------------------------------------------------- verifiche dei file
def check_pdf(path, min_pages=1) -> dict:
    from pypdf import PdfReader

    r = PdfReader(str(path))
    n = len(r.pages)
    if n < min_pages:
        _fail(f"PDF con {n} pagine (attese almeno {min_pages})")
    text = (r.pages[0].extract_text() or "").strip()
    return {"pages": n, "first_page_text_chars": len(text)}


def check_zip(path, must: list[str], first: str | None = None) -> dict:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            bad = z.testzip()
    except zipfile.BadZipFile:
        _fail(f"{Path(path).name}: archivio non valido")
    if bad:
        _fail(f"{Path(path).name}: file danneggiato nell'archivio ({bad})")
    miss = [m for m in must if not any(n == m or n.endswith("/" + m) for n in names)]
    if miss:
        _fail(f"{Path(path).name}: mancano {', '.join(miss)}")
    if first and names[0] != first:
        _fail(f"{Path(path).name}: '{first}' deve essere il primo file")
    return {"entries": len(names)}


def check_image(path, min_w=256, min_h=256) -> dict:
    from PIL import Image, ImageStat

    with Image.open(path) as im:
        im.load()
        w, h = im.size
        st = ImageStat.Stat(im.convert("L"))
    if w < min_w or h < min_h:
        _fail(f"immagine {w}x{h} troppo piccola")
    if st.stddev[0] < MIN_CONTRAST:
        _fail("immagine uniforme (vuota o tutta di un colore)")
    return {"width": w, "height": h, "contrast": round(st.stddev[0], 1)}


def check_audio(path, min_s=1.0, max_s=None) -> dict:
    from . import audio_analysis

    a = audio_analysis.analyze(Path(path))
    d = a.get("duration_s", 0)
    if a.get("empty") or d < min_s:
        _fail(f"audio di {d} s (atteso almeno {min_s} s)")
    if max_s and d > max_s:
        _fail(f"audio di {d} s (atteso al massimo {max_s} s)")
    if (a.get("active_rms_dbfs") or -99) < -50:
        _fail("audio quasi muto")
    return {k: a.get(k) for k in ("duration_s", "integrated_lufs", "true_peak_dbtp", "peak_dbfs") if k in a}


def check_video(path, min_s=0.5, need_audio=False) -> dict:
    from . import providers

    p = providers.ffmpeg().probe(Path(path))
    vs = [s for s in p.get("streams", []) if s.get("codec_type") == "video"]
    au = [s for s in p.get("streams", []) if s.get("codec_type") == "audio"]
    if not vs:
        _fail(f"{Path(path).name}: nessuna traccia video")
    if need_audio and not au:
        _fail(f"{Path(path).name}: nessuna traccia audio")
    d = float((p.get("format") or {}).get("duration") or 0)
    if d < min_s:
        _fail(f"video di {d:.2f} s (atteso almeno {min_s} s)")
    v = vs[0]
    return {
        "duration_s": round(d, 2),
        "width": v.get("width"),
        "height": v.get("height"),
        "codec": v.get("codec_name"),
        "audio": bool(au),
    }


# ------------------------------------------------------------------------------------------------- motori
def _llm(kind="llm"):
    from . import offline

    try:
        return offline._ollama_model(kind)
    except offline._Skip as e:
        raise Blocked(e.message) from None


def _workflow(key):
    """Il workflow deve poter girare qui: se l'hardware non e adatto il limite e dichiarato; se manca qualcosa,
    il collaudo e bloccato con l'indicazione di cosa installare."""
    from . import compat, providers, workflow_library

    name = settings.get("workflows", key)
    try:
        wf = workflow_library.get(name)
    except StudioError:
        raise Blocked(f"workflow {name} non presente") from None
    req = compat.workflow_requirements(workflow_library.required_models(wf))
    ev = compat.evaluate(req, compat.machine())
    if ev["level"] in ("non supportato", "insufficiente"):
        raise Blocked(
            f"{name}: {ev['label'].lower()} su questo PC" + (f" ({'; '.join(ev['notes'][:2])})" if ev["notes"] else ""),
            "declared",
        )
    miss = workflow_library.missing_models(wf)
    _need(
        not miss,
        f"{name}: modelli mancanti "
        + ", ".join(Path(m).name for m in miss[:3])
        + " (installali da Modelli e hardware)",
    )
    _need(providers.comfyui().health().get("ok"), "ComfyUI non avviato o non installato")
    return name


def _piper():
    from . import providers

    h = providers.piper().health()
    _need(h.get("ok"), "Piper non installato")
    return h


def _deliverable_path(d):
    return core.resolve(d["path"])


# ------------------------------------------------------------------------------------------------- scenari automatici
def sc_core(ctx):
    from . import backup

    st = core.db_status()
    if st["integrity"] != "ok" or st["foreign_key_violations"]:
        _fail(f"database: integrita {st['integrity']}, {st['foreign_key_violations']} chiavi esterne non valide")
    expected = len(list((core.ROOT / "database" / "migrations").glob("*.sql")))
    if st["schema_version"] < expected:
        _fail(f"migrazioni applicate fino alla {st['schema_version']}, attese {expected}")
    sig = release_signature()
    if sig["ok"] is False:
        _fail("firma della release: " + (sig["reason"] or "non valida"))
    b = backup.create(kind="acceptance", include_assets=False)
    v = backup.verify(b["id"])
    if not v["ok"]:
        _fail("backup non integro")
    r = backup.restore_test(b["id"], trigger="acceptance")
    if not r["ok"]:
        _fail("prova di ripristino: " + "; ".join(r["problems"]))
    backup.delete(b["id"])
    ctx.metrics.update(schema_version=st["schema_version"], release_signature=sig["label"])
    return f"Database integro (schema {st['schema_version']}), {sig['label']}, backup e ripristino verificati"


def sc_hardware(ctx):
    from . import compat, model_manager

    hw = compat.machine(force=True)
    s = compat.summary(hw)
    b = compat.run_benchmark()
    errs = [r["test"] for r in b["results"] if r["status"] == "errore"]
    rep = compat.report(hw)
    installed = [m for m in model_manager.models(include_engines=False) if m["status"] in ("installato", "corrotto")]
    corrupt = []
    for m in installed:
        if m["type"] == "hf":
            v = model_manager.verify(m["id"])
            if not v.get("ok", True):
                corrupt.append(m["name"])
    ctx.metrics.update(
        machine=s,
        fingerprint=b["fingerprint"],
        benchmark={r["test"]: {"status": r["status"], "value": r["value"], "unit": r["unit"]} for r in b["results"]},
        profiles={p["name"]: p.get("level") for p in b["profiles"]},
        models_installed=len(installed),
        workflows={w["name"]: w["level"] for w in rep["workflows"]},
    )
    if corrupt:
        _fail("modelli corrotti: " + ", ".join(corrupt))
    if "cpu" in errs or "disk" in errs:
        _fail("prove di base non riuscite: " + ", ".join(errs))
    gpu = s["gpu"] or "nessuna GPU dedicata"
    return (
        f"{gpu}, {s['vram_gb']} GB VRAM, {s['ram_gb']} GB RAM; {len(b['results'])} prove registrate"
        + (f" ({len(errs)} con errore: {', '.join(errs)})" if errs else "")
        + f"; {len(installed)} modelli verificati"
    )


def sc_book(ctx):
    from . import book, editing, exporters

    model = _llm()
    p = ctx.project("book", "Libro", "Una guardiana del faro riceve una lettera che non avrebbe dovuto leggere")
    pid = p["id"]
    if not book.chapters(pid):
        book.architect(pid, chapters_count=3, parts_count=1)
    ch = book.chapters(pid)[0]
    t0 = time.perf_counter()
    book.write_chapter(pid, ch["id"], model=model)
    ctx.metrics["write_seconds"] = round(time.perf_counter() - t0, 1)
    editing.rewrite_pass(pid, ch["id"], "style", model=model)
    c = book.chapter(pid, ch["id"])
    words = book.words(c["text"])
    ctx.metrics["words"] = words
    if words < 300:
        _fail(f"capitolo di sole {words} parole")
    out = {d["type"]: d for d in exporters.book(pid, with_print_cover=False)}
    for t in ("book_docx", "book_pdf", "book_epub"):
        if t not in out:
            _fail(f"export mancante: {t}")
    pdf = _deliverable_path(out["book_pdf"])
    ctx.output("Libro PDF di stampa", pdf, "pdf", **check_pdf(pdf, 2))
    epub = _deliverable_path(out["book_epub"])
    ctx.output("Libro EPUB", epub, "epub", **check_zip(epub, ["META-INF/container.xml"], first="mimetype"))
    docx = _deliverable_path(out["book_docx"])
    ctx.output("Libro DOCX", docx, "docx", **check_zip(docx, ["word/document.xml"]))
    return f"Capitolo scritto e rivisto con {model} ({words} parole), DOCX, PDF ed EPUB validi"


def sc_comic(ctx):
    from . import comic_export, comics, story, visual_comics, writer

    _llm()
    _workflow("comic_panel")
    p = ctx.project("comic", "Fumetto", "Una guardiana del faro e una tempesta")
    pid = p["id"]
    ctx.share("comic", pid)
    if not story.get(pid)["characters"]:
        story.upsert_character(
            pid, {"name": "Ada", "description": "guardiana del faro, capelli rossi, impermeabile giallo"}
        )
    if not comics.pages(pid):
        comics.plan(pid, 1, 2)
    writer.write_comic_script(pid)
    page = comics.pages(pid)[0]
    t0 = time.perf_counter()
    for panel in page["panels"]:
        if not panel["asset_id"] or panel["status"] == "stale":
            visual_comics.generate_panel(pid, panel["id"])
    ctx.metrics["seconds_per_panel"] = round((time.perf_counter() - t0) / max(1, len(page["panels"])), 1)
    for i, panel in enumerate(comics.pages(pid)[0]["panels"], 1):
        a = core.one("SELECT path FROM assets WHERE id=?", (panel["asset_id"],))
        f = core.resolve(a["path"])
        ctx.output(f"Vignetta {i}", f, "image", **check_image(f, MIN_GEN_PX, MIN_GEN_PX))
    page_png = comics.compose(pid, page["id"])
    ctx.output("Tavola composta", page_png, "image", **check_image(page_png, 1500, 2000))
    out = comic_export.export_all(pid, print_pdf=True)
    cbz = core.resolve(out["cbz"]["path"])
    ctx.output("Fumetto CBZ", cbz, "zip", **check_zip(cbz, ["ComicInfo.xml"]))
    pdf = core.resolve(out["print_pdf"]["path"])
    ctx.output("Fumetto PDF di stampa", pdf, "pdf", **check_pdf(pdf, 1))
    dig = core.resolve(out["pdf"]["path"])
    ctx.output("Fumetto PDF digitale", dig, "pdf", **check_pdf(dig, 1))
    return f"{len(page['panels'])} vignette generate, tavola, PDF di stampa, PDF digitale e CBZ validi"


def sc_audio(ctx):
    from . import mixer, sound, voice

    _piper()
    p = ctx.project("audio", "Audio", "Un episodio audio sul faro")
    pid = p["id"]
    v = core.one("SELECT * FROM voices WHERE project_id=? AND name='Narratore'", (pid,)) or voice.save_voice(
        pid, {"name": "Narratore"}
    )
    take = voice.synthesize(
        pid, v["id"], "Il faro di Capo Nero si accende ogni sera alle otto. Quella notte, pero, rimase spento."
    )
    a = core.one("SELECT path FROM assets WHERE id=?", (take["asset_id"],))
    ctx.output("Voce (Piper)", core.resolve(a["path"]), "audio", **check_audio(core.resolve(a["path"]), 2))
    sfx_note = ""
    try:
        _workflow("sound_effect")
        fx = sound.generate(
            pid, {"category": "ambience", "prompt": "sea waves and wind at night", "duration": 8, "variants": 1}
        )[0]
        fa = core.one("SELECT path FROM assets WHERE id=?", (fx["asset_id"],))
        ctx.output(
            "Ambienza (Stable Audio)", core.resolve(fa["path"]), "audio", **check_audio(core.resolve(fa["path"]), 4)
        )
    except Blocked as e:
        if e.status == "failed":
            raise
        sfx_note, fx = f"; ambienza non generata ({e.message})", None
    s = mixer.create_session(pid, "Collaudo", "podcast")
    tv = mixer.add_track(pid, s["id"], "Voce", "voice")
    mixer.add_clip(pid, tv["id"], take["asset_id"], 1.0)
    if fx:
        ta = mixer.add_track(pid, s["id"], "Ambienza", "ambience")
        mixer.add_clip(pid, ta["id"], fx["asset_id"], 0.0)
    info = mixer.render(pid, s["id"])
    an = info["analysis"]
    ctx.metrics.update(lufs=an.get("integrated_lufs"), true_peak=an.get("true_peak_dbtp"), qc=info["check"]["status"])
    if info["check"]["status"] == "failed":
        _fail("QC del mix: " + "; ".join(info["check"]["problems"]))
    mix = core.resolve(info["wav"])
    ctx.output("Mix masterizzato", mix, "audio", **check_audio(mix, 3))
    return f"Voce, mix e mastering ({an.get('integrated_lufs')} LUFS, QC {info['check']['status']}){sfx_note}"


def sc_music(ctx):
    from . import music

    _workflow("music_track")
    p = ctx.project("music", "Musica")
    pid = p["id"]
    t0 = time.perf_counter()
    t = music.create(
        pid,
        {
            "prompt": "calm piano theme by the sea",
            "style": "ambient piano, gentle, warm",
            "instrumental": True,
            "duration": 30,
            "variants": 1,
        },
    )[0]
    ctx.metrics["seconds_for_30s"] = round(time.perf_counter() - t0, 1)
    f = core.resolve(core.one("SELECT path FROM assets WHERE id=?", (t["asset_id"],))["path"])
    ctx.output("Brano (30 s)", f, "audio", **check_audio(f, 25, 35))
    an = music.analyze(pid, t["id"])
    ctx.metrics.update(bpm=an.get("bpm"), key=an.get("key"), sections=len(an.get("sections") or []))
    try:
        _workflow("music_repaint")
        e = music.extend(pid, t["id"], {"seconds": 10, "where": "end", "variants": 1})[0]
        fe = core.resolve(core.one("SELECT path FROM assets WHERE id=?", (e["asset_id"],))["path"])
        ctx.output("Brano esteso (+10 s)", fe, "audio", **check_audio(fe, 35, 45))
        ext = ", estensione di 10 s"
    except Blocked as b:
        if b.status == "failed":
            raise
        ext = f"; estensione non provata ({b.message})"
    return f"Brano di 30 s generato in {ctx.metrics['seconds_for_30s']} s, analisi (BPM {an.get('bpm')}){ext}"


def sc_film(ctx):
    from . import media, screenplay, video_gen, video_qc

    _workflow("video_shot")
    p = ctx.project("film", "Film", "Una guardiana del faro e una lettera")
    pid = p["id"]
    ctx.share("film", pid)
    if not screenplay.scenes(pid):
        sc = screenplay.save(
            pid,
            {
                "int_ext": "EST.",
                "location": "Faro",
                "time_of_day": "NOTTE",
                "synopsis": "Il faro illumina il mare in tempesta.",
            },
        )
        for prompt in (
            "a lighthouse at night in a storm, cinematic wide shot",
            "close-up of the lighthouse lamp turning, cinematic",
        ):
            s = video_gen.add_shot(pid, {"prompt": prompt, "duration_s": 2, "fps": 16, "frames": 33})
            core.exec("UPDATE video_shots SET screenplay_id=? WHERE id=?", (sc["id"], s["id"]))
    t0 = time.perf_counter()
    r = video_gen.generate_all(pid)
    ctx.metrics["seconds_per_shot"] = round((time.perf_counter() - t0) / max(1, r["generated"]), 1)
    if r["errors"]:
        _fail("inquadrature non generate: " + "; ".join(str(e) for e in r["errors"][:2]))
    video_gen.to_timeline(pid)
    prev = media.render(pid, mode="preview")
    ctx.output("Anteprima del film", _deliverable_path(prev), "video", **check_video(_deliverable_path(prev), 3))
    master = media.render(pid, mode="final", preset="hd720")
    mf = _deliverable_path(master)
    chk = check_video(mf, 3)
    qc = video_qc.run(pid, mf, preset="hd720", deliverable_id=master["id"])
    ctx.metrics.update(qc=qc["status"], qc_problems=qc["problems"])
    ctx.output("Master 720p", mf, "video", **chk, qc=qc["status"])
    if qc["status"] == "failed":
        _fail("QC video: " + "; ".join(qc["problems"]))
    return (
        f"{len(video_gen.shots(pid))} inquadrature, anteprima e master 720p ({chk['duration_s']} s, QC {qc['status']})"
    )


def sc_animation(ctx):
    from . import animation, providers, screenplay, story, video_gen, voice

    _workflow("anim_character")
    p = ctx.project("animation", "Animazione", "Una volpe guardiana del faro")
    pid = p["id"]
    ch = core.one(
        "SELECT * FROM story_characters WHERE project_id=? AND name='Volpe'", (pid,)
    ) or story.upsert_character(pid, {"name": "Volpe", "description": "cartoon fox, orange fur, blue scarf"})
    front = core.one(
        "SELECT * FROM anim_sheets WHERE project_id=? AND character_id=? AND kind='view' AND "
        "item='front' AND approved=1 AND asset_id IS NOT NULL",
        (pid, ch["id"]),
    )
    if not front:
        front = animation.generate_item(pid, ch["id"], "view", "front")
        animation.approve_item(pid, front["id"])
        front = animation.get_item(pid, front["id"])
    f = core.resolve(core.one("SELECT path FROM assets WHERE id=?", (front["asset_id"],))["path"])
    ctx.output("Model sheet: vista frontale", f, "image", **check_image(f, MIN_GEN_PX, MIN_GEN_PX))
    if not screenplay.scenes(pid):
        screenplay.save(
            pid,
            {
                "int_ext": "INT.",
                "location": "Faro",
                "time_of_day": "NOTTE",
                "synopsis": "La volpe accende la lanterna.",
            },
        )
    sc = screenplay.scenes(pid)[0]
    shots = video_gen.shots(pid)
    if not shots:
        s = video_gen.add_shot(pid, {"prompt": "fox lights the lantern", "duration_s": 2})
        core.exec(
            "UPDATE video_shots SET screenplay_id=?,dialogue=? WHERE id=?",
            (sc["id"], "Volpe: Chi ha spento la luce?", s["id"]),
        )
        shots = video_gen.shots(pid)
    shot = shots[0]
    layers = animation.layers(pid, shot["id"])
    if not layers:
        layers = animation.auto_layout(pid, shot["id"])
    char = next((x for x in layers if x["type"] == "character"), None)
    _need(char, "nessun livello del personaggio nell'inquadratura")
    engine = "rhubarb" if providers.rhubarb().health().get("ok") else "energy"
    note = "" if engine == "rhubarb" else " (Rhubarb non installato: lip sync dall'energia della voce)"
    _piper()
    v = core.one("SELECT * FROM voices WHERE project_id=? AND name='Volpe'", (pid,)) or voice.save_voice(
        pid, {"name": "Volpe"}
    )
    take = voice.synthesize(pid, v["id"], "Chi ha spento la luce del faro?")
    l = animation.lipsync(pid, char["id"], take["asset_id"], offset=0.2, engine=engine)
    ctx.metrics.update(lipsync_engine=l["lipsync"]["engine"], mouth_cues=len(l["lipsync"]["cues"]))
    if len(l["lipsync"]["cues"]) < 3:
        _fail("lip sync con meno di 3 bocche")
    an = animation.animatic(pid)
    af = _deliverable_path(an)
    ctx.output("Animatic", af, "video", **check_video(af, 1.5, need_audio=True))
    return f"Model sheet, livelli, lip sync ({l['lipsync']['engine']}, {len(l['lipsync']['cues'])} bocche) e animatic{note}"


def sc_game(ctx):
    from . import game_builder, game_design, providers

    p = ctx.project("videogame", "Gioco", "Un enigma nel faro")
    pid = p["id"]
    game_design.save_gdd(pid, {"template": "puzzle"})
    if not core.one("SELECT id FROM game_entities WHERE project_id=? AND kind='level'", (pid,)):
        game_design.generate_level(pid, "puzzle", name="Collaudo", seed=3)
    r = game_builder.build(pid, "puzzle")
    qa = {c[0]: c[1] for c in r["qa"]["checks"]}
    ctx.metrics["qa"] = qa
    z = _deliverable_path(r)
    ctx.output("Progetto Godot", z, "zip", **check_zip(z, ["project.godot", "main.tscn"]))
    bad = [k for k, v in qa.items() if v == "failed"]
    if bad:
        _fail("QA del gioco: " + ", ".join(bad))
    _need(providers.godot().exe(), "Godot non installato: la prova a runtime non e stata eseguita")
    if qa.get("game_runtime") != "passed":
        _fail("il gioco non parte in Godot")
    return f"Gioco puzzle costruito, QA statico e a runtime in Godot superati ({len(qa)} controlli)"


def sc_dependencies(ctx):
    from . import dependencies, quality, story

    pid = ctx.shared("comic")
    _need(pid, "serve prima lo scenario Fumetto (le vignette da invalidare)")
    ada = core.one("SELECT * FROM story_characters WHERE project_id=? AND name='Ada'", (pid,))
    _need(ada, "personaggio Ada non trovato nel progetto del fumetto")
    _workflow("comic_panel")
    before = dict(ada)
    after = story.upsert_character(
        pid,
        {"id": ada["id"], "name": "Ada", "description": (ada["description"] or "") + ", cicatrice sul sopracciglio"},
    )
    marked = dependencies.character_changed(pid, before, after)
    stale = dependencies.stale_items(pid)
    ctx.metrics["stale_after_change"] = len(stale)
    if not stale:
        _fail("cambiare il personaggio non ha segnato nulla da aggiornare")
    r = dependencies.regenerate(pid, limit=10)
    rest = dependencies.stale_items(pid)
    left = [i for i in rest if i["regenerable"]]
    manual = sorted({i["type"] for i in rest if not i["regenerable"]})  # es. export da rifare a mano
    ctx.metrics.update(
        regenerated=len(r["regenerated"]), errors=len(r["errors"]), still_stale=len(left), to_redo_by_hand=manual
    )
    if r["errors"] or left:
        _fail(
            f"rigenerazione incompleta: {len(r['errors'])} errori, {len(left)} elementi ancora da aggiornare"
            + (f" ({r['errors'][0]['error']})" if r["errors"] else "")
        )
    q = quality.run(pid)
    ctx.metrics["quality_passed"] = q["passed"]
    extra = f"; da rifare con un nuovo export: {', '.join(manual)}" if manual else ""
    qc = "superato" if q["passed"] else "con avvisi"
    return f"{len(marked)} elementi segnati, {len(r['regenerated'])} rigenerati, QC di progetto {qc}{extra}"


def sc_director(ctx):
    from . import director, video_gen

    _llm()
    pid = ctx.shared("film")
    _need(pid, "serve prima lo scenario Film")
    before = video_gen.shots(pid)
    total0 = sum(float(s["duration_s"]) for s in before)
    pl = director.plan(pid, "Nel film allunga di 2 secondi la scena del faro")
    tools = [a["tool"] for a in pl["actions"]]
    ctx.metrics.update(planner=pl["planner"], tools=tools)
    if "film_scene_extend" not in tools:
        _fail(f"la regia non ha capito la richiesta (azioni proposte: {', '.join(tools) or 'nessuna'})")
    director.apply(pid, pl["id"])
    director.execute(pid, pl["id"])
    d = director.get_plan(pid, pl["id"])
    if d["status"] != "applied":
        _fail("piano non applicato: " + "; ".join(a.get("result", "") for a in d["actions"] if a["status"] == "failed"))
    total1 = sum(float(s["duration_s"]) for s in video_gen.shots(pid))
    if total1 <= total0:
        _fail("la scena non risulta piu lunga")
    director.undo(pid, pl["id"])
    total2 = sum(float(s["duration_s"]) for s in video_gen.shots(pid))
    if abs(total2 - total0) > 0.01:
        _fail("l'annullamento non ha ripristinato la durata")
    return f"Richiesta capita ({pl['planner']}), scena da {total0:g} a {total1:g} s, annullamento verificato"


def sc_offline_run(ctx):
    from . import offline

    r = offline.verify(heavy=True)
    ctx.metrics.update(
        summary=r["summary"],
        network_attempts=r["network_attempts"],
        functions={x["function"]: x["status"] for x in r["results"]},
    )
    failed = [x["label"] for x in r["results"] if x["status"] == "failed"]
    if failed or r["network_attempts"]:
        _fail(
            "con la rete staccata non funzionano: "
            + ", ".join(failed)
            + (f"; {r['network_attempts']} tentativi di connessione" if r["network_attempts"] else "")
        )
    ok = r["summary"].get("ok", 0)
    return f"{ok} funzioni provate senza rete, nessun tentativo di connessione esterna"


# ------------------------------------------------------------------------------------------------- controlli dei passi guidati
def _net_is_down():
    for host, port in (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443)):
        try:
            with socket.create_connection((host, port), timeout=3):
                return False, f"la rete risponde ancora ({host})"
        except OSError:
            continue
    return True, "nessuna connessione verso Internet"


def ck_network_down(run, step):
    return _net_is_down()


def ck_desktop(run, step):
    from . import session

    h = session.health()
    if os.environ.get("LACS_DESKTOP") != "1":
        return False, "lo Studio non risulta avviato dall'app LACS.exe"
    return True, f"app desktop attiva, backend {h['version']} pronto"


def _launch_lines(name):
    f = settings.path("logs") / f"{name}.log"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("==== ") and f" avvio {name} " in line + " ":
            try:
                out.append(datetime.fromisoformat(line.split()[1]))
            except ValueError:
                pass
    return out


def ck_worker_restarted(run, step):
    since = datetime.fromisoformat(step.get("started_at") or run["started_at"])
    starts = [t for t in _launch_lines("worker") if t.astimezone(timezone.utc) > since.astimezone(timezone.utc)]
    return (
        bool(starts),
        (
            "il supervisore ha riavviato il worker"
            if starts
            else "nessun riavvio del worker registrato "
            "dopo l'inizio del passo: termina 'python' del worker da Gestione attivita e riprova"
        ),
    )


def ck_recovery(run, step):
    from . import session

    r = session.recovery(force_check=True)
    if not r["unclean_previous"]:
        return False, "l'ultimo avvio non segnala una chiusura anomala"
    return (
        r["db_ok"],
        "recovery dopo la chiusura forzata: database integro" if r["db_ok"] else "recovery: database danneggiato",
    )


def _external_categories():
    """Categorie su un disco diverso da quello del database (un SSD USB su Windows risulta spesso 'interno')."""
    from . import storage

    cats = storage.overview()["categories"]
    db = next((c for c in cats if c["kind"] == "database"), {})
    db_root = (db.get("volume") or {}).get("root")
    out = []
    for c in cats:
        v = c.get("volume")
        if c["kind"] != "database" and v and (v.get("type") in ("rimovibile", "rete") or v.get("root") != db_root):
            out.append(c)
    return out


def ck_storage_moved(run, step):
    ext = [c for c in _external_categories() if c["kind"] in ("assets", "models", "exports", "backups")]
    if not ext:
        return False, "nessuna cartella su un disco esterno: spostala da Dischi e offline"
    step["data"] = {"categories": [c["kind"] for c in ext]}
    return True, "su disco esterno: " + ", ".join(c["label"] for c in ext)


def ck_storage_unplugged(run, step):
    cats = (run["steps_data"].get("storage_moved") or {}).get("categories") or ["assets"]
    off = [c for c in cats if settings.offline_reason(c)]
    return (
        bool(off),
        "categorie scollegate riconosciute: " + ", ".join(off) if off else "il disco risulta ancora collegato",
    )


def ck_storage_back(run, step):
    from . import storage

    cats = (run["steps_data"].get("storage_moved") or {}).get("categories") or ["assets"]
    off = [c for c in cats if settings.offline_reason(c)]
    if off:
        cand = [x for c in off for x in storage.relink_candidates(c)]
        hint = " (il disco ha un'altra lettera: usa RICOLLEGA in Dischi e offline)" if cand else ""
        return False, "ancora scollegate: " + ", ".join(off) + hint
    st = core.db_status()
    return (st["integrity"] == "ok", "disco di nuovo disponibile, database integro")


def _log_has(name, start, ok, bad):
    """Esito dell'ultima esecuzione dell'installer letto dal suo log (trascrizione di PowerShell)."""
    f = settings.path("logs") / name
    if not f.exists():
        return False, f"{name} non trovato: l'installer non e stato eseguito con questi dati"
    txt = f.read_text(encoding="utf-8", errors="replace")
    k = txt.rfind(start)
    last = txt[k:] if k >= 0 else txt[-20000:]
    if bad in last:
        return False, f"{name}: l'ultima esecuzione non e stata completata (vedi il log)"
    if ok in last:
        return True, f"{name}: ultima esecuzione completata"
    return False, f"{name}: esito dell'ultima esecuzione non trovato"


def ck_install(run, step):
    return _log_has("install.log", "- INSTALLAZIONE", "INSTALLAZIONE COMPLETATA", "INSTALLAZIONE NON COMPLETATA")


def ck_update(run, step):
    return _log_has("update.log", "- AGGIORNAMENTO", "AGGIORNAMENTO COMPLETATO", "AGGIORNAMENTO NON COMPLETATO")


def ck_reinstalled(run, step):
    """Disinstallato conservando i progetti e reinstallato: i progetti del collaudo ci sono ancora."""
    ok, msg = _log_has("uninstall.log", "- DISINSTALLAZIONE", "DISINSTALLAZIONE COMPLETATA", "DISINSTALLAZIONE NON")
    if not ok:
        return False, msg
    ok, msg = ck_install(run, step)
    if not ok:
        return False, msg
    un = (settings.path("logs") / "uninstall.log").stat().st_mtime
    ins = (settings.path("logs") / "install.log").stat().st_mtime
    if ins < un:
        return False, "dopo la disinstallazione non risulta una nuova installazione"
    n = core.one("SELECT COUNT(*) n FROM acceptance_projects WHERE run_id=?", (run["id"],))["n"]
    left = core.one(
        "SELECT COUNT(*) n FROM acceptance_projects a JOIN projects p ON p.id=a.project_id WHERE a.run_id=?",
        (run["id"],),
    )["n"]
    return left == n, f"disinstallato e reinstallato; progetti di prova conservati {left} su {n}"


CHECKS = {
    "network_down": ck_network_down,
    "desktop": ck_desktop,
    "worker_restarted": ck_worker_restarted,
    "recovery": ck_recovery,
    "storage_moved": ck_storage_moved,
    "storage_unplugged": ck_storage_unplugged,
    "storage_back": ck_storage_back,
    "install": ck_install,
    "update": ck_update,
    "reinstalled": ck_reinstalled,
}


# ------------------------------------------------------------------------------------------------- catalogo degli scenari
def _s(label, phases, benches, about, auto=None, steps=(), review=False, optional=()):
    return {
        "label": label,
        "phases": phases,
        "benches": benches,
        "optional": optional,
        "about": about,
        "auto": auto,
        "steps": list(steps),
        "review": review,
    }


def _st(sid, text, check=None):
    return {"id": sid, "text": text, "check": check}


SCENARIOS = {
    "core": _s(
        "Core, database e backup",
        ["P0"],
        ["msi", "ryzen", "terzo"],
        "Integrita del database, migrazioni, firma della release installata, backup e prova di ripristino.",
        auto=sc_core,
    ),
    "hardware": _s(
        "Hardware, modelli e profili",
        ["P9"],
        ["msi", "ryzen", "terzo"],
        "Rilevamento dell'hardware, prove di CPU, disco, FFmpeg, LLM e immagine, verifica SHA-256 dei "
        "modelli installati, compatibilita di workflow e profili.",
        auto=sc_hardware,
    ),
    "book": _s(
        "Libro",
        ["P1"],
        ["msi", "ryzen"],
        "Story Architect, scrittura e revisione di un capitolo con Ollama, "
        "export DOCX, PDF di stampa ed EPUB verificati.",
        auto=sc_book,
        review=True,
        optional=["terzo"],
    ),
    "comic": _s(
        "Fumetto",
        ["P2"],
        ["msi", "ryzen"],
        "Sceneggiatura, 2 vignette con ComfyUI, tavola composta, " "PDF di stampa e CBZ verificati.",
        auto=sc_comic,
        review=True,
    ),
    "audio": _s(
        "Voce e audio",
        ["P3"],
        ["msi", "ryzen"],
        "Voce con Piper, ambienza con Stable Audio, mix con " "mastering e QC (loudness e true peak).",
        auto=sc_audio,
        review=True,
    ),
    "music": _s(
        "Musica",
        ["P4"],
        ["msi", "ryzen"],
        "Brano di 30 s con ACE-Step, analisi, estensione di 10 s.",
        auto=sc_music,
        review=True,
    ),
    "film": _s(
        "Film e video",
        ["P5"],
        ["msi", "ryzen"],
        "Due inquadrature con Wan, montaggio, anteprima e master " "720p con QC video.",
        auto=sc_film,
        review=True,
    ),
    "animation": _s(
        "Animazione",
        ["P6"],
        ["msi", "ryzen"],
        "Model sheet, livelli, lip sync con Rhubarb su una voce " "Piper, animatic con audio.",
        auto=sc_animation,
        review=True,
    ),
    "game": _s(
        "Videogioco",
        ["P7"],
        ["msi", "ryzen"],
        "Gioco puzzle costruito per Godot 4 con QA statico e prova a " "runtime senza finestra.",
        auto=sc_game,
        review=True,
        optional=["terzo"],
    ),
    "dependencies": _s(
        "Dipendenze e QC",
        ["P8"],
        ["msi"],
        "Personaggio modificato: le vignette diventano da " "aggiornare, si rigenerano solo quelle, QC di progetto.",
        auto=sc_dependencies,
        optional=["ryzen"],
    ),
    "director": _s(
        "Regia unica",
        ["P8"],
        ["msi"],
        'La regia capisce "allunga la scena del faro" con il modello ' "locale, applica, verifica e annulla.",
        auto=sc_director,
        optional=["ryzen"],
    ),
    "desktop": _s(
        "App desktop e recovery",
        ["P10"],
        ["msi", "terzo"],
        "Avvio da LACS.exe, area di notifica, "
        "riavvio automatico di un servizio, recovery dopo una chiusura forzata.",
        steps=[
            _st(
                "desktop", "Avvia lo Studio con LACS.exe (non con AVVIA.bat) e apri questa pagina dall'app.", "desktop"
            ),
            _st("tray", "Chiudi la finestra con la X: l'icona resta nell'area di notifica; riaprila da li."),
            _st(
                "worker_restarted",
                "Premi INIZIA, poi in Gestione attivita termina il processo python del "
                "worker (riga di comando con backend.app.worker): entro pochi secondi deve ripartire. "
                "Poi premi VERIFICA.",
                "worker_restarted",
            ),
            _st(
                "recovery",
                "Termina LACS.exe e StudioLauncher.exe da Gestione attivita (chiusura forzata), "
                "riapri LACS.exe e torna qui: lo Studio deve segnalare il recovery con database integro.",
                "recovery",
            ),
            _st(
                "quit",
                "Esci dal menu dell'area di notifica: nessun processo python, ollama o ComfyUI "
                "deve restare in Gestione attivita. Riapri l'app e segna l'esito.",
            ),
        ],
        optional=["ryzen"],
    ),
    "offline": _s(
        "Funzionamento offline",
        ["P11"],
        ["msi"],
        "Con la rete staccata: chat, RAG, libro, fumetto, audio, "
        "musica, video, animazione, gioco, export, backup e ripristino, con le generazioni pesanti.",
        auto=sc_offline_run,
        steps=[
            _st("network_down", "Stacca Wi-Fi e cavo di rete (modalita aereo), poi premi VERIFICA.", "network_down"),
        ],
        optional=["ryzen"],
    ),
    "storage": _s(
        "Disco esterno",
        ["P11"],
        ["msi"],
        "Spostamento su SSD esterno, scollegamento, ricollegamento e " "integrita.",
        steps=[
            _st(
                "storage_moved",
                "Da Dischi e offline sposta la categoria Asset (o Modelli) su un SSD "
                "esterno, con la verifica SHA-256.",
                "storage_moved",
            ),
            _st(
                "storage_unplugged",
                "Scollega il disco con lo Studio aperto: la categoria deve risultare "
                "scollegata senza errori. Premi VERIFICA.",
                "storage_unplugged",
            ),
            _st(
                "storage_back",
                "Ricollega il disco (anche con un'altra lettera: in quel caso usa RICOLLEGA "
                "in Dischi e offline) e premi VERIFICA.",
                "storage_back",
            ),
        ],
        optional=["ryzen"],
    ),
    "install": _s(
        "Installazione, aggiornamento, disinstallazione",
        ["P0", "P11"],
        ["terzo", "msi"],
        "Installazione pulita con INSTALLA.bat, primo avvio, AGGIORNA.bat da una versione precedente, "
        "DISINSTALLA.bat conservando i progetti e reinstallazione.",
        steps=[
            _st(
                "install",
                "Su un PC senza lo Studio esegui INSTALLA.bat dallo zip firmato e segui le " "domande fino alla fine.",
                "install",
            ),
            _st(
                "onboarding",
                "Al primo avvio: lo Studio riconosce GPU, RAM e profilo consigliato e la "
                "pagina Modelli e hardware mostra cosa e compatibile. Segna l'esito.",
            ),
            _st(
                "update",
                "Esegui AGGIORNA.bat con lo zip di una release successiva (o la stessa): "
                "l'aggiornamento verifica la firma e conserva dati e impostazioni.",
                "update",
            ),
            _st(
                "reinstalled",
                "Genera prima il rapporto, poi esegui DISINSTALLA.bat (senza rimuovere i "
                "progetti) e reinstalla con INSTALLA.bat: i progetti del collaudo devono esserci ancora.",
                "reinstalled",
            ),
        ],
        optional=["ryzen"],
    ),
}
assert all(s["auto"] or s["steps"] for s in SCENARIOS.values())
assert all(st["check"] in (None, *CHECKS) for s in SCENARIOS.values() for st in s["steps"])


# ------------------------------------------------------------------------------------------------- prontezza
def _rq_llm():
    return _llm()


def _rq_wf(key):
    return lambda: _workflow(key)


def _rq_piper():
    _piper()
    return "Piper"


def _rq_godot():
    from . import providers

    _need(providers.godot().exe(), "Godot non installato")
    return "Godot"


def _rq_rhubarb():
    from . import providers

    _need(providers.rhubarb().health().get("ok"), "Rhubarb non installato (il lip sync usera l'energia della voce)")
    return "Rhubarb"


# cosa serve a ogni scenario: (etichetta, controllo, profilo da installare, obbligatorio)
REQUIREMENTS = {
    "book": [("Modello linguistico (Ollama)", _rq_llm, "CORE", True)],
    "comic": [
        ("Modello linguistico (Ollama)", _rq_llm, "CORE", True),
        ("Immagini SDXL (ComfyUI)", _rq_wf("comic_panel"), "COMIC", True),
    ],
    "audio": [
        ("Voci Piper", _rq_piper, "AUDIO", True),
        ("Effetti e ambienze Stable Audio", _rq_wf("sound_effect"), "AUDIO", False),
    ],
    "music": [
        ("Musica ACE-Step", _rq_wf("music_track"), "MUSIC", True),
        ("Estensione ACE-Step (repaint)", _rq_wf("music_repaint"), "MUSIC", False),
    ],
    "film": [("Video Wan 2.1 (ComfyUI)", _rq_wf("video_shot"), "VIDEO", True)],
    "animation": [
        ("Model sheet SDXL + OpenPose", _rq_wf("anim_character"), "ANIMATION", True),
        ("Voci Piper", _rq_piper, "AUDIO", True),
        ("Rhubarb Lip Sync", _rq_rhubarb, "ANIMATION", False),
    ],
    "game": [("Godot 4", _rq_godot, "GAME", True)],
    "dependencies": [("Immagini SDXL (ComfyUI)", _rq_wf("comic_panel"), "COMIC", True)],
    "director": [("Modello linguistico (Ollama)", _rq_llm, "CORE", True)],
}


def readiness(bench: str) -> dict:
    """Prima del collaudo: per ogni scenario, cosa manca su questo PC e quale profilo installare (nessuna prova)."""
    if bench not in BENCHES:
        raise InvalidInput(f"Banco di prova sconosciuto: {bench}")
    cache, out = {}, []
    for sid, s in SCENARIOS.items():
        if bench not in s["benches"] and bench not in s["optional"]:
            continue
        items = []
        for label, fn, profile, required in REQUIREMENTS.get(sid, []):
            if label not in cache:
                try:
                    fn()
                    cache[label] = ("ok", "pronto")
                except Blocked as e:
                    cache[label] = (e.status, e.message)
                except Exception as e:  # noqa: BLE001
                    cache[label] = ("blocked", str(e)[:200])
            st, msg = cache[label]
            items.append({"label": label, "status": st, "message": msg, "profile": profile, "required": required})
        req = [i for i in items if i["required"]]
        state = "ready"
        if any(i["status"] == "blocked" for i in req):
            state = "blocked"
        elif any(i["status"] == "declared" for i in req):
            state = "declared"
        out.append(
            {"scenario": sid, "label": s["label"], "required": bench in s["benches"], "state": state, "items": items}
        )
    missing = sorted({i["profile"] for x in out for i in x["items"] if i["status"] == "blocked" and i["required"]})
    return {
        "bench": bench,
        "scenarios": out,
        "ready": sum(1 for x in out if x["state"] != "blocked"),
        "total": len(out),
        "profiles_to_install": missing,
        "advice": (
            "Tutto pronto: puoi iniziare."
            if not missing
            else "Prima del collaudo installa i profili "
            + ", ".join(missing)
            + " (AGGIORNA.bat -Profili "
            + ",".join(missing)
            + ", oppure da Modelli e hardware)."
        ),
    }


# ------------------------------------------------------------------------------------------------- esecuzioni
def release_signature() -> dict:
    """Firma della copia installata (manifest + firma RSA): ok, non firmata (copia di sviluppo) o non valida."""
    import importlib.util

    root = core.ROOT
    tool = root / "tools" / "release_sign.py"
    key = root / "installer" / "release_key.json"
    if not (root / "RELEASE_MANIFEST.json").exists() or not tool.exists() or not key.exists():
        return {"ok": None, "label": "copia di sviluppo (non firmata)", "reason": None}
    spec = importlib.util.spec_from_file_location("lacs_release_sign", tool)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    pub = json.loads(key.read_text(encoding="utf-8"))
    r = mod.verify_release(root, pub)
    fp = pub.get("fingerprint") or ""
    return {
        "ok": r["ok"],
        "label": f"release {r.get('version')} firmata ({fp[:9]}...)" if r["ok"] else "firma non valida",
        "reason": r.get("reason"),
        "fingerprint": fp,
    }


def suggest_bench() -> str:
    from . import compat

    s = compat.summary(compat.machine())
    if s["vendor"] == "NVIDIA":
        return "msi"
    if s["vendor"] == "AMD":
        return "ryzen"
    return "terzo"


def _run_row(r):
    if not r:
        return None
    d = dict(r)
    d["machine"] = json.loads(d.pop("machine_json") or "{}")
    d["steps_data"] = json.loads(d.pop("steps_data_json") or "{}")
    return d


def _res_row(r):
    d = dict(r)
    for k in ("metrics", "outputs", "steps"):
        d[k] = json.loads(d.pop(k + "_json") or ("[]" if k != "metrics" else "{}"))
    d["status_label"] = STATUS_LABEL.get(d["status"], d["status"])
    return d


def create_run(bench: str, note: str = "") -> dict:
    from . import compat

    if bench not in BENCHES:
        raise InvalidInput(f"Banco di prova sconosciuto: {bench}")
    hw = compat.machine(force=True)
    rid = core.uid()
    core.exec(
        "INSERT INTO acceptance_runs(id,bench,origin,version,machine_json,fingerprint,status,note,started_at,"
        "steps_data_json) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            rid,
            bench,
            "local",
            settings.app_version(),
            json.dumps(compat.summary(hw)),
            compat.fingerprint(hw),
            "open",
            note[:500],
            core.now(),
            "{}",
        ),
    )
    for sid, s in SCENARIOS.items():
        if bench in s["benches"] or bench in s["optional"]:
            steps = [{"id": st["id"], "status": "pending", "note": "", "message": ""} for st in s["steps"]]
            core.exec(
                "INSERT INTO acceptance_results(id,run_id,scenario,required,status,steps_json,metrics_json,"
                "outputs_json) VALUES(?,?,?,?,?,?,?,?)",
                (core.uid(), rid, sid, int(bench in s["benches"]), "pending", json.dumps(steps), "{}", "[]"),
            )
    core.audit(None, "acceptance.run_created", {"run": rid, "bench": bench})
    return get_run(rid)


def _settle_interrupted(r):
    """Scenari rimasti 'in coda' o 'in corso' quando il lavoro non c'e piu (errore, worker fermato): da rifare."""
    job = core.one("SELECT status,error FROM jobs WHERE id=?", (r["last_job"],)) if r.get("last_job") else None
    if job and job["status"] in ("pending", "running", "retrying"):
        return
    why = "Interrotto: " + ((job or {}).get("error") or "il lavoro non e stato completato") + ". Rieseguilo."
    core.exec(
        "UPDATE acceptance_results SET status='failed',message=? WHERE run_id=? AND status IN ('queued','running')",
        (why[:500], r["id"]),
    )


def get_run(rid) -> dict:
    r = _run_row(core.one("SELECT * FROM acceptance_runs WHERE id=?", (rid,)))
    if not r:
        raise NotFound("Collaudo non trovato")
    if r["origin"] == "local" and core.one(
        "SELECT 1 FROM acceptance_results WHERE run_id=? AND status IN ('queued','running')", (rid,)
    ):
        _settle_interrupted(r)
    res = [_res_row(x) for x in core.rows("SELECT * FROM acceptance_results WHERE run_id=? ORDER BY rowid", (rid,))]
    for x in res:
        s = SCENARIOS.get(x["scenario"], {})
        x.update(
            label=s.get("label", x["scenario"]),
            about=s.get("about", ""),
            phases=s.get("phases", []),
            kind="guidato" if s.get("steps") else "automatico",
            has_auto=bool(s.get("auto")),
            needs_review=bool(s.get("review")),
        )
        texts = {st["id"]: st for st in s.get("steps", [])}
        for st in x["steps"]:
            st["text"] = texts.get(st["id"], {}).get("text", "")
            st["auto_check"] = bool(texts.get(st["id"], {}).get("check"))
    r["results"] = res
    r["bench_label"] = BENCHES.get(r["bench"], {}).get("label", r["bench"])
    req = [x for x in res if x["required"]]
    r["summary"] = {s: sum(1 for x in res if x["status"] == s) for s in STATUS_LABEL}
    r["required_ok"] = sum(1 for x in req if _accepted(x))
    r["required_total"] = len(req)
    r["accepted"] = bool(req) and r["required_ok"] == len(req)
    return r


def _accepted(x) -> bool:
    if x["status"] not in OK_STATUSES:
        return False
    if x.get("needs_review") and x["status"] == "passed":
        return x.get("review") == "approved"
    return True


def runs() -> list[dict]:
    out = []
    for r in core.rows("SELECT * FROM acceptance_runs ORDER BY started_at DESC LIMIT 50"):
        g = get_run(r["id"])
        g.pop("results")
        out.append(g)
    return out


def _result(rid, sid):
    x = core.one("SELECT * FROM acceptance_results WHERE run_id=? AND scenario=?", (rid, sid))
    if not x:
        raise NotFound("Scenario non previsto per questo banco di prova")
    return _res_row(x)


def _open_run(rid):
    r = get_run(rid)
    if r["origin"] != "local":
        raise InvalidInput("Un rapporto importato non si modifica: rifai il collaudo su quel PC")
    return r


def enqueue(rid, scenarios: list[str] | None = None) -> dict:
    """Mette in coda gli scenari automatici (tutti quelli da fare, o quelli indicati)."""
    r = _open_run(rid)
    todo = []
    for x in r["results"]:
        s = SCENARIOS[x["scenario"]]
        if not s["auto"] or (scenarios and x["scenario"] not in scenarios):
            continue
        if not scenarios and x["status"] not in ("pending", "failed", "blocked"):
            continue
        if any(st["status"] != "passed" for st in x["steps"]):
            if scenarios:
                raise InvalidInput(f"{s['label']}: completa prima i passi guidati")
            continue
        todo.append(x["scenario"])
    if not todo:
        raise InvalidInput("Nessuno scenario automatico da eseguire")
    for sid in todo:
        core.exec("UPDATE acceptance_results SET status='queued',message='' WHERE run_id=? AND scenario=?", (rid, sid))
    job = core.enqueue(None, QUEUE, "acceptance.run", {"run_id": rid, "scenarios": todo}, priority=40)
    core.exec("UPDATE acceptance_runs SET last_job=? WHERE id=?", (job["id"], rid))
    return {"job_id": job["id"], "queued": todo}


def run_job(job: dict) -> dict:
    payload = json.loads(job["payload_json"] or "{}")
    # ripreso dopo un riavvio del worker: si rifanno solo gli scenari non ancora conclusi
    return execute(payload["run_id"], payload["scenarios"], only_open=True)


class _VramSampler:
    """Picco di VRAM usata (somma delle GPU NVIDIA) durante uno scenario; non disponibile per AMD su Windows."""

    def __init__(self):
        from . import hardware

        self.hw, self.peak, self.stop_ev = hardware, None, threading.Event()
        self.t = None

    def _loop(self):
        while not self.stop_ev.is_set():
            try:
                g = self.hw.nvidia_gpus()
                if g:
                    used = sum(x["vram_total_gb"] - x["vram_free_gb"] for x in g)
                    self.peak = max(self.peak or 0, round(used, 2))
            except Exception:  # noqa: BLE001
                pass
            self.stop_ev.wait(2)

    def __enter__(self):
        if self.hw.nvidia_gpus():
            self.t = threading.Thread(target=self._loop, daemon=True)
            self.t.start()
        return self

    def __exit__(self, *a):
        self.stop_ev.set()
        if self.t:
            self.t.join(timeout=5)


def execute(rid, scenarios: list[str], only_open: bool = False) -> dict:
    get_run(rid)
    done = {}
    for sid in scenarios:
        s = SCENARIOS.get(sid)
        if not s or not s["auto"]:
            continue
        if only_open and _result(rid, sid)["status"] not in ("queued", "running"):
            continue
        ctx = Ctx(rid)
        core.exec(
            "UPDATE acceptance_results SET status='running',started_at=?,message='' WHERE run_id=? AND scenario=?",
            (core.now(), rid, sid),
        )
        t0 = time.perf_counter()
        with _VramSampler() as vs:
            try:
                msg, status = s["auto"](ctx), "passed"
            except Blocked as e:
                msg, status = e.message, e.status
            except StudioError as e:
                msg, status = e.message + (f" - {e.hint}" if e.hint else ""), "failed"
            except Exception as e:  # noqa: BLE001 - esito registrato nel rapporto
                msg, status = f"Errore interno: {type(e).__name__}: {e}", "failed"
        if vs.peak is not None:
            ctx.metrics["vram_peak_gb"] = vs.peak
        secs = round(time.perf_counter() - t0, 1)
        core.exec(
            "UPDATE acceptance_results SET status=?,message=?,seconds=?,metrics_json=?,outputs_json=?,finished_at=?,"
            "review=NULL,review_note='' WHERE run_id=? AND scenario=?",
            (
                status,
                str(msg)[:2000],
                secs,
                json.dumps(ctx.metrics, default=str),
                json.dumps(ctx.outputs),
                core.now(),
                rid,
                sid,
            ),
        )
        done[sid] = status
    core.audit(None, "acceptance.executed", {"run": rid, "results": done})
    return {"run_id": rid, "results": done}


def step(rid, sid, step_id, action: str, note: str = "") -> dict:
    """Passo guidato: start (segna l'inizio), check (controllo automatico), pass / fail (esito dato dall'utente)."""
    run = _open_run(rid)
    x = _result(rid, sid)
    spec = next((st for st in SCENARIOS[sid]["steps"] if st["id"] == step_id), None)
    if not spec:
        raise NotFound("Passo non trovato")
    stp = next(st for st in x["steps"] if st["id"] == step_id)
    stp["note"] = (note or stp.get("note") or "")[:1000]
    if action == "start":
        stp.update(status="running", started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), message="")
    elif action == "check":
        if not spec["check"]:
            raise InvalidInput("Questo passo non ha un controllo automatico: segna tu l'esito")
        ok, msg = CHECKS[spec["check"]](run, stp)
        stp.update(status="passed" if ok else "failed", message=msg, checked_at=core.now())
        if ok and stp.get("data"):
            run["steps_data"][step_id] = stp["data"]
            core.exec("UPDATE acceptance_runs SET steps_data_json=? WHERE id=?", (json.dumps(run["steps_data"]), rid))
    elif action in ("pass", "fail"):
        if spec["check"] and action == "pass":
            raise InvalidInput("Questo passo si conferma con VERIFICA (controllo automatico)")
        stp.update(status="passed" if action == "pass" else "failed", message="esito indicato dall'utente")
    else:
        raise InvalidInput("Azione non valida")
    steps = x["steps"]
    status = x["status"]
    if any(st["status"] == "failed" for st in steps):
        status = "failed"
    elif all(st["status"] == "passed" for st in steps):
        status = "pending" if SCENARIOS[sid]["auto"] and x["status"] in ("pending", "failed") else "passed"
        if not SCENARIOS[sid]["auto"]:
            status = "passed"
    else:
        status = "pending" if status in ("failed", "passed") else status
    msg = (
        next((st["message"] for st in steps if st["status"] == "failed"), x["message"])
        if status == "failed"
        else (
            "passi guidati completati" + (": ora esegui la parte automatica" if SCENARIOS[sid]["auto"] else "")
            if all(st["status"] == "passed" for st in steps)
            else x["message"]
        )
    )
    core.exec(
        "UPDATE acceptance_results SET steps_json=?,status=?,message=? WHERE run_id=? AND scenario=?",
        (json.dumps(steps), status, msg, rid, sid),
    )
    return get_run(rid)


def skip(rid, sid, note) -> dict:
    _open_run(rid)
    _result(rid, sid)
    if not (note or "").strip():
        raise InvalidInput("Scrivi il motivo per cui salti lo scenario")
    core.exec(
        "UPDATE acceptance_results SET status='skipped',message=? WHERE run_id=? AND scenario=?",
        (note.strip()[:500], rid, sid),
    )
    return get_run(rid)


def review(rid, sid, verdict: str, note: str = "") -> dict:
    """Giudizio dell'utente sul risultato creativo (sez. 45: qualita dimostrata con criteri del vertical)."""
    _open_run(rid)
    x = _result(rid, sid)
    if verdict not in REVIEW_LABEL:
        raise InvalidInput("Giudizio non valido")
    if x["status"] != "passed":
        raise InvalidInput("Si giudica solo uno scenario superato")
    if verdict == "rejected" and not (note or "").strip():
        raise InvalidInput("Scrivi cosa non va: serve per correggere")
    core.exec(
        "UPDATE acceptance_results SET review=?,review_note=? WHERE run_id=? AND scenario=?",
        (verdict, (note or "")[:1500], rid, sid),
    )
    return get_run(rid)


def close_run(rid) -> dict:
    r = _open_run(rid)
    core.exec("UPDATE acceptance_runs SET status='closed',finished_at=? WHERE id=?", (core.now(), rid))
    core.audit(None, "acceptance.closed", {"run": rid, "accepted": r["accepted"]})
    return get_run(rid)


def output_file(rid, sid, index: int) -> Path:
    x = _result(rid, sid)
    if not 0 <= index < len(x["outputs"]):
        raise NotFound("File non trovato")
    p = Path(x["outputs"][index]["path"])
    if not p.exists():
        raise NotFound("Il file non c'e piu (progetto di prova eliminato?)")
    return p


def delete_projects(rid) -> dict:
    """Elimina i progetti di prova di un collaudo (dopo averli giudicati): il rapporto resta."""
    ids = [r["project_id"] for r in core.rows("SELECT project_id FROM acceptance_projects WHERE run_id=?", (rid,))]
    for pid in ids:
        for cat in ("assets", "exports"):
            try:
                shutil.rmtree(settings.path(cat) / pid, ignore_errors=True)
            except StudioError:
                pass
        core.exec("DELETE FROM projects WHERE id=?", (pid,))
    core.exec("DELETE FROM acceptance_projects WHERE run_id=?", (rid,))
    return {"deleted": len(ids)}


# ------------------------------------------------------------------------------------------------- rapporto
def report_data(rid) -> dict:
    from . import compat

    r = get_run(rid)
    if r["origin"] == "imported":
        return json.loads(core.one("SELECT report_json FROM acceptance_runs WHERE id=?", (rid,))["report_json"])
    sig = release_signature()
    results = []
    for x in r["results"]:
        results.append(
            {
                "scenario": x["scenario"],
                "label": x["label"],
                "phases": x["phases"],
                "required": bool(x["required"]),
                "status": x["status"],
                "message": x["message"],
                "seconds": x["seconds"],
                "metrics": x["metrics"],
                "outputs": [
                    {k: o[k] for k in ("label", "kind", "bytes", "sha256", "checks")} | {"file": Path(o["path"]).name}
                    for o in x["outputs"]
                ],
                "steps": [{k: st.get(k) for k in ("id", "status", "message", "note")} for st in x["steps"]],
                "review": x["review"],
                "review_note": x["review_note"],
                "accepted": _accepted(x),
            }
        )
    hw = compat.machine()
    return {
        "format": REPORT_FORMAT,
        "product": "LocalAICreativeStudio",
        "run_id": r["id"],
        "bench": r["bench"],
        "bench_label": r["bench_label"],
        "version": r["version"],
        "release": {k: sig.get(k) for k in ("ok", "label", "fingerprint")},
        "machine": r["machine"],
        "fingerprint": r["fingerprint"],
        "os": hw.get("os"),
        "started_at": r["started_at"],
        "finished_at": r["finished_at"],
        "generated_at": core.now(),
        "note": r["note"],
        "accepted": r["accepted"],
        "required_ok": r["required_ok"],
        "required_total": r["required_total"],
        "results": results,
    }


def _sample(o, dest: Path) -> str | None:
    """Campioni piccoli per giudicare la qualita a distanza: immagini a 768 px, 20 s di audio, 8 s di video."""
    from . import providers

    src = Path(o["path"])
    if not src.exists():
        return None
    base = f"{hashlib.sha1(o['path'].encode()).hexdigest()[:8]}_{src.stem}"[:60]
    try:
        if o["kind"] == "image":
            from PIL import Image

            with Image.open(src) as im:
                im = im.convert("RGB")
                im.thumbnail((768, 768))
                out = dest / f"{base}.jpg"
                im.save(out, "JPEG", quality=82)
            return out.name
        ff = providers.ffmpeg()
        if o["kind"] == "audio" and ff.exe():
            out = dest / f"{base}.mp3"
            ff.ffmpeg(["-y", "-i", str(src), "-t", "20", "-ac", "2", "-b:a", "128k", str(out)])
            return out.name
        if o["kind"] == "video" and ff.exe():
            out = dest / f"{base}.mp4"
            ff.ffmpeg(
                [
                    "-y",
                    "-i",
                    str(src),
                    "-t",
                    "8",
                    "-vf",
                    "scale=-2:360",
                    "-c:v",
                    "libx264",
                    "-crf",
                    "30",
                    "-preset",
                    "veryfast",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "96k",
                    str(out),
                ]
            )
            return out.name
        if o["kind"] == "pdf" and o["bytes"] < 8 * 1024 * 1024:
            out = dest / f"{base}.pdf"
            shutil.copy2(src, out)
            return out.name
    except Exception:  # noqa: BLE001 - un campione mancante non blocca il rapporto
        return None
    return None


def report_pdf(data: dict, path: Path) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from . import typeset

    typeset.register_fonts()
    font, bold = "Montserrat", "Montserrat-Bold"
    st = ParagraphStyle("b", fontName=font, fontSize=9, leading=12)
    h1 = ParagraphStyle("h1", fontName=bold, fontSize=16, leading=20, spaceAfter=6)
    h2 = ParagraphStyle("h2", fontName=bold, fontSize=11, leading=14, spaceBefore=8, spaceAfter=4)
    small = ParagraphStyle("s", parent=st, fontSize=8, leading=10, textColor=colors.HexColor("#444444"))

    def esc(s):
        return str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    m = data["machine"]
    story = [
        Paragraph("Rapporto di collaudo - Local AI Creative Studio", h1),
        Paragraph(
            f"<b>{esc(data['bench_label'])}</b> - versione {esc(data['version'])} - {esc(data['release']['label'])}", st
        ),
        Paragraph(
            f"GPU {esc(m.get('gpu') or 'nessuna dedicata')}, VRAM {esc(m.get('vram_gb'))} GB, RAM "
            f"{esc(m.get('ram_gb'))} GB, backend {esc(', '.join(m.get('backends') or []))}; impronta "
            f"{esc(data['fingerprint'])}",
            st,
        ),
        Paragraph(f"Iniziato {esc(data['started_at'])}, rapporto del {esc(data['generated_at'])}", small),
        Spacer(1, 4 * mm),
        Paragraph(
            ("ESITO: ACCETTATO" if data["accepted"] else "ESITO: NON ANCORA ACCETTATO")
            + f" - scenari obbligatori superati {data['required_ok']} su {data['required_total']}",
            h2,
        ),
    ]
    rows = [["Scenario", "Fasi", "Esito", "Giudizio", "Tempo"]]
    for x in data["results"]:
        rows.append(
            [
                Paragraph(esc(x["label"]) + ("" if x["required"] else " (facoltativo)"), st),
                ", ".join(x["phases"]),
                STATUS_LABEL.get(x["status"], x["status"]),
                REVIEW_LABEL.get(x["review"] or "", "-"),
                f"{x['seconds']:.0f} s" if x["seconds"] else "-",
            ]
        )
    t = Table(rows, colWidths=[70 * mm, 22 * mm, 32 * mm, 26 * mm, 18 * mm], repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, 0), bold, 9),
                ("FONT", (0, 1), (-1, -1), font, 9),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#999999")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6eef7")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(t)
    for x in data["results"]:
        story.append(Paragraph(f"{esc(x['label'])} - {esc(STATUS_LABEL.get(x['status'], x['status']))}", h2))
        if x["message"]:
            story.append(Paragraph(esc(x["message"]), st))
        for stp in x["steps"]:
            story.append(
                Paragraph(
                    f"Passo {esc(stp['id'])}: {esc(STATUS_LABEL.get(stp['status'], stp['status']))} "
                    f"{esc(stp.get('message') or '')} {esc(stp.get('note') or '')}",
                    small,
                )
            )
        for o in x["outputs"]:
            ck = ", ".join(f"{k} {v}" for k, v in (o["checks"] or {}).items())
            story.append(Paragraph(f"File: {esc(o['label'])} ({o['bytes'] // 1024} KB) {esc(ck)}", small))
        mt = {k: v for k, v in (x["metrics"] or {}).items() if not isinstance(v, (dict, list))}
        if mt:
            story.append(Paragraph("Misure: " + esc(", ".join(f"{k} {v}" for k, v in mt.items())), small))
        if x["review_note"]:
            story.append(Paragraph("Giudizio: " + esc(x["review_note"]), small))
    SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title="Rapporto di collaudo",
    ).build(story)
    return path


def export_report(rid, with_samples=True) -> Path:
    """Zip da inviare: rapporto JSON e PDF, campioni ridotti dei risultati, diagnostica senza dati personali."""
    data = report_data(rid)
    r = get_run(rid)
    out_dir = settings.path("exports") / "collaudo"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    zpath = out_dir / f"LACS_collaudo_{data['bench']}_{data['version']}_{stamp}.zip"
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        tmpd = Path(tmp)
        samples = tmpd / "campioni"
        samples.mkdir()
        if with_samples and r["origin"] == "local":
            for x in r["results"]:
                for i, o in enumerate(x["outputs"]):
                    name = _sample(o, samples)
                    if name:
                        data["results"][[y["scenario"] for y in data["results"]].index(x["scenario"])]["outputs"][i][
                            "sample"
                        ] = ("campioni/" + name)
        body = json.dumps(data, indent=1, ensure_ascii=False, default=str).encode("utf-8")
        (tmpd / "rapporto.json").write_bytes(body)
        (tmpd / "rapporto.sha256").write_text(hashlib.sha256(body).hexdigest() + "  rapporto.json\n")
        report_pdf(data, tmpd / "rapporto.pdf")
        (tmpd / "diagnostica.json").write_text(
            json.dumps(diagnostics(), indent=1, ensure_ascii=False, default=str), encoding="utf-8"
        )
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(tmpd.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(tmpd).as_posix())
    core.exec("UPDATE acceptance_runs SET last_report=? WHERE id=?", (str(zpath), rid))
    return zpath


def diagnostics() -> dict:
    """Come /api/system/diagnostics: niente token, password, percorsi utente o contenuti dei progetti."""
    from . import components, hardware, main, providers

    logs = {}
    for name in ("backend.log", "worker.log", "launcher.log", "comfyui.log", "ollama.log", "install.log", "update.log"):
        f = settings.path("logs") / name
        if f.exists():
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
            logs[name] = [main._redact(line) for line in lines]
    prov = {}
    for n, p in providers.registry().items():
        try:
            prov[n] = p.health()
        except Exception as e:  # noqa: BLE001
            prov[n] = {"ok": False, "error": str(e)[:200]}
    return {
        "version": settings.app_version(),
        "hardware": hardware.detect(),
        "database": core.db_status(),
        "providers": prov,
        "components": components.status()["components"],
        "logs": logs,
    }


def import_report(data: bytes, filename: str = "") -> dict:
    """Importa il rapporto di un altro PC (zip esportato o rapporto.json) per la matrice di accettazione."""
    raw = data
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(__import__("io").BytesIO(data)) as z:
                raw = z.read("rapporto.json")
                sha = z.read("rapporto.sha256").decode().split()[0] if "rapporto.sha256" in z.namelist() else None
        except (zipfile.BadZipFile, KeyError):
            raise InvalidInput("Lo zip non contiene rapporto.json") from None
        if sha and hashlib.sha256(raw).hexdigest() != sha:
            raise InvalidInput("Il rapporto e stato modificato dopo l'esportazione (SHA-256 diverso)")
    try:
        rep = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise InvalidInput("File non valido: serve lo zip del collaudo o rapporto.json") from None
    if (
        rep.get("product") != "LocalAICreativeStudio"
        or rep.get("format") != REPORT_FORMAT
        or rep.get("bench") not in BENCHES
    ):
        raise InvalidInput("Non e un rapporto di collaudo di questa applicazione")
    if core.one("SELECT id FROM acceptance_runs WHERE id=?", (rep["run_id"],)):
        raise InvalidInput("Questo rapporto e gia presente")
    core.exec(
        "INSERT INTO acceptance_runs(id,bench,origin,version,machine_json,fingerprint,status,note,started_at,"
        "finished_at,steps_data_json,report_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            rep["run_id"],
            rep["bench"],
            "imported",
            rep["version"],
            json.dumps(rep.get("machine") or {}),
            rep.get("fingerprint") or "",
            "closed",
            (rep.get("note") or "")[:500],
            rep["started_at"],
            rep.get("finished_at") or rep.get("generated_at"),
            "{}",
            json.dumps(rep),
        ),
    )
    for x in rep["results"]:
        core.exec(
            "INSERT INTO acceptance_results(id,run_id,scenario,required,status,message,seconds,metrics_json,"
            "outputs_json,steps_json,review,review_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                core.uid(),
                rep["run_id"],
                x["scenario"],
                int(bool(x["required"])),
                x["status"],
                x.get("message") or "",
                x.get("seconds"),
                json.dumps(x.get("metrics") or {}),
                json.dumps([]),
                json.dumps(x.get("steps") or []),
                x.get("review"),
                x.get("review_note") or "",
            ),
        )
    core.audit(None, "acceptance.imported", {"run": rep["run_id"], "bench": rep["bench"], "file": filename[:100]})
    return get_run(rep["run_id"])


def delete_run(rid) -> dict:
    get_run(rid)
    delete_projects(rid)
    core.exec("DELETE FROM acceptance_results WHERE run_id=?", (rid,))
    core.exec("DELETE FROM acceptance_shared WHERE run_id=?", (rid,))
    core.exec("DELETE FROM acceptance_runs WHERE id=?", (rid,))
    return {"ok": True}


# ------------------------------------------------------------------------------------------------- matrice
def matrix() -> dict:
    """Per ogni fase e banco: il gradino E2E e superato se tutti gli scenari obbligatori della fase sono accettati
    nel collaudo piu recente di quel banco (locale o importato). P12 e completa con i tre banchi accettati."""
    latest = {}
    for r in core.rows("SELECT id,bench FROM acceptance_runs ORDER BY started_at"):
        latest[r["bench"]] = r["id"]
    runs_ = {b: get_run(rid) for b, rid in latest.items()}
    phases = []
    for ph, label in PHASES.items():
        cells = {}
        for b in BENCHES:
            need = [sid for sid, s in SCENARIOS.items() if ph in s["phases"] and b in s["benches"]]
            if not need:
                cells[b] = {"state": "n/a"}
                continue
            run = runs_.get(b)
            if not run:
                cells[b] = {"state": "missing", "need": need}
                continue
            res = {x["scenario"]: x for x in run["results"]}
            ok = [sid for sid in need if sid in res and _accepted(res[sid])]
            declared = [sid for sid in ok if res[sid]["status"] == "declared"]
            cells[b] = {
                "state": "ok" if len(ok) == len(need) else "open",
                "ok": len(ok),
                "total": len(need),
                "declared": declared,
                "open": [SCENARIOS[s]["label"] for s in need if s not in ok],
            }
        e2e = all(c["state"] in ("ok", "n/a") for c in cells.values())
        phases.append({"phase": ph, "label": label, "cells": cells, "e2e": e2e})
    benches = {
        b: {
            "label": v["label"],
            "run_id": latest.get(b),
            "accepted": bool(runs_.get(b) and runs_[b]["accepted"]),
            "version": runs_[b]["version"] if b in runs_ else None,
        }
        for b, v in BENCHES.items()
    }
    return {
        "phases": phases,
        "benches": benches,
        "p12_complete": all(x["accepted"] for x in benches.values()),
        "beta_finale": [p["phase"] for p in phases if p["e2e"]],
    }


def overview() -> dict:
    return {
        "benches": [{"id": k, **v} for k, v in BENCHES.items()],
        "suggested_bench": suggest_bench(),
        "scenarios": [
            {
                "id": k,
                "label": s["label"],
                "phases": s["phases"],
                "benches": s["benches"],
                "optional": s["optional"],
                "about": s["about"],
                "guided": bool(s["steps"]),
                "auto": bool(s["auto"]),
                "review": s["review"],
            }
            for k, s in SCENARIOS.items()
        ],
        "runs": runs(),
        "matrix": matrix(),
        "release": release_signature(),
        "status_labels": STATUS_LABEL,
    }
