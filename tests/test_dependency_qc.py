"""P8 Dependency Engine e QC cross-media: invalidazione per aspetto con motivi e anteprima d'impatto, rigenerazione
solo di cio che e da aggiornare, export legati alle fonti, voce e pronunce, copertine, QC video (fps, durata, clip
mancanti), QC dei giochi, controlli cross-media, storico e rapporto QC, API."""

import json
import subprocess

import pytest
from pypdf import PdfReader

from backend.app import (
    book,
    board_editor,
    comics,
    core,
    cover,
    dependencies,
    exporters,
    game_qa,
    media,
    providers,
    quality,
    screenplay,
    storyboard,
    story,
    video_gen,
    video_qc,
    visual_comics,
    voice,
)
from conftest import FFMPEG, needs_ffmpeg


def _scene(pid, title, text, ordinal=1, typ="scene"):
    nid = core.uid()
    core.exec(
        "INSERT INTO narrative_nodes(id,project_id,parent_id,type,title,ordinal,status,content_json,created_at,"
        "updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (nid, pid, None, typ, title, ordinal, "draft", json.dumps({"text": text}), core.now(), core.now()),
    )
    return nid


def _comic_with_two_panels(pid):
    ada = story.upsert_character(pid, {"name": "Ada", "description": "capelli rossi"})
    story.upsert_character(pid, {"name": "Bruno", "description": "barba"})
    comics.plan(pid, 1, 2)
    p1, p2 = comics.pages(pid)[0]["panels"]
    board_editor.save_panel(pid, p1["id"], {"prompt": "Ada on the stairs"})
    board_editor.save_panel(pid, p2["id"], {"prompt": "Bruno at the door"})
    visual_comics.generate_panel(pid, p1["id"])
    visual_comics.generate_panel(pid, p2["id"])
    return ada, p1, p2


def _status(pid, pnl):
    return core.one("SELECT status FROM comic_panels WHERE id=?", (pnl,))["status"]


# ------------------------------------------------------------------ invalidazione per aspetto
def test_aspect_targeted_invalidation_preview_and_reasons(project, fake_comfy, client):
    p = project(kind="comic")
    pid = p["id"]
    ada, p1, p2 = _comic_with_two_panels(pid)
    chap = _scene(pid, "Capitolo 1", "Ada sale le scale.", typ="chapter")
    dependencies.link(pid, "character", ada["id"], "narrative_node", chap, "review", "text")
    # anteprima: un cambio di carattere tocca il testo, non la vignetta; nessuna scrittura
    imp = client.post(
        f"/api/projects/{pid}/characters/impact",
        json={"name": "Ada", "description": "capelli rossi", "personality": {"tono": "ironica"}},
    ).json()
    assert [i["id"] for i in imp["items"]] == [chap] and imp["by_type"][0]["type"] == "narrative_node"
    assert (
        _status(pid, p1["id"]) == "generated"
        and core.one("SELECT status FROM narrative_nodes WHERE id=?", (chap,))["status"] == "draft"
    )
    r = client.post(
        f"/api/projects/{pid}/characters",
        json={"name": "Ada", "description": "capelli rossi", "personality": {"tono": "ironica"}},
    ).json()
    assert [x["id"] for x in r["invalidated"]] == [chap]
    assert _status(pid, p1["id"]) == "generated" and _status(pid, p2["id"]) == "generated"
    # un cambio d'aspetto tocca la vignetta di Ada e non il capitolo ne la vignetta di Bruno
    dependencies.resolve(pid, "narrative_node", chap)
    assert core.one("SELECT status FROM narrative_nodes WHERE id=?", (chap,))["status"] == "draft"
    r = client.post(
        f"/api/projects/{pid}/characters",
        json={
            "name": "Ada",
            "description": "capelli rossi",
            "personality": {"tono": "ironica"},
            "visual_identity": {"prompt": "short blond hair"},
        },
    ).json()
    assert [x["id"] for x in r["invalidated"]] == [p1["id"]]
    assert _status(pid, p1["id"]) == "stale" and _status(pid, p2["id"]) == "generated"
    st = {i["id"]: i for i in dependencies.stale_items(pid)}
    assert set(st) == {p1["id"]} and "visual_identity" in st[p1["id"]]["reasons"][0]["reason"]
    assert st[p1["id"]]["label"] == "Tavola 1, vignetta 1" and st[p1["id"]]["regenerable"]
    ev = dependencies.events(pid)
    assert ev[0]["aspects"] == ["visual"] and ev[0]["summary"] == {"comic_panel": 1}
    # descrizione = aspetto visivo e testuale insieme
    dependencies.link(pid, "character", ada["id"], "narrative_node", chap, "review", "text")
    out = dependencies.character_changed(
        pid,
        core.one("SELECT * FROM story_characters WHERE id=?", (ada["id"],)),
        {**core.one("SELECT * FROM story_characters WHERE id=?", (ada["id"],)), "description": "altro"},
    )
    assert {x["type"] for x in out} == {"narrative_node", "comic_panel"}
    assert dependencies.preview(pid, "character", [ada["id"]], ["audio"])["items"] == []


