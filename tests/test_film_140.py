"""1.40.0: titoli di testa e coda, musica che si abbassa sotto la voce, motore video che impara dal PC,
RIFAI inquadratura con lo stesso motore della pipeline (profilo del fisso AMD, motori simulati, FFmpeg vero)."""

import pytest
import json

from conftest import needs_ffmpeg

from backend.app import compat, core, ltx_video, providers, settings, soundtrack, video_gen

from test_comic_amd_e2e import AMD, _lock, _realistic
from test_master_integrity import _film, _modes


# prove end-to-end lunghe (pipeline intere con FFmpeg): nella CI, non nell'autotest dell'installazione
pytestmark = pytest.mark.engine


def _amd(fake_comfy, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)


def test_ltx_learns_from_this_pc(monkeypatch):
    monkeypatch.setattr(ltx_video, "workflow", lambda pid=None: {"nodes": {}})
    monkeypatch.setattr(ltx_video, "_on_cpu", lambda: False)
    ltx_video.reset_learning()
    assert ltx_video.available()
    ltx_video.record_failure("HIP error")
    assert ltx_video.available()  # un errore solo non basta
    ltx_video.record_failure("HIP error")
    assert "due volte" in ltx_video.unavailable_reason()
    ltx_video.record_speed(60)  # una riuscita azzera gli errori
    assert ltx_video.available()
    for _ in range(12):
        ltx_video.record_speed(ltx_video.SLOW_LIMIT_S * 2)
    assert "troppo lento" in ltx_video.unavailable_reason()
    # con una nuova versione si riprova da capo
    st = json.loads(ltx_video._state_file().read_text())
    st["version"] = "0.0.1"
    ltx_video._state_file().write_text(json.dumps(st))
    assert ltx_video.available()
    monkeypatch.setattr(ltx_video, "_on_cpu", lambda: True)
    assert ltx_video.available()  # 1.45: anche sulla CPU, finche non supera i 40 minuti per inquadratura
    monkeypatch.setattr(ltx_video, "_mode", lambda: "gpu")
    assert "CPU" in ltx_video.unavailable_reason()
    monkeypatch.setattr(ltx_video, "_mode", lambda: "always")
    assert ltx_video.available()
    monkeypatch.setattr(ltx_video, "_mode", lambda: "off")
    assert "spento" in ltx_video.unavailable_reason()


def test_video_engine_endpoint(client, fake_comfy, monkeypatch):
    _amd(fake_comfy, monkeypatch)
    r = client.get("/api/system/video-engine").json()
    assert r["engine"] == "ltx-video" and r["reason"] is None, r
    ltx_video.record_failure("x")
    ltx_video.record_failure("x")
    r = client.get("/api/system/video-engine").json()
    assert r["engine"] == "keyframes" and "due volte" in r["reason"]
    r = client.post("/api/system/video-engine/retry-ltx").json()
    assert r["engine"] == "ltx-video"


@needs_ffmpeg
def test_film_has_titles_ducking_and_remake(client, fake_llm, fake_comfy, fake_piper, monkeypatch):
    _amd(fake_comfy, monkeypatch)
    commands = []
    real = providers.FFmpegProvider.ffmpeg

    def spy(self, args, *a, **k):
        commands.append(" ".join(map(str, args)))
        return real(self, args, *a, **k)

    monkeypatch.setattr(providers.FFmpegProvider, "ffmpeg", spy)
    pid, jobs = _film(client, "La torre di vetro")
    shots = video_gen.shots(pid)
    # titoli di testa e di coda nel montaggio, prima e dopo le inquadrature
    clips = core.rows("SELECT c.asset_id,a.metadata_json,a.path FROM media_clips c JOIN assets a ON a.id=c.asset_id "
                      "JOIN media_timelines t ON t.id=c.timeline_id WHERE t.project_id=? AND c.track='video' "
                      "ORDER BY c.ordinal", (pid,))
    assert len(clips) == len(shots) + 2
    assert "titolo_di_testa" in clips[0]["path"] and "titoli_di_coda" in clips[-1]["path"]
    # la voce parte dopo il titolo
    first_voice = core.one("SELECT MIN(start_seconds) s FROM media_clips c JOIN media_timelines t ON t.id=c.timeline_id "
                           "WHERE t.project_id=? AND c.track='voice'", (pid,))["s"]
    assert first_voice >= soundtrack.TITLE_S - soundtrack.TRANSITION_S - 0.01
    # la musica si abbassa da sola sotto la voce
    assert any("sidechaincompress" in c for c in commands), "ducking mancante"
    d = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master' ORDER BY created_at DESC "
                 "LIMIT 1", (pid,))
    info = providers.ffmpeg().probe(core.resolve(d["path"]))
    assert float(info["format"]["duration"]) >= soundtrack.estimated_length(pid) - 1.5
    # pagina del film: motore di ogni ripresa
    api = client.get(f"/api/projects/{pid}/video/shots").json()
    assert {s["engine"] for s in api} == {"ltx-video"}
    # RIFAI: stesso motore della pipeline (LTX su AMD), non Wan
    n_ltx = sum(any(n.get("class_type") == "LTXVImgToVideo" for n in g.values()) for g in fake_comfy.graphs)
    r = client.post(f"/api/projects/{pid}/video/shots/{api[0]['id']}/generate")
    assert r.status_code == 200, r.text
    assert r.json()["engine"] == "ltx-video"
    assert sum(any(n.get("class_type") == "LTXVImgToVideo" for n in g.values()) for g in fake_comfy.graphs) > n_ltx
    # titoli spenti in Impostazioni: il film esce senza
    settings.save({"video": {"titles": "off"}})
    assert not soundtrack.titles_on()
    assert soundtrack.estimated_length(pid) < sum(soundtrack.shot_duration(x) for x in video_gen.shots(pid)) + 1


def test_video_settings_are_checked(client):
    assert client.put("/api/system/settings", json={"video": {"ltx": "turbo"}}).status_code >= 400
    assert client.put("/api/system/settings", json={"video": {"titles": "off", "ltx": "always"}}).status_code == 200
    assert settings.get("video", "titles") == "off" and ltx_video._mode() == "always"
    assert not soundtrack.titles_on()
