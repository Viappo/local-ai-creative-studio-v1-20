"""P0: migrazioni, percorsi dati, integrita, import dati v1.20."""

import shutil
import sqlite3

import pytest

from backend.app import core, settings
from backend.app.errors import InvalidInput, MigrationError, NotFound


def test_migrate_from_empty_and_idempotent():
    st = core.db_status()
    assert st["integrity"] == "ok" and st["foreign_key_violations"] == 0
    assert st["schema_version"] == max(int(f.name[:4]) for f in core.MIG.glob("*.sql"))
    assert core.migrate() == []  # seconda esecuzione: nulla da fare


def test_data_lives_outside_app_folder(lacs_home):
    assert str(settings.db_file()).startswith(str(lacs_home))
    assert not str(settings.db_file()).startswith(str(core.ROOT))
    for k in settings.PATH_KEYS:
        assert settings.path(k).exists()


def test_upgrade_from_v120_schema(tmp_path, monkeypatch):
    monkeypatch.setenv("LACS_HOME", str(tmp_path / "old"))
    settings.reset_cache()
    db = settings.db_file()
    c = sqlite3.connect(db)
    for f in sorted(core.MIG.glob("*.sql"))[:13]:
        c.executescript(f.read_text(encoding="utf-8"))
    c.close()
    done = core.migrate()
    assert done == [14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30]
    assert core.db_status()["integrity"] == "ok"
    assert list(settings.path("backups").glob("*pre-migrazione*")), "backup automatico prima dell'upgrade"


def test_recovers_v120_stuck_database(tmp_path, monkeypatch):
    """Difetto D4 della v1.20: ALTER applicato ma marcatore assente -> ogni avvio falliva."""
    monkeypatch.setenv("LACS_HOME", str(tmp_path / "stuck"))
    settings.reset_cache()
    core.migrate()
    with core.conn() as c:
        c.execute("DELETE FROM schema_migrations WHERE version=13")
    assert core.migrate() == [13]


def test_failing_migration_rolls_back(tmp_path, monkeypatch):
    mig = tmp_path / "mig"
    shutil.copytree(core.MIG, mig)
    (mig / "0099_broken.sql").write_text("CREATE TABLE t_ok(x INTEGER);\nTHIS IS NOT SQL;\n", encoding="utf-8")
    monkeypatch.setattr(core, "MIG", mig)
    with pytest.raises(MigrationError):
        core.migrate()
    with core.conn() as c:
        assert not c.execute("SELECT name FROM sqlite_master WHERE name='t_ok'").fetchone(), "rollback completo"
        assert not c.execute("SELECT 1 FROM schema_migrations WHERE version=99").fetchone()


def test_import_legacy_workspace(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "workspace" / "assets" / "p1" / "image").mkdir(parents=True)
    (app / "workspace" / "assets" / "p1" / "image" / "a.png").write_bytes(b"img")
    legacy = sqlite3.connect(app / "workspace" / "studio.db")
    for f in sorted(core.MIG.glob("*.sql"))[:13]:
        legacy.executescript(f.read_text(encoding="utf-8"))
    legacy.close()
    monkeypatch.setattr(core, "ROOT", app)
    monkeypatch.setenv("LACS_HOME", str(tmp_path / "newhome"))
    settings.reset_cache()
    core.migrate()
    assert (settings.path("assets") / "p1" / "image" / "a.png").exists()
    assert core.resolve("workspace/assets/p1/image/a.png").read_bytes() == b"img"
    assert (app / "workspace" / "MIGRATO_IN_NUOVA_CARTELLA_DATI.txt").exists()


def test_relpath_resolve_roundtrip():
    f = settings.path("exports") / "x" / "y.txt"
    f.parent.mkdir(parents=True)
    f.write_text("ok")
    rel = core.relpath(f)
    assert rel == "exports/x/y.txt"
    assert core.resolve(rel) == f


def test_project_validation(project):
    with pytest.raises(InvalidInput):
        core.create_project({"kind": "podcast", "title": "x", "concept": "y"})
    with pytest.raises(InvalidInput):
        core.create_project({"kind": "book", "title": " ", "concept": "y"})
    p = project()
    assert core.nodes(p["id"])
    with pytest.raises(NotFound):
        core.require_project("nope")


def test_double_quoted_sql_literals_removed():
    """D14: nessuna stringa SQL con doppi apici (deprecate e disattivabili in SQLite)."""
    import re

    bad = []
    for f in (core.ROOT / "backend" / "app").rglob("*.py"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(
                r"(SET|WHERE|AND|IN \(|WHEN)\s*\w*\s*=?\s*\"(pending|running|completed|active|open|failed|paused|canceled|stale)\"",
                line,
            ):
                bad.append(f"{f.name}:{i}")
    assert not bad, bad
