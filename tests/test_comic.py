"""P2 Fumetto: sceneggiatura, generazione via ComfyUI (simulato), board, batch, export, watermark, review, identita."""

import json
import zipfile

from PIL import Image

from backend.app import (
    assets,
    board_editor,
    comic_batch,
    comic_export,
    comics,
    core,
    dependencies,
    identity_control,
    review_notes,
    story,
    visual_comics,
    watermarks,
    workflow_library,
    writer,
)


def test_library_workflows_registered():
    names = {w["name"] for w in core.rows("SELECT name FROM visual_workflows WHERE project_id IS NULL")}
    assert {"comic_sdxl_txt2img", "comic_sdxl_ipadapter", "video_wan21_t2v_1_3b", "music_ace_step_v1"} <= names


def test_missing_models_reported(project):
    from backend.app.errors import EngineNotInstalled
    import pytest

    p = project(kind="comic")
    comics.plan(p["id"], 1, 1)
    panel = comics.pages(p["id"])[0]["panels"][0]
    with pytest.raises(EngineNotInstalled) as e:
        visual_comics.generate_panel(p["id"], panel["id"])
    assert "sd_xl_base_1.0" in e.value.message


def test_script_generate_compose_export(project, fake_llm, fake_comfy):
    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Ada", "description": "short red hair, yellow raincoat"})
    comics.plan(p["id"], 2, 4)
    assert writer.write_comic_script(p["id"])["written"] == 8
    panel = comics.pages(p["id"])[0]["panels"][0]
    assert (
        panel["prompt"].startswith("medium shot, woman at lighthouse") and json.loads(panel["dialogue_json"])[0]["speaker"] == "Ada"
    )
    r = visual_comics.generate_panel(p["id"], panel["id"])
    graph = fake_comfy.graphs[-1]
    assert "yellow raincoat" in graph["6"]["inputs"]["text"], "identita del personaggio nel prompt"
    assert graph["3"]["inputs"]["seed"] == r["seed"]
    gen = core.one("SELECT * FROM visual_generations WHERE panel_id=?", (panel["id"],))
    assert gen["status"] == "completed" and gen["output_asset_id"] == r["asset"]["id"]
    run = core.one("SELECT * FROM provider_runs WHERE project_id=? AND provider='comfyui'", (p["id"],))
    assert run["status"] == "completed" and run["seed"] == r["seed"] and "CreativeML" in run["license"]
    f = comics.compose(p["id"], comics.pages(p["id"])[0]["id"])
    # formato comic USA 168,3 x 260,4 mm + 3 mm di abbondanza per lato, a 300 dpi
    W, H = round(168.3 / 25.4 * 300), round(260.4 / 25.4 * 300)
    b = round(3 / 25.4 * 300)
    assert Image.open(f).size == (W + 2 * b, H + 2 * b)
    out = comic_export.export_all(p["id"], print_pdf=False)
    with zipfile.ZipFile(core.resolve(out["cbz"]["path"])) as z:
        assert "ComicInfo.xml" in z.namelist() and "0001.jpg" in z.namelist()


def test_batch_runs_through_real_pipeline(project, fake_llm, fake_comfy):
    p = project(kind="comic")
    comics.plan(p["id"], 2, 2)
    wf = workflow_library.default_for("comic_panel", p["id"])
    b = comic_batch.create(p["id"], wf["id"], {"skip_generated": True})
    assert b["total_panels"] == 4
    for _ in range(20):
        if not comic_batch.process_one():
            break
    s = comic_batch.status(b["id"])
    assert s["status"] == "completed" and s["completed_panels"] == 4
    assert len(core.rows("SELECT * FROM deliverables WHERE project_id=? AND type='comic_page'", (p["id"],))) == 2


def test_character_change_invalidates_only_dependent_panels(project, fake_llm, fake_comfy, client):
    p = project(kind="comic")
    client.post(f"/api/projects/{p['id']}/characters", json={"name": "Ada", "description": "red hair"})
    client.post(f"/api/projects/{p['id']}/characters", json={"name": "Bruno", "description": "beard"})
    comics.plan(p["id"], 1, 2)
    p1, p2 = comics.pages(p["id"])[0]["panels"]
    board_editor.save_panel(p["id"], p1["id"], {"prompt": "Ada on the stairs"})
    board_editor.save_panel(p["id"], p2["id"], {"prompt": "Bruno at the door"})
    visual_comics.generate_panel(p["id"], p1["id"])
    visual_comics.generate_panel(p["id"], p2["id"])
    r = client.post(
        f"/api/projects/{p['id']}/characters", json={"name": "Ada", "description": "short blond hair"}
    ).json()
    assert [x["id"] for x in r["invalidated"]] == [p1["id"]]
    st = {x["id"]: x["status"] for x in comics.pages(p["id"])[0]["panels"]}
    assert st[p1["id"]] == "stale" and st[p2["id"]] == "generated"
    assert dependencies.graph(p["id"])


def test_board_editor_revisions(project):
    p = project(kind="comic")
    page = comics.plan(p["id"], 1, 4)[0]
    e = board_editor.element(
        p["id"], page["id"], {"element_type": "speech", "content": "Ciao", "x": 10, "y": 10, "width": 100, "height": 50}
    )
    board_editor.element(p["id"], page["id"], {**e, "content": "Salve", "style": {}})
    board_editor.save_layout(p["id"], page["id"], {"grid": "hero3"})
    revs = board_editor.revisions(page["id"])
    assert len(revs) >= 3
    restored = board_editor.restore(p["id"], page["id"], revs[-1]["id"])
    assert restored["layout"]["preset"] == "grid_2x2" and len(restored["geometry"]["panels"]) == 4


def test_watermark_and_review_notes(project):
    p = project(kind="comic")
    comics.plan(p["id"], 1, 1)
    f = core.EX / p["id"] / "comic_page_001.jpg"
    f.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (500, 700), "white").save(f)
    watermarks.save(
        p["id"],
        {
            "name": "PDF",
            "text_value": "BOZZA",
            "apply_pdf": True,
            "apply_preview": False,
            "position": "center",
            "opacity": 0.5,
        },
    )
    d = comic_export.export_pdf(p["id"])
    assert core.resolve(d["path"]).exists()
    n = review_notes.add(
        p["id"],
        {
            "subject_type": "project",
            "subject_id": p["id"],
            "note": "Correggere volto",
            "category": "visual",
            "priority": 20,
        },
    )
    assert n["author"] == "Autore"
    review_notes.resolve(n["id"])
    assert review_notes.list_(p["id"], status="resolved")[0]["id"] == n["id"]


def test_identity_presets_and_validation(project):
    p = project(kind="comic")
    a = assets.ingest(p["id"], "ref.png", b"png", "image/png")
    for mode in ("ipadapter", "controlnet", "faceid"):
        identity_control.save(p["id"], {"name": mode, "mode": mode, "reference_asset_id": a["id"]})
    wf = workflow_library.get("comic_sdxl_ipadapter")
    v = workflow_library.validate(wf["id"])
    assert v["modes"][0]["available"] and "ipadapter/ip-adapter-plus_sdxl_vit-h.safetensors" in v["models_missing"]
