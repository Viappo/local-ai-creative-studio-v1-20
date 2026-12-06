"""P11: Storage Manager (dischi, spostamenti, scollegamento e ricollegamento), modalita e verifica offline,
prove di ripristino e backup automatici."""

import datetime
import hashlib
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

import pytest

from backend.app import assets, backup, core, maintenance, offline, settings, storage, worker
from backend.app.errors import InvalidInput, StorageOffline


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _asset(pid, name="a.bin", data=b"contenuto"):
    return assets.ingest(pid, name, data, "application/octet-stream")


# ------------------------------------------------------------------------------------------------- dischi
def test_move_category_verified_and_original_kept(project, tmp_path):
    pid = project()["id"]
    a = _asset(pid, "uno.bin", b"x" * 5000)
    b = _asset(pid, "due.bin", b"y" * 7000)
    src = settings.path("assets")
    before = {p.relative_to(src): _sha(p) for p in src.rglob("*") if p.is_file()}
    dest = tmp_path / "ssd" / "LACS" / "asset"
    t = storage.move("assets", str(dest), background=False)
    assert t["status"] == "done" and "non e stata cancellata" in t["message"], t
    assert settings.path("assets") == dest
    after = {p.relative_to(dest): _sha(p) for p in dest.rglob("*") if p.is_file() and p.name != settings.MARKER}
    assert after == before
    assert all((src / k).exists() for k in before)  # l'originale resta
    meta = json.loads((dest / settings.MARKER).read_text())
    assert meta["kind"] == "assets" and meta["install_id"]
    assert settings.load()["storage"]["assets"]["marker"] is True
    # i riferimenti nel database sono portabili: gli asset si aprono dal nuovo disco
    for x in (a, b):
        stored = core.one("SELECT path FROM assets WHERE id=?", (x["id"],))["path"]
        assert stored.startswith("assets/") and core.resolve(stored).read_bytes()


def test_move_refusals(project, tmp_path):
    pid = project()["id"]
    _asset(pid)
    with pytest.raises(InvalidInput):
        storage.move("database", str(tmp_path / "db"))
    with pytest.raises(InvalidInput):
        storage.move("boh", str(tmp_path / "x"))
    full = tmp_path / "piena"
    full.mkdir()
    (full / "altro.txt").write_text("x")
    with pytest.raises(InvalidInput) as e:
        storage.move("assets", str(full), background=False)
    assert "non e vuota" in e.value.message
    with pytest.raises(InvalidInput):
        storage.move("assets", str(settings.path("assets") / "dentro"), background=False)


def test_disconnected_disk_waits_and_reconnects(project, tmp_path, client):
    pid = project()["id"]
    a = _asset(pid, "img.bin", b"z" * 3000)
    dest = tmp_path / "usb" / "asset"
    storage.move("assets", str(dest), background=False)
    unplugged = tmp_path / "usb_scollegato"
    dest.parent.rename(unplugged)  # disco scollegato
    settings.reset_cache()
    with pytest.raises(StorageOffline) as e:
        settings.path("assets")
    assert e.value.status == 503 and "non e collegato" in e.value.message
    assert not dest.exists(), "non si deve ricreare nulla al posto del disco scollegato"
    ov = storage.overview()
    assert ov["offline"] == ["assets"]
    assert settings.public()["offline_paths"]["assets"]
    # l'API risponde con un errore chiaro e l'app continua a funzionare per il resto
    r = client.get(f"/api/assets/{a['id']}/download")
    assert r.status_code == 503 and r.json()["error"] == "disco_scollegato"
    assert client.get("/api/projects").status_code == 200
    # un lavoro che ha bisogno del disco aspetta senza consumare tentativi
    jid = core.uid()
    core.exec(
        "INSERT INTO jobs(id,project_id,queue,type,status,attempt,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (jid, pid, "default", "test", "running", 1, "{}", core.now()),
    )
    j = core.one("SELECT * FROM jobs WHERE id=?", (jid,))
    import backend.app.stages as stages

    orig = stages.handle
    stages.handle = lambda j, p: settings.path("assets")
    try:
        worker.process(j)
    finally:
        stages.handle = orig
    row = core.one("SELECT status,attempt,result_json FROM jobs WHERE id=?", (jid,))
    assert row["status"] == "blocked" and json.loads(row["result_json"])["reason"] == "disco_scollegato"
    assert row["attempt"] == 0
    b = backup.create(kind="manual")  # il database si salva anche con il disco degli asset scollegato
    assert "Asset non inclusi" in b["warning"] and backup.verify(b["id"])["ok"]
    assert storage.requeue_waiting() == 0  # disco ancora scollegato
    # il disco torna: i lavori ripartono e i file sono intatti
    unplugged.rename(dest.parent)
    settings.reset_cache()
    assert storage.requeue_waiting() == 1
    assert core.one("SELECT status FROM jobs WHERE id=?", (jid,))["status"] == "queued"
    assert client.get(f"/api/assets/{a['id']}/download").status_code == 200


