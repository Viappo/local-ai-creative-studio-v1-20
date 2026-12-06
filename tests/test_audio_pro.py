"""P3 Voce e audio: analisi e QC, voci clonate con consenso, coerenza, casting, dialoghi, effetti/ambienze,
cue sheet, mixer multitraccia con ducking e mastering, mix sotto il video, API."""

import json
import subprocess

import pytest

from backend.app import assets, audio_analysis, casting, core, dialogue, mixer, sound, story, voice
from backend.app.errors import InvalidInput
from conftest import FFMPEG, needs_ffmpeg

pytestmark = needs_ffmpeg


def _wav(tmp_path, name, src, extra=()):
    f = tmp_path / name
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", src, *extra, str(f)], check=True)
    return f


def _asset(pid, tmp_path, name, src, extra=()):
    f = _wav(tmp_path, name, src, extra)
    return assets.ingest(pid, name, f.read_bytes(), "audio/wav")


def _scene(pid, title, text, ordinal=1):
    nid = core.uid()
    core.exec(
        "INSERT INTO narrative_nodes(id,project_id,parent_id,type,title,ordinal,status,content_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (nid, pid, None, "scene", title, ordinal, "draft", json.dumps({"text": text}), core.now(), core.now()),
    )
    return nid


# ------------------------------------------------------------------ analisi e QC
def test_analysis_detects_clipping_silence_and_pitch(tmp_path):
    clip = _wav(tmp_path, "clip.wav", "sine=f=220:d=2", ["-af", "volume=12", "-c:a", "pcm_f32le"])
    a = audio_analysis.analyze(clip)
    assert a["clipped_runs"] > 0 and audio_analysis.check(a, "raw")["status"] == "failed"
    gap = _wav(tmp_path, "gap.wav", "sine=f=150:d=2", ["-af", "volume=0.5,apad=pad_dur=3"])
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(gap),
            "-i",
            str(gap),
            "-filter_complex",
            "concat=n=2:v=0:a=1",
            str(tmp_path / "g2.wav"),
        ],
        check=True,
    )
    b = audio_analysis.analyze(tmp_path / "g2.wav")
    assert len(b["internal_silences"]) == 1 and b["tail_silence_s"] >= 2.9
    f = audio_analysis.voice_features(gap, "una due tre")
    assert abs(f["f0_median_hz"] - 150) < 5 and f["words_per_s"] > 0
    with pytest.raises(InvalidInput):
        audio_analysis.check(a, "nope")


def test_consistency_against_profile():
    prof = audio_analysis.profile_from(
        [{"f0_median_hz": 150, "words_per_s": 2.5, "centroid_hz": 900, "level_dbfs": -20}] * 3
    )
    ok = audio_analysis.consistency(
        prof, {"f0_median_hz": 155, "words_per_s": 2.6, "centroid_hz": 950, "level_dbfs": -21}
    )
    bad = audio_analysis.consistency(
        prof, {"f0_median_hz": 330, "words_per_s": 3.5, "centroid_hz": 900, "level_dbfs": -20}
    )
    assert ok["status"] == "passed" and bad["status"] == "warning" and len(bad["issues"]) == 2
    assert audio_analysis.consistency({}, {})["status"] == "skipped"


# ------------------------------------------------------------------ voci, clonazione, coerenza
def test_cloned_voice_requires_consent_and_good_sample(project, tmp_path):
    p = project(kind="audio")
    short = _asset(p["id"], tmp_path, "short.wav", "sine=f=180:d=2")
    with pytest.raises(InvalidInput, match="troppo breve"):
        voice.save_voice(p["id"], {"name": "Ada", "reference_asset_id": short["id"], "consent": {"granted": True}})
    good = _asset(p["id"], tmp_path, "ref.wav", "sine=f=180:d=8", ["-af", "volume=0.5"])
    with pytest.raises(InvalidInput, match="consenso"):
        voice.save_voice(p["id"], {"name": "Ada", "reference_asset_id": good["id"]})
    v = voice.save_voice(
        p["id"],
        {
            "name": "Ada",
            "reference_asset_id": good["id"],
            "exaggeration": 0.7,
            "consent": {"granted": True, "speaker": "Ada Rossi", "statement": "Autorizzazione firmata"},
        },
    )
    assert v["engine"] == "chatterbox" and v["consent"]["granted"] and v["style"]["exaggeration"] == 0.7


