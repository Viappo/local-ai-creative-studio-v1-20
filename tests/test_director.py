"""Regia unica: richiesta in italiano -> piano sugli studi -> anteprima -> conferma -> applicazione -> annullamento."""

import json

import pytest

from backend.app import ai, book, core, director, media, music, screenplay, video_gen, worker
from backend.app.errors import InvalidInput, ProviderUnavailable
from conftest import needs_ffmpeg


def _shot(pid, scene_id, prompt):
    s = video_gen.add_shot(pid, {"prompt": prompt, "duration_s": 3, "fps": 16, "frames": 49})
    core.exec("UPDATE video_shots SET screenplay_id=? WHERE id=?", (scene_id, s["id"]))
    return s


@pytest.fixture
def film(project, fake_llm, fake_comfy):
    p = project(kind="film", title="Il faro")
    pid = p["id"]
    faro = screenplay.save(
        pid,
        {"int_ext": "INT.", "location": "Faro", "time_of_day": "NOTTE", "synopsis": "Ada sale la scala a chiocciola."},
    )
    sco = screenplay.save(
        pid, {"int_ext": "EST.", "location": "Scogliera", "time_of_day": "ALBA", "synopsis": "Il mare e calmo."}
    )
    _shot(pid, faro["id"], "lighthouse interior, spiral staircase, night")
    _shot(pid, sco["id"], "cliff at dawn, calm sea")
    assert video_gen.generate_all(pid)["generated"] == 2
    assert video_gen.to_timeline(pid)["added"] == 2
    tr = music.create(
        pid,
        {"prompt": "piano theme", "style": "warm piano, hopeful", "instrumental": True, "duration": 20, "variants": 1},
    )[0]
    media.add_clip(pid, tr["asset_id"], "music", 6)
    return {"pid": pid, "faro": faro, "scogliera": sco, "track": tr}


def _run_queue():
    while worker.once():
        pass


def _video_assets(pid):
    return [c["asset_id"] for c in media.clips(pid) if c["track"] == "video"]


@needs_ffmpeg
def test_plan_preview_apply_and_undo(film, client):
    pid = film["pid"]
    shots_before = video_gen.shots(pid)
    clips_before = _video_assets(pid)
    pl = director.plan(pid, "Nel film allunga la scena del faro e fai la musica più triste")
    assert pl["status"] == "proposed" and pl["planner"] == "llm"
    tools = [a["tool"] for a in pl["actions"]]
    assert tools == ["film_scene_extend", "music_restyle", "film_render_preview"]
    ext, mus, prev = pl["actions"]
    assert ext["target"] == "S1" and ext["target_id"] == film["faro"]["id"] and ext["seconds"] == 4
    assert mus["target_id"] == film["track"]["id"] and prev.get("auto")
    assert "+4 s" in ext["description"] and pl["gpu_minutes"] > 0
    # nulla e cambiato prima della conferma
    assert video_gen.shots(pid) == shots_before
    ov = director.overview(pid)
    assert [m["role"] for m in ov["messages"]] == ["user", "assistant"] and ov["plans"][0]["id"] == pl["id"]

    q = director.apply(pid, pl["id"])
    assert q["status"] == "queued" and q["job_id"]
    with pytest.raises(InvalidInput):
        director.apply(pid, pl["id"])
    _run_queue()
    done = director.get_plan(pid, pl["id"])
    assert done["status"] == "applied", [a.get("result") for a in done["actions"]]
    assert all(a["status"] == "done" for a in done["actions"])
    faro_shot = video_gen.shots(pid)[0]
    assert faro_shot["duration_s"] == 7 and faro_shot["status"] == "generated"
    # rigenerata con la nuova durata (il simulatore restituisce sempre lo stesso file: l'asset puo coincidere)
    assert faro_shot["frames"] > shots_before[0]["frames"] and faro_shot["updated_at"] > shots_before[0]["updated_at"]
    vids = _video_assets(pid)
    assert len(vids) == 2 and vids[0] == faro_shot["asset_id"] and vids[1] == clips_before[1]
    clip = next(c for c in media.clips(pid) if c["asset_id"] == faro_shot["asset_id"])
    assert clip["duration_seconds"] == pytest.approx(faro_shot["frames"] / faro_shot["fps"], abs=0.01)
    music_asset = next(c["asset_id"] for c in media.clips(pid) if c["track"] == "music")
    new_track = music.track(pid, core.one("SELECT id FROM music_tracks WHERE asset_id=?", (music_asset,))["id"])
    assert new_track["id"] != film["track"]["id"] and "sad" in new_track["style"] and new_track["favorite"]
    assert new_track["duration"] == 20 and new_track["instrumental"]
    assert core.one("SELECT id FROM deliverables WHERE project_id=? AND type='video_preview'", (pid,))
    job = core.one("SELECT * FROM jobs WHERE id=?", (q["job_id"],))
    assert job["status"] == "completed" and json.loads(job["result_json"])["done"] == 3

    r = director.undo(pid, pl["id"])
    assert r["status"] == "undone" and not r["problems"]
    assert [a["status"] for a in r["actions"]][:2] == ["undone", "undone"]
    after = video_gen.shots(pid)
    assert [(s["duration_s"], s["asset_id"], s["status"]) for s in after] == [
        (s["duration_s"], s["asset_id"], s["status"]) for s in shots_before
    ]
    assert _video_assets(pid) == clips_before
    assert [c for c in media.clips(pid) if c["track"] == "video"][0]["duration_seconds"] == pytest.approx(
        shots_before[0]["frames"] / 16, abs=0.01
    )
    assert next(c["asset_id"] for c in media.clips(pid) if c["track"] == "music") == film["track"]["asset_id"]
    with pytest.raises(InvalidInput):
        director.undo(pid, pl["id"])
    msgs = [m["content"] for m in director.overview(pid)["messages"]]
    assert any(m.startswith("Fatto") for m in msgs) and any(m.startswith("Annullato") for m in msgs)