def test_app_starts_with_disk_unplugged(project, tmp_path):
    """Lo Studio deve avviarsi (migrazioni comprese) anche con un disco dei dati scollegato."""
    project()
    dest = tmp_path / "usb2" / "asset"
    storage.move("assets", str(dest), background=False)
    dest.parent.rename(tmp_path / "via")
    settings.reset_cache()
    core.migrate()
    import importlib

    import backend.app.main as m

    importlib.reload(m)
    from fastapi.testclient import TestClient

    c = TestClient(m.app)
    assert c.get("/api/system/health").json()["ok"]
    assert c.get("/api/system/storage").json()["offline"] == ["assets"]
    assert not dest.exists()


def test_relink_after_drive_letter_change(project, tmp_path, monkeypatch):
    pid = project()["id"]
    _asset(pid)
    vol_e, vol_f = tmp_path / "E", tmp_path / "F"
    vol_e.mkdir()
    vols = [{"root": str(vol_e), "type": "rimovibile", "label": "SSD", "fs": "exfat", "id": "1234ABCD", "online": True}]
    monkeypatch.setattr(storage, "volumes", lambda: vols)
    storage.move("exports", str(vol_e / "LACS" / "export"), background=False)
    reg = settings.load()["storage"]["exports"]
    assert reg["volume_root"] == str(vol_e) and reg["relative"] == str(Path("LACS") / "export")
    # stesso disco, nuova lettera (E: -> F:)
    vol_e.rename(vol_f)
    vols[:] = [{**vols[0], "root": str(vol_f)}]
    settings.reset_cache()
    assert storage.overview()["offline"] == ["exports"]
    cands = storage.relink_candidates("exports")
    assert len(cands) == 1 and cands[0]["path"] == str(vol_f / "LACS" / "export") and cands[0]["same_volume"]
    with pytest.raises(InvalidInput):
        storage.relink("exports", cands[0]["path"])  # senza conferma
    with pytest.raises(InvalidInput):
        storage.relink("assets", cands[0]["path"], confirm=True)  # marcatore di un'altra categoria
    r = storage.relink("exports", cands[0]["path"], confirm=True)
    assert r["ok"] and settings.path("exports") == vol_f / "LACS" / "export"
    assert storage.overview()["offline"] == []


def test_check_location_and_suitability(tmp_path, monkeypatch):
    c = storage.check_location(str(tmp_path / "nuova"), "assets")
    assert c["writable"] and c["sqlite_lock_ok"] is True and c["latency_ms"] is not None and c["ok_for_kind"]
    assert not list((tmp_path / "nuova").iterdir()), "la prova non lascia file"
    monkeypatch.setattr(storage, "volume_of", lambda p, vols=None: {"root": "/", "type": "rete", "id": "n"})
    c = storage.check_location(str(tmp_path / "nas"), "database")
    assert not c["suitable"]["database"]["ok"] and "rete" in c["suitable"]["database"]["reasons"][0]
    assert c["suitable"]["backups"]["ok"] and not c["suitable"]["tools"]["ok"]
    with pytest.raises(InvalidInput):
        storage.check_location("relativo/percorso")


def test_backups_on_same_disk_warning():
    ov = storage.overview()
    assert any("stesso disco" in w for w in ov["warnings"])
    assert {c["kind"] for c in ov["categories"]} == set(settings.PATH_KEYS)


# ------------------------------------------------------------------------------------------------- offline
def test_guard_blocks_internet_but_not_localhost():
    import socket

    with offline.guard():
        with pytest.raises(OSError):
            urllib.request.urlopen("http://example.com", timeout=2)
        with pytest.raises(OSError):
            socket.create_connection(("93.184.216.34", 80), timeout=2)
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        c = socket.create_connection(srv.getsockname(), timeout=2)  # locale: consentito
        c.close()
        srv.close()
        assert offline.is_local("localhost") and offline.is_local("::1") and not offline.is_local("10.0.0.1")
        import os

        assert os.environ.get("NO_PROXY") == "*" and not os.environ.get("HTTPS_PROXY")
    assert any(b["host"] in ("example.com", "93.184.216.34") for b in offline.blocked)
    assert not offline.active()


