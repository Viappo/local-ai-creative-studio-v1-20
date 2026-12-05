"""P6 Animazione: model sheet (viste, espressioni, pose, bocche), style e palette lock, background bible, livelli
animati, lip sync (Rhubarb ed energia), keyframe, in-betweening, render dell'inquadratura, animatic, QC, API."""

import io
import json
import os
import stat
import subprocess
import sys

import numpy as np
import pytest
from PIL import Image
from pypdf import PdfReader

from backend.app import anim_art, anim_render, animation, assets, core, providers, quality, screenplay, story, video_gen
from backend.app.errors import InvalidInput
from conftest import FFMPEG, _figure_png, needs_ffmpeg

FOUNTAIN = """INT. FARO - NOTTE

ADA sale la scala.

ADA
Chi ha acceso la lanterna?

EST. SCOGLIERA - ALBA

Il mare e calmo.
"""


def _voice(pid, seconds=2.0):
    """'Parlato' sintetico: tono modulato a sillabe, con pause all'inizio e alla fine."""
    data = subprocess.run(
        [
            FFMPEG,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=180:duration={seconds}",
            "-af",
            "volume='if(between(t,0.3,%.2f),0.4*(1+sin(2*PI*4*t)),0)':eval=frame" % (seconds - 0.3),
            "-f",
            "wav",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    return assets.ingest(pid, "ada_battuta.wav", data, "audio/wav")


def _ada(pid):
    return story.upsert_character(
        pid, {"name": "Ada", "description": "guardiana del faro, capelli rossi, cappotto blu"}
    )


def _sheet_ready(pid, cid):
    front = animation.generate_item(pid, cid, "view", "front")
    animation.approve_item(pid, front["id"])
    return front


# ------------------------------------------------------------------ strumenti grafici
def test_art_tools_skeleton_cutout_palette_mouths():
    sk = np.asarray(anim_art.skeleton(anim_art.VIEWS["front"][2], (256, 384)))
    assert sk.shape == (384, 256, 3) and (sk.sum(axis=2) > 0).mean() > 0.01
    back = np.asarray(anim_art.skeleton(anim_art.VIEWS["back"][2], (256, 384)))
    assert not np.array_equal(sk, back)  # di spalle: niente occhi/naso, lati invertiti
    img = Image.open(io.BytesIO(_figure_png()))
    cut, info = anim_art.cutout(img)
    a = np.asarray(cut)
    assert cut.mode == "RGBA" and a[0, 0, 3] == 0 and a[a.shape[0] // 2, a.shape[1] // 2, 3] == 255
    assert cut.width < img.width and info["background"] == "#d6d6d6" and 0.1 < info["coverage"] < 0.6
    pal = anim_art.extract_palette(cut, 6)
    hexes = [p["hex"] for p in pal]
    assert any(anim_art.hex_rgb(h)[0] > 150 and anim_art.hex_rgb(h)[1] < 90 for h in hexes)  # il rosso del cappotto
    assert anim_art.adherence(cut, hexes)["score"] > 0.8
    off = anim_art.adherence(cut, ["#00ff00"])["score"]
    conformed = anim_art.conform(cut, ["#00ff00", "#000000"], 1.0)
    assert off < 0.2 and anim_art.adherence(conformed, ["#00ff00", "#000000"])["score"] > 0.9
    for k in anim_art.MOUTHS:
        m = np.asarray(anim_art.mouth(k))
        assert m[..., 3].max() == 255, k
    assert anim_art.mouth_colors(["#ffffff", "#101010", "#d02030"]) == {"line": "#101010", "lip": "#d02030"}


@needs_ffmpeg
def test_energy_lipsync_cues(project, tmp_path):
    p = project(kind="animation")
    a = _voice(p["id"])
    wav, dur = animation._wav(p["id"], a["id"])
    cues = animation.energy_cues(wav)
    assert abs(dur - 2.0) < 0.05 and cues[0]["value"] == "X" and cues[-1]["value"] == "X"
    assert {c["value"] for c in cues} - {"X"}  # durante il parlato la bocca si apre
    assert all(round(c["end"] - c["start"], 3) >= round(2 / 24, 3) - 0.001 for c in cues[1:-1])  # niente sfarfallio


# ------------------------------------------------------------------ stile e palette
def test_style_and_palette_lock_invalidate(project, fake_comfy):
    p = project(kind="animation", style="cartoon")
    pid = p["id"]
    assert animation.style(pid)["style_prompt"] == "cartoon"
    with pytest.raises(InvalidInput):
        animation.save_style(pid, {"palette_locked": True})  # niente colori
    st = animation.save_style(pid, {"style_prompt": "flat 2D cartoon, thick outlines", "style_locked": True})
    assert st["style_locked"] and st["seed"]  # il seme fa parte dello stile bloccato
    with pytest.raises(InvalidInput):
        animation.save_style(pid, {"style_prompt": "watercolor"})
    ada = _ada(pid)
    front = animation.generate_item(pid, ada["id"], "view", "front")
    assert fake_comfy.graphs[-1]["3"]["inputs"]["seed"] == st["seed"]
    assert "thick outlines" in fake_comfy.graphs[-1]["6"]["inputs"]["text"]
    st = animation.save_style(pid, {"style_prompt": "watercolor", "style_locked": False})
    assert any(i["id"] == front["id"] for i in st["invalidated"])
    assert animation.get_item(pid, front["id"])["status"] == "stale"
    st = animation.save_style(pid, {"palette": ["#112233", "ff0000"], "palette_locked": True, "palette_strength": 1})
    assert st["palette"] == ["#112233", "#ff0000"]
    with pytest.raises(InvalidInput):
        animation.save_style(pid, {"palette": ["#000000"]})
    with pytest.raises(InvalidInput):
        animation.save_style(pid, {"palette": ["rosso"], "palette_locked": False})
    # palette bloccata: i nuovi disegni sono conformati ai colori di palette
    side = animation.generate_item(pid, ada["id"], "view", "front")
    assert side["meta"]["palette"]["score"] > 0.9


# ------------------------------------------------------------------ model sheet
def test_model_sheet_views_expressions_poses_mouths(project, fake_comfy):
    p = project(kind="animation")
    pid = p["id"]
    ada = _ada(pid)
    with pytest.raises(InvalidInput):
        animation.generate_item(pid, ada["id"], "view", "side")  # serve prima la vista frontale
    front = animation.generate_item(pid, ada["id"], "view", "front")
    g = fake_comfy.graphs[-1]
    assert g["32"]["class_type"] == "ControlNetApplyAdvanced" and "IPAdapterAdvanced" not in {
        n["class_type"] for n in g.values()
    }
    assert "front view" in g["6"]["inputs"]["text"] and "flat light gray background" in g["6"]["inputs"]["text"]
    assert g["31"]["inputs"]["image"] in fake_comfy.uploads  # lo scheletro OpenPose caricato
    cut = Image.open(core.resolve(core.one("SELECT path FROM assets WHERE id=?", (front["cutout_asset_id"],))["path"]))
    assert cut.mode == "RGBA" and cut.getpixel((0, 0))[3] == 0 and front["meta"]["mouth"]["y"] > 0
    animation.approve_item(pid, front["id"])
    assert len(animation.style(pid)["palette"]) >= 3  # la vista approvata propone la palette del progetto
    r = animation.generate_set(pid, ada["id"], "view")
    assert r["generated"] == 3 and not r["errors"]  # la vista frontale approvata non si ridisegna
    assert animation.get_item(pid, front["id"])["approved"] == 1
    g = fake_comfy.graphs[-1]
    assert g["23"]["class_type"] == "IPAdapterAdvanced" and g["22"]["inputs"]["image"] in fake_comfy.uploads
    assert "back view" in g["6"]["inputs"]["text"]
    back = next(i for i in animation.sheet(pid, ada["id"]) if i["item"] == "back")
    assert back["meta"]["mouth"] is None  # di spalle la bocca non si vede
    animation.generate_set(pid, ada["id"], "expression", ["happy", "angry"])
    assert "head and shoulders" in fake_comfy.graphs[-1]["6"]["inputs"]["text"]
    animation.generate_set(pid, ada["id"], "pose", ["walk"])
    animation.generate_set(pid, ada["id"], "mouth")
    items = animation.sheet(pid, ada["id"])
    assert [i["kind"] for i in items][:4] == ["view"] * 4 and sum(i["kind"] == "mouth" for i in items) == 9
    sid = next(i["id"] for i in items if i["item"] == "happy")
    assert animation.set_mouth_anchor(pid, sid, 0.5, 0.7, 0.25)["meta"]["mouth"] == {"x": 0.5, "y": 0.7, "w": 0.25}
    d = animation.export_character_sheet(pid, ada["id"])
    pdf = PdfReader(str(core.resolve(d["path"])))
    assert len(pdf.pages) == 4 and "Ada - Model sheet" in pdf.pages[0].extract_text()
    # una modifica canonica del personaggio rende da rivedere i suoi disegni
    from backend.app import dependencies

    dependencies.invalidate(pid, "character", [ada["id"]])
    assert all(i["status"] == "stale" for i in animation.sheet(pid, ada["id"]) if i["kind"] != "mouth")


# ------------------------------------------------------------------ background bible
def test_background_bible(project, fake_comfy):
    p = project(kind="animation")
    pid = p["id"]
    screenplay.import_fountain(pid, FOUNTAIN)
    story.upsert_location(pid, {"name": "Paese", "description": "case bianche sul porto"})
    r = animation.backgrounds_from_story(pid)
    names = sorted(b["name"] for b in r["backgrounds"])
    assert r["created"] == 3 and names == ["FARO - NOTTE", "PAESE", "SCOGLIERA - ALBA"]
    assert animation.backgrounds_from_story(pid)["created"] == 0  # niente doppioni
    faro = next(b for b in r["backgrounds"] if b["location"] == "FARO")
    b = animation.generate_background(pid, faro["id"])
    prompt = fake_comfy.graphs[-1]["6"]["inputs"]["text"]
    assert "night, moonlight" in prompt and "no characters" in prompt and "interior" in prompt
    assert b["status"] == "generated" and b["meta"]["colors"]
    assert animation.approve_background(pid, b["id"])["approved"] == 1
    b2 = animation.save_background(
        pid, {"location": "FARO", "time_of_day": "NOTTE", "description": "con la nebbia"}, b["id"]
    )
    assert b2["status"] == "stale"
    d = animation.export_background_bible(pid)
    assert len(PdfReader(str(core.resolve(d["path"]))).pages) == 1


# ------------------------------------------------------------------ livelli, lip sync, render, keyframe
@needs_ffmpeg
def test_layers_lipsync_render_keyframes_inbetween(project, fake_comfy):
    p = project(kind="animation")
    pid = p["id"]
    screenplay.import_fountain(pid, FOUNTAIN)
    ada = _ada(pid)
    _sheet_ready(pid, ada["id"])
    animation.backgrounds_from_story(pid)
    for b in animation.backgrounds(pid):
        animation.generate_background(pid, b["id"])
    sc = screenplay.scenes(pid)[0]
    shot = video_gen.add_shot(pid, {"prompt": "Ada climbs the stairs", "duration_s": 1.5})
    core.exec(
        "UPDATE video_shots SET screenplay_id=?,dialogue=? WHERE id=?",
        (sc["id"], "Ada: Chi ha acceso la lanterna?", shot["id"]),
    )
    lays = animation.auto_layout(pid, shot["id"])
    assert [l["type"] for l in lays] == ["background", "character"] and lays[0]["name"] == "FARO - NOTTE"
    assert video_gen.get_shot(pid, shot["id"])["mode"] == "anim"
    with pytest.raises(InvalidInput):
        animation.auto_layout(pid, shot["id"])
    char = lays[1]
    animation.update_layer(pid, char["id"], {"keys": [{"t": 0, "x": 0.3}, {"t": 1.0, "x": 0.7, "ease": "ease"}]})
    l = animation.get_layer(pid, char["id"])
    assert anim_render.state_at(l, 0)["x"] == 0.3 and anim_render.state_at(l, 2)["x"] == 0.7
    assert 0.3 < anim_render.state_at(l, 0.5)["x"] < 0.7
    with pytest.raises(InvalidInput):
        animation.update_layer(pid, char["id"], {"keys": [{"x": 1}]})
    # testo sovrapposto e riordino
    txt = animation.add_layer(pid, shot["id"], {"type": "text", "params": {"text": "Il faro"}})
    assert animation.reorder_layers(pid, shot["id"], [lays[0]["id"], txt["id"], char["id"]])[1]["type"] == "text"
    # lip sync dall'energia della voce: allunga l'inquadratura alla battuta
    voice = _voice(pid, 2.0)
    l = animation.lipsync(pid, char["id"], voice["id"], offset=0.2, engine="energy")
    assert l["lipsync"]["engine"] == "energy" and len(l["lipsync"]["cues"]) > 3
    assert video_gen.get_shot(pid, shot["id"])["duration_s"] >= 2.5
    with pytest.raises(InvalidInput):
        animation.lipsync(pid, lays[0]["id"], voice["id"])
    talk = next(c for c in l["lipsync"]["cues"] if c["value"] not in ("X", "A"))
    t_talk = 0.2 + (talk["start"] + talk["end"]) / 2
    a0, a1 = (np.asarray(anim_render.render_still(pid, shot["id"], t, (640, 360))).astype(int) for t in (0.0, t_talk))
    assert np.abs(a0 - a1).sum() > 0  # la bocca (e la posizione) cambiano
    # render dell'inquadratura con l'audio della battuta
    out = video_gen.generate(pid, shot["id"])
    assert out["status"] == "generated" and out["mode"] == "anim" and out["fps"] == 24
    info = providers.ffmpeg().probe(
        core.resolve(core.one("SELECT path FROM assets WHERE id=?", (out["asset_id"],))["path"])
    )
    kinds = {s["codec_type"] for s in info["streams"]}
    assert kinds == {"video", "audio"} and abs(float(info["format"]["duration"]) - out["duration_s"]) < 0.2
    # modificare un livello rende l'inquadratura da rigenerare
    animation.update_layer(pid, txt["id"], {"params": {"text": "Il faro (2)"}})
    assert video_gen.get_shot(pid, shot["id"])["status"] == "stale"
    # keyframe e in-betweening
    k1 = animation.make_keyframe(pid, shot["id"], "start")
    animation.make_keyframe(pid, shot["id"], "end")
    assert video_gen.get_shot(pid, shot["id"])["keyframe_asset_id"] == k1["asset_id"]
    assert len(animation.keyframes(pid, shot["id"])) == 2
    r = animation.inbetween(pid, shot["id"])
    g = fake_comfy.graphs[-1]
    n = g["55"]["inputs"]["length"]
    assert g["55"]["class_type"] == "WanVaceToVideo" and g["55"]["inputs"]["control_video"] == ["67", 0]
    assert n % 4 == 1 and g["65"]["inputs"]["batch_size"] == n - 2 and g["71"]["inputs"]["batch_size"] == n - 2
    assert {g["61"]["inputs"]["image"], g["62"]["inputs"]["image"]} <= set(fake_comfy.uploads)
    assert r["mode"] == "inbetween" and r["status"] == "generated"


@needs_ffmpeg
def test_rhubarb_provider_and_animatic(project, fake_comfy, tmp_path, monkeypatch):
    p = project(kind="animation")
    pid = p["id"]
    ada = _ada(pid)
    _sheet_ready(pid, ada["id"])
    s1 = video_gen.add_shot(pid, {"prompt": "Ada at the lighthouse", "duration_s": 1})
    s2 = video_gen.add_shot(pid, {"prompt": "the sea", "duration_s": 1})
    core.exec("UPDATE video_shots SET dialogue=? WHERE id=?", ("Chi e?", s1["id"]))
    lay = animation.add_layer(pid, s1["id"], {"type": "character", "character_id": ada["id"]})
    # Rhubarb simulato: uno script che scrive il JSON come l'eseguibile vero
    fake = tmp_path / ("rhubarb.cmd" if os.name == "nt" else "rhubarb")
    script = tmp_path / "rb.py"
    script.write_text(
        "import json,sys\na=sys.argv\nout=a[a.index('-o')+1]\nassert '-r' in a and a[a.index('-r')+1]=='phonetic'\n"
        "json.dump({'mouthCues':[{'start':0.0,'end':0.3,'value':'X'},{'start':0.3,'end':0.6,'value':'D'},"
        "{'start':0.6,'end':1.0,'value':'B'}]},open(out,'w'))\n",
        encoding="utf-8",
    )
    fake.write_text(
        (
            f'#!/bin/sh\n"{sys.executable}" "{script}" "$@"\n'
            if os.name != "nt"
            else f'@"{sys.executable}" "{script}" %*\n'
        ),
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    rb = providers.rhubarb()
    monkeypatch.setattr(rb, "exe", lambda: str(fake))
    monkeypatch.setattr(rb, "health", lambda: {"ok": True})
    l = animation.lipsync(pid, lay["id"], _voice(pid, 1.0)["id"], dialog="Chi e?")
    assert l["lipsync"]["engine"] == "rhubarb" and [c["value"] for c in l["lipsync"]["cues"]] == ["X", "D", "B"]
    assert anim_render.mouth_at(l, 0.45) == "D" and anim_render.mouth_at(l, 5) == "X"
    monkeypatch.setattr(rb, "health", lambda: {"ok": False})
    with pytest.raises(InvalidInput):
        animation.lipsync(pid, lay["id"], l["lipsync"]["audio_asset_id"], engine="rhubarb")
    # animatic: keyframe/composizione/cartello, battute al loro posto
    d = animation.animatic(pid, fps=12)
    meta = json.loads(d["metadata_json"])
    assert meta["shots"] == 2 and meta["voices"] == 1 and meta["sources"] == {"composizione": 1, "card": 1}
    info = providers.ffmpeg().probe(core.resolve(d["path"]))
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert abs(float(info["format"]["duration"]) - meta["duration_s"]) < 0.3
    assert s2["id"]


def test_animation_quality_and_api(project, client, fake_comfy):
    p = project(kind="animation")
    pid = p["id"]
    ada = _ada(pid)
    checks = {c[0]: c for c in quality.animation_checks(pid)}
    assert {
        "anim_model_sheets",
        "anim_style_lock",
        "anim_palette",
        "anim_backgrounds",
        "anim_lipsync",
        "anim_animatic",
    } <= set(checks)
    cat = client.get("/api/animation/catalog").json()
    assert "three_quarter" in cat["views"] and "D" in cat["mouths"] and "walk" in cat["poses"]
    assert client.put(
        f"/api/projects/{pid}/animation/style", json={"style_prompt": "anime", "style_locked": True}
    ).json()["style_locked"]
    assert client.put(f"/api/projects/{pid}/animation/style", json={"style_prompt": "x"}).status_code == 422
    r = client.post(
        f"/api/projects/{pid}/animation/characters/{ada['id']}/generate", json={"kind": "view", "items": ["front"]}
    ).json()
    assert r["generated"] == 1
    sid = r["items"][0]["id"]
    assert client.post(f"/api/projects/{pid}/animation/sheets/{sid}/approve").json()["approved"] == 1
    chars = client.get(f"/api/projects/{pid}/animation/characters").json()
    assert chars[0]["front_approved"]
    bg = client.post(
        f"/api/projects/{pid}/animation/backgrounds", json={"location": "Faro", "time_of_day": "NOTTE"}
    ).json()
    assert client.post(f"/api/projects/{pid}/animation/backgrounds/{bg['id']}/generate").json()["status"] == "generated"
    shot = client.post(f"/api/projects/{pid}/video/shots", json={"prompt": "Ada nel faro"}).json()
    lay = client.post(
        f"/api/projects/{pid}/animation/shots/{shot['id']}/layers",
        json={"type": "background", "background_id": bg["id"]},
    ).json()
    assert lay["type"] == "background"
    assert (
        client.post(f"/api/projects/{pid}/animation/shots/{shot['id']}/layers", json={"type": "image"}).status_code
        == 422
    )
    lst = client.get(f"/api/projects/{pid}/animation/shots/{shot['id']}/layers").json()
    assert len(lst["layers"]) == 1 and lst["keyframes"] == []
    png = client.get(f"/api/projects/{pid}/animation/shots/{shot['id']}/preview.png?width=320")
    assert png.status_code == 200 and Image.open(io.BytesIO(png.content)).size == (320, 180)
    assert client.put(f"/api/projects/{pid}/video/shots/{shot['id']}", json={"mode": "anim"}).json()["mode"] == "anim"
    ov = client.get(f"/api/projects/{pid}/animation").json()
    assert ov["characters"] == 1 and ov["characters_with_front"] == 1 and ov["shots_composed"] == 1
    assert client.get("/static/anim.html").status_code == 200 and client.get("/static/anim.js").status_code == 200


@needs_ffmpeg
def test_animatic_api_query(project, client, fake_comfy):
    p = project(kind="animation")
    video_gen.add_shot(p["id"], {"prompt": "the sea", "duration_s": 1})
    r = client.post(f"/api/projects/{p['id']}/animation/animatic?fps=12&audio=true")
    assert r.status_code == 200 and r.json()["type"] == "animatic"
    assert client.post(f"/api/projects/{p['id']}/animation/animatic?fps=99").status_code == 422