def test_takes_profile_and_consistency(project, fake_chatterbox):
    p = project(kind="audio")
    v = voice.save_voice(p["id"], {"name": "Narratore", "engine": "chatterbox"})
    t1 = voice.synthesize(p["id"], v["id"], "La notte era calma sul mare e il faro taceva.")
    assert t1["qc"]["features"]["f0_median_hz"] and t1["qc"]["consistency"]["status"] == "skipped"
    voice.approve_take(p["id"], t1["id"])
    prof = voice.list_voices(p["id"])[0]["profile"]
    assert prof["takes"] == 1 and abs(prof["f0_median_hz"] - 150) < 5
    t2 = voice.synthesize(p["id"], v["id"], "ACUTO ora la voce cambia del tutto registro e tono.")
    assert t2["qc"]["consistency"]["status"] == "warning"
    rep = voice.consistency_report(p["id"], v["id"])
    assert rep["outliers"] == 1 and rep["status"] == "warning"
    assert fake_chatterbox.calls[0]["language"] == "it"


# ------------------------------------------------------------------ casting
def test_casting_audition_suggest_choose(project, fake_piper, fake_chatterbox, fake_llm):
    p = project(kind="audio")
    c = story.upsert_character(
        p["id"], {"name": "Ada", "role": "protagonista", "description": "guardiana del faro, 40 anni"}
    )
    cid = c["id"]
    cands = casting.candidates(p["id"])
    assert {x["engine"] for x in cands} == {"piper", "chatterbox"}
    sug = casting.suggest(p["id"], cid)
    assert len(sug["candidates"]) == 2 and sug["candidates"][0]["reason"]
    auds = casting.audition(p["id"], cid, "Chi ha acceso la luce?", sug["candidates"])
    assert len(auds) == 2 and all(a["analysis"].get("f0_median_hz") for a in auds)
    v = casting.choose(p["id"], auds[1]["id"])
    assert v["character_id"] == cid and v["engine"] == "chatterbox" and v["style"]["exaggeration"] == 0.7
    assert [a["chosen"] for a in casting.list_(p["id"], cid)].count(1) == 1


# ------------------------------------------------------------------ dialoghi
def test_dialogue_parse_formats(project):
    p = project(kind="audio")
    story.upsert_character(p["id"], {"name": "Ada"})
    story.upsert_character(p["id"], {"name": "Bruno"})
    text = "La porta si apri.\n\nADA: Chi e la?\n— Sono io, — disse Bruno. — Apri.\n«Non ti credo» rispose Ada."
    lines = dialogue.parse(p["id"], text)
    assert [ln["speaker"] for ln in lines] == ["Narratore", "Ada", "Bruno", "Narratore", "Bruno", "Ada", "Narratore"]
    assert lines[1]["text"] == "Chi e la?" and lines[5]["text"] == "Non ti credo"


def test_scene_rendered_with_character_voices(project, fake_piper, fake_chatterbox):
    p = project(kind="audio")
    story.upsert_character(p["id"], {"name": "Ada"})
    voice.save_voice(p["id"], {"name": "Narratore"})
    voice.save_voice(p["id"], {"name": "Ada", "engine": "chatterbox"})
    nid = _scene(p["id"], "Il faro", "Il vento soffiava.\nADA: Chi e la?")
    r = dialogue.render_scene(p["id"], nid)
    assert [x["voice"] for x in r["lines"]] == ["Narratore", "Ada"] and not r["fallback_to_narrator"]
    assert len(dialogue.scene_lines(p["id"], nid)) == 2


