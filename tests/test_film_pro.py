"""P5 Film e video: sceneggiatura, shot planner, storyboard, i2v e video da riferimento, timeline (split, transizioni,
cartelli), proxy, anteprima, master su preset, QC video, API."""

import io
import json
import subprocess

import pytest
from PIL import Image
from pypdf import PdfReader

from backend.app import assets, core, media, proxies, screenplay, storyboard, story, video_gen, video_qc
from backend.app.errors import InvalidInput
from conftest import FFMPEG, needs_ffmpeg

FOUNTAIN = """Title: Il faro

INT. FARO - NOTTE

Il vento sbatte contro le finestre. ADA sale la scala a chiocciola.

ADA
(sottovoce)
Chi ha acceso la lanterna?

STACCO SU:

EST. SCOGLIERA - ALBA

Il mare e calmo.
"""


def _scene(pid, title, text, ordinal=1):
    nid = core.uid()
    core.exec(
        "INSERT INTO narrative_nodes(id,project_id,parent_id,type,title,ordinal,status,content_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (nid, pid, None, "scene", title, ordinal, "draft", json.dumps({"text": text}), core.now(), core.now()),
    )
    return nid


def _png(color=(40, 60, 90)):
    b = io.BytesIO()
    Image.new("RGB", (640, 360), color).save(b, "PNG")
    return b.getvalue()


def _video(tmp_path, name, src, d=2):
    f = tmp_path / name
    subprocess.run(
        [FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"{src}:duration={d}", "-pix_fmt", "yuv420p", str(f)],
        check=True,
    )
    return f


# ------------------------------------------------------------------ sceneggiatura
def test_screenplay_fountain_roundtrip_and_pdf(project):
    p = project(kind="film")
    sc = screenplay.import_fountain(p["id"], FOUNTAIN)
    assert [s["heading"] for s in sc] == ["INT. FARO - NOTTE", "EST. SCOGLIERA - ALBA"]
    assert [e["type"] for e in sc[0]["elements"]] == ["action", "character", "parenthetical", "dialogue", "transition"]
    again = screenplay.parse_fountain(screenplay.to_fountain(p["id"]))
    assert [len(s["elements"]) for s in again] == [5, 1]
    with pytest.raises(InvalidInput):
        screenplay.save(p["id"], {"int_ext": "DENTRO", "location": "x"})
    with pytest.raises(InvalidInput):
        screenplay.save(p["id"], {"location": "x", "elements": [{"type": "boh", "text": "?"}]})
    d = screenplay.export_pdf(p["id"])
    r = PdfReader(str(core.resolve(d["path"])))
    text = r.pages[1].extract_text()
    assert (
        "INT. FARO - NOTTE" in text
        and "ADA" in text
        and any("CourierPrime" in str(f.get_object()["/BaseFont"]) for f in r.pages[1]["/Resources"]["/Font"].values())
    )
    assert screenplay.page_estimate(p["id"])["pages"] > 0
    f = screenplay.export_fountain(p["id"])
    assert core.resolve(f["path"]).read_text(encoding="utf-8").startswith("Title: ")


def test_screenplay_from_story_and_shot_planning(project, fake_llm):
    p = project(kind="film")
    _scene(p["id"], "Il faro", "Ada sale le scale del faro nella tempesta. Qualcuno ha acceso la lanterna.")
    sc = screenplay.from_narrative(p["id"])
    assert sc[0]["heading"] == "INT. FARO - NOTTE" and sc[0]["elements"][1] == {"type": "character", "text": "ADA"}
    assert sc[0]["elements"][2]["text"] == "(sottovoce)" and sc[0]["elements"][-1]["text"] == "STACCO SU:"
    assert screenplay.from_narrative(p["id"]) == [], "le scene gia adattate non si rifanno senza replace"
    r = video_gen.plan_from_screenplay(p["id"])
    assert r["created"] == 2
    s1, s2 = r["shots"]
    assert (s1["shot_size"], s1["angle"], s1["movement"], s1["transition"]) == ("EWS", "low", "dolly_in", "fadeblack")
    assert s2["dialogue"] == "Chi ha acceso la lanterna?" and s2["screenplay_id"] == sc[0]["id"]
    assert "extreme wide establishing shot" in video_gen.grammar(s1) and "24mm lens" in video_gen.grammar(s1)
    u = video_gen.update_shot(p["id"], s2["id"], {"shot_size": "CU", "duration_s": 2.5})
    assert u["shot_size"] == "CU"
    with pytest.raises(InvalidInput):
        video_gen.update_shot(p["id"], s2["id"], {"movement": "volo"})
    with pytest.raises(InvalidInput):
        video_gen.update_shot(p["id"], s2["id"], {"duration_s": 30})
    assert [x["id"] for x in video_gen.reorder_shots(p["id"], [s2["id"], s1["id"]])] == [s2["id"], s1["id"]]


