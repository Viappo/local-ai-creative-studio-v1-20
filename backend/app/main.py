"""API FastAPI di Local AI Creative Studio (v1.21)."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
import traceback
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import (
    animation,
    anim_render,
    book,
    cover,
    editing,
    exporters,
    advanced_memory,
    proxies,
    screenplay,
    storyboard,
    video_qc,
    audio_analysis,
    casting,
    dialogue,
    mixer,
    sound,
    acceptance,
    agent_orchestrator,
    director,
    ai,
    assets,
    backup,
    board_editor,
    comic_batch,
    comic_export,
    comic_layout,
    comics,
    compat,
    components,
    core,
    dependencies,
    hardware,
    identity_control,
    integrations,
    media,
    memory,
    model_manager,
    offline,
    music,
    personalization,
    pipelines,
    providers,
    quality,
    resources,
    review_notes,
    session,
    storage,
    settings,
    story,
    video_gen,
    visual_comics,
    visual_qa,
    lettering,
    voice,
    watermarks,
    workflow_library,
    writer,
)
from .errors import InvalidInput, NotFound, StudioError

STATIC = core.ROOT / "backend" / "static"


def _setup_logging():
    h = RotatingFileHandler(settings.path("logs") / "backend.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger("lacs")
    if not any(isinstance(x, RotatingFileHandler) for x in root.handlers):
        root.addHandler(h)
    root.setLevel(logging.INFO)


async def project_guard(request: Request):
    """Ogni route con {pid} verifica l'esistenza del progetto: 404 chiaro invece di 500."""
    pid = request.path_params.get("pid")
    if pid is not None and not core.project(pid):
        raise NotFound("Progetto non trovato")


_setup_logging()
core.migrate()
workflow_library.sync_library()
log = logging.getLogger("lacs.api")


def _session_start():
    offline.apply_setting()
    try:
        storage.adopt_unregistered()
    except Exception as e:  # noqa: BLE001 - non deve impedire l'avvio
        log.warning("Registrazione delle cartelle personalizzate: %s", e)
    s = session.start()
    if s["unclean_previous"]:
        log.warning("La sessione precedente non si e chiusa correttamente: verifica di recovery disponibile")


@asynccontextmanager
async def _lifespan(_app):
    _session_start()
    try:
        yield
    finally:
        session.end()


app = FastAPI(
    title="Local AI Creative Studio",
    version=settings.app_version(),
    dependencies=[Depends(project_guard)],
    lifespan=_lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")
app.mount(
    "/fonts", StaticFiles(directory=str(core.ROOT / "assets" / "fonts")), name="fonts"
)  # font OFL per il board editor


@app.exception_handler(StudioError)
async def studio_error(_: Request, e: StudioError):
    return JSONResponse(e.payload(), status_code=e.status)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, e: RequestValidationError):
    fields = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err.get("loc", []) if x not in ("body", "query", "path"))
        fields.append(f"{loc}: {err.get('msg')}")
    return JSONResponse(
        {
            "error": "input_non_valido",
            "message": "Dati non validi: " + "; ".join(fields),
            "details": {"fields": e.errors()},
        },
        status_code=422,
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, e: Exception):
    log.error("%s %s\n%s", request.method, request.url.path, traceback.format_exc())
    return JSONResponse(
        {
            "error": "errore_interno",
            "message": f"Errore interno ({type(e).__name__}): {e}",
            "hint": "Dettagli nel file backend.log (Sistema > Diagnostica).",
        },
        status_code=500,
    )


def _file(stored, name=None):
    p = core.resolve(stored)
    if not p.exists():
        raise NotFound("File non presente sul disco (disco scollegato o file rimosso)")
    return FileResponse(p, filename=name or p.name)


# =========================================================================== modelli input
class NewProject(BaseModel):
    kind: Literal["book", "comic", "film", "animation", "music", "audio", "videogame"]
    title: str = Field(min_length=1, max_length=200)
    concept: str = Field(min_length=1)
    style: str = ""
    target_length: str = ""


class Revision(BaseModel):
    text: str = Field(min_length=1)


class Bible(BaseModel):
    title: str = "Story Bible"
    canon_summary: str = ""
    themes: list[str] = []
    tone: str = ""
    genres: list[str] = []
    rules: dict = {}


class Character(BaseModel):
    id: str | None = None
    name: str
    role: str = ""
    description: str = ""
    personality: dict = {}
    motivation: str = ""
    visual_identity: dict = {}
    continuity_rules: list[str] = []


class Location(BaseModel):
    id: str | None = None
    name: str
    description: str = ""
    visual_rules: dict = {}
    continuity_rules: list[str] = []


class Fact(BaseModel):
    id: str | None = None
    category: str
    key: str
    value: str
    source_type: str | None = None
    source_id: str | None = None


# =========================================================================== core
@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    return core.health()


@app.get("/api/projects")
def projects():
    return core.projects()


@app.post("/api/projects")
def create(x: NewProject):
    return core.create_project(x.model_dump())


@app.get("/api/projects/{pid}")
def project(pid: str):
    return {"project": core.project(pid), "nodes": core.nodes(pid)}


class DeleteProject(BaseModel):
    confirm_title: str = Field(min_length=1)


@app.post("/api/projects/{pid}/delete")
def project_delete(pid: str, x: DeleteProject):
    return core.delete_project(pid, x.confirm_title)


@app.post("/api/projects/{pid}/plan")
def plan(pid: str):
    p = core.project(pid)
    result = ai.production_plan(p)
    for d in result["deliverables"]:
        core.enqueue(pid, d["queue"], d["type"], d, status="planned")
    return result


@app.post("/api/projects/{pid}/revision")
def revise(pid: str, x: Revision):
    return core.change(pid, x.text, ai.make_change(core.project(pid), core.nodes(pid), x.text))


@app.post("/api/change-sets/{cid}/apply")
def apply(cid: str):
    return core.apply_change(cid)


@app.get("/api/jobs")
def jobs(project_id: str | None = None):
    return core.jobs(project_id)


@app.post("/api/jobs/{jid}/retry")
def job_retry(jid: str):
    return core.retry_job(jid)


@app.post("/api/jobs/{jid}/cancel")
def job_cancel(jid: str):
    return core.cancel_job(jid)


@app.post("/api/projects/{pid}/backup")
def project_backup(pid: str):
    return backup.create(kind="manual", project_id=pid)


# =========================================================================== asset
@app.get("/api/projects/{pid}/assets")
def asset_list(pid: str, type: str | None = None):
    return assets.listing(pid, type)


@app.post("/api/projects/{pid}/assets")
async def asset_upload(pid: str, files: list[UploadFile] = File(...), license_name: str = Form("user-provided")):
    out = []
    for f in files:
        out.append(assets.ingest(pid, f.filename or "file.bin", await f.read(), f.content_type, license_name))
    return out


# =========================================================================== regalo personalizzato
@app.post("/api/gifts")
async def gift_create(data: str = Form(...), photo: UploadFile | None = File(None),
                      photos: list[UploadFile] | None = File(None)):
    """Fumetto o libro illustrato con protagonista una persona: dati in JSON (campo data) e foto facoltativa."""
    import json as _json

    from . import gifts

    try:
        x = _json.loads(data)
    except ValueError as e:
        raise InvalidInput("Dati del regalo non validi") from e
    ph = None
    if photo is not None and photo.filename:
        raw = await photo.read()
        if raw:
            ph = (photo.filename, raw, photo.content_type or "image/jpeg")
    many = []
    for f in photos or []:
        raw = await f.read() if f is not None and f.filename else b""
        if raw:
            many.append((f.filename, raw, f.content_type or "image/jpeg"))
    return gifts.create(x, ph, start=bool(x.get("start", True)), photos=many)


@app.get("/api/gifts/{pid}/photos")
def gift_photos(pid: str):
    from . import gifts

    core.require_project(pid)
    return gifts.photos_of(pid)


@app.post("/api/gifts/{pid}/photos")
async def gift_photos_add(pid: str, photos: list[UploadFile] = File(...), boxes: str = Form("[]")):
    """1.50: altre foto della persona del regalo, con il riquadro del viso segnato su ognuna (facoltativo)."""
    import json as _json

    from . import gifts, personalization

    core.require_project(pid)
    files = []
    for f in photos:
        raw = await f.read()
        if raw:
            files.append((f.filename, raw, f.content_type or "image/jpeg"))
    pers = personalization.get(pid)
    try:
        bx = _json.loads(boxes or "[]")
    except ValueError as e:
        raise InvalidInput("Riquadri dei visi non validi") from e
    ids = gifts.add_photos(pid, pers["display_name"] if pers else "", files, bx)
    return {"added": ids, "photos": gifts.photos_of(pid)}


@app.put("/api/gifts/{pid}/age")
def gift_age(pid: str, body: dict):
    from . import gifts

    return gifts.set_age(pid, body.get("age"))


@app.put("/api/gifts/{pid}/photos/{aid}")
def gift_photo_box(pid: str, aid: str, body: dict):
    from . import gifts

    return gifts.set_face_box(pid, aid, body.get("face_box"))


@app.delete("/api/gifts/{pid}/photos/{aid}")
def gift_photo_remove(pid: str, aid: str):
    from . import gifts

    return gifts.remove_photo(pid, aid)


@app.get("/api/gifts")
def gift_list():
    from . import gifts

    return gifts.listing()


@app.post("/api/projects/{pid}/comic/redo")
def comic_redo(pid: str):
    """1.48: RIFAI STORIA E VIGNETTE dalla pagina del progetto (prima solo nella pagina Regalo)."""
    from . import gifts

    return gifts.redo_comic(pid)


@app.post("/api/projects/{pid}/comic/repair")
def comic_repair(pid: str):
    """1.48: ripara le vignette con difetti (troppo piccole per la stampa, vuote o piatte) e rifa il controllo."""
    from . import comic_batch, quality, visual_qa

    fixed = visual_qa.repair(pid)
    comic_batch.compose_all(pid)
    q = quality.run(pid)
    return {**fixed, "qc": q, "blocco": "" if q["passed"] else quality.blocking_message(q)}


@app.post("/api/gifts/{pid}/redo")
def gift_redo(pid: str):
    """Rifa un fumetto regalo: ritratto dalla foto, nuova storia con abiti, pose e luoghi diversi, nuove vignette."""
    from . import gifts

    return gifts.redo_comic(pid)


@app.get("/api/assets/{aid}/download")
def asset_download(aid: str):
    a = core.one("SELECT * FROM assets WHERE id=?", (aid,))
    if not a:
        raise NotFound("Asset non trovato")
    return _file(a["path"], a["name"])


@app.delete("/api/assets/{aid}")
def asset_delete(aid: str):
    return {"ok": assets.remove(aid)}


# =========================================================================== story
@app.get("/api/projects/{pid}/story-bible")
def story_get(pid: str):
    return story.get(pid)


@app.post("/api/projects/{pid}/story-bible")
def story_save(pid: str, x: Bible):
    return story.save_bible(pid, x.model_dump())


@app.post("/api/projects/{pid}/characters")
def character_save(pid: str, x: Character):
    before = core.one("SELECT * FROM story_characters WHERE project_id=? AND name=?", (pid, x.name))
    out = story.upsert_character(pid, x.model_dump())
    inv = dependencies.character_changed(pid, before, out)
    return {**out, "invalidated": inv} if inv else out


@app.post("/api/projects/{pid}/locations")
def location_save(pid: str, x: Location):
    before = core.one("SELECT * FROM story_locations WHERE project_id=? AND name=?", (pid, x.name))
    out = story.upsert_location(pid, x.model_dump())
    inv = dependencies.location_changed(pid, before, out)
    return {**out, "invalidated": inv} if inv else out


@app.post("/api/projects/{pid}/facts")
def fact_save(pid: str, x: Fact):
    return story.upsert_fact(pid, x.model_dump())


# =========================================================================== memoria, pipeline, qualita
@app.post("/api/projects/{pid}/memory/rebuild")
def memory_rebuild(pid: str):
    return {"chunks": memory.rebuild(pid)}


@app.get("/api/projects/{pid}/memory/search")
def memory_search(pid: str, q: str):
    return memory.search(pid, q)


@app.post("/api/projects/{pid}/pipeline/start")
def pipeline_start(pid: str):
    return pipelines.start(pid)


@app.get("/api/pipelines/latest")
def pipelines_latest():
    return pipelines.latest_runs()


@app.post("/api/projects/{pid}/pipeline/stop")
def pipeline_stop(pid: str):
    return pipelines.stop(pid)


@app.get("/api/projects/{pid}/pipeline")
def pipeline_status(pid: str):
    return pipelines.status(pid)


@app.post("/api/projects/{pid}/quality")
def quality_run(pid: str):
    return quality.run(pid)


@app.post("/api/projects/{pid}/finalize")
def finalize(pid: str):
    return pipelines.finalize(pid)