# ------------------------------------------------------------------ effetti, ambienze, cue sheet
def test_sfx_generation_loop_and_import(project, fake_comfy, tmp_path):
    p = project(kind="audio")
    out = sound.generate(p["id"], {"category": "foley", "prompt": "footsteps on gravel", "duration": 4, "variants": 2})
    assert len(out) == 2 and out[0]["asset_id"] != out[1]["asset_id"]
    g = fake_comfy.graphs[-1]
    assert (
        "foley recording" in g["3"]["inputs"]["text"]
        and g["5"]["inputs"]["seconds"] == 4
        and "music" in g["4"]["inputs"]["text"]
    )
    amb = sound.generate(
        p["id"], {"category": "ambience", "prompt": "night forest, crickets", "duration": 12, "variants": 1}
    )[0]
    assert amb["loop"] == 1 and amb["duration"] < 12
    with pytest.raises(InvalidInput, match="licenza"):
        sound.import_sound(
            p["id"], {"asset_id": _asset(p["id"], tmp_path, "door.wav", "sine=f=90:d=2")["id"], "category": "sfx"}
        )
    imp = sound.import_sound(
        p["id"],
        {
            "asset_id": core.one("SELECT id FROM assets WHERE name LIKE '%door%'")["id"],
            "category": "sfx",
            "license": "CC0 (freesound)",
            "name": "Porta",
        },
    )
    assert imp["source"] == "imported" and sound.library(p["id"], q="Porta")[0]["id"] == imp["id"]
    with pytest.raises(InvalidInput):
        sound.generate(p["id"], {"category": "sfx", "prompt": "x", "duration": 500})


def test_cue_sheet_and_project_mix(project, fake_llm, fake_comfy, fake_piper, tmp_path):
    p = project(kind="audio")
    _scene(p["id"], "Capitolo 1", "Ada sale le scale del faro mentre il mare ruggisce. La lanterna e spenta.")
    voice.narrate_project(p["id"])
    cues = sound.cue_sheet(p["id"])
    assert {c["category"] for c in cues} == {"ambience", "foley"}
    r = sound.generate_cues(p["id"])
    assert r["generated"] == 2 and not r["failed"]
    music = _asset(p["id"], tmp_path, "bed.wav", "sine=f=330:d=4", ["-ac", "2"])
    s = mixer.build_from_project(p["id"], music_asset_id=music["id"])
    kinds = sorted(t["kind"] for t in s["tracks"])
    assert kinds == ["ambience", "music", "sfx", "voice"] and s["preset"] == "audiobook"
    foley = next(t for t in s["tracks"] if t["kind"] == "sfx")["clips"][0]
    voice_clip = next(t for t in s["tracks"] if t["kind"] == "voice")["clips"][0]
    assert (
        voice_clip["start_s"] == 1.0
        and voice_clip["start_s"] <= foley["start_s"] < voice_clip["start_s"] + voice_clip["duration_s"]
    )
    info = mixer.render(p["id"], s["id"])
    assert core.resolve(info["wav"]).exists()
    assert sorted(f.rsplit("stem_", 1)[1] for f in info["stems"]) == [
        "Ambienze.wav",
        "Effetti_e_Foley.wav",
        "Musica.wav",
        "Voce_Narratore.wav",
    ]
    assert info["check"]["preset"] == "audiobook"


def test_mixer_ducking_mastering_and_qc(project, tmp_path):
    p = project(kind="audio")
    v = _asset(p["id"], tmp_path, "v.wav", "sine=f=200:d=4", ["-af", "volume=0.3"])
    m = _asset(p["id"], tmp_path, "m.wav", "sine=f=440:d=3", ["-af", "volume=0.5", "-ac", "2"])
    s = mixer.create_session(p["id"], "Puntata 1", "podcast")
    tv = mixer.add_track(p["id"], s["id"], "Voce", "voice")
    tm = mixer.add_track(p["id"], s["id"], "Musica", "music")
    assert tm["duck"] == 1 and tm["gain_db"] == -10
    mixer.add_clip(p["id"], tv["id"], v["id"], 2.0)
    c = mixer.add_clip(p["id"], tm["id"], m["id"], 0.0, duration_s=8, loop=True, fade_out_s=2)
    assert c["duration_s"] == 8
    info = mixer.render(p["id"], s["id"])
    a = info["analysis"]
    assert abs(info["duration_s"] - 8) < 0.01 and abs(a["duration_s"] - 8) < 0.1
    assert abs(a["integrated_lufs"] - (-16)) <= 1.5 and a["true_peak_dbtp"] <= -0.9, a
    assert info["check"]["status"] in ("passed", "warning") and not info["check"]["problems"]
    assert len(info["stems"]) == 2
    # mute della voce: resta solo la musica, il ducking non si applica
    mixer.update_track(p["id"], tv["id"], {"mute": True})
    args, filters, outs, total = mixer.build_graph(mixer.get(p["id"], s["id"]))
    assert not any("sidechaincompress" in f for f in filters) and len(outs) == 1
    mixer.update_track(p["id"], tv["id"], {"mute": False, "solo": True})
    assert len(mixer.build_graph(mixer.get(p["id"], s["id"]))[2]) == 1
    with pytest.raises(InvalidInput):
        mixer.update_track(p["id"], tm["id"], {"pan": 3})
    assert core.one("SELECT status FROM audio_qc WHERE subject_id=?", (s["id"],))


