"""Collaudo di accettazione P12: scenari E2E, passi guidati, giudizi, rapporto, importazione e matrice."""

import io
import json
import os
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from backend.app import acceptance, compat, core, providers, settings, worker
from backend.app.errors import InvalidInput
from conftest import FAKE_HW, FFMPEG, needs_ffmpeg

GODOT = os.environ.get("LACS_TEST_GODOT")


def _drain():
    while worker.once():
        pass


@pytest.fixture
def engines(fake_llm, fake_comfy, fake_piper, fake_chatterbox, monkeypatch):
    g = providers.godot()
    monkeypatch.setattr(g, "exe", lambda: GODOT if GODOT and Path(GODOT).exists() else None)
    monkeypatch.setattr(acceptance, "MIN_GEN_PX", 256)  # il simulatore di ComfyUI produce immagini piccole
    monkeypatch.setattr(acceptance, "MIN_CONTRAST", -1)  # ... e di un solo colore
    monkeypatch.setattr(fake_piper, "available", lambda: True)

    def speech(job):  # "parlato" a sillabe: il lip sync dall'energia trova bocche aperte e chiuse
        out = Path(job["output"])
        vol = "volume='if(between(t,0.3,2.7),0.4*(1+sin(2*PI*4*t)),0)':eval=frame"
        subprocess.run(
            [FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=180:duration=3", "-af", vol, str(out)],
            check=True,
        )
        return {"output": str(out), "outputs_meta": []}

    monkeypatch.setattr(fake_piper, "execute", speech)
    return fake_comfy


@needs_ffmpeg
def test_msi_run_all_automatic_scenarios(engines):
    run = acceptance.create_run("msi", "prova")
    ids = [x["scenario"] for x in run["results"]]
    assert {"core", "book", "comic", "film", "director", "offline", "storage", "install", "desktop"} <= set(ids)
    q = acceptance.enqueue(run["id"])
    assert "offline" not in q["queued"]  # ha un passo guidato da fare prima (staccare la rete)
    assert acceptance.get_run(run["id"])["summary"]["queued"] == len(q["queued"])
    _drain()
    r = acceptance.get_run(run["id"])
    res = {x["scenario"]: x for x in r["results"]}
    expect_pass = [
        "core",
        "hardware",
        "book",
        "comic",
        "audio",
        "music",
        "film",
        "animation",
        "dependencies",
        "director",
    ]
    for sid in expect_pass:
        assert res[sid]["status"] == "passed", (sid, res[sid]["message"])
    if GODOT and Path(GODOT).exists():
        assert res["game"]["status"] == "passed", res["game"]["message"]
    else:
        assert res["game"]["status"] == "blocked" and "Godot" in res["game"]["message"]
    kinds = {o["kind"] for x in res.values() for o in x["outputs"]}
    assert {"pdf", "epub", "docx", "image", "audio", "video", "zip"} <= kinds
    book = res["book"]
    assert book["metrics"]["words"] >= 300 and any(o["checks"].get("pages", 0) >= 2 for o in book["outputs"])
    assert all(len(o["sha256"]) == 64 and o["bytes"] > 0 for x in res.values() for o in x["outputs"])
    assert res["dependencies"]["metrics"]["regenerated"] >= 1 and res["dependencies"]["metrics"]["still_stale"] == 0
    assert res["director"]["metrics"]["tools"][0] == "film_scene_extend"
    assert res["animation"]["metrics"]["lipsync_engine"] == "energy" and "Rhubarb" in res["animation"]["message"]
    assert res["film"]["metrics"]["qc"] in ("passed", "warning")
    # i risultati creativi vanno giudicati: senza giudizio lo scenario non conta come accettato
    assert not r["accepted"] and r["required_ok"] < r["required_total"]
    with pytest.raises(InvalidInput):
        acceptance.review(run["id"], "book", "rejected", "")
    acceptance.review(run["id"], "book", "approved", "Prosa scorrevole")
    assert next(x for x in acceptance.get_run(run["id"])["results"] if x["scenario"] == "book")["review"] == "approved"
    # file prodotti consultabili
    f = acceptance.output_file(run["id"], "comic", 0)
    assert f.exists() and f.suffix in (".png", ".jpg", ".webp")
    with pytest.raises(InvalidInput):  # gli scenari con passi guidati non partono prima dei passi
        acceptance.enqueue(run["id"], ["offline"])
    # rapporto
    z = acceptance.export_report(run["id"])
    with zipfile.ZipFile(z) as zz:
        names = set(zz.namelist())
        rep = json.loads(zz.read("rapporto.json"))
        assert (
            zz.read("rapporto.sha256").decode().split()[0]
            == __import__("hashlib").sha256(zz.read("rapporto.json")).hexdigest()
        )
        assert zz.read("rapporto.pdf")[:4] == b"%PDF"
        diag = json.loads(zz.read("diagnostica.json"))
    assert {"rapporto.json", "rapporto.pdf", "diagnostica.json"} <= names
    assert any(n.startswith("campioni/") and n.endswith(".jpg") for n in names)
    assert any(n.startswith("campioni/") and n.endswith(".mp4") for n in names)
    assert any(n.startswith("campioni/") and n.endswith(".mp3") for n in names)
    assert rep["bench"] == "msi" and rep["machine"] and not rep["accepted"]
    assert all("path" not in o for x in rep["results"] for o in x["outputs"])  # nessun percorso locale
    assert "database" in diag and "hardware" in diag
    # i progetti di prova restano finche non si eliminano
    n = core.one("SELECT COUNT(*) n FROM acceptance_projects WHERE run_id=?", (run["id"],))["n"]
    assert n >= 7
    assert acceptance.delete_projects(run["id"])["deleted"] == n
    assert not core.one("SELECT 1 FROM projects WHERE title LIKE '[Collaudo]%'")


def test_declared_limits_and_blocked_engines(fake_llm, monkeypatch):
    monkeypatch.setattr(compat, "machine", lambda force=False: FAKE_HW)
    run = acceptance.create_run("ryzen")
    real = compat.evaluate

    def ev(req, hw):
        e = real(req, hw)
        if any("wan" in c for c in req.get("components", [])):
            return e | {"level": "non supportato", "label": "Non supportato", "notes": ["serve CUDA"]}
        return e

    monkeypatch.setattr(compat, "evaluate", ev)
    acceptance.execute(run["id"], ["film", "comic"])
    res = {x["scenario"]: x for x in acceptance.get_run(run["id"])["results"]}
    assert res["film"]["status"] == "declared" and "serve CUDA" in res["film"]["message"]
    assert res["comic"]["status"] == "blocked"
    assert "ComfyUI" in res["comic"]["message"] or "modelli mancanti" in res["comic"]["message"]
    assert acceptance._accepted(res["film"]) and not acceptance._accepted(res["comic"])
    # uno scenario bloccato si puo saltare solo con un motivo, e non conta come accettato
    with pytest.raises(InvalidInput):
        acceptance.skip(run["id"], "comic", " ")
    acceptance.skip(run["id"], "comic", "ComfyUI non ancora installato")
    assert not acceptance._accepted(acceptance._result(run["id"], "comic"))


def test_guided_steps_with_automatic_checks(monkeypatch, fake_llm):
    run = acceptance.create_run("msi")
    rid = run["id"]
    # rete ancora collegata -> passo non superato
    monkeypatch.setattr(acceptance, "_net_is_down", lambda: (False, "la rete risponde ancora (1.1.1.1)"))
    r = acceptance.step(rid, "offline", "network_down", "check")
    x = next(x for x in r["results"] if x["scenario"] == "offline")
    assert x["status"] == "failed" and x["steps"][0]["message"].startswith("la rete")
    with pytest.raises(InvalidInput):  # i passi con controllo automatico non si confermano a mano
        acceptance.step(rid, "offline", "network_down", "pass")
    monkeypatch.setattr(acceptance, "_net_is_down", lambda: (True, "nessuna connessione"))
    r = acceptance.step(rid, "offline", "network_down", "check")
    x = next(x for x in r["results"] if x["scenario"] == "offline")
    assert x["status"] == "pending" and "parte automatica" in x["message"]
    q = acceptance.enqueue(rid, ["offline"])
    assert q["queued"] == ["offline"]

    # disco esterno: spostato, scollegato, ricollegato
    from backend.app import storage

    cats = [
        {"kind": "database", "label": "Database", "volume": {"root": "C:\\", "type": "interno"}},
        {"kind": "assets", "label": "Asset", "volume": {"root": "E:\\", "type": "interno"}},
    ]
    monkeypatch.setattr(storage, "overview", lambda: {"categories": cats})
    r = acceptance.step(rid, "storage", "storage_moved", "check")
    assert next(x for x in r["results"] if x["scenario"] == "storage")["steps"][0]["status"] == "passed"
    assert r["steps_data"]["storage_moved"]["categories"] == ["assets"]
    monkeypatch.setattr(settings, "offline_reason", lambda k: "disco scollegato" if k == "assets" else None)
    acceptance.step(rid, "storage", "storage_unplugged", "check")
    monkeypatch.setattr(storage, "relink_candidates", lambda k: [{"path": "F:\\asset"}])
    r = acceptance.step(rid, "storage", "storage_back", "check")
    x = next(x for x in r["results"] if x["scenario"] == "storage")
    assert x["status"] == "failed" and "RICOLLEGA" in x["steps"][2]["message"]
    monkeypatch.setattr(settings, "offline_reason", lambda k: None)
    r = acceptance.step(rid, "storage", "storage_back", "check")
    assert next(x for x in r["results"] if x["scenario"] == "storage")["status"] == "passed"

    # app desktop: avvio dall'app, riavvio del worker registrato dal supervisore, recovery
    monkeypatch.delenv("LACS_DESKTOP", raising=False)
    acceptance.step(rid, "desktop", "desktop", "check")
    monkeypatch.setenv("LACS_DESKTOP", "1")
    acceptance.step(rid, "desktop", "desktop", "check")
    acceptance.step(rid, "desktop", "tray", "pass", "ok, icona presente")
    acceptance.step(rid, "desktop", "worker_restarted", "start")
    r = acceptance.step(rid, "desktop", "worker_restarted", "check")
    assert next(x for x in r["results"] if x["scenario"] == "desktop")["steps"][2]["status"] == "failed"
    log = settings.path("logs") / "worker.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    from datetime import datetime, timedelta, timezone

    later = (datetime.now(timezone.utc) + timedelta(seconds=5)).isoformat(timespec="seconds")
    log.write_text(f"\n==== {later} avvio worker ====\nworker pronto\n", encoding="utf-8")
    r = acceptance.step(rid, "desktop", "worker_restarted", "check")
    assert next(x for x in r["results"] if x["scenario"] == "desktop")["steps"][2]["status"] == "passed"

    # installazione: esito letto dai log dell'installer
    (settings.path("logs") / "install.log").write_text(
        "  LOCAL AI CREATIVE STUDIO 1.34.0 - INSTALLAZIONE\n== Fine\n  INSTALLAZIONE COMPLETATA\n", encoding="utf-8"
    )
    r = acceptance.step(acceptance.create_run("terzo")["id"], "install", "install", "check")
    assert next(x for x in r["results"] if x["scenario"] == "install")["steps"][0]["status"] == "passed"
    (settings.path("logs") / "install.log").write_text(
        "  LOCAL AI CREATIVE STUDIO 1.34.0 - INSTALLAZIONE\n  INSTALLAZIONE COMPLETATA\n"
        "  LOCAL AI CREATIVE STUDIO 1.34.0 - INSTALLAZIONE\n  INSTALLAZIONE NON COMPLETATA\n",
        encoding="utf-8",
    )
    r = acceptance.step(r["id"], "install", "install", "check")
    assert next(x for x in r["results"] if x["scenario"] == "install")["steps"][0]["status"] == "failed"


def test_import_and_matrix(tmp_path):
    run = acceptance.create_run("terzo", "PC di Mario")
    rid = run["id"]
    for x in run["results"]:
        if x["steps"]:
            for st in x["steps"]:
                core.exec(
                    "UPDATE acceptance_results SET status='passed' WHERE run_id=? AND scenario=?", (rid, x["scenario"])
                )
        else:
            core.exec(
                "UPDATE acceptance_results SET status='passed' WHERE run_id=? AND scenario=?", (rid, x["scenario"])
            )
    r = acceptance.get_run(rid)
    assert r["accepted"]  # core, hardware, desktop, install: nessuno con giudizio creativo
    z = acceptance.export_report(rid, with_samples=False)
    data = z.read_bytes()
    acceptance.delete_run(rid)
    assert acceptance.matrix()["benches"]["terzo"]["run_id"] is None
    imp = acceptance.import_report(data, z.name)
    assert imp["origin"] == "imported" and imp["accepted"] and imp["bench"] == "terzo"
    with pytest.raises(InvalidInput):
        acceptance.import_report(data)
    with pytest.raises(InvalidInput):
        acceptance.step(imp["id"], "install", "install", "check")
    # rapporto manomesso
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(buf, "w") as dst:
        for n in src.namelist():
            b = src.read(n)
            if n == "rapporto.json":
                b = b.replace(b'"accepted": true', b'"accepted": false')
            dst.writestr(n, b)
    with pytest.raises(InvalidInput):
        acceptance.import_report(buf.getvalue())
    with pytest.raises(InvalidInput):
        acceptance.import_report(b"non json")
    m = acceptance.matrix()
    p0 = next(p for p in m["phases"] if p["phase"] == "P0")
    assert p0["cells"]["terzo"]["state"] == "ok" and p0["cells"]["msi"]["state"] == "missing"
    assert not p0["e2e"] and m["benches"]["terzo"]["accepted"] and not m["p12_complete"]
    p10 = next(p for p in m["phases"] if p["phase"] == "P10")
    assert p10["cells"]["ryzen"]["state"] == "n/a"


def test_interrupted_job_is_marked(fake_llm):
    run = acceptance.create_run("msi")
    q = acceptance.enqueue(run["id"], ["core"])
    core.exec("UPDATE jobs SET status='failed',error='worker fermato' WHERE id=?", (q["job_id"],))
    x = acceptance._result(run["id"], "core")
    assert x["status"] == "queued"
    x = next(x for x in acceptance.get_run(run["id"])["results"] if x["scenario"] == "core")
    assert x["status"] == "failed" and "worker fermato" in x["message"]


def test_api_and_page(client):
    ov = client.get("/api/acceptance").json()
    assert {b["id"] for b in ov["benches"]} == {"msi", "ryzen", "terzo"} and ov["suggested_bench"] in acceptance.BENCHES
    assert len(ov["matrix"]["phases"]) == 12
    r = client.post("/api/acceptance/runs", json={"bench": "terzo"})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert client.post("/api/acceptance/runs", json={"bench": "nope"}).status_code == 422
    r = client.post(f"/api/acceptance/runs/{rid}/scenarios/install/steps/onboarding", json={"action": "pass"})
    assert r.status_code == 200
    assert (
        client.post(
            f"/api/acceptance/runs/{rid}/scenarios/install/steps/onboarding", json={"action": "boh"}
        ).status_code
        == 422
    )
    r = client.post(f"/api/acceptance/runs/{rid}/report?samples=false")
    assert r.status_code == 200 and r.json()["name"].startswith("LACS_collaudo_terzo")
    d = client.get(f"/api/acceptance/runs/{rid}/report")
    assert d.status_code == 200 and d.content[:2] == b"PK"
    files = {"file": ("rapporto.zip", b"PKxx", "application/zip")}
    assert client.post("/api/acceptance/import", files=files).status_code == 422
    assert client.delete(f"/api/acceptance/runs/{rid}").json()["ok"]
    assert client.get(f"/api/acceptance/runs/{rid}").status_code == 404
    page = client.get("/static/collaudo.html")
    assert page.status_code == 200 and "Collaudo" in page.text
    assert "collaudo" in client.get("/static/common.js").text


def test_cli_runs_automatic_scenarios_and_writes_report(fake_llm, tmp_path, capsys):
    from backend.app import cli

    cli.main(["acceptance", "--bench", "terzo", "--only", "core", "--report", str(tmp_path), "--no-samples"])
    out = capsys.readouterr().out
    assert "Core, database e backup" in out and "superato" in out
    assert list(tmp_path.glob("LACS_collaudo_terzo_*.zip"))


def test_release_signature_of_installed_tree(tmp_path, monkeypatch):
    import importlib.util
    import shutil as sh

    root = tmp_path / "app"
    (root / "tools").mkdir(parents=True)
    (root / "installer").mkdir()
    sh.copy2(core.ROOT / "tools" / "release_sign.py", root / "tools" / "release_sign.py")
    (root / "VERSION").write_text("9.9.9\n")
    spec = importlib.util.spec_from_file_location("rs", root / "tools" / "release_sign.py")
    rs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rs)
    key = rs.keygen(1024)
    (root / "installer" / "release_key.json").write_text(json.dumps(rs.public_key(key)))
    monkeypatch.setattr(core, "ROOT", root)
    assert acceptance.release_signature()["ok"] is None  # copia di sviluppo
    rs.sign_release(root, {x: rs._b64(key[x]) for x in ("n", "e", "d", "p", "q")})
    r = acceptance.release_signature()
    assert r["ok"] and "9.9.9" in r["label"] and r["fingerprint"] == rs.public_key(key)["fingerprint"]
    (root / "VERSION").write_text("1.0.0\n")
    r = acceptance.release_signature()
    assert r["ok"] is False and "VERSION" in r["reason"]