def test_regenerate_only_stale_and_deliverables(project, fake_comfy):
    p = project(kind="comic")
    pid = p["id"]
    ada, p1, p2 = _comic_with_two_panels(pid)
    before = {x["id"]: x["asset_id"] for x in comics.pages(pid)[0]["panels"]}
    f = exporters._out(pid) / "fumetto.pdf"
    f.write_bytes(b"%PDF-1.4")
    d = exporters.register(pid, "comic_pdf", "Fumetto PDF", f)
    assert {g["source_id"] for g in dependencies.graph(pid) if g["target_id"] == d["id"]} == {p1["id"], p2["id"]}
    dependencies.invalidate(pid, "character", [ada["id"]], ["visual"], "test")
    # la vignetta e da aggiornare, e con lei l'export che la contiene (da rivedere, non rigenerabile)
    st = {i["type"]: i for i in dependencies.stale_items(pid)}
    assert set(st) == {"comic_panel", "deliverable"} and not st["deliverable"]["regenerable"]
    n_graphs = len(fake_comfy.graphs)
    r = dependencies.regenerate(pid)
    assert [x["id"] for x in r["regenerated"]] == [p1["id"]] and not r["errors"] and r["remaining"] == 0
    assert len(fake_comfy.graphs) == n_graphs + 1  # una sola generazione: Bruno non e stato toccato
    after = {x["id"]: x["asset_id"] for x in comics.pages(pid)[0]["panels"]}
    assert after[p2["id"]] == before[p2["id"]] and _status(pid, p1["id"]) == "generated"
    # l'export resta da rivedere finche non si conferma (o si riesporta)
    left = dependencies.stale_items(pid)
    assert [i["type"] for i in left] == ["deliverable"]
    assert dependencies.resolve(pid, "deliverable", d["id"])["status"] == "ready"
    assert dependencies.stale_items(pid) == []
    with pytest.raises(Exception):
        dependencies.resolve(pid, "deliverable", d["id"])


def test_storyboard_marks_and_screenplay_chain(project, fake_comfy, fake_llm):
    p = project(kind="film")
    pid = p["id"]
    story.upsert_character(pid, {"name": "Ada", "description": "capelli rossi"})
    node = _scene(pid, "Il faro", "Ada sale la scala.")
    sid = screenplay.save(
        pid,
        {
            "int_ext": "INT.",
            "location": "Faro",
            "time_of_day": "NOTTE",
            "node_id": node,
            "elements": [{"type": "action", "text": "Ada sale."}],
        },
    )["id"]
    shot = video_gen.add_shot(pid, {"prompt": "Ada climbs the stairs"})
    storyboard.generate_frame(pid, shot["id"])
    ada = core.one("SELECT id FROM story_characters WHERE name='Ada'")["id"]
    dependencies.invalidate(pid, "character", [ada], ["visual"], "nuovo costume")
    it = next(i for i in dependencies.stale_items(pid) if i["type"] == "storyboard_frame")
    assert it["reasons"][0]["reason"] == "nuovo costume" and dependencies.is_stale(pid, "storyboard_frame", shot["id"])
    r = dependencies.regenerate(pid, types=["storyboard_frame"])
    assert r["regenerated"][0]["type"] == "storyboard_frame" and not dependencies.is_stale(
        pid, "storyboard_frame", shot["id"]
    )
    # testo -> sceneggiatura -> PDF: la modifica di un nodo arriva fino all'export della sceneggiatura
    d = screenplay.export_pdf(pid)
    inv = dependencies.invalidate(pid, "narrative_node", [node])
    assert {(i["type"], i["id"]) for i in inv} >= {("screenplay_scene", sid), ("deliverable", d["id"])}
    assert core.one("SELECT status FROM deliverables WHERE id=?", (d["id"],))["status"] == "stale"


