"""Collaudo di tutti gli studi come li usa Stefano: dall'app (API), sul fisso AMD RX 6600 senza CUDA (ComfyUI ROCm),
con il worker vero che alterna i lavori. Motori simulati (Ollama, ComfyUI, Piper); FFmpeg vero."""

import json

import pytest

from conftest import needs_ffmpeg

from backend.app import compat, core, worker

from test_comic_amd_e2e import AMD, _lock, _realistic

# prove end-to-end lunghe (pipeline intere con FFmpeg): nella CI, non nell'autotest dell'installazione
pytestmark = pytest.mark.engine


BRIEF = {
    "book": ("Il faro di Enialys", "Romanzo fantasy per ragazzi: una giovane guardiana scopre che il faro parla", "30 pagine"),
    "comic": ("La Nascita di un Eroe", "Enialys scopre i suoi poteri e affronta l'ombra del villaggio", "4 pagine"),
    "film": ("Prova di cortometraggio Fantasy", "Un drago anziano insegna a volare a una ragazza", "2 minuti"),
    "animation": ("Storia animata", "Una volpe e un gufo cercano la luna caduta nel bosco", "1 minuto"),
    "music": ("Tema di Enialys", "Tema orchestrale epico e malinconico", "2 minuti"),
    "audio": ("Radiodramma", "Due fratelli trovano una radio che parla dal futuro", "5 minuti"),
    "videogame": ("Enialys Quest", "Platform 2D: Enialys raccoglie frammenti di luce", ""),
}

# cosa deve uscire alla fine per ciascuno studio (tipi di consegna)
EXPECT = {
    "book": {"book_pdf", "book_epub", "book_docx"},
    "comic": {"comic_pdf", "comic_cbz"},
    "film": {"video_master", "subtitles_srt", "film_poster", "film_trailer"},
    "animation": {"video_master", "subtitles_srt", "film_poster", "film_trailer"},
    "music": set(),
    "audio": set(),
    "videogame": set(),
}


def _run(limit=3000):
    for turn in range(limit):
        if not worker.step(turn):
            return turn
    raise AssertionError("il worker non finisce")


