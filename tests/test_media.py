"""P3-P5: voce, musica, video e montaggio. Con FFmpeg reale dove indicato (marcatore 'engine')."""

import json

import pytest

from backend.app import core, media, music, providers, video_gen, voice, writer
from backend.app.errors import EngineNotInstalled, NotImplementedYet
from conftest import needs_ffmpeg

engine = [pytest.mark.engine, needs_ffmpeg]


def test_music_requires_models(project):
    p = project(kind="music")
    with pytest.raises(EngineNotInstalled):
        music.create(p["id"], {"prompt": "piano ballad", "instrumental": True})


@pytest.mark.engine
@needs_ffmpeg
def test_music_create_variants_and_edit(project, fake_llm, fake_comfy):
    p = project(kind="music")
    tracks = music.create(p["id"], {"mode": "simple", "prompt": "ballata pop con pianoforte", "variants": 2, "duration": 30})
    assert len(tracks) == 2 and tracks[0]["seed"] != tracks[1]["seed"]
    assert "[verse]" in tracks[0]["lyrics"], "Simple con voce: testo generato dall'LLM locale"
    g = fake_comfy.graphs[-1]
    assert g["17"]["inputs"]["seconds"] == 30 and g["14"]["inputs"]["tags"].startswith("ballata")
    t = tracks[0]
    crop = music.edit(p["id"], t["id"], "crop", {"start": 0, "end": 1.5})
    info = providers.ffmpeg().probe(core.resolve(core.one("SELECT path FROM assets WHERE id=?", (crop["asset_id"],))["path"]))
    assert float(info["format"]["duration"]) == pytest.approx(1.5, abs=0.1)
    a, b = music.edit(p["id"], t["id"], "split", {"at": 1})
    assert a["parent_id"] == t["id"] and b["operation"] == "split_b"
    fade = music.edit(p["id"], t["id"], "fade", {"fade_in": 0.5, "fade_out": 0.5})
    master = music.edit(p["id"], t["id"], "master", {"lufs": -14})
    qc = music.qc(p["id"], master["id"])
    assert qc["integrated_lufs"] is not None and qc["true_peak_dbtp"] is not None
    d = music.export(p["id"], master["id"], "mp3")
    assert core.resolve(d["path"]).suffix == ".mp3"
    assert core.rows("SELECT * FROM asset_lineage WHERE parent_asset_id=?", (t["asset_id"],))
    with pytest.raises(NotImplementedYet):
        music.edit(p["id"], t["id"], "extend", {})
    assert fade["operation"] == "fade"


@pytest.mark.engine
@needs_ffmpeg
def test_voice_takes_pronunciation_and_master(project, fake_piper, fake_llm):
    p = project(kind="audio")
    v = voice.save_voice(p["id"], {"name": "Narratore", "voice_model": "it_IT-paola-medium"})
    voice.set_pronunciation(p["id"], "NIS2", "nis due")
    calls = []
    orig = fake_piper.execute

    def spy(job):
        calls.append(job["text"])
        return orig(job)

    fake_piper.execute = spy
    t = voice.synthesize(p["id"], v["id"], "La direttiva NIS2\n\nentra in vigore.", None)
    assert calls[-1] == "La direttiva nis due entra in vigore."
    assert json.loads(t["qc_json"]).get("integrated_lufs") is not None
    writer.write_units(p["id"], limit=2)
    assert voice.narrate_project(p["id"])["takes"] == 2
    d = voice.export_program(p["id"])
    meta = json.loads(d["metadata_json"])
    assert meta["takes"] == 2 and abs(meta["qc"]["integrated_lufs"] + 16) < 2.5


def test_voice_requires_installed_model(project):
    p = project(kind="audio")
    v = voice.save_voice(p["id"], {"name": "N", "voice_model": "inesistente"})
    with pytest.raises(EngineNotInstalled):
        voice.synthesize(p["id"], v["id"], "ciao")


@pytest.mark.engine
@needs_ffmpeg
def test_video_shots_timeline_and_render(project, fake_llm, fake_comfy):
    p = project(kind="film")
    writer.write_units(p["id"], limit=2)
    plan = video_gen.plan_shots(p["id"])
    assert plan["created"] == 2
    res = video_gen.generate_all(p["id"])
    assert res["generated"] == 2 and not res["errors"]
    g = fake_comfy.graphs[-1]
    assert g["40"]["inputs"]["length"] == 33 and g["50"]["inputs"]["fps"] == 16
    assert video_gen.to_timeline(p["id"])["added"] == 2
    tracks = music_asset = None
    from conftest import _media
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        from backend.app import assets

        music_asset = assets.ingest(p["id"], "tema.flac", _media("audio", tmp), "audio/flac")
    media.add_clip(p["id"], music_asset["id"], "music", 0)
    d = media.render(p["id"], width=640, height=360, fps=24)
    meta = json.loads(d["metadata_json"])
    assert meta["clips"] == 2 and meta["audio_tracks"] == 1 and meta["duration_s"] > 1.5
    info = providers.ffmpeg().probe(core.resolve(d["path"]))
    kinds = {s["codec_type"] for s in info["streams"]}
    assert kinds == {"video", "audio"}
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (v["width"], v["height"]) == (640, 360) and tracks is None


def test_frames_must_be_4k_plus_1(project, fake_comfy):
    from backend.app.errors import InvalidInput

    p = project(kind="film")
    s = video_gen.add_shot(p["id"], {"prompt": "a boat", "frames": 32})
    with pytest.raises(InvalidInput):
        video_gen.generate_shot(p["id"], s["id"])