@app.get("/api/deliverables/{did}/download")
def download_deliverable(did: str):
    d = core.one("SELECT * FROM deliverables WHERE id=?", (did,))
    if not d or not d["path"]:
        raise NotFound("Deliverable non trovato")
    return _file(d["path"])


@app.get("/api/projects/{pid}/godot/check")
def godot_check(pid: str):
    return integrations.godot_check(settings.path("exports") / pid / "godot_project")


@app.get("/api/projects/{pid}/dependencies")
def dependency_graph(pid: str):
    return dependencies.graph(pid)


# =========================================================================== dipendenze e QC (P8)
class ImpactIn(BaseModel):
    source_type: str
    source_ids: list[str] = Field(min_length=1)
    aspects: list[Literal["visual", "text", "audio", "any"]] | None = None


class RegenIn(BaseModel):
    types: list[str] | None = None
    ids: list[str] | None = None
    limit: int = Field(20, ge=1, le=200)


@app.get("/api/projects/{pid}/dependencies/summary")
def dependency_summary(pid: str):
    return {**dependencies.graph_summary(pid), "events": dependencies.events(pid, 20)}


@app.get("/api/projects/{pid}/stale")
def stale_list(pid: str):
    return dependencies.stale_items(pid)


@app.post("/api/projects/{pid}/impact")
def impact(pid: str, x: ImpactIn):
    return dependencies.preview(pid, x.source_type, x.source_ids, x.aspects)


@app.post("/api/projects/{pid}/characters/impact")
def character_impact(pid: str, x: Character):
    """Anteprima d'impatto di una modifica a un personaggio, prima di salvarla."""
    before = core.one("SELECT * FROM story_characters WHERE project_id=? AND name=?", (pid, x.name))
    if not before:
        return {"aspects": [], "items": [], "by_type": [], "untouched": 0, "new": True}
    after = {
        **before,
        "role": x.role,
        "description": x.description,
        "motivation": x.motivation,
        "personality_json": json.dumps(x.personality, ensure_ascii=False),
        "visual_identity_json": json.dumps(x.visual_identity, ensure_ascii=False),
        "continuity_rules_json": json.dumps(x.continuity_rules, ensure_ascii=False),
    }
    asp = dependencies.changed_aspects(before, after, dependencies.CHARACTER_FIELDS)
    if not asp:
        return {"aspects": [], "items": [], "by_type": [], "untouched": 0}
    return dependencies.preview(pid, "character", [before["id"]], asp)


@app.post("/api/projects/{pid}/regenerate-stale")
def regenerate_stale(pid: str, x: RegenIn):
    return dependencies.regenerate(pid, x.types, x.ids, x.limit)


@app.post("/api/projects/{pid}/stale/{typ}/{iid}/resolve")
def stale_resolve(pid: str, typ: str, iid: str):
    return dependencies.resolve(pid, typ, iid)


@app.get("/api/projects/{pid}/quality/history")
def quality_history(pid: str):
    return quality.history(pid)


@app.get("/api/projects/{pid}/quality/last")
def quality_last(pid: str):
    return quality.last_run(pid)


@app.post("/api/projects/{pid}/quality/report")
def quality_report(pid: str):
    return quality.report_pdf(pid)


@app.post("/api/projects/{pid}/game/qa")
def game_qa_run(pid: str):
    from . import game_qa

    r = game_qa.run(pid)
    return {
        **r,
        "checks": [
            {"type": a, "status": b, "details": c, "label": quality.LABELS.get(a, a)} for a, b, c in r["checks"]
        ],
    }


# =========================================================================== scrittura (P1)
class WriteIn(BaseModel):
    only_missing: bool = True
    limit: int | None = None


@app.post("/api/projects/{pid}/write")
def write_units(pid: str, x: WriteIn):
    return writer.write_units(pid, x.only_missing, x.limit)


# =========================================================================== personalizzazione e fumetto
class Personalization(BaseModel):
    id: str | None = None
    display_name: str
    traits: list[str] = []
    quirks: list[str] = []
    occasions: list[str] = []
    relationship_notes: str = ""
    cover_title: str | None = None
    cover_subtitle: str | None = None
    cover_style: str = "bookstore"


class VisualIdentity(BaseModel):
    id: str | None = None
    character_id: str | None = None
    name: str
    reference_asset_ids: list[str] = []
    identity_prompt: str = ""
    negative_prompt: str = ""
    wardrobe: list = []
    palette: list = []
    approved: bool = False


class ComicPlan(BaseModel):
    pages: int = Field(8, ge=1, le=200)
    panels_per_page: int = Field(4, ge=1, le=9)


class Clip(BaseModel):
    asset_id: str
    track: str = "video"
    duration: float | None = Field(None, gt=0)
    start: float = 0
    position: int | None = None


class ClipEdit(BaseModel):
    ordinal: int | None = None
    duration: float | None = Field(None, gt=0)
    start: float | None = Field(None, ge=0)
    trim_in: float | None = Field(None, ge=0)
    trim_out: float | None = Field(None, gt=0)
    fade_in: float | None = Field(None, ge=0)
    fade_out: float | None = Field(None, ge=0)
    volume: float | None = Field(None, ge=0, le=4)
    transition: str | None = None
    transition_s: float | None = Field(None, ge=0.05, le=3)


@app.get("/api/projects/{pid}/personalization")
def get_personalization(pid: str):
    return personalization.get(pid)


@app.post("/api/projects/{pid}/personalization")
def save_personalization(pid: str, x: Personalization):
    return personalization.save(pid, x.model_dump())


@app.post("/api/projects/{pid}/visual-identities")
def save_visual(pid: str, x: VisualIdentity):
    return personalization.visual_identity(pid, x.model_dump())


@app.post("/api/projects/{pid}/comic/plan")
def comic_plan(pid: str, x: ComicPlan):
    return comics.plan(pid, x.pages, x.panels_per_page)


@app.post("/api/projects/{pid}/comic/script")
def comic_script(pid: str, x: WriteIn):
    return writer.write_comic_script(pid, x.only_missing)


@app.get("/api/projects/{pid}/comic/pages")
def comic_pages(pid: str):
    return comics.pages(pid)


@app.post("/api/projects/{pid}/comic/pages/{page_id}/compose")
def comic_compose(pid: str, page_id: str, mode: Literal["print", "screen"] = "print", preview: bool = False):
    r = comics.compose_report(pid, page_id, mode, None, preview)
    return {**r, "path": core.relpath(r["path"])}


# --- fumetto professionale (P2): formato, gabbie, lettering, QA, uscite di stampa
class ComicMetaIn(BaseModel):
    format: str | None = None
    reading_direction: Literal["ltr", "rtl"] | None = None
    bleed_mm: float | None = Field(None, ge=0, le=10)
    safe_mm: float | None = Field(None, ge=0, le=25)
    gutter_mm: float | None = Field(None, ge=0, le=20)
    border_mm: float | None = Field(None, ge=0, le=3)
    dpi: int | None = None
    lettering_font: str | None = None
    uppercase: bool | None = None
    page_numbers: bool | None = None
    color_mode: Literal["rgb", "cmyk", "grayscale"] | None = None


class PresetIn(BaseModel):
    preset: str
    margin_mm: float | None = Field(None, ge=0, le=40)
    spread: Literal["left", "right"] | None = None


class ComicQAIn(BaseModel):
    page_id: str | None = None
    identity: bool = False


class ComicPrintIn(BaseModel):
    crop_marks: bool = True
    color_mode: Literal["rgb", "cmyk", "grayscale"] | None = None


class ComicCoverIn(BaseModel):
    kind: Literal["ebook", "print"] = "ebook"
    art_asset_id: str | None = None
    text_color: str = "#FFFFFF"
    back_color: str = "#1d2b44"


@app.get("/api/comic/formats")
def comic_formats():
    return [{"id": k, "width_mm": v[0], "height_mm": v[1], "label": v[2]} for k, v in comic_layout.FORMATS.items()]


@app.get("/api/projects/{pid}/comic/meta")
def comic_meta_get(pid: str):
    return comic_layout.meta(pid)


@app.put("/api/projects/{pid}/comic/meta")
def comic_meta_put(pid: str, x: ComicMetaIn):
    d = x.model_dump(exclude_none=True)
    for k in ("uppercase", "page_numbers"):
        if k in d:
            d[k] = int(d[k])
    if "lettering_font" in d and d["lettering_font"] not in lettering.FONT_FILES:
        from .errors import InvalidInput

        raise InvalidInput("Font di lettering: " + ", ".join(lettering.FONT_FILES))
    return comic_layout.save_meta(pid, d)


@app.get("/api/projects/{pid}/comic/presets")
def comic_presets(pid: str):
    return comic_layout.presets_info(pid)


@app.post("/api/projects/{pid}/comic/pages/{page_id}/preset")
def comic_apply_preset(pid: str, page_id: str, x: PresetIn):
    if x.preset not in comic_layout.PRESETS:
        from .errors import InvalidInput

        raise InvalidInput("Layout sconosciuto: " + ", ".join(comic_layout.PRESETS))
    return comic_layout.apply_preset(pid, page_id, x.preset, x.margin_mm, x.spread)


@app.post("/api/projects/{pid}/comic/pages/{page_id}/auto-letter")
def comic_auto_letter(pid: str, page_id: str, replace: bool = True):
    return lettering.auto_letter(pid, page_id, replace)


@app.post("/api/projects/{pid}/comic/qa")
def comic_qa(pid: str, x: ComicQAIn):
    return visual_qa.run(pid, x.page_id, x.identity)


@app.get("/api/projects/{pid}/comic/qa")
def comic_qa_latest(pid: str, page_id: str | None = None):
    return visual_qa.latest(pid, page_id)


@app.post("/api/projects/{pid}/comic/export/print")
def comic_export_print(pid: str, x: ComicPrintIn):
    return comic_export.export_print_pdf(pid, x.crop_marks, x.color_mode)


@app.post("/api/projects/{pid}/comic/export/digital")
def comic_export_digital(pid: str):
    return {"pdf": comic_export.export_pdf(pid), "cbz": comic_export.export_cbz(pid)}


@app.post("/api/projects/{pid}/comic/cover")
def comic_cover(pid: str, x: ComicCoverIn):
    return comic_export.make_cover(pid, x.kind, x.art_asset_id, x.text_color, x.back_color)


@app.post("/api/projects/{pid}/timeline/clips")
def add_clip(pid: str, x: Clip):
    return media.add_clip(pid, x.asset_id, x.track, x.duration, x.start, x.position)


class TitleCardIn(BaseModel):
    text: str = Field(min_length=1)
    subtitle: str = ""
    duration: float = Field(3, ge=0.5, le=20)
    position: int | None = None
    bg: str = "#000000"
    fg: str = "#FFFFFF"


@app.post("/api/projects/{pid}/timeline/title-card")
def timeline_title(pid: str, x: TitleCardIn):
    return media.title_card(pid, x.text, x.subtitle, x.duration, x.position, x.bg, x.fg)


@app.post("/api/projects/{pid}/timeline/clips/{clip_id}/split")
def timeline_split(pid: str, clip_id: str, at: float):
    return media.split_clip(pid, clip_id, at)


@app.post("/api/projects/{pid}/timeline/clips/{clip_id}/move")
def timeline_move(pid: str, clip_id: str, position: int):
    return media.move_clip(pid, clip_id, position)


@app.post("/api/projects/{pid}/timeline/rough-cut")
def timeline_rough_cut(pid: str):
    return media.rough_cut(pid)


@app.post("/api/projects/{pid}/timeline/proxies")
def timeline_proxies(pid: str):
    return proxies.ensure_timeline(pid)


@app.get("/api/video/presets")
def video_presets():
    return {k: {**v, "size": list(v["size"])} for k, v in media.PRESETS.items()}


@app.get("/api/projects/{pid}/video/qc")
def video_qc_latest(pid: str):
    return video_qc.latest(pid)


@app.get("/api/projects/{pid}/timeline/clips")
def list_clips(pid: str):
    return media.clips(pid)


@app.put("/api/projects/{pid}/timeline/clips/{clip_id}")
def edit_clip(pid: str, clip_id: str, x: ClipEdit):
    return media.update_clip(pid, clip_id, x.model_dump())


@app.delete("/api/projects/{pid}/timeline/clips/{clip_id}")
def delete_clip(pid: str, clip_id: str):
    return {"ok": media.remove_clip(pid, clip_id)}


@app.post("/api/projects/{pid}/timeline/render")
def render_timeline(
    pid: str, mix_session_id: str | None = None, mode: Literal["final", "preview"] = "final", preset: str | None = None
):
    return media.render(pid, mix_session_id=mix_session_id, mode=mode, preset=preset)


class WorkflowIn(BaseModel):
    name: str
    kind: str = "comic_panel"
    workflow: dict
    bindings: dict


class VisualRequest(BaseModel):
    workflow_id: str | None = None
    timeout: int = 900


@app.post("/api/projects/{pid}/visual-workflows")
def add_visual_workflow(pid: str, x: WorkflowIn):
    return visual_comics.save_workflow(pid, x.name, x.kind, x.workflow, x.bindings)