@needs_ffmpeg
@pytest.mark.parametrize("kind", list(BRIEF))
def test_every_studio_from_the_app_on_amd(kind, client, fake_llm, fake_comfy, fake_piper, fake_chatterbox, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    title, concept, length = BRIEF[kind]
    r = client.post("/api/projects", json={"kind": kind, "title": title, "concept": concept, "style": "fantasy",
                                           "target_length": length})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    r = client.post(f"/api/projects/{pid}/pipeline/start")
    assert r.status_code == 200, r.text
    _run()
    jobs = core.rows("SELECT queue,status,error,result_json FROM jobs WHERE project_id=? AND status!='canceled'", (pid,))
    assert {j["status"] for j in jobs} == {"completed"}, "\n".join(f"{j['queue']} {j['status']} {j['error']}" for j in jobs)
    st = client.get(f"/api/projects/{pid}/pipeline").json()
    assert st["runs"][0]["status"] == "completed"
    types = {d["type"] for d in st["deliverables"]}
    assert types, "nessuna consegna"
    assert EXPECT[kind] <= types, types
    for d in core.rows("SELECT path FROM deliverables WHERE project_id=?", (pid,)):
        f = core.resolve(d["path"])
        assert f.exists() and f.stat().st_size > 0, d["path"]
    paths = [d["path"] for d in st["deliverables"]]
    assert len(paths) == len(set(paths)), "lo stesso file compare piu volte tra le consegne"
    if kind == "music":  # "2 minuti" -> brani da 120 s (prima sempre 60 s)
        from backend.app import providers

        mp3 = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='music_mp3'", (pid,))
        dur = float(providers.ffmpeg().probe(core.resolve(mp3["path"]))["format"]["duration"])
        assert abs(dur - 120) < 2, dur
    if kind in ("film", "animation", "audio"):  # personaggi creati in automatico (Animation Studio, casting voci)
        assert core.one("SELECT COUNT(*) n FROM story_characters WHERE project_id=?", (pid,))["n"] >= 2
    if kind in ("film", "animation"):
        assert st["runs"][0]["progress"] == 1
        # il master si apre con il Lettore multimediale di Windows (15 dic: yuv444p / High 4:4:4 -> 0x80004005)
        from backend.app import providers, video_qc

        master = core.resolve(core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master'", (pid,))["path"])
        v = next(x for x in providers.ffmpeg().probe(master)["streams"] if x["codec_type"] == "video")
        assert (v["codec_name"], v["pix_fmt"], v["profile"]) == ("h264", "yuv420p", "High"), v
        a = video_qc.analyze(master)
        assert sum(b["duration"] for b in a["black"]) < 0.2 * a["duration_s"], a["black"]  # immagini vere, non nero
        assert video_qc.check(a, "hd720")["status"] != "failed", video_qc.check(a, "hd720")
        tr = core.resolve(core.one("SELECT path FROM deliverables WHERE project_id=? AND type='film_trailer'", (pid,))["path"])
        ti = providers.ffmpeg().probe(tr)
        tv = next(x for x in ti["streams"] if x["codec_type"] == "video")
        assert tv["pix_fmt"] == "yuv420p" and 20 <= float(ti["format"]["duration"]) <= 40, ti["format"]
        assert any(x["codec_type"] == "audio" for x in ti["streams"])  # sulla colonna sonora
        # tutte le clip delle inquadrature sono riproducibili anche da sole
        for s in core.rows("SELECT a.path FROM video_shots s JOIN assets a ON a.id=s.asset_id WHERE s.project_id=?", (pid,)):
            cv = next(x for x in providers.ffmpeg().probe(core.resolve(s["path"]))["streams"] if x["codec_type"] == "video")
            assert cv["pix_fmt"] == "yuv420p", cv
        # il Film Studio mostra la sceneggiatura fatta dalla pipeline
        assert core.one("SELECT COUNT(*) n FROM screenplay_scenes WHERE project_id=?", (pid,))["n"] > 0
    print(f"\nCOLLAUDO {kind}: {sorted(types)}")


@needs_ffmpeg
def test_old_unplayable_master_is_redone(client, fake_llm, fake_comfy, fake_piper, monkeypatch):
    """Il master fatto dalla 1.37.1 (yuv444p) non si apriva in Windows: all'avvio il worker lo rifa."""
    import subprocess

    from backend.app import exporters, providers

    monkeypatch.setattr(compat, "machine", lambda force=False: AMD)
    _lock("rocm")
    _realistic(fake_comfy, monkeypatch)
    pid = client.post("/api/projects", json={"kind": "film", "title": "Corto", "concept": "Un drago insegna a volare",
                                             "style": "fantasy", "target_length": "1 minuto"}).json()["id"]
    client.post(f"/api/projects/{pid}/pipeline/start")
    _run()
    d = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master'", (pid,))
    f = core.resolve(d["path"])
    old = f.with_name("old.mp4")
    subprocess.run([providers.ffmpeg().exe(), "-y", "-loglevel", "error", "-i", str(f), "-map", "0", "-c:a", "copy",
                    "-c:s", "copy", "-c:v", "libx264", "-pix_fmt", "yuv444p", str(old)], check=True)
    old.replace(f)
    assert not exporters.playable(f)
    assert exporters.redo_unplayable_masters() == [pid]
    assert exporters.redo_unplayable_masters() == []  # gia in coda
    _run()
    new = core.one("SELECT path FROM deliverables WHERE project_id=? AND type='video_master' ORDER BY created_at DESC LIMIT 1", (pid,))
    assert exporters.playable(core.resolve(new["path"]))
    assert {j["status"] for j in core.rows("SELECT status FROM jobs WHERE project_id=?", (pid,))} == {"completed"}
