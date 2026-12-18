"""Il master del film di Stefano (16 dic) si vedeva tutto nero e senza audio.

Causa: due processi avevano scritto lo stesso file MP4 insieme (indice 'moov' ripetuto, dati spostati), quindi il
lettore decodificava dati sbagliati; in piu il film non aveva voce ne musica. Questi test riproducono il caso sul
profilo del fisso AMD (motori simulati, FFmpeg vero)."""

import pytest
import struct
import subprocess
import sys
import threading
import wave
from pathlib import Path

from conftest import needs_ffmpeg

from backend.app import compat, core, exporters, ltx_video, providers, settings, soundtrack, video_gen, voice, worker

from test_collaudo_amd import _run
from test_comic_amd_e2e import AMD, _lock, _realistic


# prove end-to-end lunghe (pipeline intere con FFmpeg): nella CI, non nell'autotest dell'installazione
pytestmark = pytest.mark.engine


def _clip(path: Path, seconds=4):
    subprocess.run([providers.ffmpeg().exe(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc=d={seconds}:s=640x360:r=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "24",
                    "-movflags", "+faststart", str(path)], check=True)


def _corrupt_like_stefano(path: Path):
    """Come il file di Stefano: una seconda copia dell'indice 'moov' davanti ai dati e la coda mancante."""
    d = path.read_bytes()
    pos, boxes = 0, {}
    while pos < len(d):
        size, kind = struct.unpack(">I4s", d[pos:pos + 8])
        boxes[kind] = (pos, size)
        pos += size
    mp, ms = boxes[b"moov"]
    path.write_bytes(d[:mp + ms] + d[mp:mp + ms] + d[mp + ms:len(d) - ms // 2])


@needs_ffmpeg
def test_corrupted_master_is_detected(tmp_path):
    f = tmp_path / "master.mp4"
    _clip(f)
    ff = providers.ffmpeg()
    assert ff.integrity(f) == []
    assert exporters.playable(f, deep=True)
    _corrupt_like_stefano(f)
    bad = ff.integrity(f)
    assert bad and "moov" in bad[0]
    assert not exporters.playable(f, deep=True)


@needs_ffmpeg
def test_two_renders_of_the_same_file_cannot_mix(tmp_path):
    """Due FFmpeg sullo stesso file di uscita: ognuno scrive su un temporaneo suo, vince l'ultimo, file integro."""
    out = tmp_path / "master.mp4"
    ff = providers.ffmpeg()
    args = ["-y", "-f", "lavfi", "-i", "testsrc=d=6:s=1280x720:r=24", "-c:v", "libx264", "-preset", "veryfast",
            "-movflags", "+faststart", str(out)]
    errors = []

    def go():
        try:
            ff.ffmpeg(list(args), timeout=300)
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    th = [threading.Thread(target=go) for _ in range(3)]
    for t in th:
        t.start()
    for t in th:
        t.join()
    assert not errors
    assert ff.integrity(out) == []
    assert not list(tmp_path.glob(".*.part*")), "temporanei rimasti"


def test_only_one_worker_per_data_folder():
    assert worker.acquire_single_instance()
    try:
        code = (
            "import sys; sys.path.insert(0, %r); from backend.app import worker; "
            "sys.exit(0 if worker.acquire_single_instance() else 7)" % str(Path(__file__).resolve().parents[1])
        )
        p = subprocess.run([sys.executable, "-c", code], env={**__import__("os").environ}, timeout=60)
        assert p.returncode == 7, "un secondo worker ha preso il blocco"
    finally:
        worker.release_single_instance()
    assert worker.acquire_single_instance()
    worker.release_single_instance()


@needs_ffmpeg
def test_black_master_of_stefano_is_redone_at_start(client, fake_llm, fake_comfy, fake_piper, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    pid = client.post("/api/projects", json={"kind": "film", "title": "Il dio del tuono", "concept": "Un eroe nordico",
                                             "style": "epic", "target_length": "1 minuto"}).json()["id"]
    client.post(f"/api/projects/{pid}/pipeline/start")
    _run()
    d = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master'", (pid,))
    f = core.resolve(d["path"])
    _corrupt_like_stefano(f)
    assert exporters.redo_unplayable_masters() == [pid]
    _run()
    new = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master' ORDER BY created_at DESC "
                   "LIMIT 1", (pid,))
    nf = core.resolve(new["path"])
    assert providers.ffmpeg().integrity(nf) == []
    assert {j["status"] for j in core.rows("SELECT status FROM jobs WHERE project_id=?", (pid,))} == {"completed"}


def _tone(path: Path, seconds=2.0):
    import math

    sr = 22050
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / sr)))
                               for i in range(int(sr * seconds))))


