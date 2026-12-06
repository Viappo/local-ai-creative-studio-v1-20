"""P4 Music Create Studio: analisi, timeline per sezioni, Replace, Extend, stems e mix, versioni, A/B, API."""

import subprocess
from pathlib import Path

import pytest

from backend.app import assets, audio_analysis, core, music, music_analysis, providers
from backend.app.errors import InvalidInput
from conftest import FFMPEG, needs_ffmpeg

pytestmark = needs_ffmpeg

LYRICS = "[verse]\nLa notte scende sul mare\n[chorus]\nResta qui con me"


def _render(tmp_path, name, src, extra=()):
    f = tmp_path / name
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", src, *extra, str(f)], check=True)
    return f


def _song(tmp_path):
    """Due parti diverse (accordo di Do maggiore, poi La minore con cassa a 150 BPM): un confine a 20 s."""
    a = _render(
        tmp_path, "a.wav", "aevalsrc='0.2*sin(2*PI*261.63*t)+0.2*sin(2*PI*329.63*t)+0.2*sin(2*PI*392*t)':s=44100:d=20"
    )
    b = _render(
        tmp_path,
        "b.wav",
        "aevalsrc='0.2*sin(2*PI*220*t)+0.2*sin(2*PI*261.63*t)+0.2*sin(2*PI*329.63*t)"
        "+0.3*exp(-30*mod(t,0.4))*sin(2*PI*80*t)':s=44100:d=20",
    )
    out = tmp_path / "song.flac"
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(a),
            "-i",
            str(b),
            "-filter_complex",
            "concat=n=2:v=0:a=1",
            "-ac",
            "2",
            str(out),
        ],
        check=True,
    )
    return out


def _track(pid, tmp_path, lyrics=LYRICS):
    f = _song(tmp_path)
    a = assets.ingest(pid, "song.flac", f.read_bytes(), "audio/flac")
    return music._insert(
        pid,
        title="Il faro",
        mode="custom",
        prompt="ballata",
        style="pop ballad, piano",
        lyrics=lyrics,
        instrumental=0,
        duration=40,
        seed=7,
        params_json="{}",
        asset_id=a["id"],
        operation="create",
        status="ready",
    )


def _dur(t):
    return (
        audio_analysis.decode(
            core.resolve(core.one("SELECT path FROM assets WHERE id=?", (t["asset_id"],))["path"]), 8000, True
        ).shape[1]
        / 8000
    )


# ------------------------------------------------------------------ analisi
def test_tempo_key_and_lyric_tags(tmp_path):
    click = _render(tmp_path, "click.wav", "aevalsrc='0.8*exp(-60*mod(t,0.5))*sin(2*PI*1000*t)':s=44100:d=30")
    r = music_analysis.analyze(click)
    assert abs(r["bpm"] - 120) < 2
    tags = music_analysis.lyric_tags("[Intro]\n[Verse 1]\nuno\ndue\n[Pre-Chorus]\nsu\n[Chorus]\noh\n[Outro]")
    assert [t["kind"] for t in tags] == ["intro", "verse", "pre_chorus", "chorus", "outro"] and tags[1][
        "lyrics"
    ] == "uno\ndue"


def test_analyze_creates_estimated_sections(project, tmp_path):
    p = project(kind="music")
    t = _track(p["id"], tmp_path)
    a = music.analyze(p["id"], t["id"])
    assert a["key"].startswith("Do") or a["key"].startswith("La")
    secs = a["sections"]
    assert [s["kind"] for s in secs] == ["verse", "chorus"] and abs(secs[1]["start_s"] - 20) < 1.5
    assert secs[0]["lyrics"] == "La notte scende sul mare" and secs[0]["estimated"] == 1
    # modifica a mano della timeline
    edited = music.save_sections(
        p["id"],
        t["id"],
        [
            {"kind": "intro", "label": "Intro", "start_s": 0, "end_s": 4},
            {"kind": "verse", "label": "Strofa", "start_s": 4, "end_s": 20},
            {"kind": "chorus", "label": "Ritornello", "start_s": 20, "end_s": 40},
        ],
    )
    assert len(edited) == 3 and edited[0]["estimated"] == 0
    with pytest.raises(InvalidInput):
        music.save_sections(
            p["id"],
            t["id"],
            [
                {"kind": "verse", "label": "x", "start_s": 0, "end_s": 30},
                {"kind": "chorus", "label": "y", "start_s": 25, "end_s": 40},
            ],
        )
    with pytest.raises(InvalidInput):
        music.save_sections(p["id"], t["id"], [{"kind": "verse", "label": "x", "start_s": 0, "end_s": 99}])
    assert len(music.analyze(p["id"], t["id"])["sections"]) == 3, "le sezioni a mano non vengono sovrascritte"