def test_voice_and_pronunciation_invalidate_only_affected_takes(project, fake_piper):
    p = project(kind="audio")
    pid = p["id"]
    v = voice.save_voice(pid, {"name": "Narratore"})
    t1 = voice.synthesize(pid, v["id"], "Il porto di Camogli all'alba.")
    t2 = voice.synthesize(pid, v["id"], "La barca rientra.")
    voice.set_pronunciation(pid, "Camogli", "Camòlli")
    st = {i["id"] for i in dependencies.stale_items(pid)}
    assert st == {t1["id"]}
    reason = dependencies.stale_items(pid)[0]["reasons"][0]["reason"]
    assert "Camogli" in reason
    voice.set_pronunciation(pid, "Camogli", "Camòlli")  # stessa pronuncia: nulla cambia
    assert len(dependencies.events(pid)) == 1
    voice.save_voice(pid, {"name": "Narratore", "notes": "solo note"})
    assert {i["id"] for i in dependencies.stale_items(pid)} == {t1["id"]}  # le note non cambiano il suono
    voice.save_voice(pid, {"name": "Narratore", "length_scale": 1.2})
    assert {i["id"] for i in dependencies.stale_items(pid)} == {t1["id"], t2["id"]}
    r = dependencies.regenerate(pid, types=["voice_take"])
    assert len(r["regenerated"]) == 2 and dependencies.stale_items(pid) == []
    assert core.one("SELECT status FROM voice_takes WHERE id=?", (t1["id"],))["status"] == "superseded"


def test_cover_depends_on_author_and_subtitle(project):
    p = project(kind="book")
    pid = p["id"]
    book.meta(pid)
    cover.ebook_cover(pid)
    book.save_meta(pid, {"genre": "noir"})  # non stampato in copertina
    assert dependencies.stale_items(pid) == []
    book.save_meta(pid, {"author": "Stefano Viappiani"})
    st = dependencies.stale_items(pid)
    assert [i["type"] for i in st] == ["cover"] and "author" in st[0]["reasons"][0]["reason"]


# ------------------------------------------------------------------ QC video
@needs_ffmpeg
def test_video_qc_fps_duration_and_missing_clips(project, tmp_path):
    p = project(kind="film")
    f = tmp_path / "c.mp4"
    subprocess.run(
        [
            FFMPEG,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=1280x720:rate=25:duration=2",
            "-pix_fmt",
            "yuv420p",
            str(f),
        ],
        check=True,
    )
    a = video_qc.analyze(f)
    c = video_qc.check(a, "hd720", {"fps": 24, "duration_s": 3.0})
    assert any("Fotogrammi al secondo 25" in x for x in c["problems"]) and any("Durata" in x for x in c["problems"])
    ok = video_qc.check(a, "hd720", {"fps": 25, "duration_s": 2.0})
    assert not any("Fotogrammi" in x or "Durata" in x for x in ok["problems"] + ok["warnings"])
    from backend.app import assets

    asset = assets.ingest(p["id"], "c.mp4", f.read_bytes(), "video/mp4")
    media.add_clip(p["id"], asset["id"], "video", 2)
    assert quality.video_media_checks(p["id"])[0][1] == "passed"
    core.resolve(asset["path"]).unlink()
    chk = quality.video_media_checks(p["id"])[0]
    assert chk[1] == "failed" and chk[2]["value"] == 1


# ------------------------------------------------------------------ QC giochi
def test_game_qa_static_and_runtime(project, monkeypatch):
    p = project(kind="videogame")
    pid = p["id"]
    _scene(pid, "Inizio", "Benvenuta al faro.", 1)
    _scene(pid, "Fine", "La luce si accende.", 2)
    g = providers.godot()
    monkeypatch.setattr(g, "exe", lambda: None)
    exporters.game(pid)
    root = exporters._out(pid) / "godot_project"
    r = game_qa.run(pid, root)
    st = {c[0]: c[1] for c in r["checks"]}
    assert st == {
        "game_missing_resources": "passed",
        "game_scene_load": "passed",
        "game_navigation": "passed",
        "game_save_load": "passed",
        "game_runtime": "warning",
    }
    assert "func save_game" in (root / "main.gd").read_text() and (root / "qa_runner.gd").exists()
    # runtime con Godot (simulato): validazione + script di QA
    calls = []
    monkeypatch.setattr(g, "exe", lambda: "godot")
    monkeypatch.setattr(
        g, "run", lambda job, project_id=None: calls.append(job["capability"]) or {"ok": True, "errors": []}
    )
    r = game_qa.run(pid, root)
    assert calls == ["game.validate", "game.qa"] and dict((c[0], c[1]) for c in r["checks"])["game_runtime"] == "passed"
    monkeypatch.setattr(g, "exe", lambda: None)
    # rotture: risorsa mancante, collegamento a scena inesistente, salvataggio tolto
    data = json.loads((root / "story.json").read_text())
    data["scenes"][0]["background"] = "res://art/manca.png"
    data["scenes"][0]["choices"] = [{"text": "vai", "target": "nessuna"}]
    (root / "story.json").write_text(json.dumps(data))
    (root / "main.gd").write_text((root / "main.gd").read_text().replace("func save_game", "func salva"))
    st = {c[0]: c[1] for c in game_qa.run(pid, root)["checks"]}
    assert (
        st["game_missing_resources"] == "failed"
        and st["game_navigation"] == "failed"
        and st["game_save_load"] == "failed"
    )
    q = quality.run(pid)
    assert {"game_missing_resources", "game_navigation"} <= {c["type"] for c in q["checks"]} and not q["passed"]
    assert next(m for m in q["by_medium"] if m["medium"] == "gioco")["failed"] >= 3


