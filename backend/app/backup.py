"""Backup verificabili e ripristino (sez. 27, 39, 44).

Un backup e un archivio ZIP con:
  studio.db        copia coerente del database (API di backup SQLite, anche con WAL attivo)
  assets/...       file degli asset (opzionale; per un progetto solo i suoi asset)
  manifest.json    versione app, versione schema, SHA-256 e dimensione di ogni file

Il ripristino verifica tutti gli hash prima di toccare qualsiasi dato, crea un backup di
sicurezza dello stato attuale e sposta (non cancella) gli asset correnti nella cache.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from . import core, settings
from .errors import Conflict, InvalidInput, NotFound

MEDIA_EXT = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm", ".mov", ".mp3", ".flac", ".ogg", ".m4a", ".zip"}


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshot_db(dst: Path):
    src = core.connect()
    tgt = sqlite3.connect(dst)
    try:
        src.backup(tgt)
    finally:
        tgt.close()
        src.close()


def create(kind: str = "manual", project_id: str | None = None, include_assets: bool | None = None) -> dict:
    if project_id:
        core.require_project(project_id)
    if include_assets is None:
        include_assets = bool(settings.get("backup", "include_assets", True))
    assets_skipped = None
    if include_assets and settings.offline_reason("assets"):
        # disco degli asset scollegato: il database (la parte critica) si salva comunque, e lo si dice
        assets_skipped = settings.offline_reason("assets")
        include_assets = False
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    name = f"{stamp}_{kind}{'_' + project_id[:8] if project_id else ''}.zip"
    out = settings.path("backups") / name
    files = []
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        dbcopy = Path(tmp) / "studio.db"
        _snapshot_db(dbcopy)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(dbcopy, "studio.db")
            files.append({"path": "studio.db", "sha256": _sha(dbcopy), "size": dbcopy.stat().st_size})
            if include_assets:
                root = settings.path("assets")
                base = root / project_id if project_id else root
                if base.exists():
                    for f in sorted(base.rglob("*")):
                        if not f.is_file():
                            continue
                        arc = "assets/" + f.relative_to(root).as_posix()
                        z.write(
                            f,
                            arc,
                            compress_type=zipfile.ZIP_STORED if f.suffix.lower() in MEDIA_EXT else zipfile.ZIP_DEFLATED,
                        )
                        files.append({"path": arc, "sha256": _sha(f), "size": f.stat().st_size})
            with core.conn() as c:
                schema = c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            counts = _counts(dbcopy)
            manifest = {
                "format": 1,
                "app_version": settings.app_version(),
                "schema_version": schema,
                "kind": kind,
                "project_id": project_id,
                "include_assets": include_assets,
                "created_at": core.now(),
                "counts": counts,
                "assets_skipped": assets_skipped,
                "files": files,
            }
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
    digest = _sha(out)
    core.exec(
        "INSERT INTO backup_runs VALUES(?,?,?,?,?,?,?)",
        (core.uid(), project_id, kind, core.relpath(out), "completed", digest, core.now()),
    )
    _apply_retention()
    out_d = {"id": name, "path": str(out), "sha256": digest, "files": len(files), "size": out.stat().st_size}
    if assets_skipped:
        out_d["warning"] = f"Asset non inclusi: disco degli asset scollegato ({assets_skipped})"
    return out_d


COUNTED = ("projects", "assets", "characters", "scenes", "jobs")


def _counts(db: Path) -> dict:
    c = sqlite3.connect(db)
    try:
        out = {}
        for t in COUNTED:
            try:
                out[t] = c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: S608 - nomi fissi
            except sqlite3.Error:
                pass
        return out
    finally:
        c.close()


def restore_test(backup_id: str | None = None, trigger: str = "manual") -> dict:
    """Prova di ripristino (sez. 27, 39): l'archivio viene ripristinato in una cartella temporanea, senza toccare i
    dati attuali, e il database ottenuto viene controllato (integrita, chiavi esterne, conteggi, apertura degli asset).
    """
    import time as _t

    t0 = _t.perf_counter()
    if backup_id is None:
        cands = [
            b for b in listing() if "error" not in b and not b.get("project_id") and b.get("kind") != "pre_restore"
        ]
        if not cands:
            raise NotFound("Nessun backup completo da provare: crea prima un backup")
        backup_id = cands[0]["id"]
    f = _safe_name(backup_id)
    checks, problems = {}, []
    v = verify(backup_id)
    checks["hash"] = v["ok"]
    problems += v["problems"]
    m = v.get("manifest", {})
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        with zipfile.ZipFile(f) as z:
            z.extractall(tmp)
        db = Path(tmp) / "studio.db"
        try:
            c = sqlite3.connect(db)
            try:
                integ = c.execute("PRAGMA integrity_check").fetchone()[0]
                fk = len(c.execute("PRAGMA foreign_key_check").fetchall())
                schema = c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            finally:
                c.close()
            checks.update(integrity=integ, foreign_key_violations=fk, schema_version=schema)
            if integ != "ok":
                problems.append(f"integrita del database: {integ}")
            if fk:
                problems.append(f"{fk} violazioni di chiavi esterne")
            counts = _counts(db)
            checks["counts"] = counts
            exp = m.get("counts") or {}
            diff = {k: (exp[k], counts.get(k)) for k in exp if counts.get(k) != exp[k]}
            if diff:
                problems.append("conteggi diversi dal momento del backup: " + json.dumps(diff))
        except sqlite3.Error as e:
            problems.append(f"il database ripristinato non si apre: {e}")
        assets = (
            [p for p in (Path(tmp) / "assets").rglob("*") if p.is_file()] if (Path(tmp) / "assets").exists() else []
        )
        checks["assets_restored"] = len(assets)
        unreadable = 0
        for p in assets[:2000]:
            try:
                with open(p, "rb") as h:
                    h.read(1)
            except OSError:
                unreadable += 1
        if unreadable:
            problems.append(f"{unreadable} asset non leggibili")
    status = "ok" if not problems else "failed"
    dur = round(_t.perf_counter() - t0, 2)
    rid = core.uid()
    core.exec(
        "INSERT INTO restore_tests(id,backup_id,status,trigger,details_json,duration_s,created_at) VALUES(?,?,?,?,?,?,?)",
        (rid, backup_id, status, trigger, json.dumps({"checks": checks, "problems": problems}), dur, core.now()),
    )
    return {
        "id": rid,
        "backup_id": backup_id,
        "ok": not problems,
        "status": status,
        "checks": checks,
        "problems": problems,
        "duration_s": dur,
        "trigger": trigger,
    }


def restore_tests(limit=20) -> list[dict]:
    rows = core.rows("SELECT * FROM restore_tests ORDER BY created_at DESC LIMIT ?", (limit,))
    for r in rows:
        r.update(json.loads(r.pop("details_json") or "{}"))
    return rows


def _apply_retention():
    keep = int(settings.get("backup", "retention", 20) or 20)
    auto = sorted(
        (f for f in settings.path("backups").glob("*.zip") if "_manual" not in f.name),
        key=lambda f: f.name,
        reverse=True,
    )
    for f in auto[keep:]:
        try:
            f.unlink()
        except OSError:
            pass


def _safe_name(backup_id: str) -> Path:
    if "/" in backup_id or "\\" in backup_id or not backup_id.endswith(".zip"):
        raise InvalidInput("Identificativo di backup non valido")
    f = settings.path("backups") / backup_id
    if not f.exists():
        raise NotFound("Backup non trovato")
    return f


def listing() -> list[dict]:
    out = []
    for f in sorted(settings.path("backups").glob("*.zip"), reverse=True):
        item = {"id": f.name, "size": f.stat().st_size, "created": f.name[:15]}
        try:
            with zipfile.ZipFile(f) as z:
                m = json.loads(z.read("manifest.json"))
            item.update(
                {k: m.get(k) for k in ("kind", "project_id", "app_version", "schema_version", "include_assets")}
            )
            item["file_count"] = len(m.get("files", []))
        except (KeyError, zipfile.BadZipFile, ValueError):
            item["error"] = "Archivio senza manifest o danneggiato"
        out.append(item)
    return out


def verify(backup_id: str) -> dict:
    f = _safe_name(backup_id)
    problems = []
    with zipfile.ZipFile(f) as z:
        try:
            m = json.loads(z.read("manifest.json"))
        except KeyError:
            return {"ok": False, "problems": ["manifest.json mancante"]}
        names = set(z.namelist())
        for item in m["files"]:
            if item["path"] not in names:
                problems.append(f"Manca {item['path']}")
                continue
            h = hashlib.sha256()
            with z.open(item["path"]) as src:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    h.update(chunk)
            if h.hexdigest() != item["sha256"]:
                problems.append(f"Hash diverso per {item['path']}")
    return {
        "ok": not problems,
        "problems": problems,
        "files": len(m["files"]),
        "manifest": {k: v for k, v in m.items() if k != "files"},
    }


def restore(backup_id: str, confirm: bool = False, accept_full_db: bool = False) -> dict:
    """Ripristino completo del database (+ asset se presenti nell'archivio)."""
    if not confirm:
        raise InvalidInput("Il ripristino sostituisce i dati attuali: conferma esplicita richiesta (confirm=true)")
    f = _safe_name(backup_id)
    check = verify(backup_id)
    if not check["ok"]:
        raise Conflict("Backup non integro: ripristino annullato", details={"problemi": check["problems"]})
    manifest = check["manifest"]
    if manifest.get("project_id") and not accept_full_db:
        raise Conflict(
            "Questo e un backup di progetto: contiene l'intero database a quella data, quindi riporterebbe "
            "indietro anche gli altri progetti.",
            hint="Conferma con accept_full_db=true solo se e cio che vuoi (un backup di sicurezza viene creato comunque).",
        )
    safety = create(kind="pre_restore", include_assets=False)
    db = settings.db_file()
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        with zipfile.ZipFile(f) as z:
            z.extractall(tmp)
        newdb = Path(tmp) / "studio.db"
        # sostituzione del DB: copia via API SQLite per non lasciare WAL/SHM incoerenti
        src = sqlite3.connect(newdb)
        tgt = sqlite3.connect(db, timeout=30)
        try:
            src.backup(tgt)
        finally:
            src.close()
            tgt.close()
        restored_assets = 0
        moved_to = None
        tmp_assets = Path(tmp) / "assets"
        if tmp_assets.exists():
            assets_root = settings.path("assets")
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            moved_to = settings.path("cache") / f"asset_precedenti_{stamp}"
            if manifest.get("project_id"):
                scope = [assets_root / manifest["project_id"]]
            else:
                scope = [p for p in assets_root.iterdir()]
            for p in scope:
                if p.exists():
                    moved_to.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(p), str(moved_to / p.name))
            for src_file in tmp_assets.rglob("*"):
                if src_file.is_file():
                    dst = assets_root / src_file.relative_to(tmp_assets)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dst)
                    restored_assets += 1
    core.migrate()  # un backup di una versione precedente viene portato allo schema attuale
    core.audit(None, "backup.restored", {"backup": backup_id, "safety_backup": safety["id"]})
    return {
        "restored": backup_id,
        "assets_restored": restored_assets,
        "previous_assets_moved_to": str(moved_to) if moved_to else None,
        "safety_backup": safety["id"],
        "db": core.db_status(),
    }


def delete(backup_id: str) -> bool:
    f = _safe_name(backup_id)
    os.remove(f)
    return True