# ------------------------------------------------------------------ storyboard e generazione
def test_storyboard_i2v_and_reference(project, fake_llm, fake_comfy):
    p = project(kind="film")
    story.upsert_character(p["id"], {"name": "Ada", "description": "guardiana del faro"})
    screenplay.import_fountain(p["id"], FOUNTAIN)
    video_gen.plan_from_screenplay(p["id"])
    s1, s2 = video_gen.shots(p["id"])[:2]
    fr = storyboard.generate_frame(p["id"], s1["id"])
    g = fake_comfy.graphs[-1]
    assert (g["5"]["inputs"]["width"], g["5"]["inputs"]["height"]) == (1344, 768) and "storyboard frame" not in g["6"][
        "inputs"
    ]["text"]
    assert fr["shot"]["storyboard_asset_id"]
    sb = storyboard.export_pdf(p["id"])
    assert json.loads(sb["metadata_json"])["shots"] == 4  # 2 scene x 2 inquadrature
    # i2v: senza fotogramma errore, con lo storyboard parte dal primo frame a 24 fps
    video_gen.update_shot(p["id"], s2["id"], {"mode": "i2v"})
    with pytest.raises(InvalidInput, match="fotogramma"):
        video_gen.generate(p["id"], s2["id"])
    video_gen.update_shot(p["id"], s1["id"], {"mode": "i2v"})
    out = video_gen.generate(p["id"], s1["id"])
    g = fake_comfy.graphs[-1]
    assert g["55"]["class_type"] == "Wan22ImageToVideoLatent" and g["60"]["inputs"]["image"]
    assert g["55"]["inputs"]["length"] == 97 and g["50"]["inputs"]["fps"] == 24 and g["55"]["inputs"]["width"] == 1280
    assert "low angle" in g["6"]["inputs"]["text"] and out["status"] == "generated"
    # ref: immagine dell'identita approvata del personaggio citato
    ref = assets.ingest(p["id"], "ada.png", _png(), "image/png")
    cid = core.one("SELECT id FROM story_characters WHERE name='Ada'")["id"]
    core.exec(
        "INSERT INTO visual_identities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (core.uid(), p["id"], cid, "Ada", json.dumps([ref["id"]]), "", "", "[]", "[]", 1, core.now(), core.now()),
    )
    video_gen.update_shot(p["id"], s2["id"], {"mode": "ref"})
    video_gen.generate(p["id"], s2["id"])
    g = fake_comfy.graphs[-1]
    assert (
        g["55"]["class_type"] == "WanVaceToVideo"
        and g["58"]["class_type"] == "TrimVideoLatent"
        and g["60"]["inputs"]["image"].endswith("ada.png")
    )
    # modifiche sostanziali rendono obsoleta l'inquadratura generata
    assert video_gen.update_shot(p["id"], s1["id"], {"movement": "static"})["status"] == "stale"


