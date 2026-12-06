"""P10: sessione del backend, health leggero e recovery dopo una chiusura anomala."""

import json

from backend.app import backup, core, session, settings, worker


def test_health_is_light_and_versioned(client):
    r = client.get("/api/system/health").json()
    assert r["ok"] and r["version"] == settings.app_version() and r["db_ms"] >= 0


def test_clean_and_unclean_sessions(client):
    marker = settings.path("logs") / "backend.session"
    s = session.start()
    assert not s["unclean_previous"] and marker.exists()
    assert json.loads(marker.read_text())["pid"] == s["pid"]
    rec = client.get("/api/system/recovery").json()
    assert rec["unclean_previous"] is False and rec["db"] is None and rec["db_ok"] and rec["advice"] is None
    session.end()
    assert not marker.exists()
    assert session.start()["unclean_previous"] is False

    # il processo muore senza chiudere: il marcatore resta e il prossimo avvio lo rileva
    core.exec(
        "INSERT INTO jobs(id,project_id,queue,type,status,attempt,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (core.uid(), None, "default", "test", "running", 1, "{}", core.now()),
    )
    assert worker.recover_stale() == 1
    s = session.start()
    assert s["unclean_previous"] and s["previous"]["pid"]
    rec = client.get("/api/system/recovery").json()
    assert rec["unclean_previous"] and rec["db"]["integrity"] == "ok" and rec["db_ok"]
    assert rec["resumed_jobs"] == 1 and "lavori ripresi" in rec["advice"]
    assert core.one("SELECT COUNT(*) n FROM audit_events WHERE event='recovery.unclean_shutdown'")["n"] == 1

    backup.create("manual")
    rec = client.get("/api/system/recovery?check=true").json()
    assert rec["last_backup"]["kind"] == "manual"


def test_shutdown_endpoint_ends_session(client, monkeypatch):
    import threading

    monkeypatch.setattr(threading, "Timer", lambda *a, **k: type("T", (), {"start": lambda self: None})())
    session.start()
    assert client.post("/api/system/shutdown").json()["ok"]
    assert not (settings.path("logs") / "backend.session").exists()
    assert (settings.path("logs") / "shutdown.request").exists()


def test_damaged_db_advice(client, monkeypatch):
    session.start()
    session._state["unclean_previous"] = True
    session._state["checked"] = False
    monkeypatch.setattr(
        core,
        "db_status",
        lambda: {"integrity": "*** page 3 corrupt", "foreign_key_violations": 0, "schema_version": 23},
    )
    rec = client.get("/api/system/recovery").json()
    assert not rec["db_ok"] and "ripristina" in rec["advice"]