def test_reinstall_check_reads_uninstall_and_install_logs(fake_llm):
    run = acceptance.create_run("terzo")
    logs = settings.path("logs")
    logs.mkdir(parents=True, exist_ok=True)
    r = acceptance.step(run["id"], "install", "reinstalled", "check")
    assert "uninstall.log" in next(x for x in r["results"] if x["scenario"] == "install")["steps"][3]["message"]
    (logs / "install.log").write_text("  LOCAL AI CREATIVE STUDIO 1.34.0 - INSTALLAZIONE\n  INSTALLAZIONE COMPLETATA\n")
    (logs / "uninstall.log").write_text(
        "  LOCAL AI CREATIVE STUDIO - DISINSTALLAZIONE\n  DISINSTALLAZIONE COMPLETATA.\n"
    )
    os.utime(logs / "install.log", (time.time() - 60, time.time() - 60))  # installazione prima della disinstallazione
    r = acceptance.step(run["id"], "install", "reinstalled", "check")
    assert "nuova installazione" in next(x for x in r["results"] if x["scenario"] == "install")["steps"][3]["message"]
    os.utime(logs / "install.log", (time.time() + 10, time.time() + 10))
    r = acceptance.step(run["id"], "install", "reinstalled", "check")
    st = next(x for x in r["results"] if x["scenario"] == "install")["steps"][3]
    assert st["status"] == "passed" and "conservati 0 su 0" in st["message"]