# ------------------------------------------------------------------ Replace ed Extend
def test_replace_section_keeps_the_rest(project, fake_comfy, tmp_path):
    p = project(kind="music")
    t = _track(p["id"], tmp_path)
    music.analyze(p["id"], t["id"])
    chorus = music.sections(p["id"], t["id"])[1]
    out = music.replace_section(
        p["id"],
        t["id"],
        {
            "section_id": chorus["id"],
            "lyrics": "Torna da me stanotte",
            "style": "bigger drums",
            "variants": 2,
            "strength": 0.8,
        },
    )
    assert len(out) == 2 and all(x["parent_id"] == t["id"] and x["operation"] == "replace" for x in out)
    g = fake_comfy.graphs[-1]
    assert g["70"]["class_type"] == "LoadAudio" and g["52"]["inputs"]["denoise"] == 0.8
    x0, w = g["74"]["inputs"]["x"], g["73"]["inputs"]["width"]
    assert 470 <= x0 <= 500 and 500 <= x0 + w <= 1000  # finestra 19,4-40 s su 40 s
    assert "Torna da me stanotte" in g["14"]["inputs"]["lyrics"] and "La notte scende" in g["14"]["inputs"]["lyrics"]
    assert "bigger drums" in g["14"]["inputs"]["tags"]
    assert abs(_dur(out[0]) - 40) < 0.2
    # il primo tratto e identico all'originale (Do maggiore), solo il ritornello cambia
    new = audio_analysis.decode(
        core.resolve(core.one("SELECT path FROM assets WHERE id=?", (out[0]["asset_id"],))["path"]), 8000, True
    )[0]
    old = audio_analysis.decode(
        core.resolve(core.one("SELECT path FROM assets WHERE id=?", (t["asset_id"],))["path"]), 8000, True
    )[0]
    head = slice(8000 * 2, 8000 * 15)
    assert abs(new[head] - old[head]).max() < 0.02
    tail = slice(8000 * 25, 8000 * 38)
    assert abs(new[tail] - old[tail]).max() > 0.1
    secs = music.sections(p["id"], out[0]["id"])
    assert secs[1]["lyrics"] == "Torna da me stanotte" and secs[1]["style"] == "bigger drums"
    with pytest.raises(InvalidInput):
        music.replace_section(p["id"], t["id"], {"start": 30, "end": 30.5})


def test_extend_end_and_start(project, fake_comfy, tmp_path):
    p = project(kind="music")
    t = _track(p["id"], tmp_path)
    music.analyze(p["id"], t["id"])
    end = music.extend(p["id"], t["id"], {"seconds": 12, "where": "end", "lyrics": "Addio", "variants": 1})[0]
    assert abs(_dur(end) - 52) < 0.3 and end["lyrics"].endswith("[outro]\nAddio")
    s = music.sections(p["id"], end["id"])
    assert s[-1]["kind"] == "outro" and s[-1]["start_s"] == pytest.approx(40, abs=0.2)
    g = fake_comfy.graphs[-1]
    assert g["74"]["inputs"]["x"] == round(38 / 52 * 1000) and g["52"]["inputs"]["denoise"] == 1.0
    start = music.extend(p["id"], t["id"], {"seconds": 8, "where": "start", "kind": "intro", "variants": 1})[0]
    s2 = music.sections(p["id"], start["id"])
    assert s2[0]["kind"] == "intro" and s2[1]["start_s"] == pytest.approx(8, abs=0.01) and abs(_dur(start) - 48) < 0.3
    assert start["lyrics"].startswith("[intro]")
    with pytest.raises(InvalidInput):
        music.extend(p["id"], t["id"], {"seconds": 210})
    lin = music.lineage(p["id"], end["id"])
    assert lin["ancestors"][0]["id"] == t["id"] and len(music.lineage(p["id"], t["id"])["children"]) == 2