@app.get("/api/projects/{pid}/visual-workflows")
def list_visual_workflows(pid: str):
    return visual_comics.workflows(pid)


@app.post("/api/projects/{pid}/comic/panels/{panel_id}/generate")
def generate_panel(pid: str, panel_id: str, x: VisualRequest):
    return visual_comics.generate_panel(pid, panel_id, x.workflow_id, x.timeout)


@app.post("/api/projects/{pid}/comic/pages/{page_id}/generate")
def generate_page(pid: str, page_id: str, x: VisualRequest):
    return visual_comics.generate_page(pid, page_id, x.workflow_id)


class IdentityPreset(BaseModel):
    name: str
    mode: str
    reference_asset_id: str | None = None
    strength: float = 0.8
    settings: dict = {}


@app.post("/api/projects/{pid}/identity-presets")
def identity_save(pid: str, x: IdentityPreset):
    return identity_control.save(pid, x.model_dump())


@app.get("/api/projects/{pid}/identity-presets")
def identity_list(pid: str):
    return identity_control.list_(pid)


@app.get("/api/visual-workflows/{wid}/validate")
def workflow_validate(wid: str):
    return workflow_library.validate(wid)


class LayoutIn(BaseModel):
    layout: dict


class PanelEdit(BaseModel):
    prompt: str | None = None
    caption: str | None = None
    dialogue: list | None = None
    asset_id: str | None = None
    staging: list | None = None  # chi e in scena e dove: [{"name","position": left|center|right|off,"action_en"}]


class BoardElement(BaseModel):
    id: str | None = None
    panel_id: str | None = None
    element_type: str
    content: str = ""
    x: float
    y: float
    width: float
    height: float
    z_index: int = 10
    style: dict = {}


@app.get("/api/projects/{pid}/comic/pages/{page_id}/editor")
def board_get(pid: str, page_id: str):
    x = board_editor.get(pid, page_id)
    if not x:
        raise NotFound("Tavola non trovata")
    return x


@app.put("/api/projects/{pid}/comic/pages/{page_id}/layout")
def board_layout(pid: str, page_id: str, x: LayoutIn):
    return board_editor.save_layout(pid, page_id, x.layout)


