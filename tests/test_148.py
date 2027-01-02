"""1.48: vignette con difetti riparate da sole e RIFAI STORIA E VIGNETTE nella pagina del progetto."""
import json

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


def _face_img(cx, cy, r=60, size=(600, 800)):
    from PIL import Image, ImageDraw

    im = Image.new("RGB", size, (70, 110, 160))  # sfondo blu
    d = ImageDraw.Draw(im)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(224, 172, 140))  # viso color pelle
    d.ellipse((cx - r * 0.45, cy - r * 0.2, cx - r * 0.2, cy + r * 0.05), fill=(30, 20, 20))  # occhi
    d.ellipse((cx + r * 0.2, cy - r * 0.2, cx + r * 0.45, cy + r * 0.05), fill=(30, 20, 20))
    d.rectangle((cx - r * 0.3, cy + r * 0.45, cx + r * 0.3, cy + r * 0.55), fill=(120, 30, 30))  # bocca
    return im


def test_heads_found_where_drawn():
    from backend.app import subject_map

    hs = subject_map.heads(_face_img(450, 200))
    assert hs and abs(hs[0]["x"] - 0.75) < 0.06 and abs(hs[0]["y"] - 0.25) < 0.06
    from PIL import Image

    assert subject_map.heads(Image.new("RGB", (600, 800), (70, 110, 160))) == []


def test_face_fix_only_on_a_real_face():
    """Erik, 30 dic: il ritocco dipingeva un volto sul corpo, dove la regia prevedeva la testa."""
    from backend.app import comic_faces

    img = _face_img(420, 200)
    todo = [{"name": "Erik", "box": (300, 80, 540, 320)}, {"name": "Bran", "box": (20, 500, 200, 680)}]
    out = comic_faces.located(img, todo)
    assert [x["name"] for x in out] == ["Erik"]  # dove non c'e un viso non si ritocca
    x0, y0, x1, y1 = out[0]["box"]
    assert x0 < 420 < x1 and y0 < 200 < y1


def test_age_lock_for_children(lacs_home):
    from backend.app import comics, story, visual_comics

    p = core.create_project({"kind": "comic", "title": "E", "concept": "c", "style": "s", "target_length": "1 pagina"})
    story.upsert_character(p["id"], {"name": "Erik", "role": "protagonista",
                                     "visual_identity": {"prompt": "boy, 9 years old, blue beanie"}})
    comics.plan(p["id"], 1, 1)
    panel = comics.pages(p["id"])[0]["panels"][0]
    panel = {**panel, "prompt": "medium shot, Erik kicks the ball in the temple yard"}
    pos, neg, _ = visual_comics.build_prompt(p["id"], panel, [])
    assert "9 year old boy" in pos and "young child" in pos
    assert "adult" in neg and "teenager" in neg


def test_repair_fits_overflowing_text(project, fake_llm, fake_comfy):
    """Erik, 30 dic: la consegna restava ferma su "6 vignette con difetti" anche dopo RIPARA VIGNETTE, perche i testi
    fuori dal balloon non venivano toccati."""
    from backend.app import comics, lettering, quality, visual_qa

    p = project(kind="comic")
    comics.plan(p["id"], 1, 1)
    pg = comics.pages(p["id"])[0]
    long = "Non ci posso credere, il samurai ha calciato il pallone fin sopra il tetto del tempio antico! " * 2
    lettering._insert(pg["id"], None, "speech", long, 0.3, 0.3, 0.12, 0.05, {})
    before = [r for r in visual_qa.run(p["id"])["results"] if r["check"] == "lettering_overflow"]
    assert before and before[0]["status"] == "failed"
    msg = quality._explain({"type": "visual_qa", "details": {"failed": 1, "difetti": quality._failed_by_check(
        before)}}, [])
    assert "testi che non entrano nel balloon: tav. 1" in msg
    done = visual_qa.repair(p["id"], redraw_limit=0)
    assert done["testi"] == 1
    assert not [r for r in visual_qa.run(p["id"])["results"] if r["check"] == "lettering_overflow"]