# ------------------------------------------------------------------ stems e mix
def test_stems_mix_and_render(project, tmp_path, monkeypatch):
    p = project(kind="music")
    t = _track(p["id"], tmp_path)

    def fake_demucs(job):
        out = Path(job["output_dir"]) / "htdemucs" / "song"
        out.mkdir(parents=True)
        for name, vol in (("vocals", 0.3), ("drums", 0.5), ("bass", 0.4), ("other", 0.6)):
            subprocess.run(
                [
                    FFMPEG,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    job["input"],
                    "-af",
                    f"volume={vol}",
                    str(out / f"{name}.wav"),
                ],
                check=True,
            )
        return {"stems": sorted(str(f) for f in out.glob("*.wav"))}

    d = providers.demucs()
    monkeypatch.setattr(d, "execute", fake_demucs)
    monkeypatch.setattr(d, "health", lambda: {"ok": True})
    music.edit(p["id"], t["id"], "stems", {})
    s = music.mix_session(p["id"], t["id"])
    assert [tr["name"] for tr in s["tracks"]] == ["Voce", "Batteria", "Basso", "Altri strumenti"]
    assert all(tr["duck"] == 0 for tr in s["tracks"]) and s["preset"] == "streaming"
    assert music.mix_session(p["id"], t["id"])["id"] == s["id"], "la sessione si riapre, non si duplica"
    from backend.app import mixer

    mixer.update_track(p["id"], s["tracks"][0]["id"], {"mute": True})  # versione strumentale
    r = music.render_mix(p["id"], t["id"])
    nt = r["track"]
    assert (
        nt["operation"] == "mix"
        and nt["parent_id"] == t["id"]
        and abs(r["render"]["analysis"]["integrated_lufs"] + 14) < 1.5
    )
    assert len(music.sections(p["id"], nt["id"])) == len(music.sections(p["id"], t["id"]))


def test_compare_and_favorite(project, tmp_path):
    p = project(kind="music")
    t = _track(p["id"], tmp_path)
    loud = music.edit(p["id"], t["id"], "master", {"lufs": -10})
    c = music.compare(p["id"], t["id"], loud["id"])
    assert c["b"]["match_gain_db"] < 0 and c["a"]["match_gain_db"] == 0
    assert music.set_favorite(p["id"], t["id"])["favorite"] == 1


def test_music_api(project, client, fake_comfy, tmp_path):
    p = project(kind="music")
    pid = p["id"]
    t = _track(pid, tmp_path)
    a = client.post(f"/api/projects/{pid}/music/tracks/{t['id']}/analyze").json()
    assert a["bpm"] >= 0 and len(a["sections"]) == 2
    full = client.get(f"/api/projects/{pid}/music/tracks/{t['id']}").json()
    assert full["analysis"]["key"] and full["sections"][0]["label"]
    secs = [
        {"kind": "verse", "label": "Strofa", "start_s": 0, "end_s": 20},
        {"kind": "chorus", "label": "Ritornello", "start_s": 20, "end_s": 40},
    ]
    assert len(client.put(f"/api/projects/{pid}/music/tracks/{t['id']}/sections", json={"sections": secs}).json()) == 2
    r = client.post(
        f"/api/projects/{pid}/music/tracks/{t['id']}/replace", json={"start": 22, "end": 30, "variants": 1}
    ).json()
    assert r[0]["operation"] == "replace"
    e = client.post(f"/api/projects/{pid}/music/tracks/{t['id']}/extend", json={"seconds": 10, "variants": 1}).json()
    assert e[0]["operation"] == "extend"
    assert client.post(f"/api/projects/{pid}/music/tracks/{t['id']}/extend", json={"seconds": 2}).status_code == 422
    assert client.get(f"/api/projects/{pid}/music/tracks/{e[0]['id']}/lineage").json()["ancestors"][0]["id"] == t["id"]
    assert client.get(f"/api/projects/{pid}/music/compare", params={"a": t["id"], "b": r[0]["id"]}).json()["a"]["title"]
    assert client.post(f"/api/projects/{pid}/music/tracks/{t['id']}/mix").status_code == 422  # niente stems
    assert client.post(f"/api/projects/{pid}/music/tracks/{t['id']}/favorite").json()["favorite"] == 1
    assert client.get("/static/music.html").status_code == 200
