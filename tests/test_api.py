"""API: errori leggibili (D10), progetti inesistenti, route principali, sistema."""


def test_health_and_info(client):
    h = client.get("/api/health").json()
    assert h["database"]["integrity"] == "ok"
    assert {"ollama", "comfyui", "ffmpeg", "godot", "piper", "demucs"} <= set(h)
    assert client.get("/api/system/info").json()["version"]


def test_unknown_project_is_404_everywhere(client):
    for method, url in [
        ("get", "/api/projects/nope"),
        ("post", "/api/projects/nope/plan"),
        ("post", "/api/projects/nope/backup"),
        ("post", "/api/projects/nope/pipeline/start"),
        ("get", "/api/projects/nope/assets"),
        ("post", "/api/projects/nope/quality"),
        ("get", "/api/projects/nope/music/tracks"),
    ]:
        r = getattr(client, method)(url)
        assert r.status_code == 404, url
        assert r.json()["message"] == "Progetto non trovato"


def test_validation_message_in_italian(client):
    r = client.post("/api/projects", json={"kind": "podcast", "title": "x", "concept": "y"})
    assert r.status_code == 422 and r.json()["message"].startswith("Dati non validi")


def test_ollama_down_is_503_with_hint(client):
    p = client.post("/api/projects", json={"kind": "book", "title": "T", "concept": "C"}).json()
    r = client.post(f"/api/projects/{p['id']}/plan")
    assert r.status_code == 503
    body = r.json()
    assert "Ollama" in body["message"] and body["hint"]


def test_missing_items_are_404(client):
    assert client.get("/api/comic/batches/nope").status_code == 404
    assert client.post("/api/change-sets/nope/apply").status_code == 404
    assert client.get("/api/visual-workflows/nope/validate").status_code == 404
    assert client.get("/api/assets/nope/download").status_code == 404


def test_plan_with_llm_creates_planned_jobs(client, fake_llm):
    p = client.post("/api/projects", json={"kind": "book", "title": "T", "concept": "C"}).json()
    r = client.post(f"/api/projects/{p['id']}/plan")
    assert r.status_code == 200
    jobs = client.get(f"/api/jobs?project_id={p['id']}").json()
    assert jobs and all(j["status"] == "planned" for j in jobs)


def test_system_endpoints(client):
    assert client.get("/api/system/hardware").json()["suggested_profile"] in ("basic", "balanced", "quality")
    comp = client.get("/api/system/components").json()
    assert {p["name"] for p in comp["profiles"]} >= {
        "CORE",
        "BOOK",
        "COMIC",
        "AUDIO",
        "MUSIC",
        "VIDEO",
        "ANIMATION",
        "GAME",
        "COMPLETE",
    }
    assert client.get("/api/system/providers").status_code == 200
    assert len(client.get("/api/system/workflows").json()) >= 3
    b = client.post("/api/system/backups").json()
    assert client.get(f"/api/system/backups/{b['id']}/verify").json()["ok"]


def test_settings_update_and_guard(client):
    r = client.put("/api/system/settings", json={"author": "Autrice Test", "profile": "balanced"})
    assert r.status_code == 200 and r.json()["author"] == "Autrice Test"
    r = client.put("/api/system/settings", json={"paths": {"database": "/tmp/x"}})
    assert r.status_code == 422
    r = client.put("/api/system/settings", json={"paths": {"wrong": "/tmp/x"}})
    assert r.status_code == 422


def test_diagnostics_redacts_secrets(client):
    from backend.app import settings

    (settings.path("logs") / "backend.log").write_text("api_key=SEGRETO123 C:\\Users\\Mario\\file\n", encoding="utf-8")
    d = client.get("/api/system/diagnostics").json()
    text = "\n".join(d["logs"]["backend.log"])
    assert "SEGRETO123" not in text and "Mario" not in text


def test_static_pages_load_common_js(client):
    for page in (
        "index.html",
        "book.html",
        "board.html",
        "batch.html",
        "chat.html",
        "advanced.html",
        "media.html",
        "system.html",
    ):
        r = client.get("/static/" + page)
        assert r.status_code == 200 and "/static/common.js" in r.text, page


def test_delete_project_with_backup(client, project):
    p = project(kind="comic", title="Doppione")
    r = client.post(f"/api/projects/{p['id']}/delete", json={"confirm_title": "Altro"})
    assert r.status_code == 422 or r.status_code == 400
    r = client.post(f"/api/projects/{p['id']}/delete", json={"confirm_title": "Doppione"})
    assert r.status_code == 200, r.text
    b = r.json()["backup"]
    assert client.get(f"/api/projects/{p['id']}").status_code == 404
    from backend.app import core

    assert core.one("SELECT id FROM backup_runs WHERE kind='pre_delete' AND path LIKE ?", ("%" + b,))