def test_video_uses_mix_as_soundtrack(project, fake_llm, fake_comfy, tmp_path):
    from backend.app import media

    p = project(kind="film")
    a = assets.ingest(
        p["id"],
        "clip.mp4",
        _wav(tmp_path, "c.mp4", "testsrc=size=320x240:rate=16:duration=2").read_bytes(),
        "video/mp4",
    )
    media.add_clip(p["id"], a["id"], "video", 2)
    s = mixer.create_session(p["id"], "Colonna", "film")
    t = mixer.add_track(p["id"], s["id"], "Voce", "voice")
    mixer.add_clip(p["id"], t["id"], _asset(p["id"], tmp_path, "vo.wav", "sine=f=180:d=2")["id"], 0)
    d = media.render(p["id"], 320, 240, 16, mix_session_id=s["id"])
    meta = json.loads(d["metadata_json"])
    assert meta["mix_session"] == s["id"] and meta["duration_s"] > 1.5


# ------------------------------------------------------------------ API
def test_audio_api(project, client, fake_comfy, fake_chatterbox, tmp_path):
    p = project(kind="audio")
    pid = p["id"]
    assert any(m["engine"] == "chatterbox" for m in client.get("/api/voice/models").json())
    v = client.post(
        f"/api/projects/{pid}/voices", json={"name": "Narratore", "engine": "chatterbox", "exaggeration": 0.4}
    ).json()
    t = client.post(f"/api/projects/{pid}/voice/takes", json={"voice_id": v["id"], "text": "Buonasera a tutti."}).json()
    assert client.post(f"/api/projects/{pid}/voice/takes/{t['id']}/approve").status_code == 200
    assert client.get(f"/api/projects/{pid}/voices/{v['id']}/consistency").json()["status"] in ("passed", "warning")
    snd = client.post(
        f"/api/projects/{pid}/sounds/generate",
        json={"category": "sfx", "prompt": "door slam", "duration": 2, "variants": 1},
    ).json()
    assert snd[0]["category"] == "sfx"
    assert client.get(f"/api/projects/{pid}/sounds", params={"category": "sfx"}).json()
    s = client.post(f"/api/projects/{pid}/mix/sessions", json={"name": "Test", "preset": "streaming"}).json()
    tr = client.post(f"/api/projects/{pid}/mix/sessions/{s['id']}/tracks", json={"name": "FX", "kind": "sfx"}).json()
    cl = client.post(
        f"/api/projects/{pid}/mix/tracks/{tr['id']}/clips", json={"asset_id": snd[0]["asset_id"], "start_s": 0.5}
    ).json()
    assert (
        client.put(f"/api/projects/{pid}/mix/clips/{cl['id']}", json={"start_s": 1.0, "gain_db": -3}).json()["start_s"]
        == 1.0
    )
    wf = client.get(f"/api/projects/{pid}/audio/waveform/{snd[0]['asset_id']}").json()
    assert wf["peaks"] and wf["duration_s"] > 1
    r = client.post(f"/api/projects/{pid}/mix/sessions/{s['id']}/render").json()
    assert r["wav"].endswith("master.wav") and r["check"]["preset"] == "streaming"
    q = client.post(
        f"/api/projects/{pid}/audio/qc", json={"asset_id": snd[0]["asset_id"], "preset": "broadcast"}
    ).json()
    assert q["status"] in ("passed", "warning", "failed") and "integrated_lufs" in q
    assert client.get("/api/audio/presets").json()["audiobook"]
    assert client.get("/static/audio.html").status_code == 200


