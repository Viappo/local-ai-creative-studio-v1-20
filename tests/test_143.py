"""1.43.0: Stefano (26 dic) "animazioni realistiche, fumetti di qualita elevata, funzioni che non si bloccano".

- animazione sul PC AMD: la camera si muove nella profondita del fotogramma (parallasse 2.5D da mappa di profondita),
  non piu fotogrammi img2img sfumati tra loro che si deformano;
- LTX-Video / Wan ricevono un paragrafo che racconta il movimento, non un elenco di parole chiave;
- i comprimari con la loro scheda hanno il loro volto, ciascuno solo nella sua area della vignetta;
- il video musicale parte nel lavoratore (la pagina non resta appesa).
"""

import json
import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from backend.app import comic_staging, core, motion, motion_prompt, parallax

from conftest import needs_ffmpeg


def _still_and_depth(tmp_path):
    w, h = 320, 192
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.zeros((h, w, 3), np.uint8)
    img[..., 0] = (xx * 255 // w).astype(np.uint8)
    img[..., 1] = (yy * 255 // h).astype(np.uint8)
    img[60:140, 130:190] = (250, 250, 250)  # soggetto vicino
    dep = np.full((h, w), 40, np.uint8)
    dep[60:140, 130:190] = 230
    s, d = tmp_path / "s.png", tmp_path / "d.png"
    Image.fromarray(img).save(s)
    Image.fromarray(dep, "L").save(d)
    return s, d


def _frames(path):
    exe = shutil.which("ffmpeg")
    out = subprocess.run([exe, "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    probe = subprocess.run([exe, "-i", str(path)], capture_output=True, text=True).stderr
    return out, probe


@pytest.mark.engine
@needs_ffmpeg
@pytest.mark.parametrize("movement", ["dolly_in", "orbit", "pan", "static"])
def test_parallax_clip_moves_the_camera(tmp_path, movement):
    s, d = _still_and_depth(tmp_path)
    out = tmp_path / "c.mp4"
    parallax.render(s, d, movement, 48, out)
    raw, probe = _frames(out)
    assert "yuv420p" in probe and "h264" in probe
    frames = np.frombuffer(raw, np.uint8).reshape(48, -1)
    diff = float(np.abs(frames[0].astype(int) - frames[-1].astype(int)).mean())
    if movement == "static":
        assert diff < 6  # quasi ferma: solo il respiro della camera
    else:
        assert diff > 2  # la camera si e mossa davvero
    # nessun salto: tra due fotogrammi vicini la differenza e piccola (movimento continuo, non diapositive)
    steps = [float(np.abs(frames[i].astype(int) - frames[i + 1].astype(int)).mean()) for i in range(47)]
    assert max(steps) < 12


def test_parallax_off_without_model(tmp_path):
    assert parallax.available() is False  # nei test il modello di profondita non c'e


def test_make_shot_uses_parallax_when_available(project, monkeypatch):
    pid = project("film")["id"]
    shot = {"id": "s1", "ordinal": 1, "movement": "dolly_in", "storyboard_asset_id": "a1"}
    calls = []
    monkeypatch.setattr(parallax, "available", lambda: True)
    monkeypatch.setattr(parallax, "clip", lambda *a, **k: calls.append("3d") or {"id": "clip3d"})
    monkeypatch.setattr(motion, "keyframes", lambda *a, **k: calls.append("keys") or [])
    monkeypatch.setattr(motion, "clip_from_still", lambda *a, **k: {"id": "old"})
    try:
        motion.make_shot(pid, shot, 4.0)
    except Exception:  # noqa: BLE001 - l'inquadratura finta non e in tabella: basta vedere quale strada ha preso
        pass
    assert calls == ["3d"]
    # profondita non riuscita: si torna ai fotogrammi chiave senza errore
    calls.clear()
    monkeypatch.setattr(parallax, "clip", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no depth")))
    try:
        motion.make_shot(pid, shot, 4.0)
    except Exception:  # noqa: BLE001
        pass
    assert calls == ["keys"]


def test_motion_prompt_tells_the_motion():
    t = motion_prompt.template({"prompt": "a knight walks into the tavern", "shot_size": "WS", "angle": "low",
                                "movement": "tracking"}, "dark fantasy film")
    assert t.startswith("Wide shot, low angle: a knight walks into the tavern.")
    assert "tracks sideways" in t and "dark fantasy film" in t and "breathe" in t
    assert "morphing" in motion_prompt.NEGATIVE and "slideshow" in motion_prompt.NEGATIVE


def test_motion_prompt_from_llm_is_cached(monkeypatch):
    from backend.app import ai

    calls = []

    def fake(system, user, schema, **kw):
        calls.append(user)
        return {"motion_en": "The knight pushes the heavy door open and steps inside, rain dripping from his cloak; "
                             "the camera tracks sideways with him."}

    monkeypatch.setattr(ai, "structured", fake)
    shot = {"id": "nope", "prompt": "knight enters", "movement": "tracking"}
    a = motion_prompt.for_shot(None, shot, "")
    assert a.startswith("The knight pushes") and "tracking" not in calls[0][:5]
    # risposta troppo corta: modello fisso
    monkeypatch.setattr(ai, "structured", lambda *a, **k: {"motion_en": "ok"})
    assert motion_prompt.for_shot(None, shot, "").startswith("Knight enters.")
    monkeypatch.setattr(ai, "structured", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ollama spento")))
    assert "knight enters" in motion_prompt.for_shot(None, shot, "").lower()


GRAPH = {
    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "x"}},
    "20": {"class_type": "LoadImage", "inputs": {"image": "ada.png"}},
    "23": {"class_type": "IPAdapterAdvanced", "inputs": {"model": ["4", 0], "image": ["20", 0], "weight": 0.6,
                                                         "ipadapter": ["21", 0]}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 896, "height": 1152}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "3": {"class_type": "KSampler", "inputs": {"model": ["23", 0], "positive": ["6", 0], "negative": ["7", 0],
                                               "latent_image": ["5", 0]}},
}


def test_secondary_character_keeps_his_face_in_his_area(lacs_home):
    from backend.app import settings

    st = comic_staging.normalize([{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}], [])
    off = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st, {}, "medium shot", "comic", 896, 1152, "Ada",
                                    extra_refs={"Bruno": "bruno_sheet.png"})
    assert sum(v["class_type"] == "IPAdapterAdvanced" for v in off.values()) == 1  # 1.44: spento di serie
    settings.save({"comic": {"secondary_faces": True}})
    st = comic_staging.normalize([{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}], [])
    g = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st, {}, "medium shot", "comic", 896, 1152, "Ada",
                                  extra_refs={"Bruno": "bruno_sheet.png", "Carla": "carla.png"})
    ipas = {i: v for i, v in g.items() if v["class_type"] == "IPAdapterAdvanced"}
    assert len(ipas) == 2  # Ada + Bruno (Carla non e in scena)
    second = next(i for i in ipas if i != "23")
    assert g[g[second]["inputs"]["image"][0]]["inputs"]["image"] == "bruno_sheet.png"
    assert g[second]["inputs"]["model"] == ["23", 0] and g["3"]["inputs"]["model"] == [second, 0]  # in catena
    assert g[second]["inputs"]["ipadapter"] == ["21", 0]
    m_ada = g[g["23"]["inputs"]["attn_mask"][0]]["inputs"]["x"]
    m_bru = g[g[second]["inputs"]["attn_mask"][0]]["inputs"]["x"]
    assert m_ada == 0 and m_bru > 400  # ognuno nella sua meta
    # un solo personaggio in scena: nessuna catena (la scheda del protagonista basta)
    st1 = comic_staging.normalize([{"name": "Bruno", "position": "center"}], [])
    g1 = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st1, {}, "close-up", "comic", 896, 1152, "Ada",
                                   extra_refs={"Bruno": "bruno_sheet.png"})
    assert sum(v["class_type"] == "IPAdapterAdvanced" for v in g1.values()) == 1
    assert g1["3"]["inputs"]["model"] == ["4", 0]  # la faccia di Ada non finisce su Bruno


def test_music_video_runs_in_background(client, project, monkeypatch):
    from backend.app import music, music_video

    pid = project("music")["id"]
    monkeypatch.setattr(music, "track", lambda p, t: {"id": t})
    r = client.post(f"/api/projects/{pid}/music/tracks/T1/video")
    assert r.status_code == 200, r.text
    jid = r.json()["job_id"]
    j = client.get(f"/api/jobs/{jid}").json()
    assert j["queue"] == "studio-task" and j["status"] == "pending"
    assert json.loads(j["payload_json"]) == {"task": "music_video", "args": {"track_id": "T1", "images": None}}
    # il lavoratore lo esegue con il gestore giusto
    from backend.app import stages

    monkeypatch.setattr(music_video, "make", lambda p, t, i: {"asset_id": "V", "track": t})
    assert stages.handle(core.one("SELECT * FROM jobs WHERE id=?", (jid,)), core.project(pid)) == \
        {"asset_id": "V", "track": "T1"}
    assert client.get("/api/jobs/nope").status_code == 404


def test_reexport_updates_the_same_deliverable(project, tmp_path):
    from backend.app import exporters

    pid = project("comic")["id"]
    f = core.EX / pid / "tavola.jpg"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    a = exporters.register(pid, "comic_page", "Tavola 1", f)
    b = exporters.register(pid, "comic_page", "Tavola 1", f, {"v": 2})
    assert a["id"] == b["id"] and b["version"] == 2
    assert core.one("SELECT COUNT(*) n FROM deliverables WHERE project_id=?", (pid,))["n"] == 1
    exporters.register(pid, "comic_pdf", "PDF", f)  # tipo diverso: consegna diversa
    assert core.one("SELECT COUNT(*) n FROM deliverables WHERE project_id=?", (pid,))["n"] == 2


def test_replace_file_retries_while_the_target_is_busy(tmp_path, monkeypatch):
    import os

    part, dest = tmp_path / "a.part", tmp_path / "a"
    part.write_text("new")
    real, calls = os.replace, []

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("in uso")
        real(a, b)

    monkeypatch.setattr(os, "replace", flaky)
    core.replace_file(part, dest)
    assert dest.read_text() == "new" and len(calls) == 3


def test_double_panel_is_detected():
    from pathlib import Path

    d = Path(__file__).parent / "data"
    assert comic_staging.looks_split(d / "vignetta_doppia_ci.jpg")  # CI 26 dic: due vignette in un'immagine
    assert not comic_staging.looks_split(d / "vignetta_buona_ci.jpg")


def test_double_panel_is_redrawn_once(project, fake_llm, fake_comfy, monkeypatch):
    from backend.app import comics, story, visual_comics, writer

    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Ada", "description": "short red hair"})
    comics.plan(p["id"], 1, 1)
    writer.write_comic_script(p["id"])
    panel = comics.pages(p["id"])[0]["panels"][0]
    seen = []
    monkeypatch.setattr(comic_staging, "looks_split", lambda path: seen.append(path) or len(seen) == 1)
    r = visual_comics.generate_panel(p["id"], panel["id"])
    assert len(seen) == 2 and len(fake_comfy.graphs) == 2
    assert "split panel" in fake_comfy.graphs[-1]["7"]["inputs"]["text"]
    assert comics.pages(p["id"])[0]["panels"][0]["asset_id"] == r["asset"]["id"]
    # mai piu di un secondo tentativo
    seen.clear()
    monkeypatch.setattr(comic_staging, "looks_split", lambda path: seen.append(path) or True)
    visual_comics.generate_panel(p["id"], panel["id"])
    assert len(seen) == 2


def test_faces_are_redrawn_in_place(project, fake_llm, fake_comfy, monkeypatch):
    from backend.app import comic_faces, comics, story, visual_comics, writer

    monkeypatch.setattr(comic_faces, "enabled", lambda: True)
    monkeypatch.setattr(comic_faces, "located", lambda img, todo: todo)  # il finto disegno non ha visi (1.49)
    real_paste = comic_faces.paste
    # il finto ComfyUI restituisce sempre la stessa immagine: il ritocco deve comunque cambiare qualcosa
    monkeypatch.setattr(comic_faces, "paste", lambda b, p, box: real_paste(b, Image.new("RGB", p.size, "red"), box))

    p = project(kind="comic")
    story.upsert_character(p["id"], {"name": "Ada", "description": "short red hair"})
    comics.plan(p["id"], 1, 1)
    writer.write_comic_script(p["id"])
    panel = comics.pages(p["id"])[0]["panels"][0]
    r = visual_comics.generate_panel(p["id"], panel["id"])
    imgs = [g for g in fake_comfy.graphs if any(v["class_type"] == "VAEEncode" for v in g.values())]
    assert imgs, "il volto si ridisegna in img2img"
    k = next(v for v in imgs[0].values() if v["class_type"] == "KSampler")
    assert k["inputs"]["denoise"] == comic_faces.DENOISE
    assert "detailed expressive face" in json.dumps(imgs[0])
    a = core.one("SELECT * FROM assets WHERE id=?", (r["asset"]["id"],))
    assert json.loads(a["metadata_json"]).get("face_fix_of")
    assert core.one("SELECT relation FROM asset_lineage WHERE child_asset_id=?", (a["id"],))["relation"] == "face_fix"


def test_face_boxes_follow_the_staging():
    from backend.app import comic_faces

    st = comic_staging.normalize([{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}], [])
    b = comic_faces.boxes(st, "medium", True, 1000, 1400, ["Bruno"])
    assert [x["name"] for x in b] == ["Bruno", "Ada"]  # prima chi parla
    bx = {x["name"]: x["box"] for x in b}
    assert bx["Ada"][0] < 300 and bx["Bruno"][2] > 700
    assert all(x1 - x0 == y1 - y0 and 0 <= x0 and x1 <= 1000 and y1 <= 1400 for x0, y0, x1, y1 in bx.values())
    assert comic_faces.boxes(st, "close", True, 1000, 1400, []) == []  # primo piano: non serve
    base = Image.new("RGB", (400, 400), "black")
    out = comic_faces.paste(base, Image.new("RGB", (50, 50), "white"), (100, 100, 300, 300))
    assert out.getpixel((200, 200)) == (255, 255, 255) and out.getpixel((10, 10)) == (0, 0, 0)
    assert out.getpixel((104, 104))[0] < 60  # bordi sfumati, niente riquadro visibile


def test_motion_template_includes_the_action():
    t = motion_prompt.template({"prompt": "two people on a cliff", "description": "she turns to him and he raises a hand",
                                "movement": "static"})
    assert t.startswith("Two people on a cliff. She turns to him and he raises a hand.")


def test_identity_reference_does_not_impose_the_composition(tmp_path):
    from backend.app import visual_comics

    g = json.loads(json.dumps(GRAPH))
    visual_comics._tame_identity(g, 2)
    assert g["23"]["inputs"]["start_at"] == visual_comics.IDENTITY_START and g["23"]["inputs"]["weight"] == 0.5
    g1 = json.loads(json.dumps(GRAPH))
    visual_comics._tame_identity(g1, 1)
    assert g1["23"]["inputs"]["weight"] == 0.6 and g1["23"]["inputs"]["start_at"] == visual_comics.IDENTITY_START
    sheet = tmp_path / "scheda.png"
    Image.new("RGB", (832, 1216), "grey").save(sheet)
    with Image.open(visual_comics.face_crop(sheet)) as im:
        assert im.size == (665, 665)  # testa e spalle, non la figura intera
