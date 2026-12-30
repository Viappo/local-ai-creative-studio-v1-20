"""1.48: vignette con difetti riparate da sole e RIFAI STORIA E VIGNETTE nella pagina del progetto."""

from backend.app import core, pipelines, visual_qa


def _drain():
    from test_books_gifts import _drain as d

    d()


def _failed(pid, check):
    return [r for r in visual_qa.run(pid)["results"] if r["status"] == "failed" and r["check"] == check]


def test_small_panels_are_upscaled(project, fake_llm, fake_comfy, lacs_home):
    p = project(kind="comic", target_length="4 pagine")
    pipelines.start(p["id"])
    _drain()
    pid = p["id"]
    if True:  # una vignetta disegnata ma piccola (le immagini finte sono tinta unita: si mette un disegno vero)
        from PIL import Image

        x = core.one("SELECT c.id,a.path FROM comic_panels c JOIN comic_pages g ON g.id=c.page_id JOIN assets a "
                     "ON a.id=c.asset_id WHERE g.project_id=? LIMIT 1", (pid,))
        Image.effect_noise((256, 320), 60).convert("RGB").save(core.resolve(x["path"]), "PNG")
        small = _failed(pid, "resolution")
    assert small
    out = visual_qa.repair(pid)
    assert out["ingrandite"] >= 1, out
    assert x["id"] in {r["panel_id"] for r in small}
    assert x["id"] not in {r["panel_id"] for r in _failed(pid, "resolution")}


def test_redo_from_project_page(client, project, fake_llm, fake_comfy, lacs_home):
    p = project(kind="comic", target_length="4 pagine")
    pipelines.start(p["id"])
    _drain()
    r = client.post(f"/api/projects/{p['id']}/comic/redo")
    assert r.status_code == 200, r.text
    _drain()
    rows = core.rows("SELECT c.prompt,c.asset_id FROM comic_panels c JOIN comic_pages g ON g.id=c.page_id "
                     "WHERE g.project_id=?", (p["id"],))
    assert rows and all(x["prompt"] and x["asset_id"] for x in rows)
    assert client.post(f"/api/projects/{p['id']}/comic/repair").status_code == 200
