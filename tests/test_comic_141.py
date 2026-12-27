"""1.41.0: il fumetto di Stefano (12 dic) non era un fumetto: niente balloon, protagonista diverso in ogni vignetta,
colore e bianco e nero mescolati, sempre la griglia 2x2, niente copertina. Pipeline completa sul profilo AMD."""

import pytest
import json

from backend.app import comic_layout, comic_pro, compat, core, pipelines, workflow_library

from test_comic_amd_e2e import AMD, _drain, _lock, _realistic


# prove end-to-end lunghe (pipeline intere con FFmpeg): nella CI, non nell'autotest dell'installazione
pytestmark = pytest.mark.engine


def _comic(project, fake_llm, fake_comfy, monkeypatch, style="fantasy"):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    p = project(kind="comic")
    core.exec("UPDATE projects SET style=?,target_length='4 tavole' WHERE id=?", (style, p["id"]))
    pipelines.start(p["id"])
    _drain()
    jobs = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (p["id"],))
    assert {j["status"] for j in jobs} == {"completed"}, jobs
    return p["id"]


def _panel_graphs(fake_comfy):
    out = []
    for g in fake_comfy.graphs:
        save = next((n for n in g.values() if n.get("class_type") == "SaveImage"), None)
        if save and "comic" in save["inputs"].get("filename_prefix", ""):
            out.append(g)
    return out


def _texts(g):
    enc = [n["inputs"]["text"] for n in g.values() if n.get("class_type") == "CLIPTextEncode"]
    return enc[0], enc[1]


def test_comic_is_a_real_comic(project, fake_llm, fake_comfy, monkeypatch):
    pid = _comic(project, fake_llm, fake_comfy, monkeypatch)
    # aspetto fisso dei personaggi e scheda del protagonista disegnata prima delle vignette
    chars = core.rows("SELECT name,visual_identity_json FROM story_characters WHERE project_id=?", (pid,))
    looks = [json.loads(c["visual_identity_json"]).get("prompt") for c in chars]
    assert looks and all(looks), chars
    sheet = core.one("SELECT * FROM identity_presets WHERE project_id=? AND mode='ipadapter'", (pid,))
    assert sheet and sheet["reference_asset_id"]
    graphs = _panel_graphs(fake_comfy)
    ip = [g for g in graphs if any(n.get("class_type") == "IPAdapterAdvanced" for n in g.values())]
    assert len(ip) >= len(graphs) - 2, "le vignette non usano la scheda del personaggio"  # scheda e copertina senza
    # stile bloccato: colore pieno in tutte, bianco e nero escluso, stesso aspetto del protagonista
    prot_look = looks[0]
    for g in ip:
        pos, neg = _texts(g)
        assert pos.startswith("(full color comic book illustration:1.3), fantasy"), pos[:80]
        assert "photorealistic" in neg
        assert "grayscale" in neg and "black and white" in neg
        assert prot_look[:40] in pos
    # regia di tavola: layout diversi
    presets = {json.loads(r["layout_json"])["preset"] for r in core.rows(
        "SELECT layout_json FROM comic_pages WHERE project_id=?", (pid,))}
    assert len(presets) >= 3, presets
    # lettering: didascalie e balloon dalla sceneggiatura su ogni tavola
    for pg in core.rows("SELECT id FROM comic_pages WHERE project_id=?", (pid,)):
        kinds = {e["element_type"] for e in core.rows("SELECT element_type FROM board_elements WHERE page_id=?", (pg["id"],))}
        assert {"speech", "caption"} <= kinds, kinds
    # copertina in testa al PDF digitale
    d = core.one("SELECT metadata_json FROM deliverables WHERE project_id=? AND type='comic_pdf' ORDER BY created_at DESC "
                 "LIMIT 1", (pid,))
    assert json.loads(d["metadata_json"])["cover"] is True


def test_black_and_white_style_stays_black_and_white(project, fake_llm, fake_comfy, monkeypatch):
    _comic(project, fake_llm, fake_comfy, monkeypatch, style="noir in bianco e nero")
    for g in _panel_graphs(fake_comfy):
        pos, neg = _texts(g)
        assert pos.startswith("(black and white comic book art"), pos[:60]
        assert "color" in neg


def test_panel_is_drawn_in_the_shape_of_its_frame():
    assert comic_pro.size_for(2.0, {}) == {"width": 1344, "height": 768}
    assert comic_pro.size_for(0.4, {}) == {"width": 640, "height": 1536}
    cpu = comic_pro.size_for(1.75, {"width": 640, "height": 832, "steps": 18})
    assert cpu["steps"] == 18 and cpu["width"] > cpu["height"] and cpu["width"] * cpu["height"] <= 640 * 832 * 1.1
    assert comic_pro.plan_presets(8)[0] == "hero_top" and len(set(comic_pro.plan_presets(8))) >= 6
    assert all(x in comic_layout.PRESETS for x in comic_pro.PAGE_PRESETS)
    assert workflow_library.IDENTITY_WORKFLOW == "comic_sdxl_ipadapter"


def _ckpt(g):
    return next(n["inputs"]["ckpt_name"] for n in g.values() if n.get("class_type") == "CheckpointLoaderSimple")


def test_panels_use_dreamshaper_turbo_with_eight_steps(project, fake_llm, fake_comfy, monkeypatch):
    _comic(project, fake_llm, fake_comfy, monkeypatch)
    graphs = _panel_graphs(fake_comfy)
    assert graphs and {_ckpt(g) for g in graphs} == {"DreamShaperXL_Turbo_v2_1.safetensors"}
    for g in graphs:
        ks = next(n for n in g.values() if n.get("class_type") == "KSampler")
        assert ks["inputs"]["steps"] == 8 and ks["inputs"]["cfg"] == 2.0


def test_without_dreamshaper_the_comic_still_works_with_sdxl_base(project, fake_llm, fake_comfy, monkeypatch):
    from backend.app import settings

    (settings.path("models") / "comfyui" / "checkpoints" / "DreamShaperXL_Turbo_v2_1.safetensors").unlink()
    _comic(project, fake_llm, fake_comfy, monkeypatch)
    assert {_ckpt(g) for g in _panel_graphs(fake_comfy)} == {"sd_xl_base_1.0.safetensors"}
