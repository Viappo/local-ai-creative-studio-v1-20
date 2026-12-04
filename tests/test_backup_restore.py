"""P0: backup verificabili, rilevamento manomissioni, ripristino con backup di sicurezza."""

import json
import zipfile

import pytest

from backend.app import assets, backup, core, settings
from backend.app.errors import Conflict, InvalidInput


def test_backup_contains_db_assets_and_manifest(project):
    p = project()
    assets.ingest(p["id"], "ref.png", b"PNGDATA", "image/png")
    b = backup.create()
    with zipfile.ZipFile(b["path"]) as z:
        names = z.namelist()
        m = json.loads(z.read("manifest.json"))
    assert "studio.db" in names and any(n.startswith("assets/") for n in names)
    assert m["schema_version"] == core.db_status()["schema_version"] and len(m["files"]) == b["files"]
    assert backup.verify(b["id"])["ok"]


def test_tampered_backup_is_rejected(project):
    project()
    b = backup.create()
    src = settings.path("backups") / b["id"]
    bad = settings.path("backups") / ("x" + b["id"])
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(bad, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "studio.db":
                data = data[:-10] + b"0123456789"
            zout.writestr(item, data)
    v = backup.verify(bad.name)
    assert not v["ok"] and "studio.db" in v["problems"][0]
    with pytest.raises(Conflict):
        backup.restore(bad.name, confirm=True)


def test_restore_roundtrip(project):
    p = project(title="Da salvare")
    a = assets.ingest(p["id"], "ref.png", b"ORIGINAL", "image/png")
    b = backup.create()
    core.exec("DELETE FROM projects WHERE id=?", (p["id"],))
    core.resolve(a["path"]).write_bytes(b"CHANGED")
    with pytest.raises(InvalidInput):
        backup.restore(b["id"])  # serve conferma esplicita
    r = backup.restore(b["id"], confirm=True)
    assert core.project(p["id"])["title"] == "Da salvare"
    assert core.resolve(a["path"]).read_bytes() == b"ORIGINAL"
    assert r["safety_backup"] and r["db"]["integrity"] == "ok"
    assert r["previous_assets_moved_to"], "gli asset correnti vengono spostati, non cancellati"


def test_project_backup_requires_full_db_acknowledgement(project):
    p = project()
    b = backup.create(kind="manual", project_id=p["id"])
    with pytest.raises(Conflict):
        backup.restore(b["id"], confirm=True)
    assert backup.restore(b["id"], confirm=True, accept_full_db=True)["restored"] == b["id"]


def test_retention_keeps_manual_backups(monkeypatch, project):
    project()
    settings.save({"backup": {"retention": 2}})
    manual = backup.create(kind="manual")
    for _ in range(4):
        backup.create(kind="pre_change", include_assets=False)
    names = [b["id"] for b in backup.listing()]
    assert manual["id"] in names
    assert sum("pre_change" in n for n in names) == 2


def test_invalid_backup_id():
    with pytest.raises(InvalidInput):
        backup.verify("../../etc/passwd")