def test_offline_mode_setting_and_downloads(client):
    from backend.app import model_manager

    r = client.put("/api/system/offline", json={"offline": True}).json()
    assert r["offline"] and r["guard_active"]
    try:
        with pytest.raises(InvalidInput) as e:
            model_manager.install("sdxl-base", background=False)
        assert "offline" in e.value.message
        with pytest.raises(OSError):
            urllib.request.urlopen("https://huggingface.co", timeout=2)
    finally:
        r = client.put("/api/system/offline", json={"offline": False}).json()
    assert not r["offline"] and not r["guard_active"]


def test_verify_offline_runs_real_local_functions(fake_llm, fake_comfy, fake_piper, monkeypatch):
    r = offline.verify()
    st = {x["function"]: x for x in r["results"]}
    assert set(st) == set(offline.FUNCTIONS)
    assert r["network_attempts"] == 0
    for f in ("book", "export", "backup", "restore"):
        assert st[f]["status"] == "ok", st[f]
    assert st["comic"]["status"] in ("ready", "not_available")
    assert st["game"]["status"] in ("ok", "ready"), st["game"]
    # nessuna traccia lasciata: progetti temporanei, export e backup di prova eliminati
    assert not core.rows("SELECT id FROM projects WHERE title LIKE '[Verifica offline]%'")
    assert not [b for b in backup.listing() if b.get("kind") == "offline_check"]
    last = offline.last_run()
    assert last["run_id"] == r["run_id"] and len(last["results"]) == len(offline.FUNCTIONS)

    assert st["chat"]["status"] == "ok" and st["rag"]["status"] == "ok"
    # con "esegui anche le generazioni" il fumetto genera davvero una vignetta (poi eliminata)
    h = offline.verify(["comic"], heavy=True)["results"][0]
    assert h["status"] == "ok" and "generazione eseguita" in h["message"], h
    assert not core.rows("SELECT id FROM projects WHERE title LIKE '[Verifica offline]%'")

    # una funzione che prova a uscire su Internet risulta in errore, con l'host tentato
    def leaky(ctx):
        urllib.request.urlopen("https://api.esempio-cloud.com/v1", timeout=2)
        return "ok", "non dovrebbe arrivare qui"

    monkeypatch.setitem(offline.CHECKS, "chat", leaky)
    r = offline.verify(["chat"])
    x = r["results"][0]
    assert x["status"] == "failed" and x["blocked_connections"] >= 1 and "api.esempio-cloud.com" in x["hosts"]


# ------------------------------------------------------------------------------------------------- backup
def test_restore_test_and_detects_damage(project):
    pid = project()["id"]
    _asset(pid, "foto.bin", b"q" * 4000)
    b = backup.create(kind="manual")
    r = backup.restore_test()
    assert r["ok"] and r["backup_id"] == b["id"], r
    assert r["checks"]["integrity"] == "ok" and r["checks"]["counts"]["projects"] == 1
    assert r["checks"]["assets_restored"] == 1
    # archivio manomesso: un asset cambiato dopo il backup
    f = settings.path("backups") / b["id"]
    bad = f.with_name(f.name.replace("_manual", "_manomesso"))
    with zipfile.ZipFile(f) as zi, zipfile.ZipFile(bad, "w") as zo:
        for it in zi.infolist():
            data = zi.read(it.filename)
            if it.filename.startswith("assets/"):
                data = b"alterato"
            zo.writestr(it, data)
    r2 = backup.restore_test(bad.name)
    assert not r2["ok"] and any("Hash diverso" in p for p in r2["problems"])
    assert [t["status"] for t in backup.restore_tests()][:2] == ["failed", "ok"]


def test_scheduled_backup_and_restore_test(project):
    now = datetime.datetime.now(datetime.timezone.utc)
    assert maintenance.auto_backup_if_due(now) is None  # nessun progetto: niente da salvare
    pid = project()["id"]
    first = maintenance.auto_backup_if_due(now)
    assert first and "_auto" in first["id"]
    assert maintenance.auto_backup_if_due(now + datetime.timedelta(hours=2)) is None  # non ancora dovuto
    # dopo 25 ore senza modifiche non serve un nuovo backup
    assert maintenance.auto_backup_if_due(now + datetime.timedelta(hours=25)) is None
    core.exec("UPDATE projects SET updated_at=? WHERE id=?", ((now + datetime.timedelta(hours=1)).isoformat(), pid))
    assert maintenance.auto_backup_if_due(now + datetime.timedelta(hours=25))
    t = maintenance.restore_test_if_due(now)
    assert t and t["ok"] and t["trigger"] == "scheduled"
    assert maintenance.restore_test_if_due(now + datetime.timedelta(days=1)) is None
    assert maintenance.restore_test_if_due(now + datetime.timedelta(days=8))
    out = maintenance.tick(now + datetime.timedelta(days=8, hours=1))
    assert set(out) == {"requeued", "backup", "restore_test"}