# ------------------------------------------------------------------ cross-media, storico, rapporto
def test_cross_media_checks_history_and_report(project, fake_comfy, client):
    p = project(kind="film")
    pid = p["id"]
    story.upsert_character(pid, {"name": "Ada"})
    screenplay.import_fountain(pid, "INT. FARO - NOTTE\n\nADA\nChi e?\n\nMARCO\nSono io.\n")
    shot = video_gen.add_shot(pid, {"prompt": "Ada at the door", "duration_s": 30})
    storyboard.generate_frame(pid, shot["id"])
    q = quality.run(pid)
    c = {x["type"]: x for x in q["checks"]}
    assert c["cross_characters_screenplay"]["status"] == "warning" and c["cross_characters_screenplay"]["details"][
        "personaggi"
    ] == ["MARCO"]
    assert c["cross_visual_identity"]["details"]["personaggi"] == ["Ada"]
    assert c["cross_duration"]["details"]["value"] > 2 and c["cross_duration"]["medium"] == "cross-media"
    assert c["cross_dependencies"]["status"] == "passed" and c["video_missing_clips"]["status"] == "passed"
    assert c["text_completeness"]["medium"] == "testo" and c["cross_duration"]["label"].startswith("Durata")
    quality.run(pid)
    h = client.get(f"/api/projects/{pid}/quality/history").json()
    assert len(h) == 2 and {m["medium"] for m in h[0]["by_medium"]} >= {"cross-media", "video", "testo"}
    assert client.get(f"/api/projects/{pid}/quality/last").json()["id"] == h[0]["id"]
    d = client.post(f"/api/projects/{pid}/quality/report").json()
    text = "".join(pg.extract_text() for pg in PdfReader(str(core.resolve(d["path"]))).pages)
    assert "Rapporto di controllo qualita" in text and "Cross-media" in text
    assert d["type"] == "qc_report"


def test_dependency_api(project, fake_comfy, client):
    p = project(kind="comic")
    pid = p["id"]
    ada, p1, p2 = _comic_with_two_panels(pid)
    imp = client.post(
        f"/api/projects/{pid}/impact",
        json={"source_type": "character", "source_ids": [ada["id"]], "aspects": ["visual"]},
    ).json()
    assert [i["id"] for i in imp["items"]] == [p1["id"]] and imp["items"][0]["label"].startswith("Tavola")
    assert (
        client.post(
            f"/api/projects/{pid}/impact", json={"source_type": "character", "source_ids": [], "aspects": ["visual"]}
        ).status_code
        == 422
    )
    dependencies.invalidate(pid, "character", [ada["id"]], ["visual"], "test api")
    assert [i["id"] for i in client.get(f"/api/projects/{pid}/stale").json()] == [p1["id"]]
    r = client.post(f"/api/projects/{pid}/regenerate-stale", json={"types": ["comic_panel"]}).json()
    assert len(r["regenerated"]) == 1 and r["remaining"] == 0
    s = client.get(f"/api/projects/{pid}/dependencies/summary").json()
    assert (
        any(
            e["source_type"] == "character" and e["target_type"] == "comic_panel" and e["aspect"] == "visual"
            for e in s["edges"]
        )
        and s["events"][0]["reason"] == "test api"
    )
    assert client.post(f"/api/projects/{pid}/stale/comic_panel/{p1['id']}/resolve").status_code == 404
    assert client.get("/static/qc.html").status_code == 200 and client.get("/static/qc.js").status_code == 200
