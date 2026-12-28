"""1.47: regalo fumetto dalla foto. Il volto viene dalla foto, abiti, pose e luoghi cambiano con la storia."""

import io
import json

from PIL import Image

from backend.app import comic_pro, core, gifts


def _photo():
    b = io.BytesIO()
    Image.new("RGB", (512, 640), (200, 150, 120)).save(b, "JPEG")
    return ("marco.jpg", b.getvalue(), "image/jpeg")


def test_split_look_keeps_clothes_out_of_every_panel():
    body, clothes = gifts.split_look("capelli ricci castani, occhiali rossi, impermeabile giallo; jeans")
    assert body == "capelli ricci castani, occhiali rossi"
    assert clothes == "impermeabile giallo, jeans"


def test_gift_look_and_concept(lacs_home):
    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "il rally", "pages": 4,
                      "appearance": "barba corta, felpa blu"}, _photo(), start=False)
    pid = r["project"]["id"]
    c = core.one("SELECT * FROM story_characters WHERE project_id=?", (pid,))
    assert json.loads(c["visual_identity_json"])["prompt"] == "barba corta"
    assert "felpa blu" not in r["project"]["concept"]  # nel concept la sceneggiatura la ripeteva ovunque
    assert json.loads(c["visual_identity_json"])["favorite_clothes"] == "felpa blu"
    assert "stessi abiti" not in c["continuity_rules_json"]
    assert comic_pro.gift_photo(pid)["reference_asset_id"] == r["photo_asset_id"]


def test_ensure_looks_no_outfit_for_real_person(lacs_home, fake_llm):
    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "il rally", "pages": 4}, _photo(), start=False)
    comic_pro.ensure_looks(r["project"]["id"])
    asked = json.dumps([c.get("messages") for c in fake_llm.calls], ensure_ascii=False)
    assert "PERSONA VERA DEL REGALO" in asked and "dalla foto" in asked


def test_photo_sheet_replaces_photo(lacs_home, fake_comfy, monkeypatch):
    from test_comic_amd_e2e import _realistic

    _realistic(fake_comfy, monkeypatch)
    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "il rally", "pages": 4}, _photo(), start=False)
    pid = r["project"]["id"]
    s = comic_pro.model_sheet(pid)
    assert s["from_photo"]
    assert comic_pro.gift_photo(pid) is None  # ora il riferimento e il ritratto, non la foto
    assert comic_pro.model_sheet(pid) is None or not comic_pro.model_sheet(pid).get("from_photo")


def test_redo_gift_comic(client, fake_llm, fake_comfy, lacs_home, monkeypatch):
    from test_books_gifts import _drain

    from test_comic_amd_e2e import _realistic

    _realistic(fake_comfy, monkeypatch)
    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "il rally", "pages": 4}, _photo())
    pid = r["project"]["id"]
    _drain()
    assert any(g["id"] == pid and g["panels"] for g in client.get("/api/gifts").json())
    old = {x["id"]: x["asset_id"] for x in core.rows(
        "SELECT x.id,x.asset_id FROM comic_panels x JOIN comic_pages g ON g.id=x.page_id WHERE g.project_id=?", (pid,))}
    n = len(fake_llm.calls)
    res = client.post(f"/api/gifts/{pid}/redo")
    assert res.status_code == 200, res.text
    _drain()
    new = core.rows("SELECT x.id,x.asset_id,x.status,x.caption,x.prompt FROM comic_panels x JOIN comic_pages g "
                    "ON g.id=x.page_id WHERE g.project_id=?", (pid,))
    assert all(x["asset_id"] and x["asset_id"] != old[x["id"]] for x in new), "vignette non ridisegnate"
    assert all(x["prompt"] for x in new)
    assert any("FUMETTO REGALO" in json.dumps(c.get("messages"), ensure_ascii=False) for c in fake_llm.calls[n:])


def test_wardrobe_changes_outfit_with_place(lacs_home, monkeypatch):
    """Prova vera del 28 dic: qwen3:8b metteva 'felpa blu' in campo, aula, albergo e aeroporto, e in italiano."""
    from backend.app import ai, gift_wardrobe

    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "il viaggio", "pages": 4,
                      "appearance": "barba corta, felpa blu"}, _photo(), start=False)
    pid = r["project"]["id"]
    same = [{"shot_en": "wide shot", "outfit_en": "blue hoodie", "action_en": "waving", "setting_en": s}
            for s in ("wheat field at sunset", "airport departure hall", "desert dunes near the pyramids")]
    monkeypatch.setattr(ai, "structured", lambda *a, **k: {"wardrobe": same})
    panels = [{"visual_prompt_en": "Marco in felpa blu, guarda la mongolfiera", "caption": "", "dialogue": []}
              for _ in range(3)]
    out = gift_wardrobe.apply(pid, panels, {"favorite": "felpa blu"})
    prompts = [x["visual_prompt_en"] for x in out]
    assert "blue hoodie" in prompts[0]
    assert "travel jacket" in prompts[1] and "linen shirt" in prompts[2]
    assert not any(gift_wardrobe.italian(x) for x in prompts)


def test_wardrobe_without_model_and_strip(lacs_home):
    from backend.app import gift_wardrobe

    r = gifts.create({"format": "fumetto", "name": "Marco", "theme": "il viaggio", "pages": 4}, _photo(), start=False)
    panels = [{"visual_prompt_en": "medium shot, Marco on a snowy mountain", "caption": "", "dialogue": []},
              {"visual_prompt_en": "close-up, Marco at a gala dinner", "caption": "", "dialogue": []}]
    out = gift_wardrobe.apply(r["project"]["id"], panels, {})
    assert "parka" in out[0]["visual_prompt_en"] and "evening" in out[1]["visual_prompt_en"]
    assert gift_wardrobe.strip_clothes("Male, 40 years old, short beard, wearing a blue hoodie, always fiddling with a "
                                       "map") == "Male, 40 years old, short beard"


def test_italian_panel_prompts_are_translated(lacs_home, monkeypatch):
    from backend.app import ai, writer

    p = core.create_project({"kind": "comic", "title": "T", "concept": "c", "style": "s", "target_length": "1 pagina"})
    monkeypatch.setattr(ai, "structured", lambda *a, **k: {"prompts": ["medium shot, Erik kicks the ball in the rain"]})
    panels = [{"visual_prompt_en": "Campo medio, Erik calcia il pallone sotto la pioggia, luce fredda"},
              {"visual_prompt_en": "close-up, the samurai smiles"}]
    out = writer.english_prompts(p["id"], panels)
    assert out[0]["visual_prompt_en"] == "medium shot, Erik kicks the ball in the rain"
    assert out[1]["visual_prompt_en"] == "close-up, the samurai smiles"


def test_english_detects_and_translates(lacs_home, monkeypatch):
    from backend.app import ai, english

    assert english.italian("Wide shot, Marco in felpa blu, guarda la mongolfiera che si alza al tramonto")
    assert not english.italian("Wide shot, Marco in a red aviator jacket climbs into the basket at dawn")
    assert not english.italian("Erik and Il Samurai Calciatore stand on the football pitch under heavy rain at night")
    monkeypatch.setattr(ai, "structured", lambda *a, **k: {"prompts": ["1. low angle, the knight raises his sword"]})
    out = english.ensure("x", ["basso angolo, il cavaliere alza la spada nella tempesta", "close-up, a cat"])
    assert out == ["low angle, the knight raises his sword", "close-up, a cat"]