def test_backups_offline_do_not_fall_back(project, tmp_path):
    project()
    dest = tmp_path / "nas" / "backup"
    storage.move("backups", str(dest), background=False)
    shutil.rmtree(dest.parent)  # NAS non raggiungibile
    settings.reset_cache()
    with pytest.raises(StorageOffline):
        backup.create(kind="manual")
    out = maintenance.tick()
    assert out["backup"] is None  # rimandato, nessun backup scritto altrove
    assert not (settings.default_path("backups")).exists() or not list(settings.default_path("backups").glob("*_auto*"))


# ------------------------------------------------------------------------------------------------- API e pagina
def test_api_and_page(client, project, tmp_path):
    project()
    ov = client.get("/api/system/storage").json()
    assert {"categories", "volumes", "warnings", "offline", "tasks"} <= set(ov)
    c = client.post("/api/system/storage/check", json={"path": str(tmp_path / "x"), "kind": "exports"}).json()
    assert c["writable"]
    t = client.post("/api/system/storage/exports/move", json={"dest": str(tmp_path / "exp")}).json()
    for _ in range(200):
        t = client.get(f"/api/system/storage/tasks/{t['id']}").json()
        if t["status"] != "running":
            break
        import time

        time.sleep(0.05)
    assert t["status"] == "done"
    assert client.put("/api/system/settings", json={"paths": {"exports": "/tmp/y"}}).status_code == 422
    assert client.post("/api/system/storage/exports/relink", json={"path": str(tmp_path / "exp")}).status_code == 422
    assert client.get("/api/system/storage/exports/candidates").json() == []
    assert client.get("/api/system/offline").json()["offline"] is False
    client.post("/api/system/backups")
    rt = client.post("/api/system/backups/restore-test").json()
    assert rt["ok"]
    plan = client.get("/api/system/backups/restore-tests").json()
    assert plan["tests"][0]["id"] == rt["id"] and plan["plan"]["restore_test_days"] == 7
    assert client.put("/api/system/backups/plan", json={"auto_hours": 12}).json()["auto_hours"] == 12
    assert client.put("/api/system/backups/plan", json={"retention": 1}).status_code == 422
    for page in ("storage.html", "storage.js", "storage.css"):
        assert client.get(f"/static/{page}").status_code == 200
    html = client.get("/static/storage.html").text
    for t in ("DISCHI", "VERIFICA OFFLINE", "BACKUP AUTOMATICI"):
        assert t in html


def test_adopt_paths_chosen_at_install(tmp_path):
    custom = tmp_path / "D" / "Modelli"
    settings.save({"paths": {"models": str(custom)}})  # come fa INSTALLA -CartellaModelli
    custom.mkdir(parents=True)
    assert storage.adopt_unregistered() == ["models"]
    assert (custom / settings.MARKER).is_file() and settings.load()["storage"]["models"]["marker"]
    assert storage.adopt_unregistered() == []
    custom.rename(tmp_path / "D" / "altro")
    settings.reset_cache()
    assert settings.offline_reason("models")


def test_candidates_ignore_unreadable_volumes(project, tmp_path, monkeypatch):
    """Un volume non leggibile (es. la partizione EFI) non deve rompere la ricerca del disco da ricollegare."""
    project()
    storage.move("exports", str(tmp_path / "ext" / "export"), background=False)
    (tmp_path / "ext").rename(tmp_path / "via")
    settings.reset_cache()
    real_is_file = Path.is_file

    def is_file(self):
        if str(self).startswith("/vietato"):
            raise PermissionError(13, "Permission denied")
        return real_is_file(self)

    monkeypatch.setattr(Path, "is_file", is_file)
    monkeypatch.setattr(
        storage, "volumes", lambda: [{"root": "/vietato", "type": "interno", "id": "x", "online": True}]
    )
    assert storage.relink_candidates("exports") == []
    assert storage.overview()["offline"] == ["exports"]