def test_chatterbox_provider_contract(monkeypatch, tmp_path):
    from backend.app import providers
    from backend.app.errors import EngineNotInstalled

    c = providers.chatterbox()
    assert "audio.voice_clone" in c.caps and not c.health()["ok"]
    probs = c.validate(
        {
            "capability": "audio.tts",
            "language": "xx",
            "items": [{"text": " ", "output": "o.wav", "reference": str(tmp_path / "no.wav")}],
        }
    )
    assert len(probs) == 3
    with pytest.raises(EngineNotInstalled):
        c.execute({"items": [{"text": "ciao", "output": str(tmp_path / "o.wav")}]})
    # runner reale con un finto pacchetto chatterbox: verifica il protocollo stdin/stdout e l'ambiente HF_HOME
    import sys

    fake = tmp_path / "site"
    (fake / "chatterbox").mkdir(parents=True)
    (fake / "chatterbox" / "__init__.py").write_text("")
    (fake / "chatterbox" / "mtl_tts.py").write_text(
        "import os\nclass ChatterboxMultilingualTTS:\n    sr = 24000\n    @classmethod\n    def from_pretrained(cls, device):\n"
        "        assert os.environ['HF_HOME'].endswith('huggingface')\n        return cls()\n"
        "    def generate(self, text, **kw):\n        import torch\n        return torch.zeros(1, 2400)\n"
    )
    (fake / "torch").mkdir()
    (fake / "torch" / "__init__.py").write_text(
        "class _C:\n    @staticmethod\n    def is_available():\n        return False\ncuda = _C()\n"
        "def manual_seed(s):\n    pass\nclass _T:\n    shape = (1, 2400)\ndef zeros(*a):\n    return _T()\n"
    )
    (fake / "torchaudio").mkdir()
    (fake / "torchaudio" / "__init__.py").write_text("def save(path, wav, sr):\n    open(path, 'wb').write(b'RIFF')\n")
    monkeypatch.setenv("PYTHONPATH", str(fake))
    monkeypatch.setattr(c, "python", lambda: sys.executable)
    out = tmp_path / "a.wav"
    r = c.execute({"language": "it", "items": [{"text": "Ciao", "output": str(out), "seed": 3}]})
    assert r["outputs"] == [str(out)] and out.exists()


def test_quality_gate_reports_audio(project, fake_chatterbox, tmp_path):
    from backend.app import quality

    p = project(kind="audio")
    v = voice.save_voice(p["id"], {"name": "Narratore", "engine": "chatterbox"})
    t = voice.synthesize(p["id"], v["id"], "Una prova di lettura per il controllo di qualita.")
    s = mixer.create_session(p["id"], "Prova", "podcast")
    tr = mixer.add_track(p["id"], s["id"], "Voce", "voice")
    mixer.add_clip(p["id"], tr["id"], t["asset_id"], 0.5)
    mixer.render(p["id"], s["id"], stems=False)
    names = {c["type"] if "type" in c else c.get("check_type") for c in quality.run(p["id"])["checks"]}
    assert {"voice_takes", "voice_consistency", "audio_master_qc"} <= names


def test_f0_on_stationary_tone():
    """Una vocale tenuta (tono esattamente periodico) ha energia identica in ogni frame: l'intonazione va trovata."""
    import numpy as np

    from backend.app.audio_analysis import _f0_track

    sr = 16000
    t = np.arange(int(sr * 2.5)) / sr
    f0 = _f0_track((0.075 * np.sin(2 * np.pi * 150 * t)).astype(np.float32))
    assert f0.size > 50 and abs(float(np.median(f0)) - 150) < 3
