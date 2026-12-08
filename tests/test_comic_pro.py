"""P2 Fumetto professionale: gabbie, lettering, composizione di stampa, PDF con TrimBox, CBZ manga, QA visivo, API."""

import io
import random
import zipfile

import pytest
from PIL import Image, ImageDraw
from pypdf import PdfReader

from backend.app import assets, board_editor, comic_export, comic_layout, comics, core, lettering, story, visual_qa
from backend.app.errors import Conflict

MM = 72 / 25.4


def _art(seed, size=(1400, 1800), flat=False):
    """Illustrazione di prova: forme casuali (mai piatta) oppure colore uniforme."""
    rnd = random.Random(seed)
    im = Image.new("RGB", size, (rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    if not flat:
        d = ImageDraw.Draw(im)
        for _ in range(40):
            x, y = rnd.randrange(size[0]), rnd.randrange(size[1])
            r = rnd.randrange(40, 300)
            d.ellipse((x - r, y - r, x + r, y + r), fill=(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)))
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


def _fill(pid, page, seeds=None, flat=()):
    for i, panel in enumerate(page["panels"]):
        s = (seeds or {}).get(i, i * 7 + 1)
        a = assets.ingest(pid, f"art_{page['page_no']}_{i}.png", _art(s, flat=i in flat), "image/png")
        board_editor.save_panel(pid, panel["id"], {"asset_id": a["id"]})


# ------------------------------------------------------------------ gabbie
@pytest.mark.parametrize("preset", list(comic_layout.PRESETS))
def test_presets_inside_trim_and_ordered(preset):
    W, H = comic_layout.FORMATS["us_comic"][:2]
    panels = comic_layout.compute(preset, W, H)
    assert panels
    for g in panels:
        for x, y in g["poly"]:
            assert -1e-6 <= x <= 1 + 1e-6 and -1e-6 <= y <= 1 + 1e-6
        assert comic_layout.polygon_area(g["poly"]) > 0.01
    tops = [min(p[1] for p in g["poly"]) for g in panels if not g.get("inset")]
    assert all(
        b >= a - 0.05 for a, b in zip(tops, tops[1:])
    ), "ordine di lettura dall'alto (tolleranza per i tagli obliqui)"


def test_rtl_mirrors_reading_order():
    W, H = comic_layout.FORMATS["manga_b6"][:2]
    ltr = comic_layout.compute("grid_2x2", W, H)
    rtl = comic_layout.compute("grid_2x2", W, H, rtl=True)
    assert min(x for x, _ in ltr[0]["poly"]) < 0.5 < min(x for x, _ in rtl[0]["poly"])


def test_apply_preset_adds_removes_and_protects_work(project):
    p = project(kind="comic")
    page = comics.plan(p["id"], 1, 4)[0]
    r = comic_layout.apply_preset(p["id"], page["id"], "grid_3x2")
    assert len(r["panels"]) == 6 and r["geometry"]["preset"] == "grid_3x2"
    board_editor.save_panel(p["id"], r["panels"][5]["id"], {"caption": "Lavoro da non perdere"})
    with pytest.raises(Conflict):
        comic_layout.apply_preset(p["id"], page["id"], "splash")
    r = comic_layout.apply_preset(p["id"], page["id"], "three_tier", spread=None)
    assert len(r["panels"]) == 7


def test_legacy_v120_layout_is_converted(project):
    p = project(kind="comic")
    page = comics.plan(p["id"], 1, 4)[0]
    board_editor.save_layout(p["id"], page["id"], {"grid": "hero3"})
    ed = board_editor.get(p["id"], page["id"])
    assert ed["geometry"]["preset"] == "hero_top" and ed["geometry"]["elements_units"] == "px800"


# ------------------------------------------------------------------ lettering
def test_fit_shrinks_then_overflows():
    short = lettering.fit("Ciao!", 600, 300, "ComicNeue", 300, 6.5, 9.5)
    assert not short["overflow"] and short["pt"] == 9.5
    long = lettering.fit("parola " * 200, 300, 120, "ComicNeue", 300, 6.5, 9.5)
    assert long["overflow"] and long["pt"] == 6.5


def test_auto_letter_places_balloons_inside_panels(project):
    p = project(kind="comic")
    page = comics.plan(p["id"], 1, 4)[0]
    for panel in page["panels"]:
        board_editor.save_panel(
            p["id"],
            panel["id"],
            {
                "caption": "Quella notte.",
                "dialogue": [{"speaker": "Ada", "text": "Chi e la?"}, {"speaker": "Bruno", "text": "Sono io, apri."}],
            },
        )
    r = lettering.auto_letter(p["id"], page["id"])
    assert r["created"] == 12
    ed = board_editor.get(p["id"], page["id"])
    for e in ed["elements"]:
        g = ed["geometry"]["panels"][[x["id"] for x in ed["panels"]].index(e["panel_id"])]
        x0, y0, x1, y1 = lettering.inner_box(g["poly"])
        assert x0 - 1e-6 <= e["x"] and e["x"] + e["width"] <= x1 + 1e-6 and y0 - 1e-6 <= e["y"]
    rep = comics.compose_report(p["id"], page["id"], "screen")
    assert not any(e["overflow"] for e in rep["elements"])
    qa = visual_qa.run(p["id"], page["id"])
    assert not [x for x in qa["results"] if x["check"] == "balloon_overlap"]


# ------------------------------------------------------------------ composizione e uscite
def test_compose_print_bleed_spread_and_screen(project):
    p = project(kind="comic")
    pages = comics.plan(p["id"], 2, 1)
    comic_layout.apply_preset(p["id"], pages[0]["id"], "splash", spread="left")
    comic_layout.apply_preset(p["id"], pages[1]["id"], "splash", spread="right")
    a = assets.ingest(p["id"], "wide.png", _art(3, (3000, 1600)), "image/png")
    board_editor.save_panel(p["id"], comics.pages(p["id"])[0]["panels"][0]["id"], {"asset_id": a["id"]})
    left = comics.compose_report(p["id"], pages[0]["id"], "print")
    right = comics.compose_report(p["id"], pages[1]["id"], "print")
    assert left["panels"][0]["has_art"] and right["panels"][0]["has_art"], "la pagina destra usa l'arte della sinistra"
    L, R = Image.open(left["path"]), Image.open(right["path"])
    assert L.size == R.size and L.getpixel((2, 2)) != (255, 255, 255), "splash a vivo fino all'abbondanza"
    scr = comics.compose_report(p["id"], pages[0]["id"], "screen")
    assert Image.open(scr["path"]).size[0] < L.size[0] and scr["dpi"] == comics.SCREEN_DPI


def test_print_pdf_trimbox_bleed_cmyk_and_preflight(project):
    p = project(kind="comic")
    pages = comics.plan(p["id"], 2, 4)
    _fill(p["id"], pages[0])  # la seconda tavola resta senza immagini
    d = comic_export.export_print_pdf(p["id"], crop_marks=True, color_mode="cmyk")
    r = PdfReader(str(core.resolve(d["path"])))
    tw, th = comic_layout.FORMATS["us_comic"][:2]
    pg = r.pages[0]
    assert abs(float(pg.trimbox.width) - tw * MM) < 1 and abs(float(pg.bleedbox.width) - (tw + 6) * MM) < 1
    assert float(pg.mediabox.width) > float(pg.bleedbox.width), "area di servizio per i crocini"
    img = next(iter(pg.images)).image
    assert img.mode == "CMYK"
    pre = d["preflight"]
    assert not pre["ok"] and any("Tavola 2" in x and "mancante" in x for x in pre["problems"])
    assert any("ICC" in w for w in pre["warnings"])


def test_cbz_manga_with_cover_and_digital_pdf(project):
    p = project(kind="comic")
    comic_layout.save_meta(p["id"], {"reading_direction": "rtl", "format": "manga_b6"})
    pages = comics.plan(p["id"], 2, 2)
    for pg in pages:
        _fill(p["id"], pg)
    c = comic_export.make_cover(p["id"], "ebook")
    assert core.resolve(c["path"]).exists()
    d = comic_export.export_cbz(p["id"])
    with zipfile.ZipFile(core.resolve(d["path"])) as z:
        names = z.namelist()
        info = z.read("ComicInfo.xml").decode()
    assert names[:2] == ["ComicInfo.xml", "0000.jpg"] and "0002.jpg" in names
    assert "<Manga>YesAndRightToLeft</Manga>" in info and 'Type="FrontCover"' in info
    pdf = comic_export.export_pdf(p["id"])
    assert len(PdfReader(str(core.resolve(pdf["path"]))).pages) == 3


def test_print_cover_uses_comic_format(project):
    p = project(kind="comic")
    pages = comics.plan(p["id"], 4, 1)
    _fill(p["id"], pages[0])
    c = comic_export.make_cover(p["id"], "print")
    pg = PdfReader(str(core.resolve(c["path"]))).pages[0]
    tw, th = comic_layout.FORMATS["us_comic"][:2]
    assert abs(float(pg.mediabox.height) - (th + 6) * MM) < 1


# ------------------------------------------------------------------ QA visivo
def test_visual_qa_detects_problems(project):
    p = project(kind="comic")
    page = comics.plan(p["id"], 1, 4)[0]
    _fill(p["id"], page, seeds={0: 5, 1: 5}, flat=(2,))
    board_editor.element(
        p["id"],
        page["id"],
        {
            "element_type": "speech",
            "content": "parola " * 120,
            "x": 0.1,
            "y": 0.1,
            "width": 0.15,
            "height": 0.05,
            "style": {},
        },
    )
    board_editor.element(
        p["id"],
        page["id"],
        {"element_type": "speech", "content": "Ehi", "x": 0.12, "y": 0.11, "width": 0.15, "height": 0.05, "style": {}},
    )
    r = visual_qa.run(p["id"])
    checks = {(x["check"], x["status"]) for x in r["results"]}
    assert ("near_duplicate", "warning") in checks
    assert ("flat_image", "failed") in checks
    assert ("lettering_overflow", "failed") in checks
    assert ("balloon_overlap", "warning") in checks
    assert not r["ok"] and visual_qa.latest(p["id"])


def test_identity_check_with_vision_model(project, fake_llm):
    from backend.app import settings

    settings.save({"models": {"vision": "qwen3:8b"}})
    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Ada", "description": "capelli rossi corti, impermeabile giallo"})
    page = comics.plan(p["id"], 1, 2)[0]
    _fill(p["id"], page)
    board_editor.save_panel(p["id"], page["panels"][0]["id"], {"prompt": "Ada on the stairs"})
    r = visual_qa.run(p["id"], identity=True)
    ids = [x for x in r["results"] if x["check"] == "identity"]
    assert ids[0]["status"] == "passed" and ids[1]["status"] == "skipped"
    call = [c for c in fake_llm.calls if c["capability"] == "vision.structured"][0]
    assert call["model"] == "qwen3:8b" and call["messages"][-1]["images"]


def test_identity_skipped_when_vision_missing(project):
    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Ada", "description": "rossa"})
    page = comics.plan(p["id"], 1, 1)[0]
    _fill(p["id"], page)
    board_editor.save_panel(p["id"], page["panels"][0]["id"], {"prompt": "Ada"})
    r = visual_qa.run(p["id"], identity=True)  # nessun Ollama: mai bloccante
    assert [x["status"] for x in r["results"] if x["check"] == "identity"] == ["skipped"]


# ------------------------------------------------------------------ API
def test_comic_api_end_to_end(project, client):
    p = project(kind="comic")
    pid = p["id"]
    assert any(f["id"] == "bd" for f in client.get("/api/comic/formats").json())
    m = client.put(
        f"/api/projects/{pid}/comic/meta", json={"format": "bd", "uppercase": True, "color_mode": "grayscale"}
    ).json()
    assert m["format"] == "bd" and m["uppercase"] == 1
    assert client.put(f"/api/projects/{pid}/comic/meta", json={"lettering_font": "Arial"}).status_code == 422
    page = client.post(f"/api/projects/{pid}/comic/plan", json={"pages": 1, "panels_per_page": 4}).json()[0]
    assert len(client.get(f"/api/projects/{pid}/comic/presets").json()) == len(comic_layout.PRESETS)
    r = client.post(f"/api/projects/{pid}/comic/pages/{page['id']}/preset", json={"preset": "manga_5"}).json()
    assert len(r["panels"]) == 5
    assert (
        client.post(f"/api/projects/{pid}/comic/pages/{page['id']}/preset", json={"preset": "nope"}).status_code == 422
    )
    for panel in r["panels"]:
        board_editor.save_panel(pid, panel["id"], {"dialogue": [{"speaker": "Ada", "text": "Andiamo!"}]})
    assert client.post(f"/api/projects/{pid}/comic/pages/{page['id']}/auto-letter").json()["created"] == 5
    c = client.post(f"/api/projects/{pid}/comic/pages/{page['id']}/compose?mode=screen&preview=true").json()
    assert c["path"].endswith("_screen_preview.jpg") and len(c["elements"]) == 5
    assert client.get("/api/files", params={"path": c["path"]}).status_code == 200
    _fill(pid, comics.pages(pid)[0])
    qa = client.post(f"/api/projects/{pid}/comic/qa", json={"page_id": page["id"]}).json()
    assert qa["summary"]["failed"] == 0
    assert client.get(f"/api/projects/{pid}/comic/qa").json()
    pr = client.post(f"/api/projects/{pid}/comic/export/print", json={"crop_marks": False}).json()
    assert pr["preflight"]["ok"], pr["preflight"]
    dg = client.post(f"/api/projects/{pid}/comic/export/digital").json()
    assert dg["pdf"]["id"] and dg["cbz"]["id"]
    cv = client.post(f"/api/projects/{pid}/comic/cover", json={"kind": "ebook"}).json()
    assert cv["path"].endswith(".jpg")
    ed = client.get(f"/api/projects/{pid}/comic/pages/{page['id']}/editor").json()
    assert ed["size_mm"] == [240.0, 320.0] and ed["meta"]["color_mode"] == "grayscale"
    assert client.get("/fonts/Bangers_400Regular.ttf").status_code == 200