@app.put("/api/projects/{pid}/comic/panels/{panel_id}")
def board_panel(pid: str, panel_id: str, x: PanelEdit):
    return board_editor.save_panel(pid, panel_id, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/comic/pages/{page_id}/elements")
def board_element(pid: str, page_id: str, x: BoardElement):
    return board_editor.element(pid, page_id, x.model_dump())


@app.delete("/api/projects/{pid}/comic/elements/{element_id}")
def board_element_delete(pid: str, element_id: str):
    return {"ok": board_editor.delete_element(pid, element_id)}


@app.get("/api/projects/{pid}/comic/pages/{page_id}/revisions")
def board_revisions(pid: str, page_id: str):
    return board_editor.revisions(page_id)


@app.post("/api/projects/{pid}/comic/pages/{page_id}/revisions/{rid}/restore")
def board_restore(pid: str, page_id: str, rid: str):
    return board_editor.restore(pid, page_id, rid)


class ComicBatchIn(BaseModel):
    workflow_id: str | None = None
    skip_generated: bool = True
    timeout: int = 900
    priority: int = 100


@app.post("/api/projects/{pid}/comic/batches")
def batch_create(pid: str, x: ComicBatchIn):
    wid = x.workflow_id or workflow_library.default_for("comic_panel", pid)["id"]
    return comic_batch.create(pid, wid, x.model_dump(exclude={"workflow_id"}))


@app.get("/api/projects/{pid}/comic/batches")
def batch_list(pid: str):
    return comic_batch.list_(pid)


@app.get("/api/comic/batches/{bid}")
def batch_status(bid: str):
    return comic_batch.status(bid)


@app.post("/api/comic/batches/{bid}/pause")
def batch_pause(bid: str):
    return comic_batch.pause(bid)


@app.post("/api/comic/batches/{bid}/resume")
def batch_resume(bid: str):
    return comic_batch.resume(bid)


@app.post("/api/comic/batches/{bid}/cancel")
def batch_cancel(bid: str):
    return comic_batch.cancel(bid)


@app.post("/api/comic/batches/{bid}/retry-failed")
def batch_retry(bid: str):
    return comic_batch.retry_failed(bid)


class PriorityIn(BaseModel):
    priority: int


class ComicExportIn(BaseModel):
    dpi: int = Field(150, ge=72, le=600)


@app.put("/api/comic/batches/{bid}/priority")
def batch_priority(bid: str, x: PriorityIn):
    return comic_batch.set_priority(bid, x.priority)


@app.put("/api/comic/batches/{bid}/items/{item_id}/priority")
def batch_item_priority(bid: str, item_id: str, x: PriorityIn):
    return comic_batch.set_item_priority(bid, item_id, x.priority)


@app.get("/api/comic/queue")
def comic_queue():
    return comic_batch.queue_view()


@app.post("/api/projects/{pid}/comic/export")
def export_comic(pid: str, x: ComicExportIn):
    return comic_export.export_all(pid, x.dpi)


class WatermarkIn(BaseModel):
    id: str | None = None
    name: str
    enabled: bool = True
    text_value: str = ""
    image_asset_id: str | None = None
    position: str = "bottom-right"
    opacity: float = 0.35
    scale: float = 0.16
    margin: int = 30
    font_size: int = 34
    color: str = "#FFFFFF"
    apply_preview: bool = True
    apply_pdf: bool = False
    apply_cbz: bool = False


class ReviewNoteIn(BaseModel):
    subject_type: str
    subject_id: str
    author: str = ""
    note: str
    priority: int = 100
    category: str = "general"
    page_id: str | None = None
    panel_id: str | None = None


@app.post("/api/projects/{pid}/watermarks")
def watermark_save(pid: str, x: WatermarkIn):
    return watermarks.save(pid, x.model_dump())


@app.get("/api/projects/{pid}/watermarks")
def watermark_list(pid: str):
    return watermarks.list_(pid)


@app.post("/api/projects/{pid}/review-notes")
def review_note_add(pid: str, x: ReviewNoteIn):
    d = x.model_dump()
    d["author"] = d["author"] or settings.get("author") or "Autore"
    return review_notes.add(pid, d)


@app.get("/api/projects/{pid}/review-notes")
def review_note_list(
    pid: str,
    subject_type: str | None = None,
    subject_id: str | None = None,
    status: str | None = None,
    category: str | None = None,
    priority_max: int | None = None,
    page_id: str | None = None,
    panel_id: str | None = None,
    author: str | None = None,
    q: str | None = None,
):
    return review_notes.list_(
        pid, subject_type, subject_id, status, category, priority_max, page_id, panel_id, author, q
    )


@app.post("/api/review-notes/{nid}/resolve")
def review_note_resolve(nid: str):
    return review_notes.resolve(nid)


@app.post("/api/review-notes/{nid}/reopen")
def review_note_reopen(nid: str):
    return review_notes.reopen(nid)


# =========================================================================== memoria avanzata, agenti, asset avanzati
class ChatIn(BaseModel):
    text: str = Field(min_length=1)


class StoryObjectIn(BaseModel):
    id: str | None = None
    name: str
    description: str = ""
    properties: dict = {}
    continuity_rules: list[str] = []


class RelationshipIn(BaseModel):
    source_type: str
    source_id: str
    target_type: str
    target_id: str
    relation: str
    description: str = ""


class TimelineIn(BaseModel):
    ordinal: int
    title: str
    description: str = ""
    time_label: str = ""
    participants: list[str] = []
    location_id: str | None = None


class TagIn(BaseModel):
    tag: str = Field(min_length=1)


class CollectionIn(BaseModel):
    name: str
    description: str = ""


@app.post("/api/projects/{pid}/memory/vectorize")
def vectorize(pid: str):
    return advanced_memory.vectorize(pid)


@app.get("/api/projects/{pid}/memory/hybrid")
def hybrid(pid: str, q: str, limit: int = 12):
    return advanced_memory.hybrid(pid, q, limit)


@app.get("/api/projects/{pid}/memory/conflicts")
def memory_conflicts(pid: str):
    return advanced_memory.conflicts(pid)


@app.get("/api/agents")
def agent_list():
    return agent_orchestrator.agents()


@app.post("/api/projects/{pid}/chat/sessions")
def chat_session(pid: str):
    return agent_orchestrator.session(pid)


@app.get("/api/projects/{pid}/chat/sessions")
def chat_sessions(pid: str):
    return agent_orchestrator.sessions(pid)


@app.get("/api/chat/sessions/{sid}/messages")
def chat_messages(sid: str):
    return agent_orchestrator.messages(sid)


@app.post("/api/projects/{pid}/chat/sessions/{sid}/messages")
def chat_send(pid: str, sid: str, x: ChatIn):
    return agent_orchestrator.chat(pid, sid, x.text)


class AcceptanceNew(BaseModel):
    bench: str
    note: str = Field(default="", max_length=500)


class AcceptanceRun(BaseModel):
    scenarios: list[str] | None = None


class AcceptanceStep(BaseModel):
    action: str = Field(pattern="^(start|check|pass|fail)$")
    note: str = Field(default="", max_length=1000)


class AcceptanceReview(BaseModel):
    verdict: str = Field(pattern="^(approved|rejected)$")
    note: str = Field(default="", max_length=1500)


class AcceptanceSkip(BaseModel):
    note: str = Field(min_length=1, max_length=500)


# P12 collaudo di accettazione: banchi di prova, scenari E2E con i motori reali, rapporto da inviare, matrice
@app.get("/api/acceptance")
def acceptance_overview():
    return acceptance.overview()


@app.post("/api/acceptance/runs")
def acceptance_create(x: AcceptanceNew):
    return acceptance.create_run(x.bench, x.note)


@app.post("/api/acceptance/import")
async def acceptance_import(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 300 * 1024 * 1024:
        raise HTTPException(413, "File troppo grande")
    return acceptance.import_report(data, file.filename or "")


@app.get("/api/acceptance/readiness")
def acceptance_readiness(bench: str):
    return acceptance.readiness(bench)


@app.get("/api/acceptance/matrix")
def acceptance_matrix():
    return acceptance.matrix()


@app.get("/api/acceptance/runs/{rid}")
def acceptance_get(rid: str):
    return acceptance.get_run(rid)


@app.delete("/api/acceptance/runs/{rid}")
def acceptance_delete(rid: str):
    return acceptance.delete_run(rid)


@app.post("/api/acceptance/runs/{rid}/run")
def acceptance_run(rid: str, x: AcceptanceRun = AcceptanceRun()):
    return acceptance.enqueue(rid, x.scenarios)


@app.post("/api/acceptance/runs/{rid}/scenarios/{sid}/steps/{step_id}")
def acceptance_step(rid: str, sid: str, step_id: str, x: AcceptanceStep):
    return acceptance.step(rid, sid, step_id, x.action, x.note)


@app.post("/api/acceptance/runs/{rid}/scenarios/{sid}/review")
def acceptance_review(rid: str, sid: str, x: AcceptanceReview):
    return acceptance.review(rid, sid, x.verdict, x.note)


@app.post("/api/acceptance/runs/{rid}/scenarios/{sid}/skip")
def acceptance_skip(rid: str, sid: str, x: AcceptanceSkip):
    return acceptance.skip(rid, sid, x.note)


@app.get("/api/acceptance/runs/{rid}/scenarios/{sid}/outputs/{index}")
def acceptance_output(rid: str, sid: str, index: int):
    p = acceptance.output_file(rid, sid, index)
    return FileResponse(p, filename=p.name, content_disposition_type="inline")


@app.post("/api/acceptance/runs/{rid}/close")
def acceptance_close(rid: str):
    return acceptance.close_run(rid)


@app.post("/api/acceptance/runs/{rid}/delete-projects")
def acceptance_delete_projects(rid: str):
    return acceptance.delete_projects(rid)


@app.post("/api/acceptance/runs/{rid}/report")
def acceptance_report(rid: str, samples: bool = True):
    p = acceptance.export_report(rid, with_samples=samples)
    return {"path": str(p), "name": p.name, "bytes": p.stat().st_size}


@app.get("/api/acceptance/runs/{rid}/report")
def acceptance_report_download(rid: str):
    r = acceptance.get_run(rid)
    p = Path(r["last_report"] or "")
    if not r["last_report"] or not p.exists():
        raise HTTPException(404, "Genera prima il rapporto")
    return FileResponse(p, filename=p.name)


class DirectorIn(BaseModel):
    text: str = Field(min_length=1, max_length=100000)
    model: str | None = None


class DirectorApply(BaseModel):
    skip: list[int] = Field(default_factory=list)


# Regia unica: richiesta in italiano -> piano con anteprima -> conferma -> applicazione in coda -> annullamento
@app.get("/api/projects/{pid}/director")
def director_overview(pid: str):
    return director.overview(pid)


@app.post("/api/projects/{pid}/director/plan")
def director_plan(pid: str, x: DirectorIn):
    return director.plan(pid, x.text, x.model)


@app.get("/api/projects/{pid}/director/plans/{plan_id}")
def director_get(pid: str, plan_id: str):
    return director.get_plan(pid, plan_id)


@app.post("/api/projects/{pid}/director/plans/{plan_id}/apply")
def director_apply(pid: str, plan_id: str, x: DirectorApply = DirectorApply()):
    return director.apply(pid, plan_id, x.skip)


@app.post("/api/projects/{pid}/director/plans/{plan_id}/discard")
def director_discard(pid: str, plan_id: str):
    return director.discard(pid, plan_id)


@app.post("/api/projects/{pid}/director/plans/{plan_id}/undo")
def director_undo(pid: str, plan_id: str):
    return director.undo(pid, plan_id)


@app.post("/api/agent-actions/{aid}/execute")
def action_execute(aid: str):
    return agent_orchestrator.execute(aid)


@app.post("/api/assets/{aid}/tags")
def asset_tag(aid: str, x: TagIn):
    assets.tag(aid, x.tag)
    return {"ok": True}


@app.delete("/api/assets/{aid}/tags/{tag}")
def asset_untag(aid: str, tag: str):
    assets.untag(aid, tag)
    return {"ok": True}


@app.get("/api/projects/{pid}/assets/search")
def asset_search(pid: str, q: str | None = None, type: str | None = None, tag: str | None = None):
    return assets.search(pid, q, type, tag)


@app.post("/api/projects/{pid}/asset-collections")
def asset_collection(pid: str, x: CollectionIn):
    return assets.collection(pid, x.name, x.description)


@app.get("/api/projects/{pid}/story-advanced")
def story_advanced(pid: str):
    return story.advanced(pid)


@app.post("/api/projects/{pid}/story-objects")
def story_object(pid: str, x: StoryObjectIn):
    return story.object_upsert(pid, x.model_dump())


@app.post("/api/projects/{pid}/story-relationships")
def story_relationship(pid: str, x: RelationshipIn):
    return story.relationship(pid, x.model_dump())


@app.post("/api/projects/{pid}/story-timeline")
def story_timeline(pid: str, x: TimelineIn):
    return story.timeline(pid, x.model_dump())


class AgentConfigIn(BaseModel):
    enabled: bool = True
    auto_execute: bool = False
    permissions: dict = {}


class CollectionItemIn(BaseModel):
    asset_id: str
    ordinal: int = 0


class LineageIn(BaseModel):
    parent_asset_id: str
    child_asset_id: str
    relation: str = "derived"


@app.get("/api/projects/{pid}/memory/stats")
def memory_stats(pid: str):
    return advanced_memory.stats(pid)


@app.put("/api/agents/{aid}")
def agent_config(aid: str, x: AgentConfigIn):
    if not core.one("SELECT id FROM agent_definitions WHERE id=?", (aid,)):
        raise NotFound("Agente non trovato")
    core.exec(
        "UPDATE agent_definitions SET enabled=?,auto_execute=?,permission_json=?,updated_at=? WHERE id=?",
        (int(x.enabled), int(x.auto_execute), json.dumps(x.permissions), core.now(), aid),
    )
    return core.one("SELECT * FROM agent_definitions WHERE id=?", (aid,))


@app.get("/api/projects/{pid}/asset-tags")
def asset_tags(pid: str):
    return assets.tags(pid)


@app.get("/api/projects/{pid}/asset-collections")
def asset_collections(pid: str):
    return assets.collections(pid)


@app.post("/api/asset-collections/{cid}/items")
def asset_collection_item(cid: str, x: CollectionItemIn):
    assets.add_collection(cid, x.asset_id, x.ordinal)
    return {"ok": True}


@app.get("/api/asset-collections/{cid}/items")
def asset_collection_items(cid: str):
    return assets.collection_items(cid)


@app.get("/api/assets/{aid}/lineage")
def asset_lineage_get(aid: str):
    return assets.lineage_for(aid)


@app.post("/api/projects/{pid}/asset-lineage")
def asset_lineage_post(pid: str, x: LineageIn):
    return {"id": assets.lineage(pid, x.parent_asset_id, x.child_asset_id, x.relation)}


# =========================================================================== voce (P3)
class VoiceIn(BaseModel):
    name: str = Field(min_length=1)
    engine: Literal["piper", "chatterbox"] = "piper"
    voice_model: str | None = None
    character_id: str | None = None
    speaker: int | None = None
    language: str | None = None
    reference_asset_id: str | None = None
    consent: dict | None = None
    exaggeration: float | None = Field(None, ge=0.25, le=2.0)
    cfg_weight: float | None = Field(None, ge=0, le=1)
    temperature: float | None = Field(None, ge=0.05, le=2)
    seed: int | None = None
    length_scale: float = Field(1.0, ge=0.5, le=2.0)
    noise_scale: float | None = None
    noise_w: float | None = None
    sentence_silence: float = Field(0.3, ge=0, le=3)
    notes: str = ""


class TakeIn(BaseModel):
    voice_id: str
    text: str = Field(min_length=1)
    node_id: str | None = None
    exaggeration: float | None = Field(None, ge=0.25, le=2.0)
    length_scale: float | None = Field(None, ge=0.5, le=2.0)


class PronunciationIn(BaseModel):
    term: str = Field(min_length=1)
    spoken: str = Field(min_length=1)


@app.get("/api/voice/models")
def voice_models():
    return voice.available_models()


@app.get("/api/projects/{pid}/voices")
def voices_list(pid: str):
    return voice.list_voices(pid)


@app.post("/api/projects/{pid}/voices")
def voices_save(pid: str, x: VoiceIn):
    return voice.save_voice(pid, x.model_dump(exclude_none=True))


@app.get("/api/projects/{pid}/voices/{vid}/consistency")
def voices_consistency(pid: str, vid: str):
    return voice.consistency_report(pid, vid)


@app.post("/api/projects/{pid}/voice/takes")
def voice_take(pid: str, x: TakeIn):
    ov = {k: v for k, v in {"exaggeration": x.exaggeration, "length_scale": x.length_scale}.items() if v is not None}
    return voice.synthesize(pid, x.voice_id, x.text, x.node_id, ov or None)


@app.get("/api/projects/{pid}/voice/takes")
def voice_takes(pid: str, node_id: str | None = None, voice_id: str | None = None):
    return voice.takes(pid, node_id, voice_id)


@app.post("/api/projects/{pid}/voice/takes/{tid}/approve")
def voice_take_approve(pid: str, tid: str):
    return voice.approve_take(pid, tid)


@app.post("/api/projects/{pid}/voice/narrate")
def voice_narrate(pid: str, voice_id: str | None = None):
    return voice.narrate_project(pid, voice_id)


@app.get("/api/projects/{pid}/pronunciations")
def pron_list(pid: str):
    return voice.pronunciations(pid)


@app.post("/api/projects/{pid}/pronunciations")
def pron_save(pid: str, x: PronunciationIn):
    return voice.set_pronunciation(pid, x.term, x.spoken)


@app.delete("/api/projects/{pid}/pronunciations/{term}")
def pron_delete(pid: str, term: str):
    return voice.delete_pronunciation(pid, term)


class ProgramIn(BaseModel):
    preset: str | None = None


@app.post("/api/projects/{pid}/voice/export")
def voice_export(pid: str, x: ProgramIn | None = None):
    if x and x.preset and x.preset not in audio_analysis.PRESETS:
        from .errors import InvalidInput

        raise InvalidInput("Preset: " + ", ".join(audio_analysis.PRESETS))
    return voice.export_program(pid, preset=x.preset if x else None)


# --- casting (P3)
class AuditionIn(BaseModel):
    character_id: str | None = None
    text: str | None = None
    candidates: list[dict] | None = None


@app.get("/api/projects/{pid}/casting/candidates")
def casting_candidates(pid: str):
    return casting.candidates(pid)


@app.get("/api/projects/{pid}/casting/suggest/{character_id}")
def casting_suggest(pid: str, character_id: str):
    return casting.suggest(pid, character_id)


@app.post("/api/projects/{pid}/casting/auditions")
def casting_audition(pid: str, x: AuditionIn):
    return casting.audition(pid, x.character_id, x.text, x.candidates)


@app.get("/api/projects/{pid}/casting/auditions")
def casting_list(pid: str, character_id: str | None = None):
    return casting.list_(pid, character_id)


@app.post("/api/projects/{pid}/casting/auditions/{aid}/choose")
def casting_choose(pid: str, aid: str, name: str | None = None):
    return casting.choose(pid, aid, name)


# --- dialoghi a piu voci
@app.get("/api/projects/{pid}/dialogue/{node_id}")
def dialogue_preview(pid: str, node_id: str):
    n = core.one("SELECT * FROM narrative_nodes WHERE id=? AND project_id=?", (node_id, pid))
    if not n:
        raise NotFound("Scena non trovata")
    lines = dialogue.parse(pid, json.loads(n["content_json"] or "{}").get("text") or "")
    cm = (
        dialogue.cast_map(pid, sorted({ln["speaker"] for ln in lines}))
        if lines and voice.list_voices(pid)
        else {"voices": {}, "fallback": []}
    )
    return {
        "lines": lines,
        "cast": {k: v["name"] for k, v in cm["voices"].items()},
        "fallback_to_narrator": cm["fallback"],
        "takes": dialogue.scene_lines(pid, node_id),
    }


@app.post("/api/projects/{pid}/dialogue/{node_id}/render")
def dialogue_render(pid: str, node_id: str):
    return dialogue.render_scene(pid, node_id)


# --- effetti, Foley, ambienze
class SoundGenIn(BaseModel):
    category: Literal["sfx", "foley", "ambience"] = "sfx"
    prompt: str = Field(min_length=2)
    name: str | None = None
    duration: float = Field(6, ge=1, le=120)
    variants: int = Field(2, ge=1, le=4)
    loop: bool = True
    seed: int | None = None
    tags: list[str] | None = None


class SoundImportIn(BaseModel):
    asset_id: str
    category: Literal["sfx", "foley", "ambience", "music_bed", "voice", "other"] = "sfx"
    name: str | None = None
    license: str = ""
    loop: bool = False
    tags: list[str] | None = None


class CueIn(BaseModel):
    category: Literal["sfx", "foley", "ambience"] | None = None
    description: str | None = None
    prompt_en: str | None = None
    anchor_text: str | None = None
    duration: float | None = Field(None, ge=0.5, le=120)
    sound_id: str | None = None
    status: Literal["planned", "generated", "skipped"] | None = None


@app.get("/api/projects/{pid}/sounds")
def sounds_list(pid: str, category: str | None = None, q: str | None = None):
    return sound.library(pid, category, q)


@app.post("/api/projects/{pid}/sounds/generate")
def sounds_generate(pid: str, x: SoundGenIn):
    return sound.generate(pid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/sounds/import")
def sounds_import(pid: str, x: SoundImportIn):
    return sound.import_sound(pid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/sounds/{sid}/loop")
def sounds_loop(pid: str, sid: str, crossfade_s: float | None = None):
    return sound.make_loop(pid, sid, crossfade_s)


@app.delete("/api/projects/{pid}/sounds/{sid}")
def sounds_delete(pid: str, sid: str):
    return {"ok": sound.delete(pid, sid)}


@app.post("/api/projects/{pid}/sounds/cues")
def cues_make(pid: str, node_id: str | None = None):
    return sound.cue_sheet(pid, [node_id] if node_id else None)


@app.get("/api/projects/{pid}/sounds/cues")
def cues_list(pid: str, node_id: str | None = None):
    return sound.cues(pid, node_id)


@app.put("/api/projects/{pid}/sounds/cues/{cid}")
def cues_update(pid: str, cid: str, x: CueIn):
    return sound.update_cue(pid, cid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/sounds/cues/generate")
def cues_generate(pid: str):
    return sound.generate_cues(pid)


# --- mixer multitraccia
class MixSessionIn(BaseModel):
    name: str = "Mix"
    preset: str = "podcast"
    duck_db: float = Field(-12, ge=-40, le=0)


class MixSessionEdit(BaseModel):
    name: str | None = None
    preset: str | None = None
    master_gain_db: float | None = Field(None, ge=-24, le=12)
    duck_db: float | None = Field(None, ge=-40, le=0)


class MixAutoIn(BaseModel):
    name: str = "Mix del progetto"
    preset: str | None = None
    music_asset_id: str | None = None


class MixTrackIn(BaseModel):
    name: str = Field(min_length=1)
    kind: Literal["voice", "music", "sfx", "foley", "ambience", "other"] = "other"
    gain_db: float | None = Field(None, ge=-60, le=12)
    pan: float | None = Field(None, ge=-1, le=1)
    duck: bool | None = None


class MixTrackEdit(BaseModel):
    name: str | None = None
    gain_db: float | None = Field(None, ge=-60, le=12)
    pan: float | None = Field(None, ge=-1, le=1)
    mute: bool | None = None
    solo: bool | None = None
    duck: bool | None = None
    ordinal: int | None = None


class MixClipIn(BaseModel):
    asset_id: str
    start_s: float = Field(0, ge=0)
    offset_s: float = Field(0, ge=0)
    duration_s: float | None = Field(None, gt=0)
    gain_db: float = Field(0, ge=-60, le=24)
    fade_in_s: float = Field(0, ge=0)
    fade_out_s: float = Field(0, ge=0)
    loop: bool = False
    label: str | None = None


class MixClipEdit(BaseModel):
    track_id: str | None = None
    label: str | None = None
    start_s: float | None = Field(None, ge=0)
    offset_s: float | None = Field(None, ge=0)
    duration_s: float | None = Field(None, gt=0)
    gain_db: float | None = Field(None, ge=-60, le=24)
    fade_in_s: float | None = Field(None, ge=0)
    fade_out_s: float | None = Field(None, ge=0)
    loop: bool | None = None


@app.get("/api/audio/presets")
def audio_presets():
    return audio_analysis.PRESETS


@app.get("/api/projects/{pid}/mix/sessions")
def mix_sessions(pid: str):
    return mixer.sessions(pid)


@app.post("/api/projects/{pid}/mix/sessions")
def mix_session_new(pid: str, x: MixSessionIn):
    return mixer.create_session(pid, x.name, x.preset, x.duck_db)


@app.post("/api/projects/{pid}/mix/auto")
def mix_auto(pid: str, x: MixAutoIn):
    return mixer.build_from_project(pid, x.name, x.preset, x.music_asset_id)


@app.get("/api/projects/{pid}/mix/sessions/{sid}")
def mix_session_get(pid: str, sid: str):
    return mixer.get(pid, sid)


@app.put("/api/projects/{pid}/mix/sessions/{sid}")
def mix_session_edit(pid: str, sid: str, x: MixSessionEdit):
    return mixer.update_session(pid, sid, x.model_dump(exclude_none=True))


@app.delete("/api/projects/{pid}/mix/sessions/{sid}")
def mix_session_delete(pid: str, sid: str):
    return {"ok": mixer.delete_session(pid, sid)}


@app.post("/api/projects/{pid}/mix/sessions/{sid}/tracks")
def mix_track_new(pid: str, sid: str, x: MixTrackIn):
    kw = {k: v for k, v in x.model_dump(exclude={"name", "kind"}).items() if v is not None}
    return mixer.add_track(pid, sid, x.name, x.kind, **kw)


@app.put("/api/projects/{pid}/mix/tracks/{tid}")
def mix_track_edit(pid: str, tid: str, x: MixTrackEdit):
    return mixer.update_track(pid, tid, x.model_dump(exclude_none=True))


@app.delete("/api/projects/{pid}/mix/tracks/{tid}")
def mix_track_delete(pid: str, tid: str):
    return {"ok": mixer.delete_track(pid, tid)}


@app.post("/api/projects/{pid}/mix/tracks/{tid}/clips")
def mix_clip_new(pid: str, tid: str, x: MixClipIn):
    return mixer.add_clip(
        pid, tid, x.asset_id, x.start_s, **x.model_dump(exclude={"asset_id", "start_s"}, exclude_none=True)
    )


@app.put("/api/projects/{pid}/mix/clips/{cid}")
def mix_clip_edit(pid: str, cid: str, x: MixClipEdit):
    return mixer.update_clip(pid, cid, x.model_dump(exclude_none=True))


@app.delete("/api/projects/{pid}/mix/clips/{cid}")
def mix_clip_delete(pid: str, cid: str):
    return {"ok": mixer.delete_clip(pid, cid)}


@app.post("/api/projects/{pid}/mix/sessions/{sid}/render")
def mix_render(pid: str, sid: str, stems: bool = True):
    return mixer.render(pid, sid, stems)


@app.get("/api/projects/{pid}/audio/waveform/{asset_id}")
def audio_waveform(pid: str, asset_id: str, buckets: int = 400):
    return mixer.waveform(pid, asset_id, max(50, min(2000, buckets)))


class AudioQCIn(BaseModel):
    asset_id: str
    preset: str = "podcast"


@app.post("/api/projects/{pid}/audio/qc")
def audio_qc(pid: str, x: AudioQCIn):
    a = core.one("SELECT * FROM assets WHERE id=? AND project_id=?", (x.asset_id, pid))
    if not a:
        raise NotFound("File non trovato")
    an = audio_analysis.analyze(core.resolve(a["path"]))
    ck = audio_analysis.check(an, x.preset)
    core.exec(
        "INSERT INTO audio_qc VALUES(?,?,?,?,?,?,?,?)",
        (core.uid(), pid, "asset", x.asset_id, x.preset, ck["status"], json.dumps({**an, **ck}), core.now()),
    )
    return {**an, **ck}


# =========================================================================== musica (P4: Music Create Studio)
class MusicIn(BaseModel):
    mode: Literal["simple", "custom"] = "simple"
    title: str | None = None
    prompt: str = ""
    style: str = ""
    lyrics: str = ""
    generate_lyrics: bool = False
    instrumental: bool = False
    duration: float = 60
    variants: int = Field(2, ge=1, le=4)
    advanced: dict = {}


class MusicEditIn(BaseModel):
    start: float | None = None
    end: float | None = None
    fade_in: float | None = None
    fade_out: float | None = None
    at: float | None = None
    lufs: float | None = None
    two_stems: str | None = None


class LyricsIn(BaseModel):
    prompt: str
    style: str = ""


@app.get("/api/projects/{pid}/music/tracks")
def music_tracks(pid: str):
    return music.tracks(pid)


@app.post("/api/projects/{pid}/music/create")
def music_create(pid: str, x: MusicIn):
    return music.create(pid, x.model_dump())


@app.post("/api/projects/{pid}/music/lyrics")
def music_lyrics(pid: str, x: LyricsIn):
    return {"lyrics": writer.generate_lyrics(pid, x.prompt, x.style)}


class SectionItem(BaseModel):
    kind: str = "other"
    label: str = Field(min_length=1)
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    lyrics: str = ""
    style: str = ""


class SectionsIn(BaseModel):
    sections: list[SectionItem]


class ReplaceIn(BaseModel):
    section_id: str | None = None
    start: float | None = Field(None, ge=0)
    end: float | None = Field(None, gt=0)
    lyrics: str | None = None
    style: str | None = None
    strength: float = Field(0.9, ge=0.3, le=1.0)
    crossfade: float = Field(0.6, ge=0.1, le=3)
    variants: int = Field(2, ge=1, le=4)
    seed: int | None = None


class ExtendIn(BaseModel):
    seconds: float = Field(30, ge=5, le=120)
    where: Literal["end", "start"] = "end"
    kind: str | None = None
    label: str | None = None
    lyrics: str | None = None
    style: str | None = None
    variants: int = Field(2, ge=1, le=4)
    seed: int | None = None


@app.get("/api/projects/{pid}/music/tracks/{tid}")
def music_track_get(pid: str, tid: str):
    t = music.track(pid, tid)
    return {
        **t,
        "analysis": json.loads(t["analysis_json"] or "{}"),
        "stems": json.loads(t["stems_json"] or "{}"),
        "edit": json.loads(t["edit_json"] or "{}"),
        "sections": music.sections(pid, tid),
    }


@app.post("/api/projects/{pid}/music/tracks/{tid}/video")
def music_video_make(pid: str, tid: str, images: bool | None = None, wait: bool = False):
    """Video musicale del brano: scene dal testo, tagli a tempo, titolo e testo karaoke (1.42). Dalla 1.43 parte
    nel lavoratore (la pagina segue l'avanzamento con /api/jobs/{id}); wait=true lo fa subito e restituisce il video."""
    from . import music_video

    music.track(pid, tid)
    if wait:
        return music_video.make(pid, tid, images)
    j = core.enqueue(pid, "studio-task", "studio_task", {"task": "music_video",
                                                          "args": {"track_id": tid, "images": images}}, priority=50)
    return {"job_id": j["id"], "status": j["status"]}


@app.get("/api/jobs/{jid}")
def job_get(jid: str):
    j = core.one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not j:
        from .errors import NotFound

        raise NotFound("Lavoro non trovato")
    return {**j, "result": json.loads(j.get("result_json") or "{}")}


@app.post("/api/projects/{pid}/music/tracks/{tid}/analyze")
def music_analyze(pid: str, tid: str, reset_sections: bool = False):
    return music.analyze(pid, tid, reset_sections)


@app.get("/api/projects/{pid}/music/tracks/{tid}/sections")
def music_sections(pid: str, tid: str):
    return music.sections(pid, tid)


@app.put("/api/projects/{pid}/music/tracks/{tid}/sections")
def music_sections_save(pid: str, tid: str, x: SectionsIn):
    return music.save_sections(pid, tid, [s.model_dump() for s in x.sections])


@app.post("/api/projects/{pid}/music/tracks/{tid}/replace")
def music_replace(pid: str, tid: str, x: ReplaceIn):
    return music.replace_section(pid, tid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/music/tracks/{tid}/extend")
def music_extend(pid: str, tid: str, x: ExtendIn):
    return music.extend(pid, tid, x.model_dump(exclude_none=True))


@app.get("/api/projects/{pid}/music/tracks/{tid}/lineage")
def music_lineage(pid: str, tid: str):
    return music.lineage(pid, tid)


@app.post("/api/projects/{pid}/music/tracks/{tid}/favorite")
def music_favorite(pid: str, tid: str, value: bool = True):
    return music.set_favorite(pid, tid, value)


@app.get("/api/projects/{pid}/music/compare")
def music_compare(pid: str, a: str, b: str):
    return music.compare(pid, a, b)


@app.post("/api/projects/{pid}/music/tracks/{tid}/mix")
def music_mix(pid: str, tid: str):
    return music.mix_session(pid, tid)


@app.post("/api/projects/{pid}/music/tracks/{tid}/mix/render")
def music_mix_render(pid: str, tid: str):
    return music.render_mix(pid, tid)


@app.post("/api/projects/{pid}/music/tracks/{tid}/{op}")
def music_edit(pid: str, tid: str, op: str, x: MusicEditIn):
    if op == "qc":
        return music.qc(pid, tid)
    if op.startswith("export-"):
        return music.export(pid, tid, op.split("-", 1)[1])
    return music.edit(pid, tid, op, {k: v for k, v in x.model_dump().items() if v is not None})


# =========================================================================== video (P5/P6)
class ShotIn(BaseModel):
    prompt: str = Field(min_length=3)
    negative_prompt: str | None = None
    node_id: str | None = None
    width: int = 832
    height: int = 480
    frames: int = 33
    fps: int = 16


@app.get("/api/projects/{pid}/video/shots")
def video_shots(pid: str):
    out = video_gen.shots(pid)
    for s in out:  # con quale motore e stata fatta la ripresa (Wan, LTX-Video, fotogrammi chiave)
        a = core.one("SELECT metadata_json FROM assets WHERE id=?", (s["asset_id"],)) if s.get("asset_id") else None
        meta = json.loads((a or {}).get("metadata_json") or "{}")
        s["engine"] = meta.get("mode") or ("wan" if meta.get("workflow") else None) if a else None
    return out


@app.post("/api/projects/{pid}/video/shots")
def video_add_shot(pid: str, x: ShotIn):
    return video_gen.add_shot(pid, x.model_dump())


@app.post("/api/projects/{pid}/video/plan")
def video_plan(pid: str):
    return video_gen.plan_shots(pid)


@app.post("/api/projects/{pid}/video/shots/{sid}/generate")
def video_generate(pid: str, sid: str):
    from . import stages

    # stesso motore della pipeline su questo PC: Wan (NVIDIA), LTX-Video (AMD), fotogrammi chiave (sempre)
    return stages.remake_shot(pid, sid)


@app.post("/api/projects/{pid}/video/to-timeline")
def video_to_timeline(pid: str):
    return video_gen.to_timeline(pid)


class ShotEdit(BaseModel):
    prompt: str | None = None
    negative_prompt: str | None = None
    shot_size: str | None = None
    angle: str | None = None
    movement: str | None = None
    lens: str | None = None
    duration_s: float | None = None
    description: str | None = None
    dialogue: str | None = None
    mode: Literal["t2v", "i2v", "ref", "anim", "inbetween"] | None = None
    keyframe_asset_id: str | None = None
    reference_asset_id: str | None = None
    transition: str | None = None
    transition_s: float | None = None
    notes: str | None = None
    width: int | None = None
    height: int | None = None
    seed: int | None = None


class IdsIn(BaseModel):
    ids: list[str]


class ScreenplayIn(BaseModel):
    int_ext: str = "INT."
    location: str = ""
    time_of_day: str = "GIORNO"
    synopsis: str = ""
    elements: list[dict] = []
    node_id: str | None = None


class FountainIn(BaseModel):
    text: str = Field(min_length=3)
    replace: bool = False


@app.get("/api/video/grammar")
def video_grammar():
    lab = lambda d: {k: v[0] if isinstance(v, tuple) else v for k, v in d.items()}  # noqa: E731
    return {
        "sizes": lab(video_gen.SIZES),
        "angles": lab(video_gen.ANGLES),
        "movements": lab(video_gen.MOVES),
        "transitions": video_gen.TRANSITIONS,
        "modes": video_gen.MODES,
        "screenplay_types": list(screenplay.TYPES),
        "int_ext": list(screenplay.INT_EXT),
        "times": list(screenplay.TIMES),
        "aspects": list(storyboard.ASPECTS),
    }


@app.put("/api/projects/{pid}/video/shots/{sid}")
def video_shot_edit(pid: str, sid: str, x: ShotEdit):
    return video_gen.update_shot(pid, sid, x.model_dump(exclude_none=True))


@app.delete("/api/projects/{pid}/video/shots/{sid}")
def video_shot_delete(pid: str, sid: str):
    return {"ok": video_gen.delete_shot(pid, sid)}


@app.post("/api/projects/{pid}/video/shots/reorder")
def video_shot_reorder(pid: str, x: IdsIn):
    return video_gen.reorder_shots(pid, x.ids)


@app.post("/api/projects/{pid}/video/plan-from-screenplay")
def video_plan_screenplay(pid: str, max_shots: int = 8):
    return video_gen.plan_from_screenplay(pid, max_shots=max(1, min(20, max_shots)))


@app.post("/api/projects/{pid}/video/generate-all")
def video_generate_all(pid: str):
    return video_gen.generate_all(pid)


@app.post("/api/projects/{pid}/storyboard/{sid}")
def storyboard_frame(pid: str, sid: str, aspect: str = "16:9"):
    return storyboard.generate_frame(pid, sid, aspect)


@app.post("/api/projects/{pid}/storyboard")
def storyboard_all(pid: str, only_missing: bool = True, aspect: str = "16:9"):
    return storyboard.generate_all(pid, only_missing, aspect)


@app.post("/api/projects/{pid}/storyboard-pdf")
def storyboard_pdf(pid: str):
    return storyboard.export_pdf(pid)


@app.get("/api/projects/{pid}/screenplay")
def screenplay_list(pid: str):
    return {"scenes": screenplay.scenes(pid), "estimate": screenplay.page_estimate(pid)}


@app.post("/api/projects/{pid}/screenplay")
def screenplay_new(pid: str, x: ScreenplayIn):
    return screenplay.save(pid, x.model_dump())


@app.put("/api/projects/{pid}/screenplay/{sid}")
def screenplay_edit(pid: str, sid: str, x: ScreenplayIn):
    return screenplay.save(pid, x.model_dump(), sid)


@app.delete("/api/projects/{pid}/screenplay/{sid}")
def screenplay_delete(pid: str, sid: str):
    return {"ok": screenplay.delete(pid, sid)}


@app.post("/api/projects/{pid}/screenplay/reorder")
def screenplay_reorder(pid: str, x: IdsIn):
    return screenplay.reorder(pid, x.ids)


@app.post("/api/projects/{pid}/screenplay/from-story")
def screenplay_from_story(pid: str, replace: bool = False):
    return screenplay.from_narrative(pid, replace=replace)


@app.post("/api/projects/{pid}/screenplay/import")
def screenplay_import(pid: str, x: FountainIn):
    return screenplay.import_fountain(pid, x.text, x.replace)


@app.get("/api/projects/{pid}/screenplay/fountain")
def screenplay_fountain(pid: str):
    return {"text": screenplay.to_fountain(pid)}


@app.post("/api/projects/{pid}/screenplay/export")
def screenplay_export(pid: str, fmt: Literal["pdf", "fountain"] = "pdf"):
    return screenplay.export_pdf(pid) if fmt == "pdf" else screenplay.export_fountain(pid)


# =========================================================================== videogioco (P7)
class GameDesignIn(BaseModel):
    template: Literal["visual_novel", "point_click", "topdown_rpg", "platformer", "puzzle", "adventure"] | None = None
    title: str | None = None
    genre: str | None = None
    pitch: str | None = None
    pillars: list[str] | str | None = None
    core_loop: str | None = None
    controls: str | None = None
    art_style: str | None = None
    audience: str | None = None
    win_condition: str | None = None
    lose_condition: str | None = None
    scope: str | None = None
    notes: str | None = None


class GameEntityIn(BaseModel):
    model_config = {"extra": "allow"}
    name: str = Field(min_length=1, max_length=200)


class LevelGenIn(BaseModel):
    template: str | None = None
    name: str | None = None
    width: int | None = Field(None, ge=4, le=256)
    height: int | None = Field(None, ge=4, le=128)
    seed: int | None = None


class DialogueGenIn(BaseModel):
    npc_id: str
    brief: str = Field(min_length=3)
    name: str | None = None


@app.get("/api/game/catalog")
def game_catalog():
    from . import game_builder, game_design

    return {
        "templates": game_design.TEMPLATES,
        "legend": game_design.LEGEND,
        "item_types": game_design.ITEM_TYPES,
        "behaviours": game_design.BEHAVIOURS,
        "objectives": game_design.OBJECTIVES,
        "entity_types": game_design.ENTITY_TYPES,
        "actions": game_design.ACTIONS,
        "help": game_builder.HELP,
        "expressions": {k: v[0] for k, v in animation.anim_art.EXPRESSIONS.items()},
    }


@app.get("/api/projects/{pid}/game")
def game_overview(pid: str):
    from . import game_design

    return game_design.overview(pid)


@app.get("/api/projects/{pid}/game/design")
def game_gdd(pid: str):
    from . import game_design

    return game_design.gdd(pid)


@app.put("/api/projects/{pid}/game/design")
def game_gdd_save(pid: str, x: GameDesignIn):
    from . import game_design

    return game_design.save_gdd(pid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/game/design/from-story")
def game_gdd_story(pid: str, template: str | None = None):
    from . import game_design

    return game_design.gdd_from_story(pid, template)


@app.post("/api/projects/{pid}/game/content/from-story")
def game_content_story(pid: str):
    from . import game_design

    return game_design.content_from_story(pid)


@app.post("/api/projects/{pid}/game/npcs/from-characters")
def game_npcs_chars(pid: str):
    from . import game_design

    return game_design.npcs_from_characters(pid)


@app.post("/api/projects/{pid}/game/dialogues/generate")
def game_dialogue_gen(pid: str, x: DialogueGenIn):
    from . import game_design

    return game_design.dialogue_from_text(pid, x.npc_id, x.brief, x.name)


@app.post("/api/projects/{pid}/game/levels/generate")
def game_level_gen(pid: str, x: LevelGenIn):
    from . import game_design

    return game_design.generate_level(pid, x.template, x.name, x.width, x.height, x.seed)


@app.get("/api/projects/{pid}/game/portraits")
def game_portraits(pid: str):
    from . import game_design

    return game_design.portraits(pid)


@app.post("/api/projects/{pid}/game/portraits/{character_id}")
def game_portrait_gen(pid: str, character_id: str, expression: str = "neutral"):
    from . import game_design

    return game_design.generate_portrait(pid, character_id, expression)


@app.post("/api/projects/{pid}/game/levels/{eid}/background")
def game_level_bg(pid: str, eid: str):
    from . import game_design

    return game_design.generate_level_background(pid, eid)


@app.post("/api/projects/{pid}/game/levels/{eid}/check")
def game_level_check(pid: str, eid: str):
    from . import game_qa

    return game_qa.check_level(pid, eid)


@app.post("/api/projects/{pid}/game/items/{eid}/icon")
def game_item_icon(pid: str, eid: str):
    from . import game_design

    return game_design.generate_item_icon(pid, eid)


@app.post("/api/projects/{pid}/game/build")
def game_build(pid: str, template: str | None = None):
    from . import game_builder

    r = game_builder.build(pid, template)
    if "qa" in r:
        r["qa"] = {
            **r["qa"],
            "checks": [
                {"type": a, "status": b, "details": c, "label": quality.LABELS.get(a, a)}
                for a, b, c in r["qa"]["checks"]
            ],
        }
    return r


@app.get("/api/projects/{pid}/game/{kind}")
def game_entities(pid: str, kind: str):
    from . import game_design

    return game_design.entities(pid, kind)


@app.post("/api/projects/{pid}/game/{kind}")
def game_entity_new(pid: str, kind: str, x: GameEntityIn):
    from . import game_design

    return game_design.save(pid, kind, x.model_dump())


@app.put("/api/projects/{pid}/game/{kind}/{eid}")
def game_entity_edit(pid: str, kind: str, eid: str, x: GameEntityIn):
    from . import game_design

    if game_design.get(pid, eid)["kind"] != kind:
        raise HTTPException(404, "Elemento non trovato")
    return game_design.save(pid, kind, x.model_dump(), eid)


@app.delete("/api/projects/{pid}/game/{kind}/{eid}")
def game_entity_delete(pid: str, kind: str, eid: str):
    from . import game_design

    return {"ok": game_design.delete(pid, eid)}


# =========================================================================== animazione (P6)
class AnimStyleIn(BaseModel):
    style_prompt: str | None = None
    negative_prompt: str | None = None
    style_locked: bool | None = None
    palette: list[str] | None = None
    palette_locked: bool | None = None
    palette_strength: float | None = Field(None, ge=0, le=1)
    seed: int | None = None
    reference_asset_id: str | None = None


class SheetGenIn(BaseModel):
    kind: Literal["view", "expression", "pose", "mouth"]
    items: list[str] | None = None


class MouthAnchorIn(BaseModel):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(0.16, gt=0, le=1)


class BackgroundIn(BaseModel):
    name: str = ""
    location: str = ""
    time_of_day: str = ""
    description: str = ""
    prompt: str = ""


class LayerIn(BaseModel):
    type: Literal["background", "character", "image", "text"]
    asset_id: str | None = None
    character_id: str | None = None
    background_id: str | None = None
    name: str | None = None
    params: dict = {}
    keys: list[dict] = []


class LayerEdit(BaseModel):
    asset_id: str | None = None
    name: str | None = None
    params: dict | None = None
    keys: list[dict] | None = None


class LipsyncIn(BaseModel):
    audio_asset_id: str
    offset: float = Field(0, ge=0, le=600)
    engine: Literal["auto", "rhubarb", "energy"] = "auto"
    dialog: str | None = None


@app.get("/api/animation/catalog")
def anim_catalog():
    return {
        "views": {k: v[0] for k, v in animation.anim_art.VIEWS.items()},
        "expressions": {k: v[0] for k, v in animation.anim_art.EXPRESSIONS.items()},
        "poses": {k: v[0] for k, v in animation.anim_art.POSES.items()},
        "mouths": animation.anim_art.MOUTHS,
        "layer_types": list(animation.LAYER_TYPES),
    }


@app.get("/api/projects/{pid}/animation")
def anim_overview(pid: str):
    return animation.overview(pid)


@app.get("/api/projects/{pid}/animation/style")
def anim_style(pid: str):
    return animation.style(pid)


@app.put("/api/projects/{pid}/animation/style")
def anim_style_save(pid: str, x: AnimStyleIn):
    return animation.save_style(pid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/animation/palette-from/{asset_id}")
def anim_palette_from(pid: str, asset_id: str, n: int = 8):
    return animation.palette_from_asset(pid, asset_id, max(2, min(16, n)))


@app.get("/api/projects/{pid}/animation/characters")
def anim_characters(pid: str):
    return animation.characters(pid)


@app.post("/api/projects/{pid}/animation/characters/{cid}/generate")
def anim_sheet_generate(pid: str, cid: str, x: SheetGenIn):
    return animation.generate_set(pid, cid, x.kind, x.items)


@app.post("/api/projects/{pid}/animation/characters/{cid}/{kind}/{item}")
def anim_sheet_item(pid: str, cid: str, kind: str, item: str, seed: int | None = None):
    return animation.generate_item(pid, cid, kind, item, seed)


@app.post("/api/projects/{pid}/animation/characters/{cid}/sheet-pdf")
def anim_sheet_pdf(pid: str, cid: str):
    return animation.export_character_sheet(pid, cid)


@app.post("/api/projects/{pid}/animation/sheets/{sid}/approve")
def anim_sheet_approve(pid: str, sid: str, approved: bool = True):
    return animation.approve_item(pid, sid, approved)


@app.put("/api/projects/{pid}/animation/sheets/{sid}/mouth")
def anim_sheet_mouth(pid: str, sid: str, x: MouthAnchorIn):
    return animation.set_mouth_anchor(pid, sid, x.x, x.y, x.w)


@app.get("/api/projects/{pid}/animation/backgrounds")
def anim_backgrounds(pid: str):
    return animation.backgrounds(pid)


@app.post("/api/projects/{pid}/animation/backgrounds")
def anim_background_new(pid: str, x: BackgroundIn):
    return animation.save_background(pid, x.model_dump())


@app.post("/api/projects/{pid}/animation/backgrounds/from-story")
def anim_backgrounds_story(pid: str):
    return animation.backgrounds_from_story(pid)


@app.post("/api/projects/{pid}/animation/background-bible")
def anim_background_bible(pid: str):
    return animation.export_background_bible(pid)


@app.put("/api/projects/{pid}/animation/backgrounds/{bid}")
def anim_background_edit(pid: str, bid: str, x: BackgroundIn):
    return animation.save_background(pid, x.model_dump(), bid)


@app.delete("/api/projects/{pid}/animation/backgrounds/{bid}")
def anim_background_delete(pid: str, bid: str):
    return {"ok": animation.delete_background(pid, bid)}


@app.post("/api/projects/{pid}/animation/backgrounds/{bid}/generate")
def anim_background_generate(pid: str, bid: str):
    return animation.generate_background(pid, bid)


@app.post("/api/projects/{pid}/animation/backgrounds/{bid}/approve")
def anim_background_approve(pid: str, bid: str, approved: bool = True):
    return animation.approve_background(pid, bid, approved)


@app.get("/api/projects/{pid}/animation/shots/{shot_id}/layers")
def anim_layers(pid: str, shot_id: str):
    return {"layers": animation.layers(pid, shot_id), "keyframes": animation.keyframes(pid, shot_id)}


@app.post("/api/projects/{pid}/animation/shots/{shot_id}/layers")
def anim_layer_new(pid: str, shot_id: str, x: LayerIn):
    return animation.add_layer(pid, shot_id, x.model_dump())


@app.post("/api/projects/{pid}/animation/shots/{shot_id}/auto-layout")
def anim_auto_layout(pid: str, shot_id: str, replace: bool = False):
    return animation.auto_layout(pid, shot_id, replace)


@app.post("/api/projects/{pid}/animation/shots/{shot_id}/layers/reorder")
def anim_layer_reorder(pid: str, shot_id: str, x: IdsIn):
    return animation.reorder_layers(pid, shot_id, x.ids)


@app.put("/api/projects/{pid}/animation/layers/{lid}")
def anim_layer_edit(pid: str, lid: str, x: LayerEdit):
    return animation.update_layer(pid, lid, x.model_dump(exclude_none=True))


@app.delete("/api/projects/{pid}/animation/layers/{lid}")
def anim_layer_delete(pid: str, lid: str):
    return {"ok": animation.delete_layer(pid, lid)}


@app.post("/api/projects/{pid}/animation/layers/{lid}/lipsync")
def anim_lipsync(pid: str, lid: str, x: LipsyncIn):
    return animation.lipsync(pid, lid, x.audio_asset_id, x.offset, x.engine, x.dialog)


@app.delete("/api/projects/{pid}/animation/layers/{lid}/lipsync")
def anim_lipsync_clear(pid: str, lid: str):
    return animation.clear_lipsync(pid, lid)


@app.get("/api/projects/{pid}/animation/shots/{shot_id}/preview.png")
def anim_preview(pid: str, shot_id: str, t: float = 0.0, width: int = 640):
    return Response(
        anim_render.preview_png(pid, shot_id, max(0.0, t), max(160, min(1920, width))), media_type="image/png"
    )


@app.post("/api/projects/{pid}/animation/shots/{shot_id}/keyframe")
def anim_keyframe(pid: str, shot_id: str, position: Literal["start", "end"] = "start"):
    return animation.make_keyframe(pid, shot_id, position)


@app.post("/api/projects/{pid}/animation/shots/{shot_id}/render")
def anim_render_shot(pid: str, shot_id: str, height: int = 720):
    if height not in (480, 720, 1080):
        raise HTTPException(422, "Altezza: 480, 720 o 1080")
    return anim_render.render_shot(pid, shot_id, (height * 16 // 9 // 2 * 2, height))


@app.post("/api/projects/{pid}/animation/shots/{shot_id}/inbetween")
def anim_inbetween(pid: str, shot_id: str):
    return animation.inbetween(pid, shot_id)


@app.post("/api/projects/{pid}/animation/animatic")
def anim_animatic(pid: str, fps: int = Query(12, ge=6, le=30), audio: bool = True):
    return animation.animatic(pid, fps=fps, with_audio=audio)


# =========================================================================== libro (P1)
class BookMetaIn(BaseModel):
    logline: str | None = None
    premise: str | None = None
    structure: str | None = None
    pov_mode: str | None = None
    tense: str | None = None
    target_words: int | None = Field(None, ge=1000, le=1_000_000)
    audience: str | None = None
    genre: str | None = None
    subtitle: str | None = None
    author: str | None = None
    publisher: str | None = None
    isbn: str | None = None
    edition: str | None = None
    copyright_text: str | None = None
    dedication: str | None = None
    synopsis: str | None = None
    trim_size: str | None = None
    body_font_size: float | None = Field(None, ge=8, le=16)
    paper: Literal["white", "cream", "coated"] | None = None


class ArchitectIn(BaseModel):
    chapters: int | None = Field(None, ge=3, le=80)
    parts: int = Field(3, ge=1, le=10)
    force: bool = False


class ChapterIn(BaseModel):
    title: str | None = None
    pov: str | None = None
    goal: str | None = None
    conflict: str | None = None
    outcome: str | None = None
    brief: str | None = None
    beats: list[str] | None = None
    time_label: str | None = None
    target_words: int | None = None
    subplots: list[str] | None = None
    text: str | None = None
    note: str = ""


class NewChapterIn(BaseModel):
    part_id: str | None = None
    after_id: str | None = None
    title: str = "Nuovo capitolo"
    brief: str = ""


class PartIn(BaseModel):
    title: str = ""


class OrderIn(BaseModel):
    layout: list[dict]


class SplitIn(BaseModel):
    at_paragraph: int
    title: str = "Nuovo capitolo"


class ArcIn(BaseModel):
    character: str | None = None
    character_id: str | None = None
    start_state: str = ""
    end_state: str = ""
    arc: str = ""
    beats: list[dict] = []


class SubplotIn(BaseModel):
    name: str = Field(min_length=1)
    description: str = ""
    status: str = "open"
    chapters: list[str] = []
    resolution_node_id: str | None = None


class CoverIn(BaseModel):
    art_asset_id: str | None = None
    text_color: str = "#FFFFFF"
    back_color: str = "#1d2b44"


class CoverArtIn(BaseModel):
    prompt: str | None = None


class BookExportIn(BaseModel):
    cover_asset_id: str | None = None
    print_cover: bool = True


@app.get("/api/projects/{pid}/book")
def book_overview(pid: str):
    return {
        "meta": book.meta(pid),
        "stats": book.stats(pid),
        "parts": book.parts(pid),
        "chapters": book.chapters(pid),
        "arcs": book.arcs(pid),
        "subplots": book.subplots(pid),
        "structures": book.STRUCTURES,
        "pov_modes": book.POV_MODES,
        "trim_sizes": list(book.TRIM_SIZES),
    }


@app.put("/api/projects/{pid}/book/meta")
def book_meta(pid: str, x: BookMetaIn):
    return book.save_meta(pid, x.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/book/architect")
def book_architect(pid: str, x: ArchitectIn):
    return book.architect(pid, x.chapters, x.parts, x.force)


@app.post("/api/projects/{pid}/book/parts")
def book_add_part(pid: str, x: PartIn):
    return {"id": book.add_part(pid, x.title)}


@app.post("/api/projects/{pid}/book/chapters")
def book_add_chapter(pid: str, x: NewChapterIn):
    return book.add_chapter(pid, x.part_id, x.after_id, x.title, x.brief)


@app.put("/api/projects/{pid}/book/order")
def book_order(pid: str, x: OrderIn):
    return book.reorder(pid, x.layout)


@app.post("/api/projects/{pid}/book/write-missing")
def book_write_missing(pid: str, x: WriteIn):
    return book.write_missing(pid, x.limit)


@app.get("/api/projects/{pid}/book/chapters/{cid}")
def book_chapter(pid: str, cid: str):
    return book.chapter(pid, cid)


@app.put("/api/projects/{pid}/book/chapters/{cid}")
def book_chapter_save(pid: str, cid: str, x: ChapterIn):
    return book.update_chapter(pid, cid, x.model_dump(exclude_none=True))


@app.delete("/api/projects/{pid}/book/chapters/{cid}")
def book_chapter_archive(pid: str, cid: str):
    return book.archive_chapter(pid, cid)


@app.post("/api/projects/{pid}/book/chapters/{cid}/split")
def book_split(pid: str, cid: str, x: SplitIn):
    return book.split_chapter(pid, cid, x.at_paragraph, x.title)


@app.post("/api/projects/{pid}/book/chapters/{cid}/merge-next")
def book_merge(pid: str, cid: str):
    return book.merge_with_next(pid, cid)


@app.post("/api/projects/{pid}/book/chapters/{cid}/write")
def book_write_chapter(pid: str, cid: str):
    return book.write_chapter(pid, cid)


@app.get("/api/projects/{pid}/book/chapters/{cid}/versions/{v}")
def book_version(pid: str, cid: str, v: int):
    return book.version_text(pid, cid, v)


@app.get("/api/projects/{pid}/book/chapters/{cid}/diff")
def book_diff(pid: str, cid: str, v1: int, v2: int):
    return book.diff_versions(pid, cid, v1, v2)


@app.post("/api/projects/{pid}/book/chapters/{cid}/versions/{v}/restore")
def book_restore(pid: str, cid: str, v: int):
    return book.restore_version(pid, cid, v)


@app.post("/api/projects/{pid}/book/chapters/{cid}/edit/{kind}")
def book_edit_pass(pid: str, cid: str, kind: str):
    return editing.rewrite_pass(pid, cid, kind)


@app.post("/api/projects/{pid}/book/chapters/{cid}/continuity")
def book_continuity(pid: str, cid: str):
    return editing.continuity_check(pid, cid)


@app.get("/api/projects/{pid}/book/chapters/{cid}/mechanical")
def book_mechanical(pid: str, cid: str):
    return editing.mechanical_checks(book.chapter(pid, cid)["text"])


@app.post("/api/projects/{pid}/book/developmental")
def book_developmental(pid: str):
    return editing.developmental_review(pid)


@app.get("/api/projects/{pid}/book/passes")
def book_passes(pid: str, node_id: str | None = None):
    return editing.passes(pid, node_id)


@app.get("/api/projects/{pid}/book/passes/{pass_id}")
def book_pass(pid: str, pass_id: str):
    return editing.pass_detail(pid, pass_id)


@app.post("/api/projects/{pid}/book/passes/{pass_id}/{decision}")
def book_pass_decide(pid: str, pass_id: str, decision: Literal["accept", "reject"]):
    return editing.decide(pid, pass_id, decision == "accept")


@app.post("/api/projects/{pid}/book/arcs")
def book_arc(pid: str, x: ArcIn):
    return book.save_arc(pid, x.model_dump())


@app.post("/api/projects/{pid}/book/subplots")
def book_subplot(pid: str, x: SubplotIn):
    return book.save_subplot(pid, x.model_dump())


@app.post("/api/projects/{pid}/book/cover/art")
def book_cover_art(pid: str, x: CoverArtIn):
    return cover.generate_art(pid, x.prompt)


@app.post("/api/projects/{pid}/book/cover")
def book_cover(pid: str, x: CoverIn):
    last = core.one(
        "SELECT metadata_json FROM deliverables WHERE project_id=? AND type='book_pdf' ORDER BY created_at DESC LIMIT 1",
        (pid,),
    )
    pages = json.loads(last["metadata_json"]).get("pages") if last else None
    pages = pages or max(48, book.stats(pid)["pages_estimate"] + 8)
    return {
        "ebook": cover.ebook_cover(pid, x.art_asset_id, x.text_color),
        "print": cover.print_cover(pid, pages, x.art_asset_id, x.text_color, x.back_color),
    }


@app.get("/api/projects/{pid}/book/covers")
def book_covers(pid: str):
    return cover.latest(pid)


@app.post("/api/projects/{pid}/book/export")
def book_export(pid: str, x: BookExportIn):
    q = quality.run(pid)
    if not q["passed"]:
        from .errors import InvalidInput

        raise InvalidInput(quality.blocking_message(q), details={"checks": q["checks"]})
    return {"deliverables": exporters.book(pid, x.cover_asset_id, x.print_cover), "quality": q}


@app.get("/api/files")
def file_by_path(path: str):
    """Scarica un file generato (solo dentro le cartelle exports/assets dello Studio)."""
    from .errors import InvalidInput

    if not (path.startswith("exports/") or path.startswith("assets/")) or ".." in path:
        raise InvalidInput("Percorso non consentito")
    return _file(path)


# =========================================================================== sistema (P9/P11)
class SettingsIn(BaseModel):
    paths: dict | None = None
    services: dict | None = None
    models: dict | None = None
    workflows: dict | None = None
    profile: Literal["auto", "basic", "balanced", "quality"] | None = None
    author: str | None = None
    backup: dict | None = None
    video: dict | None = None  # {"ltx": "on"|"always"|"off", "titles": "on"|"off"}


class RestoreIn(BaseModel):
    confirm: bool = False
    accept_full_db: bool = False


@app.get("/api/system/info")
def system_info():
    return {"version": settings.app_version(), "settings": settings.public(), "database": core.db_status()}


_versions_cache: dict = {"at": 0.0, "data": None}


@app.get("/api/system/video-engine")
def system_video_engine():
    """Quale motore fa le inquadrature dei film su questo PC e perche (per Sistema e per la pagina del film)."""
    from . import ltx_video, stages

    real = stages._real_video_possible(None)
    reason = None if real else ltx_video.unavailable_reason()
    engine = "wan" if real else "ltx-video" if reason is None else "keyframes"
    label = {"wan": "Wan 2.x (video AI, NVIDIA)", "ltx-video": "LTX-Video 2B (video AI)",
             "keyframes": "Fotogrammi chiave animati"}[engine]
    return {"engine": engine, "label": label, "reason": reason, "ltx": ltx_video.state()}


@app.post("/api/system/video-engine/retry-ltx")
def system_video_engine_retry():
    from . import ltx_video

    ltx_video.reset_learning()
    return system_video_engine()


@app.get("/api/system/worker")
def system_worker():
    from . import worker_status

    return worker_status.status()


@app.get("/api/system/versions")
def system_versions():
    """Versione in esecuzione e un'eventuale versione piu recente estratta in un'altra cartella."""
    import time as _t

    from . import app_versions

    if _versions_cache["data"] is None or _t.time() - _versions_cache["at"] > 300:
        _versions_cache["data"], _versions_cache["at"] = app_versions.check(), _t.time()
    return _versions_cache["data"]


@app.get("/api/system/health")
def system_health():
    """Controllo leggero usato dal supervisore dei processi e dall'app desktop."""
    return session.health()


@app.get("/api/system/recovery")
def system_recovery(check: bool = False):
    return session.recovery(force_check=check)


@app.get("/api/system/hardware")
def system_hardware():
    return hardware.detect()


@app.get("/api/system/components")
def system_components():
    return components.status()


@app.post("/api/system/components/{cid}/install")
def system_component_install(cid: str):
    return components.pull_ollama(cid)


@app.get("/api/system/components/verify")
def system_components_verify():
    return components.verify_installed()


@app.get("/api/system/settings")
def system_settings():
    return settings.public()


@app.put("/api/system/settings")
def system_settings_save(x: SettingsIn):
    patch = {k: v for k, v in x.model_dump().items() if v is not None}
    if "video" in patch:
        allowed = {"ltx": ("on", "always", "off"), "titles": ("on", "off")}
        bad = [f"{k}={v}" for k, v in patch["video"].items() if str(v) not in allowed.get(k, ())]
        if bad:
            from .errors import InvalidInput

            raise InvalidInput("Impostazioni video non valide: " + ", ".join(bad))
    if "paths" in patch:
        bad = [k for k in patch["paths"] if k not in settings.PATH_KEYS]
        if bad:
            from .errors import InvalidInput

            raise InvalidInput("Categorie di percorso non valide: " + ", ".join(bad))
        if "database" in patch["paths"]:
            from .errors import InvalidInput

            raise InvalidInput(
                "Il database si sposta solo con lo strumento guidato di AGGIORNA.bat (-SpostaDati)",
                hint="Evita di spostare il database su dischi rimovibili o NAS non verificati.",
            )
        from .errors import InvalidInput

        # cambiare il percorso senza copiare i dati lascerebbe lo Studio senza i suoi file
        raise InvalidInput(
            "I percorsi dei dati si cambiano da Dischi e offline: i file vengono copiati e verificati prima",
            hint="POST /api/system/storage/{categoria}/move",
        )
    return settings.save(patch)


@app.get("/api/system/providers")
def system_providers():
    return {
        n: {"engine": p.engine, "capabilities": p.capabilities(), "license": p.license, **p.health()}
        for n, p in providers.registry().items()
    }


@app.get("/api/system/provider-runs")
def system_provider_runs(project_id: str | None = None, limit: int = 100):
    if project_id:
        return core.rows(
            "SELECT * FROM provider_runs WHERE project_id=? ORDER BY started_at DESC LIMIT ?", (project_id, limit)
        )
    return core.rows("SELECT * FROM provider_runs ORDER BY started_at DESC LIMIT ?", (limit,))


@app.get("/api/system/workflows")
def system_workflows():
    return [
        {**{k: v for k, v in d.items() if k not in ("workflow", "bindings")}} for d in workflow_library.library_files()
    ]


@app.get("/api/system/backups")
def backups_list():
    return backup.listing()


@app.post("/api/system/backups")
def backups_create():
    return backup.create(kind="manual")


@app.get("/api/system/backups/{bid}/verify")
def backups_verify(bid: str):
    return backup.verify(bid)


@app.post("/api/system/backups/{bid}/restore")
def backups_restore(bid: str, x: RestoreIn):
    return backup.restore(bid, x.confirm, x.accept_full_db)


@app.delete("/api/system/backups/{bid}")
def backups_delete(bid: str):
    return {"ok": backup.delete(bid)}


@app.get("/api/system/comfyui/diagnosis")
def comfy_diagnosis():
    from . import comfy_doctor

    return comfy_doctor.diagnose()


@app.get("/api/system/comfyui/report", response_class=PlainTextResponse)
def comfy_report():
    from . import comfy_doctor

    return comfy_doctor.report_text()


@app.post("/api/system/comfyui/restart")
def comfy_restart():
    from . import comfy_doctor

    return comfy_doctor.restart()


@app.post("/api/system/comfyui/retry-gpu")
def comfy_retry_gpu():
    from . import comfy_doctor

    return comfy_doctor.retry_gpu()


class ComfyRepairIn(BaseModel):
    cpu: bool = False


@app.post("/api/system/comfyui/repair")
def comfy_repair(x: ComfyRepairIn):
    from . import comfy_doctor

    return comfy_doctor.repair(x.cpu)


@app.get("/api/system/diagnostics")
def diagnostics():
    """Diagnostica esportabile, senza token, password o contenuti dei progetti (sez. 42)."""
    logs = {}
    for name in ("backend.log", "worker.log", "launcher.log", "install.log", "update.log"):
        f = settings.path("logs") / name
        if f.exists():
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
            logs[name] = [_redact(l) for l in lines]
    return {
        "version": settings.app_version(),
        "hardware": hardware.detect(),
        "database": core.db_status(),
        "providers": {n: p.health() for n, p in providers.registry().items()},
        "components": components.status()["components"],
        "logs": logs,
    }


def _redact(line: str) -> str:
    import re

    line = re.sub(r"(?i)(token|password|secret|api[_-]?key|authorization)\S*\s*[:=]\s*\S+", r"\1=***", line)
    return re.sub(r"(?i)C:\\Users\\[^\\]+", r"C:\\Users\\***", line)


# ------------------------------------------------------------------------------------------------- P9: modelli e hardware
class RemoveModelIn(BaseModel):
    force: bool = False


class BenchIn(BaseModel):
    tests: list[str] | None = None


class LimitsIn(BaseModel):
    gpu_jobs: int | None = None
    vram_policy: Literal["block", "warn"] | None = None
    free_after_job: bool | None = None
    queue_timeout_s: int | None = None


@app.get("/api/system/models")
def system_models():
    return {"models": model_manager.models(), "disk": model_manager.disk(), "tasks": model_manager.tasks(10)}


@app.get("/api/system/models/tasks")
def system_model_tasks(limit: int = 30):
    return model_manager.tasks(limit)


@app.get("/api/system/models/tasks/{tid}")
def system_model_task(tid: str):
    return model_manager.task(tid)


@app.get("/api/system/models/{cid}")
def system_model(cid: str):
    return model_manager.get(cid)


@app.post("/api/system/models/{cid}/install")
def system_model_install(cid: str):
    return model_manager.install(cid)


@app.post("/api/system/models/{cid}/update")
def system_model_update(cid: str):
    return model_manager.update(cid)


@app.post("/api/system/models/{cid}/verify")
def system_model_verify(cid: str):
    return model_manager.verify(cid)


@app.post("/api/system/models/{cid}/remove")
def system_model_remove(cid: str, x: RemoveModelIn):
    return model_manager.remove(cid, x.force)


@app.get("/api/system/compat")
def system_compat(refresh: bool = False):
    return compat.report(compat.machine(force=refresh))


@app.get("/api/system/compat/matrix")
def system_compat_matrix():
    return compat.matrix()


@app.get("/api/system/compat/workflow/{name}")
def system_compat_workflow(name: str):
    wf = workflow_library.get(name)
    return resources.preflight(wf["name"], workflow_library.required_models(wf), policy="warn")


@app.get("/api/system/benchmarks")
def system_benchmarks(limit: int = 200):
    return compat.benchmarks(limit)


@app.post("/api/system/benchmarks")
def system_benchmark_run(x: BenchIn):
    return compat.run_benchmark(x.tests)


@app.get("/api/system/benchmarks/{run_id}")
def system_benchmark_get(run_id: str):
    return compat.benchmark_run(run_id)


@app.get("/api/system/resources")
def system_resources():
    return resources.status()


@app.put("/api/system/resources/limits")
def system_resources_limits(x: LimitsIn):
    return resources.set_limits({k: v for k, v in x.model_dump().items() if v is not None})


@app.post("/api/system/resources/release")
def system_resources_release():
    return resources.release()


# ------------------------------------------------------------------------------------------------- P11: dischi e offline
class MoveIn(BaseModel):
    dest: str
    force: bool = False


class RelinkIn(BaseModel):
    path: str
    confirm: bool = False


class CheckLocationIn(BaseModel):
    path: str
    kind: str | None = None


class OfflineModeIn(BaseModel):
    offline: bool


class OfflineVerifyIn(BaseModel):
    functions: list[str] | None = None
    heavy: bool = False


class BackupPlanIn(BaseModel):
    auto_hours: float | None = None
    restore_test_days: float | None = None
    retention: int | None = None


@app.get("/api/system/storage")
def system_storage():
    return storage.overview()


@app.get("/api/system/storage/volumes")
def system_storage_volumes():
    return storage.volumes()


@app.post("/api/system/storage/check")
def system_storage_check(x: CheckLocationIn):
    return storage.check_location(x.path, x.kind)


@app.get("/api/system/storage/tasks/{tid}")
def system_storage_task(tid: str):
    return storage.task(tid)


@app.post("/api/system/storage/{kind}/move")
def system_storage_move(kind: str, x: MoveIn):
    return storage.move(kind, x.dest, force=x.force)


@app.get("/api/system/storage/{kind}/candidates")
def system_storage_candidates(kind: str):
    return storage.relink_candidates(kind)


@app.post("/api/system/storage/{kind}/relink")
def system_storage_relink(kind: str, x: RelinkIn):
    return storage.relink(kind, x.path, x.confirm)


@app.get("/api/system/offline")
def system_offline():
    return offline.status()


@app.put("/api/system/offline")
def system_offline_mode(x: OfflineModeIn):
    return offline.set_mode(x.offline)


@app.post("/api/system/offline/verify")
def system_offline_verify(x: OfflineVerifyIn):
    return offline.verify(x.functions, x.heavy)


@app.get("/api/system/backups/restore-tests")
def system_restore_tests(limit: int = 20):
    from . import maintenance

    s = settings.load().get("backup") or {}
    last_auto = maintenance.last_auto_backup()
    return {
        "tests": backup.restore_tests(limit),
        "plan": {k: s.get(k) for k in ("auto_hours", "restore_test_days", "retention", "include_assets")},
        "last_auto_backup": last_auto,
    }


@app.post("/api/system/backups/restore-test")
def system_restore_test(backup_id: str | None = None):
    return backup.restore_test(backup_id)


@app.put("/api/system/backups/plan")
def system_backup_plan(x: BackupPlanIn):
    from .errors import InvalidInput

    patch = {k: v for k, v in x.model_dump().items() if v is not None}
    if "auto_hours" in patch and not 0 <= patch["auto_hours"] <= 24 * 30:
        raise InvalidInput("auto_hours: tra 0 (disattivato) e 720")
    if "restore_test_days" in patch and not 0 <= patch["restore_test_days"] <= 90:
        raise InvalidInput("restore_test_days: tra 0 (disattivata) e 90")
    if "retention" in patch and not 3 <= patch["retention"] <= 500:
        raise InvalidInput("retention: tra 3 e 500")
    return settings.save({"backup": patch})["backup"]


@app.post("/api/system/shutdown")
def shutdown():
    """Usato dal launcher per una chiusura ordinata."""
    import os
    import threading

    (settings.path("logs") / "shutdown.request").write_text(core.now(), encoding="utf-8")
    session.end()
    threading.Timer(0.5, lambda: os._exit(0)).start()
    return {"ok": True}


__all__ = ["app", "HTTPException"]
