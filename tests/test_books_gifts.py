"""1.37: libro completo (struttura, copertina illustrata, audiolibro) e regalo personalizzato con foto."""

import io
import json
import zipfile

from PIL import Image

from conftest import needs_ffmpeg

from backend.app import core, gifts, pipelines, worker


def _drain():
    from backend.app import comic_batch

    for _ in range(3000):
        if not (comic_batch.process_one() or worker.once()):
            return


def _jobs(pid):
    return core.rows("SELECT queue,status,error,result_json FROM jobs WHERE project_id=?", (pid,))


def _photo():
    b = io.BytesIO()
    Image.new("RGB", (512, 640), (200, 150, 120)).save(b, "JPEG")
    return ("sofia.jpg", b.getvalue(), "image/jpeg")


@needs_ffmpeg
def test_book_pipeline_makes_cover_art_and_audiobook(project, fake_llm, fake_comfy, fake_piper):
    p = project(kind="book", target_length="40 pagine")
    pipelines.start(p["id"])
    _drain()
    jobs = _jobs(p["id"])
    assert {j["status"] for j in jobs} == {"completed"}, [(j["queue"], j["error"]) for j in jobs]
    assert core.one("SELECT logline FROM book_meta WHERE project_id=?", (p["id"],))["logline"]
    types = {d["type"] for d in core.rows("SELECT type FROM deliverables WHERE project_id=?", (p["id"],))}
    assert {"book_docx", "book_pdf", "book_epub", "book_cover_ebook", "audio_master_mp3"} <= types, types
    art = core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE '%cover_art%'", (p["id"],))
    assert art


def test_book_without_engines_still_exports(project, fake_llm):
    p = project(kind="book")
    pipelines.start(p["id"])
    _drain()
    jobs = {j["queue"]: j for j in _jobs(p["id"])}
    assert {j["status"] for j in jobs.values()} == {"completed"}
    assert "note" in json.loads(jobs["audio-gpu"]["result_json"])


def test_gift_storybook_with_photo(fake_llm, fake_comfy, fake_piper, lacs_home):
    r = gifts.create(
        {
            "format": "libro",
            "name": "Sofia",
            "age": 7,
            "appearance": "a 7 year old girl with curly brown hair and a yellow raincoat",
            "traits": "curiosa, coraggiosa",
            "quirks": "mangia sempre il gelato al pistacchio",
            "passions": "faro, stelle",
            "occasion": "Compleanno",
            "from_name": "Nonno Stefano",
            "theme": "il segreto del faro",
            "pages": 20,
        },
        _photo(),
    )
    pid = r["project"]["id"]
    _drain()
    jobs = _jobs(pid)
    assert {j["status"] for j in jobs} == {"completed"}, [(j["queue"], j["error"]) for j in jobs]
    # tutti i disegni con il workflow somigliante (IP-Adapter) e la foto caricata come riferimento
    ip = [g for g in fake_comfy.graphs if any("IPAdapter" in (n.get("class_type") or "") for n in g.values())]
    assert ip and len(ip) == len([g for g in fake_comfy.graphs if any(n.get("class_type") == "SaveImage" for n in g.values())])
    assert any(name.startswith("sofia") or name.endswith(".jpg") for name in fake_comfy.uploads)
    from backend.app import book

    chs = [c for c in book.chapters(pid, with_text=True) if c["text"].strip()]
    assert chs and all(c.get("illustration_path") for c in chs)
    ep = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='book_epub'", (pid,))
    names = zipfile.ZipFile(core.resolve(ep["path"])).namelist()
    assert sum(1 for n in names if n.startswith("OEBPS/img")) == len(chs)
    m = core.one("SELECT dedication FROM book_meta WHERE project_id=?", (pid,))
    assert "Sofia" in m["dedication"] and "Nonno Stefano" in m["dedication"]


def test_gift_comic_uses_photo_for_likeness(fake_llm, fake_comfy, lacs_home, monkeypatch):
    from test_comic_amd_e2e import _realistic

    _realistic(fake_comfy, monkeypatch)
    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "la corsa del rally", "pages": 4}, _photo())
    pid = r["project"]["id"]
    _drain()
    jobs = _jobs(pid)
    assert {j["status"] for j in jobs} == {"completed"}, [(j["queue"], j["error"]) for j in jobs]
    b = core.one("SELECT workflow_id FROM comic_batch_runs WHERE project_id=?", (pid,))
    from backend.app import workflow_library

    assert workflow_library.get(b["workflow_id"])["name"] in ("comic_sdxl_ipadapter", "comic_dreamshaper_turbo_ipadapter")
    assert core.one("SELECT COUNT(*) n FROM comic_pages WHERE project_id=?", (pid,))["n"] == 4
    # 1.47: dalla foto si disegna il ritratto del protagonista; le vignette usano il ritratto, non la foto intera
    sheet = core.one("SELECT id,metadata_json FROM assets WHERE project_id=? AND metadata_json LIKE '%from_photo%'", (pid,))
    assert sheet, "manca il ritratto disegnato dalla foto"
    from backend.app import identity_control

    assert identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"] == sheet["id"]
    assert r["photo_asset_id"] not in core.one("SELECT reference_asset_ids_json FROM visual_identities WHERE project_id=?",
                                               (pid,))["reference_asset_ids_json"]
    script = [c for c in fake_llm.calls if "FUMETTO REGALO" in json.dumps(c.get("messages"), ensure_ascii=False)]
    assert script, "la sceneggiatura del regalo non chiede abiti e luoghi diversi"


def test_gift_api_and_page(client):
    assert "CREA IL REGALO" in client.get("/static/regalo.html").text
    name, data, mime = _photo()
    r = client.post(
        "/api/gifts",
        data={"data": json.dumps({"format": "fumetto", "name": "Luca", "start": False})},
        files={"photo": (name, data, mime)},
    )
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["photo_asset_id"] and j["project"]["kind"] == "comic" and j["pipeline_run"] is None
    bad = client.post("/api/gifts", data={"data": json.dumps({"format": "fumetto", "name": ""})})
    assert bad.status_code == 422 and "nome" in bad.text