def test_cli_strict_exit_code(fake_llm, tmp_path, monkeypatch):
    from backend.app import cli

    monkeypatch.setattr(
        acceptance,
        "SCENARIOS",
        {
            **acceptance.SCENARIOS,
            "core": {**acceptance.SCENARIOS["core"], "auto": lambda ctx: acceptance._fail("rotto apposta")},
        },
    )
    with pytest.raises(SystemExit) as e:
        cli.main(["acceptance", "--bench", "terzo", "--only", "core", "--report", "", "--strict"])
    assert "core" in str(e.value)


def test_readiness_lists_what_to_install(engines, client):
    r = acceptance.readiness("msi")
    by = {x["scenario"]: x for x in r["scenarios"]}
    assert by["book"]["state"] == "ready" and by["comic"]["state"] == "ready"
    assert by["animation"]["state"] == "ready"  # Rhubarb manca ma e facoltativo
    assert any(i["label"] == "Rhubarb Lip Sync" and i["status"] == "blocked" for i in by["animation"]["items"])
    assert "storage" in by and by["storage"]["items"] == []
    assert client.get("/api/acceptance/readiness?bench=ryzen").status_code == 200
    assert client.get("/api/acceptance/readiness?bench=boh").status_code == 422


def test_readiness_without_engines():
    r = acceptance.readiness("ryzen")
    by = {x["scenario"]: x for x in r["scenarios"]}
    assert by["book"]["state"] == "blocked" and "CORE" in r["profiles_to_install"]
    assert "AGGIORNA.bat -Profili" in r["advice"]