@needs_ffmpeg
def test_long_extension_adds_continuation_shot_rule_planner(film, monkeypatch):
    pid = film["pid"]

    def down(*a, **k):
        raise ProviderUnavailable("Ollama non raggiungibile")

    monkeypatch.setattr(ai, "structured", down)
    pl = director.plan(pid, "allunga la scena del faro di 12 secondi")
    assert pl["planner"] == "regole" and pl["notes"]
    assert [a["tool"] for a in pl["actions"]] == ["film_scene_extend", "film_render_preview"]
    assert pl["actions"][0]["seconds"] == 12
    before = _video_assets(pid)
    director.apply(pid, pl["id"], skip=[1])  # l'anteprima si puo escludere
    _run_queue()
    done = director.get_plan(pid, pl["id"])
    assert done["status"] == "applied" and done["actions"][1]["status"] == "skipped"
    sh = video_gen.shots(pid)
    assert len(sh) == 3 and [s["duration_s"] for s in sh[:2]] == [10, 5]
    assert sh[1]["screenplay_id"] == film["faro"]["id"] and "continuation" in sh[1]["prompt"]
    assert sh[2]["screenplay_id"] == film["scogliera"]["id"]
    vids = _video_assets(pid)
    assert vids == [sh[0]["asset_id"], sh[1]["asset_id"], before[1]]
    director.undo(pid, pl["id"])
    sh = video_gen.shots(pid)
    assert len(sh) == 2 and sh[0]["duration_s"] == 3 and [s["ordinal"] for s in sh] == [1, 2]
    assert _video_assets(pid) == before


def test_invalid_actions_and_questions(film):
    pid = film["pid"]
    pl = director.plan(pid, "inventa qualcosa")
    assert pl["status"] == "question" and not pl["actions"]
    assert any("I99" in n for n in pl["notes"]) and any("delete_everything" in n for n in pl["notes"])
    with pytest.raises(InvalidInput):
        director.apply(pid, pl["id"])
    q = director.plan(pid, "cambia quella cosa")
    assert q["status"] == "question" and q["summary"] == "Quale scena intendi?"
    p2 = director.plan(pid, "fai la musica piu triste")
    assert director.discard(pid, p2["id"])["status"] == "discarded"
    with pytest.raises(InvalidInput):
        director.apply(pid, p2["id"], skip=[0, 1])
    with pytest.raises(InvalidInput):
        director.plan(pid, "   ")


def test_context_refs_cover_all_studios(film):
    ctx, refs = director.context(film["pid"])
    assert "S1 INT. FARO - NOTTE" in ctx and "[nel montaggio]" in ctx and "M1" in refs
    assert refs["S1"]["id"] == film["faro"]["id"] and refs["I2"]["type"] == "shot"
    assert all(t in director.HANDLERS for t in director.TOOLS)