# ------------------------------------------------------------------ montaggio
@needs_ffmpeg
def test_timeline_split_transitions_titles_and_master(project, tmp_path):
    p = project(kind="film")
    pid = p["id"]
    a = assets.ingest(
        pid, "a.mp4", _video(tmp_path, "a.mp4", "testsrc=size=640x360:rate=24", 3).read_bytes(), "video/mp4"
    )
    b = assets.ingest(
        pid, "b.mp4", _video(tmp_path, "b.mp4", "testsrc2=size=640x360:rate=24", 2).read_bytes(), "video/mp4"
    )
    c1 = media.add_clip(pid, a["id"], "video")
    assert c1["duration_seconds"] == pytest.approx(3, abs=0.05)
    assert proxies.get(pid, a["id"]) and core.resolve(proxies.get(pid, a["id"])["filmstrip_path"]).exists()
    media.add_clip(pid, b["id"], "video")
    first, second = media.split_clip(pid, c1["id"], 1.0)
    assert json.loads(second["metadata_json"])["trim_in"] == 1.0 and first["duration_seconds"] == 1.0
    card = media.title_card(pid, "Tre giorni dopo", "Isola di Levante", 1.5, position=1)
    assert [c["id"] for c in media.clips(pid)][0] == card["id"]
    media.update_clip(pid, card["id"], {"transition": "fadeblack", "transition_s": 0.5})
    media.update_clip(pid, second["id"], {"transition": "dissolve", "transition_s": 0.5})
    with pytest.raises(InvalidInput):
        media.update_clip(pid, second["id"], {"transition": "esplosione"})
    with pytest.raises(InvalidInput):
        media.split_clip(pid, first["id"], 0.9)
    # durata: 1,5 + 1 + 2 + 2 - 0,5 (fadeblack) - 0,5 (dissolve)
    tone = subprocess.run(
        [FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=220:duration=6", str(tmp_path / "t.wav")]
    )
    assert tone.returncode == 0
    au = assets.ingest(pid, "t.wav", (tmp_path / "t.wav").read_bytes(), "audio/wav")
    media.add_clip(pid, au["id"], "music", 6)
    prev = media.render(pid, mode="preview")
    pm = json.loads(prev["metadata_json"])
    assert pm["resolution"] == "640x360" and pm["timeline_s"] == pytest.approx(5.5, abs=0.05)
    fin = media.render(pid, preset="hd720")
    fm = json.loads(fin["metadata_json"])
    assert fm["resolution"] == "1280x720" and abs(fm["duration_s"] - 5.5) < 0.15
    qc = fin["qc"]
    assert qc["analysis"]["video"]["width"] == 1280 and qc["analysis"]["audio"]
    assert not any("durate diverse" in x for x in qc["problems"])
    v = media.render(pid, preset="vertical")
    assert json.loads(v["metadata_json"])["resolution"] == "1080x1920"
    moved = media.move_clip(pid, card["id"], 4)
    assert [c["id"] for c in moved if c["track"] == "video"][-1] == card["id"]


@needs_ffmpeg
def test_video_qc_detects_black_and_freeze(project, tmp_path):
    p = project(kind="film")
    pid = p["id"]
    ok = assets.ingest(
        pid, "ok.mp4", _video(tmp_path, "ok.mp4", "testsrc=size=320x240:rate=24", 2).read_bytes(), "video/mp4"
    )
    black = assets.ingest(
        pid,
        "black.mp4",
        _video(tmp_path, "black.mp4", "color=c=black:size=320x240:rate=24", 4).read_bytes(),
        "video/mp4",
    )
    still = assets.ingest(pid, "still.png", _png((200, 120, 40)), "image/png")
    for aid in (ok["id"], black["id"], ok["id"]):
        media.add_clip(pid, aid, "video")
    media.add_clip(pid, still["id"], "video", 5)
    media.add_clip(pid, ok["id"], "video")
    d = media.render(pid, preset="hd720")
    qc = d["qc"]
    assert any("Nero di" in x for x in qc["problems"]), qc
    assert any("ferma" in x for x in qc["problems"] + qc["warnings"]), qc
    assert video_qc.latest(pid)["status"] == "failed"
    from backend.app import quality

    names = {c.get("type") or c.get("check_type") for c in quality.run(pid)["checks"]}
    assert "video_master_qc" in names


@needs_ffmpeg
def test_rough_cut_from_generated_shots(project, fake_llm, fake_comfy):
    p = project(kind="film")
    screenplay.import_fountain(p["id"], FOUNTAIN)
    video_gen.plan_from_screenplay(p["id"])
    r = video_gen.generate_all(p["id"])
    assert r["generated"] >= 2 and not r["errors"]
    rc = media.rough_cut(p["id"])
    vids = [c for c in rc["timeline"] if c["track"] == "video"]
    assert len(vids) == rc["clips"] and vids[0]["meta"]["transition"] == "fadeblack"


# ------------------------------------------------------------------ API
def test_film_api(project, client, fake_llm, fake_comfy):
    p = project(kind="film")
    pid = p["id"]
    gr = client.get("/api/video/grammar").json()
    assert "CU" in gr["sizes"] and "dissolve" in gr["transitions"] and "i2v" in gr["modes"]
    assert client.post(f"/api/projects/{pid}/screenplay/import", json={"text": FOUNTAIN}).status_code == 200
    sp = client.get(f"/api/projects/{pid}/screenplay").json()
    assert len(sp["scenes"]) == 2 and sp["estimate"]["pages"] > 0
    sid = sp["scenes"][1]["id"]
    ed = client.put(
        f"/api/projects/{pid}/screenplay/{sid}",
        json={
            "int_ext": "EST.",
            "location": "Molo",
            "time_of_day": "SERA",
            "elements": [{"type": "action", "text": "Una barca."}],
        },
    ).json()
    assert ed["heading"] == "EST. MOLO - SERA"
    assert client.post(f"/api/projects/{pid}/screenplay/export?fmt=pdf").json()["type"] == "screenplay_pdf"
    assert client.get(f"/api/projects/{pid}/screenplay/fountain").json()["text"].count("EST. MOLO") == 1
    shots = client.post(f"/api/projects/{pid}/video/plan-from-screenplay").json()["shots"]
    assert client.put(f"/api/projects/{pid}/video/shots/{shots[0]['id']}", json={"mode": "x"}).status_code == 422
    assert (
        client.put(f"/api/projects/{pid}/video/shots/{shots[0]['id']}", json={"lens": "85mm"}).json()["lens"] == "85mm"
    )
    assert client.post(f"/api/projects/{pid}/storyboard/{shots[0]['id']}").json()["asset"]["id"]
    assert client.post(f"/api/projects/{pid}/storyboard-pdf").json()["type"] == "storyboard_pdf"
    assert client.get("/api/video/presets").json()["vertical"]["size"] == [1080, 1920]
    assert client.get("/static/film.html").status_code == 200 and client.get("/static/film.js").status_code == 200
    # modifica parziale di una clip dall'interfaccia: i campi non inviati restano invariati
    card = client.post(f"/api/projects/{pid}/timeline/title-card", json={"text": "Fine", "duration": 2}).json()
    cid = card["id"]
    ed = client.put(f"/api/projects/{pid}/timeline/clips/{cid}", json={"fade_in": 0.5}).json()
    assert ed["duration_seconds"] == 2 and json.loads(ed["metadata_json"])["fade_in"] == 0.5


def test_every_h264_output_is_playable_on_windows():
    """Da immagini RGB libx264 sceglie yuv444p (High 4:4:4) che il Lettore multimediale di Windows non apre."""
    from backend.app.providers.media_tools import playable_h264

    a = ["-i", "x.png", "-c:v", "libx264", "-crf", "20", "out.mp4"]
    assert playable_h264(a) == ["-i", "x.png", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-profile:v", "high", "out.mp4"]
    already = ["-i", "x.png", "-c:v", "libx264", "-pix_fmt", "yuv420p", "out.mp4"]
    assert playable_h264(already) == already
    audio = ["-i", "a.wav", "-c:a", "libmp3lame", "out.mp3"]
    assert playable_h264(audio) == audio