@needs_ffmpeg
def test_film_always_has_voice_subtitles_and_music(client, fake_llm, fake_comfy, fake_piper, monkeypatch):
    """Sul PC di Stefano il film era muto: ora senza Piper si usa la voce di Windows, senza ACE-Step il tappeto
    musicale, e le inquadrature senza testo prendono le frasi della scena."""
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    used = []

    def broken_piper(*a, **k):
        raise RuntimeError("piper non parte")

    def fake_windows_voice(text, out):
        used.append(text)
        _tone(out, 1.5 + len(text) / 60)
        return True

    monkeypatch.setattr(ltx_video, "available", lambda pid=None: False)  # qui: fotogrammi chiave (LTX non installato)
    monkeypatch.setattr(voice, "synthesize", broken_piper)
    monkeypatch.setattr(soundtrack, "windows_voice", fake_windows_voice)
    monkeypatch.setattr(soundtrack, "score", lambda pid: {"score": None, "skipped": "ACE-Step non installato"})
    real_plan = video_gen.plan_shots

    def plan_without_narration(pid, per_scene=1):
        r = real_plan(pid, per_scene)
        core.exec("UPDATE video_shots SET narration='' WHERE project_id=?", (pid,))
        return r

    monkeypatch.setattr(video_gen, "plan_shots", plan_without_narration)
    pid = client.post("/api/projects", json={"kind": "film", "title": "Corto muto", "concept": "Un drago e una ragazza",
                                             "style": "fantasy", "target_length": "1 minuto"}).json()["id"]
    client.post(f"/api/projects/{pid}/pipeline/start")
    _run()
    jobs = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=? AND status!='canceled'", (pid,))
    assert {j["status"] for j in jobs} == {"completed"}, jobs
    assert used, "la voce di Windows non e stata usata"
    shots = video_gen.shots(pid)
    assert all((s["narration"] or "").strip() for s in shots)
    d = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master' ORDER BY created_at DESC "
                 "LIMIT 1", (pid,))
    info = providers.ffmpeg().probe(core.resolve(d["path"]))
    kinds = {s["codec_type"] for s in info["streams"]}
    assert {"video", "audio", "subtitle"} <= kinds, kinds
    assert core.one("SELECT id FROM assets WHERE project_id=? AND path LIKE '%colonna_sonora_ambiente%'", (pid,))
    qc = core.one("SELECT status,details_json FROM video_qc WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (pid,))
    assert qc["status"] != "failed", qc["details_json"][:500]
    assert not list(Path(settings.path("exports")).rglob(".*.part*"))
    # animazione vera anche su AMD: ogni inquadratura ha fotogrammi chiave in img2img dal primo, interpolati
    for s in shots:
        a = core.one("SELECT metadata_json FROM assets WHERE id=?", (s["asset_id"],))
        meta = __import__("json").loads(a["metadata_json"] or "{}")
        assert meta.get("mode") == "keyframes" and meta.get("keyframes", 0) >= 2, meta
    assert core.one("SELECT COUNT(*) n FROM asset_lineage WHERE project_id=? AND relation='keyframe'", (pid,))["n"] >= len(shots)
    assert any("9102" in g and g["9102"]["class_type"] == "VAEEncode" for g in fake_comfy.graphs), "img2img non usato"


def _film(client, title="Il drago"):
    pid = client.post("/api/projects", json={"kind": "film", "title": title, "concept": "Un drago e una ragazza",
                                             "style": "fantasy", "target_length": "1 minuto"}).json()["id"]
    client.post(f"/api/projects/{pid}/pipeline/start")
    _run()
    jobs = core.rows("SELECT queue,status,error,result_json FROM jobs WHERE project_id=? AND status!='canceled'", (pid,))
    assert {j["status"] for j in jobs} == {"completed"}, jobs
    return pid, jobs


def _modes(pid):
    import json

    out = []
    for s in video_gen.shots(pid):
        a = core.one("SELECT metadata_json FROM assets WHERE id=?", (s["asset_id"],))
        out.append(json.loads(a["metadata_json"] or "{}").get("mode"))
    return out


@needs_ffmpeg
def test_ltx_video_on_amd(client, fake_llm, fake_comfy, fake_piper, monkeypatch):
    """Scelta di Stefano (16 dic): video AI vero sul fisso AMD con LTX-Video 2B, dal fotogramma dello storyboard."""
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    assert ltx_video.available()
    pid, jobs = _film(client)
    assert set(_modes(pid)) == {"ltx-video"}
    ltx_graphs = [g for g in fake_comfy.graphs if any(n.get("class_type") == "LTXVImgToVideo" for n in g.values())]
    assert len(ltx_graphs) >= len(video_gen.shots(pid))
    g = ltx_graphs[0]
    i2v = next(n for n in g.values() if n["class_type"] == "LTXVImgToVideo")
    assert (i2v["inputs"]["width"], i2v["inputs"]["height"], i2v["inputs"]["length"]) == (768, 512, 97)
    assert next(n for n in g.values() if n["class_type"] == "LoadImage")["inputs"]["image"]  # parte dallo storyboard
    for s in video_gen.shots(pid):  # ogni clip dura quanto la narrazione, 1280x720, integra
        a = core.one("SELECT path FROM assets WHERE id=?", (s["asset_id"],))
        f = core.resolve(a["path"])
        v = next(x for x in providers.ffmpeg().probe(f)["streams"] if x["codec_type"] == "video")
        assert (v["width"], v["height"], v["pix_fmt"]) == (1280, 720, "yuv420p")
        # mai piu corta della narrazione (la voce resterebbe senza immagini); un poco piu lunga e innocuo: il
        # montaggio la taglia alla durata dell'inquadratura
        want = soundtrack.shot_duration(s)
        assert want - 0.1 <= float(v["duration"]) <= want + 0.6, (v["duration"], want, v.get("nb_frames"))
        assert providers.ffmpeg().integrity(f) == []
    d = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master'", (pid,))
    assert providers.ffmpeg().integrity(core.resolve(d["path"])) == []


@needs_ffmpeg
def test_ltx_failure_falls_back_to_keyframes(client, fake_llm, fake_comfy, fake_piper, monkeypatch):
    """Se LTX-Video si blocca sulla scheda il film non si ferma: le altre inquadrature con i fotogrammi chiave."""
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    real = ltx_video.make_shot
    calls = []

    def flaky(pid, shot, duration, style_hint=""):
        calls.append(shot["ordinal"])
        if len(calls) > 1:
            raise RuntimeError("HIP error: hipErrorLaunchFailure")
        return real(pid, shot, duration, style_hint)

    monkeypatch.setattr(ltx_video, "make_shot", flaky)
    pid, jobs = _film(client, "Il drago 2")
    modes = _modes(pid)
    assert modes[0] == "ltx-video" and set(modes[1:]) == {"keyframes"}, modes
    assert len(calls) == 2  # dopo il primo errore LTX non si riprova a ogni inquadratura
    video_job = next(j for j in jobs if j["queue"] == "video-gpu")
    assert "LTX-Video non disponibile" in (video_job["result_json"] or "")