def test_summary_tool_reads_exported_reports(fake_llm, capsys):
    import importlib.util

    run = acceptance.create_run("terzo", "PC di prova")
    acceptance.execute(run["id"], ["core"])
    acceptance.skip(run["id"], "hardware", "nessun motivo")
    z = acceptance.export_report(run["id"], with_samples=False)
    spec = importlib.util.spec_from_file_location("acs", core.ROOT / "tools" / "acceptance_summary.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(["x", str(z)])
    out = capsys.readouterr().out
    assert "## PC terzo - versione" in out and "| Core, database e backup | superato |" in out
    assert "| P0 | da collaudare | da collaudare | 1/2 |" in out
    assert "[terzo] Hardware, modelli e profili: saltato - nessun motivo" in out


def test_resumed_job_skips_finished_scenarios(fake_llm, monkeypatch):
    run = acceptance.create_run("terzo")
    q = acceptance.enqueue(run["id"], ["core"])
    core.exec(
        "UPDATE acceptance_results SET status='passed',message='gia fatto' WHERE run_id=? AND scenario='core'",
        (run["id"],),
    )
    calls = []
    monkeypatch.setattr(
        acceptance,
        "SCENARIOS",
        {**acceptance.SCENARIOS, "core": {**acceptance.SCENARIOS["core"], "auto": lambda ctx: calls.append(1) or "ok"}},
    )
    job = core.one("SELECT * FROM jobs WHERE id=?", (q["job_id"],))
    acceptance.run_job(job)
    assert not calls and acceptance._result(run["id"], "core")["message"] == "gia fatto"