def test_rule_planner_moods():
    refs = {"M1": {"type": "track", "id": "t", "label": "Brano tema", "on_timeline": True}}
    r = director.rule_plan("rendi la musica più cupa", refs)
    assert r["actions"][0]["tool"] == "music_restyle" and "dark" in r["actions"][0]["text"]
    r = director.rule_plan("musica allegra", refs)
    assert "happy" in r["actions"][0]["text"]
    r = director.rule_plan("scrivi un sonetto", refs)
    assert not r["actions"] and "Ollama" in r["clarification"]
    r = director.rule_plan("aggiorna tutto", refs)
    assert r["actions"][0]["tool"] == "regenerate_stale"


def test_book_and_character_changes_with_undo(project, fake_llm):
    p = project(target_length="")
    pid = p["id"]
    book.architect(pid, chapters_count=3, parts_count=1)
    c1 = book.chapters(pid)[0]["id"]
    book.save_text(pid, c1, "La luce tremava lenta.\n\nAda conta i lampi.\n\nIl mare respira.", source="manual")
    ada = core.one("SELECT * FROM story_characters WHERE project_id=? AND name='Ada'", (pid,))
    assert ada
    pl = director.plan(pid, "Riscrivi il capitolo uno piu cupo e cambia la descrizione di Ada")
    assert [a["tool"] for a in pl["actions"]] == ["book_revise_chapter", "character_update"]
    assert pl["actions"][1]["target_id"] == ada["id"]
    director.apply(pid, pl["id"])
    director.execute(pid, pl["id"])  # anche senza worker: stesso codice del job
    done = director.get_plan(pid, pl["id"])
    assert done["status"] == "applied", [a.get("result") for a in done["actions"]]
    ch = book.chapter(pid, c1)
    assert "vibrava" in ch["text"] and ch["versions"][0]["source"] == "director"
    assert core.one("SELECT description FROM story_characters WHERE id=?", (ada["id"],))["description"] == (
        "Ada, capelli rossi"
    )
    director.undo(pid, pl["id"])
    assert book.chapter(pid, c1)["text"].startswith("La luce tremava")
    assert core.one("SELECT description FROM story_characters WHERE id=?", (ada["id"],))["description"] == (
        ada["description"]
    )


def test_api_and_page(film, client):
    pid = film["pid"]
    r = client.post(f"/api/projects/{pid}/director/plan", json={"text": "allunga la scena del faro"})
    assert r.status_code == 200, r.text
    pl = r.json()
    assert client.get(f"/api/projects/{pid}/director").json()["plans"][0]["id"] == pl["id"]
    assert client.get(f"/api/projects/{pid}/director/plans/{pl['id']}").json()["status"] == "proposed"
    r = client.post(f"/api/projects/{pid}/director/plans/{pl['id']}/apply", json={"skip": []})
    assert r.json()["status"] == "queued"
    r = client.post(f"/api/projects/{pid}/director/plans/{pl['id']}/apply", json={})
    assert r.status_code == 422 and "queued" in r.text
    assert client.post(f"/api/projects/{pid}/director/plans/nope/discard").status_code == 404
    assert client.post(f"/api/projects/{pid}/director/plan", json={"text": ""}).status_code == 422
    assert client.get("/api/projects/nope/director").status_code == 404
    page = client.get("/static/regia.html")
    assert page.status_code == 200 and "Regia" in page.text
    assert "regia" in client.get("/static/common.js").text


def test_music_only_project_without_timeline(project, fake_llm, fake_comfy):
    p = project(kind="music")
    tr = music.create(p["id"], {"style": "pop, bright", "instrumental": True, "duration": 15, "variants": 1})[0]
    pl = director.plan(p["id"], "fai la musica piu triste")
    assert [a["tool"] for a in pl["actions"]] == ["music_restyle"]  # niente montaggio: niente anteprima video
    director.apply(p["id"], pl["id"])
    director.execute(p["id"], pl["id"])
    d = director.get_plan(p["id"], pl["id"])
    assert d["status"] == "applied" and "in libreria" in d["actions"][0]["result"]
    assert len(music.tracks(p["id"])) == 2  # il brano originale resta
    director.undo(p["id"], pl["id"])
    assert not music.track(p["id"], d["actions"][0]["undo"]["new_track"])["favorite"]
    assert tr["id"] == d["actions"][0]["target_id"]