def test_balloons_avoid_the_drawn_faces(project, fake_llm, fake_comfy):
    """Erik, 30 dic: "alcuni testi si sovrappongono ai personaggi". Il balloon va dove nel disegno non c'e pelle."""
    import json

    from backend.app import comics, lettering, story, subject_map, visual_comics, writer

    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Erik", "description": "boy"})
    comics.plan(p["id"], 1, 1)
    writer.write_comic_script(p["id"])
    panel = comics.pages(p["id"])[0]["panels"][0]
    visual_comics.generate_panel(p["id"], panel["id"])
    row = core.one("SELECT a.path FROM comic_panels c JOIN assets a ON a.id=c.asset_id WHERE c.id=?", (panel["id"],))
    # viso grande in alto a sinistra, proprio dove andrebbe il primo balloon
    big = _face_img(220, 200, r=150, size=(900, 1200))
    big.save(core.resolve(row["path"]), "PNG")
    core.exec("UPDATE comic_panels SET dialogue_json=? WHERE id=?",
              (json.dumps([{"speaker": "Erik", "text": "Guarda che tiro, il pallone vola fino al tempio!"}]),
               panel["id"]))
    lettering.auto_letter(p["id"], panel["page_id"])
    el = core.one("SELECT * FROM board_elements WHERE panel_id=? AND element_type='speech'", (panel["id"],))
    page = core.one("SELECT * FROM comic_pages WHERE id=?", (panel["page_id"],))
    from backend.app import comic_layout

    geo = comic_layout.page_layout(p["id"], page)["panels"][0]
    seen = lettering._seen(p["id"], core.one("SELECT * FROM comic_panels WHERE id=?", (panel["id"],)), geo["poly"],
                           lettering.inner_box(geo["poly"]))
    assert seen["heads"], "il viso disegnato viene trovato"
    assert seen["cost"]((el["x"], el["y"], el["x"] + el["width"], el["y"] + el["height"])) <= lettering.SKIN_MAX
    assert subject_map  # modulo importabile


def test_repair_removes_misplaced_faces_and_moves_balloons(project, fake_llm, fake_comfy, client):
    """Vignette fatte con le versioni precedenti: volto incollato sul corpo e balloon sul viso. RIPARA VIGNETTE
    rimette il disegno originale e sposta il balloon."""
    import io
    import json

    from PIL import Image

    from backend.app import assets, comics, lettering, story, visual_comics, writer

    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Erik", "description": "boy"})
    comics.plan(p["id"], 1, 1)
    writer.write_comic_script(p["id"])
    panel = comics.pages(p["id"])[0]["panels"][0]
    visual_comics.generate_panel(p["id"], panel["id"])
    row = core.one("SELECT a.* FROM comic_panels c JOIN assets a ON a.id=c.asset_id WHERE c.id=?", (panel["id"],))
    orig_img = _face_img(220, 200, r=150, size=(900, 1200))
    orig_img.save(core.resolve(row["path"]), "PNG")
    bad = orig_img.copy()
    bad.paste(Image.effect_noise((200, 200), 80).convert("RGB"), (500, 800))  # "volto" incollato sul corpo
    buf = io.BytesIO()
    bad.save(buf, "PNG")
    fixed = assets.ingest(p["id"], "v_volti.png", buf.getvalue(), "image/png", "generated-local",
                          {"panel_id": panel["id"], "face_fix_of": row["id"], "faces": 1})
    core.exec("UPDATE comic_panels SET asset_id=? WHERE id=?", (fixed["id"], panel["id"]))
    up = visual_qa._upscale(p["id"], core.one("SELECT * FROM comic_panels WHERE id=?", (panel["id"],)), 2)
    fixed = core.one("SELECT * FROM assets WHERE id=?", (up,))  # ritoccata e poi ingrandita (1.48)
    core.exec("UPDATE comic_panels SET asset_id=?, dialogue_json=? WHERE id=?",
              (fixed["id"], json.dumps([{"speaker": "Erik", "text": "Che tiro!"}]), panel["id"]))
    lettering._insert(panel["page_id"], panel["id"], "speech", "Che tiro!", 0.08, 0.06, 0.2, 0.08,
                      {"speaker": "Erik", "tail": [0.2, 0.2]})  # sopra il viso
    r = client.post(f"/api/projects/{p['id']}/comic/repair")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["volti_tolti"] == 1 and out["balloon_spostati"] >= 1, out
    now = core.one("SELECT asset_id FROM comic_panels WHERE id=?", (panel["id"],))["asset_id"]
    assert now != fixed["id"]  # il disegno originale (poi ingrandito per la stampa), non quello col volto incollato
    assert now == row["id"] or json.loads(core.one("SELECT metadata_json FROM assets WHERE id=?", (now,))[
        "metadata_json"]).get("upscaled_from") == row["id"]


def test_gift_child_keeps_age_and_uses_face_model(lacs_home, fake_llm, fake_comfy, monkeypatch):
    """Dalla pagina Regalo con eta 9: nel disegno resta un bambino, e con la foto si usa IP-Adapter Plus Face."""
    from PIL import Image

    from backend.app import comics, gifts, settings, visual_comics
    import io

    buf = io.BytesIO()
    Image.effect_noise((256, 256), 50).convert("RGB").save(buf, "JPEG")
    g = gifts.create({"format": "fumetto", "name": "Erik", "age": "9", "theme": "il samurai calciatore", "pages": 1},
                     ("erik.jpg", buf.getvalue(), "image/jpeg"), start=False)
    pid = g["project"]["id"]
    comics.plan(pid, 1, 1)
    panel = {**comics.pages(pid)[0]["panels"][0], "prompt": "medium shot, Erik kicks a ball in a temple yard"}
    pos, neg, _ = visual_comics.build_prompt(pid, panel, [])
    assert "9 year old" in pos and "adult" in neg
    assert visual_comics.real_person(pid)
    f = settings.path("models") / "comfyui" / "ipadapter" / visual_comics.FACE_MODEL
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    graph = {"1": {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": "ip-adapter-plus_sdxl_vit-h.safetensors"}},
             "2": {"class_type": "IPAdapterAdvanced", "inputs": {"weight": 0.5}}}
    assert visual_comics.use_face_model(graph)
    assert graph["1"]["inputs"]["ipadapter_file"] == visual_comics.FACE_MODEL and graph["2"]["inputs"]["weight"] >= 0.65


def test_repair_fits_sfx_and_wide_captions(project, fake_llm, fake_comfy):
    """1.49.1, Erik tav. 7 (31 dic): dopo RIPARA VIGNETTE restava "testi che non entrano nel balloon". Le onomatopee
    non venivano toccate e un riquadro gia largo veniva rimpicciolito."""
    from backend.app import comics, lettering, visual_qa

    p = project(kind="comic")
    comics.plan(p["id"], 1, 1)
    pg = comics.pages(p["id"])[0]
    lettering._insert(pg["id"], None, "sfx", "SBAAAAAAAAAMMMM!!!", 0.4, 0.5, 0.05, 0.02, {})
    cap = ("Intanto, dall'altra parte della citta, il vecchio maestro guardava il cielo e pensava al giorno in cui "
           "anche lui aveva calciato il suo primo pallone contro le mura del tempio, tanti anni prima. ") * 2
    lettering._insert(pg["id"], None, "caption", cap, 0.05, 0.05, 0.7, 0.03, {})
    assert len([r for r in visual_qa.run(p["id"])["results"] if r["check"] == "lettering_overflow"]) == 2
    done = visual_qa.repair(p["id"], redraw_limit=0)
    assert done["testi"] == 2, done
    assert not [r for r in visual_qa.run(p["id"])["results"] if r["check"] == "lettering_overflow"]


def test_torso_under_a_head_is_not_a_head():
    """1.49.1: con il torso nudo (collo in ombra) il busto sembrava una seconda testa e ci finiva un volto sopra."""
    from PIL import ImageDraw

    from backend.app import subject_map

    im = _face_img(300, 160, r=70)
    d = ImageDraw.Draw(im)
    d.rectangle((180, 250, 420, 560), fill=(222, 170, 138))  # busto color pelle, separato dal viso dal collo in ombra
    for x in (240, 360):
        d.ellipse((x - 8, 330, x + 8, 346), fill=(150, 80, 70))  # dettagli scuri sul petto
    d.line((300, 380, 300, 520), fill=(160, 110, 90), width=6)
    hs = subject_map.heads(im)
    assert len(hs) == 1 and abs(hs[0]["y"] - 0.2) < 0.06, hs


def test_redo_rebuilds_the_photo_portrait(lacs_home, fake_llm, fake_comfy):
    """1.49.1: RIFAI STORIA E VIGNETTE rifa anche il ritratto dalla foto (prima restava quello vecchio)."""
    import io

    from PIL import Image

    from backend.app import comic_pro, gifts, identity_control

    buf = io.BytesIO()
    Image.effect_noise((256, 256), 50).convert("RGB").save(buf, "JPEG")
    g = gifts.create({"format": "fumetto", "name": "Erik", "age": "9", "theme": "il samurai calciatore", "pages": 1},
                     ("erik.jpg", buf.getvalue(), "image/jpeg"), start=False)
    pid = g["project"]["id"]
    photo = identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"]
    s1 = comic_pro.model_sheet(pid)
    assert s1 and s1.get("from_photo")
    assert identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"] == s1["asset_id"]
    assert "9 year old child" in json.dumps(fake_comfy.graphs[-1])
    assert comic_pro.reset_photo_sheet(pid)
    assert identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"] == photo
    n = len(fake_comfy.graphs)
    s2 = comic_pro.model_sheet(pid)  # ridisegnato (il finto ComfyUI da gli stessi byte: stesso asset, va bene)
    assert s2 and s2.get("from_photo") and len(fake_comfy.graphs) > n
    assert identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"] == s2["asset_id"]


def test_gift_with_many_photos_and_marked_faces(client, lacs_home, fake_llm, fake_comfy):
    """1.50 (Stefano, 31 dic): piu foto per la persona del regalo, con il viso segnato; il ritratto usa tutti i volti."""
    import io

    from PIL import Image

    from backend.app import comic_pro, gifts, identity_control

    def jpg(color):
        b = io.BytesIO()
        Image.new("RGB", (400, 600), color).save(b, "JPEG")
        return b.getvalue()

    files = [("photos", ("a.jpg", jpg("red"), "image/jpeg")), ("photos", ("b.jpg", jpg("blue"), "image/jpeg")),
             ("photos", ("costume.jpg", jpg("black"), "image/jpeg"))]
    data = {"format": "fumetto", "name": "Erik", "age": "9", "theme": "il samurai calciatore", "pages": 1,
            "start": False, "face_boxes": [[0.3, 0.1, 0.6, 0.3], [0.4, 0.2, 0.7, 0.4], None]}
    r = client.post("/api/gifts", data={"data": json.dumps(data)}, files=files)
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    ph = client.get(f"/api/gifts/{pid}/photos").json()
    assert len(ph) == 3 and sum(1 for p in ph if p["face_box"]) == 2
    assert identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"] == ph[0]["id"]
    # altre foto dopo, e riquadro corretto a mano
    r = client.post(f"/api/gifts/{pid}/photos", files=[("photos", ("c.jpg", jpg("green"), "image/jpeg"))],
                    data={"boxes": json.dumps([[0.2, 0.2, 0.5, 0.4]])})
    assert r.status_code == 200, r.text and len(r.json()["photos"]) == 4
    assert client.put(f"/api/gifts/{pid}/photos/{ph[2]['id']}", json={"face_box": [0.1, 0.1, 0.3, 0.3]}).status_code == 200
    assert client.delete(f"/api/gifts/{pid}/photos/{ph[1]['id']}").status_code == 200
    assert len(gifts.photos_of(pid)) == 3
    s = comic_pro.model_sheet(pid)
    assert s and s.get("from_photo")
    g = fake_comfy.graphs[-1]
    batches = [v for v in g.values() if v["class_type"] == "ImageBatch"]
    assert len(batches) == 2  # tre volti segnati: a, costume (ora segnato), c
    ip = next(v for v in g.values() if v["class_type"] == "IPAdapterAdvanced")
    assert ip["inputs"]["combine_embeds"] == "average" and ip["inputs"]["image"][0] in {k for k, v in g.items()
                                                                                       if v["class_type"] == "ImageBatch"}
    assert any(x["photos"] == 3 for x in client.get("/api/gifts").json() if x["id"] == pid)
    from backend.app import comics, visual_comics

    comics.plan(pid, 1, 1)
    panel = comics.pages(pid)[0]["panels"][0]
    core.exec("UPDATE comic_panels SET prompt=? WHERE id=?", ("medium shot, Erik kicks a ball", panel["id"]))
    visual_comics.generate_panel(pid, panel["id"])
    g = next(x for x in reversed(fake_comfy.graphs) if any(v["class_type"] == "IPAdapterAdvanced" for v in x.values()))
    assert len([v for v in g.values() if v["class_type"] == "ImageBatch"]) == 2  # solo i 3 volti veri (1.52)


def test_comic_outline_and_no_repeated_captions(project, fake_llm, monkeypatch):
    """1.51 (Stefano, 1 gen: "la storia fa schifo"): prima la scaletta, una tavola = un fatto nuovo; una didascalia gia
    letta non si ripete."""
    from backend.app import ai, comics, writer

    p = project(kind="comic")
    comics.plan(p["id"], 3, 2)
    real = ai.structured
    seen = []

    def fake(system, user, schema, **k):
        props = schema.get("properties", {})
        if "pages" in props:
            return {"pages": [{"page": i + 1, "event": f"fatto numero {i + 1}", "place": "stadio", "turn": "gancio"}
                              for i in range(3)]}
        if "panels" in props:
            seen.append(user)
            same = "Erik si prepara a giocare mentre il samurai lo osserva con fiducia"
            return {"panels": [{"visual_prompt_en": "medium shot, Erik", "caption": same, "dialogue": []}
                               for _ in range(2)]}
        return real(system, user, schema, **k)

    monkeypatch.setattr(ai, "structured", fake)
    writer.write_comic_script(p["id"])
    assert any("SCALETTA, QUESTA TAVOLA: fatto numero 2" in u for u in seen)
    caps = [x["caption"] for pg in comics.pages(p["id"]) for x in pg["panels"]]
    assert sum(1 for c in caps if c) == 1, caps


def test_face_reference_only_where_the_head_is():
    """1.51: con un solo personaggio il volto valeva su tutta la vignetta e il modello dei volti metteva facce su
    petto, vestiti e sfondo. Ora attn_mask nella fascia del protagonista, dall'alto fino a poco sotto il mento."""
    from backend.app import comic_staging

    g = {"6": {"class_type": "CLIPTextEncode", "inputs": {"text": "x", "clip": ["4", 1]}},
         "23": {"class_type": "IPAdapterAdvanced", "inputs": {"model": ["4", 0], "image": ["22", 0], "weight": 0.6}},
         "3": {"class_type": "KSampler", "inputs": {"model": ["23", 0], "positive": ["6", 0]}}}
    st = comic_staging.normalize([{"name": "Erik", "position": "center"}], [])
    comic_staging.regionalize(g, st, {}, "full shot, Erik runs", "comic", 896, 1152, reference_name="Erik")
    m = g["23"]["inputs"]["attn_mask"]
    src = g[g[m[0]]["inputs"]["source"][0]]["inputs"]
    assert src["height"] < 1152 * 0.6 and src["width"] < 896


def test_gift_age_can_be_set_later(client, lacs_home, fake_llm):
    import io

    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (100, 100), "red").save(b, "JPEG")
    r = client.post("/api/gifts", data={"data": json.dumps({"format": "fumetto", "name": "Erik", "pages": 1,
                                                             "start": False})},
                    files=[("photos", ("a.jpg", b.getvalue(), "image/jpeg"))])
    pid = r.json()["project"]["id"]
    assert client.put(f"/api/gifts/{pid}/age", json={"age": "9"}).status_code == 200
    assert next(x for x in client.get("/api/gifts").json() if x["id"] == pid)["age"] == "9"
    assert client.put(f"/api/gifts/{pid}/age", json={"age": "nove"}).status_code in (400, 422)


def test_real_face_is_stronger_inside_the_head_mask():
    from backend.app import visual_comics

    g = {"23": {"class_type": "IPAdapterAdvanced", "inputs": {"weight": 0.5, "start_at": 0.0, "attn_mask": ["9392", 0]}}}
    visual_comics._tame_identity(g, 1, real=True)
    assert g["23"]["inputs"]["weight"] >= 0.8 and g["23"]["inputs"]["start_at"] == visual_comics.REAL_FACE_START
    g = {"23": {"class_type": "IPAdapterAdvanced", "inputs": {"weight": 0.8, "start_at": 0.0}}}
    visual_comics._tame_identity(g, 2, real=True)  # due personaggi: come prima
    assert g["23"]["inputs"]["weight"] <= 0.5 and g["23"]["inputs"]["start_at"] >= 0.3
