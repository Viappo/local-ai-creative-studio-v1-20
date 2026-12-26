"""Core: database, migrazioni sicure, percorsi dati, progetti, job, change-set."""

from __future__ import annotations

import contextlib
import datetime
import json
import logging
import re
import shutil
import sqlite3
import threading
import uuid
from pathlib import Path

from . import settings
from .errors import InvalidInput, MigrationError, NotFound

ROOT = settings.APP_ROOT
MIG = ROOT / "database" / "migrations"
log = logging.getLogger("lacs")
KINDS = ("book", "comic", "film", "animation", "music", "audio", "videogame")


# --------------------------------------------------------------------------- percorsi
def __getattr__(name):  # PEP 562: DB/AS/EX/BK sempre allineati alle impostazioni
    mapping = {
        "DB": settings.db_file,
        "AS": lambda: settings.path("assets"),
        "EX": lambda: settings.path("exports"),
        "BK": lambda: settings.path("backups"),
    }
    if name in mapping:
        return mapping[name]()
    raise AttributeError(name)


_CATEGORIES = ("assets", "exports", "backups", "cache")


def replace_file(part, dest) -> None:
    """Sostituisce dest con part in un colpo solo. Su Windows un file aperto da un altro lettore (un altro export, il
    visualizzatore) non si puo sostituire per qualche istante: si riprova per qualche secondo."""
    import os
    import time

    for i in range(20):
        try:
            os.replace(part, dest)
            return
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.25)


def relpath(p: Path | str) -> str:
    """Percorso portabile da salvare nel DB: '<categoria>/<relativo>' oppure assoluto."""
    p = Path(p).resolve()
    for cat in _CATEGORIES:
        if settings.offline_reason(cat):  # categoria su un disco scollegato: non e la sua
            continue
        base = settings.path(cat).resolve()
        try:
            return cat + "/" + p.relative_to(base).as_posix()
        except ValueError:
            continue
    return str(p)


def resolve(stored: str | None) -> Path:
    """Inverso di relpath; gestisce anche i percorsi v1.20 ('workspace/assets/...')."""
    if not stored:
        raise NotFound("Percorso file non registrato")
    s = str(stored).replace("\\", "/")
    if s.startswith("workspace/"):
        s = s[len("workspace/") :]
    head, _, rest = s.partition("/")
    if head in _CATEGORIES and rest:
        return settings.path(head) / rest
    p = Path(stored)
    if p.is_absolute():
        return p
    return ROOT / stored


# --------------------------------------------------------------------------- database
def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def uid():
    return str(uuid.uuid4())


def connect(isolation_level="DEFERRED") -> sqlite3.Connection:
    db = settings.db_file()
    c = sqlite3.connect(db, timeout=30, isolation_level=isolation_level)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA busy_timeout=30000")
    return c


@contextlib.contextmanager
def conn():
    """Connessione con commit/rollback automatici e chiusura garantita (file non bloccati su Windows)."""
    c = connect()
    try:
        yield c
        if c.in_transaction:
            c.commit()
    except BaseException:
        if c.in_transaction:
            c.rollback()
        raise
    finally:
        c.close()


def rows(sql, p=()):
    with conn() as c:
        return [dict(x) for x in c.execute(sql, p).fetchall()]


def one(sql, p=()):
    r = rows(sql, p)
    return r[0] if r else None


def exec(sql, p=()):
    with conn() as c:
        c.execute(sql, p)


# --------------------------------------------------------------------------- migrazioni
_migrate_lock = threading.Lock()
_PRAGMA = re.compile(r"\bPRAGMA\b[^;]*;", re.I)
_ALTER_ADD = re.compile(r"^\s*ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(\w+)", re.I)


def _statements(sql: str):
    buf = ""
    for part in sql.split(";"):
        buf += part + ";"
        if sqlite3.complete_statement(buf):
            stmt = buf.strip()
            buf = ""
            if stmt.strip(";").strip():
                yield stmt
    if buf.strip(";").strip():
        yield buf


def _column_exists(c, table, column):
    return any(r[1].lower() == column.lower() for r in c.execute(f"PRAGMA table_info({table})"))


def pending_migrations(c) -> list[tuple[int, Path]]:
    applied = {r[0] for r in c.execute("SELECT version FROM schema_migrations")}
    out = []
    for f in sorted(MIG.glob("*.sql")):
        try:
            v = int(f.name.split("_", 1)[0])
        except ValueError:
            continue
        if v not in applied:
            out.append((v, f))
    return out


def migrate():
    """Applica le migrazioni mancanti, ciascuna in una transazione atomica.

    - backup automatico del DB prima di un aggiornamento di schema;
    - ALTER TABLE ADD COLUMN reso idempotente (recupera anche DB v1.20 rimasti a meta);
    - in caso di errore: rollback, nessun marcatore scritto, errore leggibile.
    """
    with _migrate_lock:
        _import_legacy_workspace()
        for d in ("logs", "assets", "exports", "backups", "cache"):
            if not settings.offline_reason(d):  # un disco scollegato non impedisce l'avvio dello Studio
                settings.path(d)
        existed = settings.db_file().exists()
        c = connect(isolation_level=None)
        try:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY,"
                "name TEXT NOT NULL,applied_at TEXT NOT NULL)"
            )
            todo = pending_migrations(c)
            if not todo:
                return []
            had_schema = existed and c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0] > 0
            if had_schema:
                _pre_migration_backup(c, todo)
            done = []
            for version, f in todo:
                sql = _PRAGMA.sub("", f.read_text(encoding="utf-8"))
                try:
                    c.execute("BEGIN IMMEDIATE")
                    for stmt in _statements(sql):
                        m = _ALTER_ADD.match(stmt)
                        if m and _column_exists(c, m.group(1), m.group(2)):
                            continue
                        c.execute(stmt)
                    c.execute(
                        "INSERT OR REPLACE INTO schema_migrations VALUES(?,?,?)",
                        (version, f.stem.split("_", 1)[1] if "_" in f.stem else f.stem, now()),
                    )
                    c.execute("COMMIT")
                    done.append(version)
                except sqlite3.Error as e:
                    if c.in_transaction:
                        c.execute("ROLLBACK")
                    raise MigrationError(
                        f"Migrazione {f.name} non applicata ({e}). Il database e rimasto alla versione "
                        f"precedente; un backup e disponibile nella cartella backups."
                    ) from e
            return done
        finally:
            c.close()


def _pre_migration_backup(c, todo):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    dst = settings.path("backups") / f"{stamp}_pre-migrazione-{todo[0][0]:04d}.db"
    tgt = sqlite3.connect(dst)
    try:
        c.backup(tgt)
    finally:
        tgt.close()
    log.info("Backup pre-migrazione: %s", dst)


def _import_legacy_workspace():
    """Prima esecuzione dopo l'aggiornamento da v1.20: sposta workspace/ nella nuova cartella dati."""
    legacy = ROOT / "workspace"
    old_db = legacy / "studio.db"
    if not old_db.exists() or settings.db_file().exists():
        return
    log.warning("Import dati v1.20 da %s", legacy)
    src = sqlite3.connect(old_db)
    dst = sqlite3.connect(settings.db_file())
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    for cat in ("assets", "exports", "backups"):
        s = legacy / cat
        if s.exists():
            shutil.copytree(s, settings.path(cat), dirs_exist_ok=True)
    (legacy / "MIGRATO_IN_NUOVA_CARTELLA_DATI.txt").write_text(
        f"I dati sono stati copiati in {settings.home()} il {now()}.\n"
        "Questa cartella puo essere eliminata dopo aver verificato i progetti.\n",
        encoding="utf-8",
    )


def db_status() -> dict:
    with conn() as c:
        integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
        fk = len(c.execute("PRAGMA foreign_key_check").fetchall())
        version = c.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    return {"integrity": integrity, "foreign_key_violations": fk, "schema_version": version}


# --------------------------------------------------------------------------- audit / progetti
def audit(pid, event, details=None):
    exec(
        "INSERT INTO audit_events VALUES(?,?,?,?,?)",
        (uid(), pid, event, json.dumps(details or {}, ensure_ascii=False), now()),
    )


def create_project(x):
    if x.get("kind") not in KINDS:
        raise InvalidInput(f"Tipo di progetto non valido: {x.get('kind')!r}. Ammessi: {', '.join(KINDS)}")
    for k in ("title", "concept"):
        if not str(x.get(k) or "").strip():
            raise InvalidInput(f"Il campo '{k}' e obbligatorio")
    i = uid()
    t = now()
    exec(
        "INSERT INTO projects VALUES(?,?,?,?,?,?,?,?,?,?)",
        (i, x["kind"], x["title"], x["concept"], x.get("style") or "", x.get("target_length") or "", "draft", 1, t, t),
    )
    seed_structure(i, x["kind"], x["concept"])
    audit(i, "project.created", x)
    return project(i)


def project(i):
    return one("SELECT * FROM projects WHERE id=?", (i,))


def delete_project(i, confirm_title: str) -> dict:
    """Elimina un progetto e tutto cio che contiene (le tabelle hanno ON DELETE CASCADE). Prima crea un backup
    completo, che resta nella cartella dei backup e si puo ripristinare da Sistema > Backup e ripristino."""
    p = require_project(i)
    if (confirm_title or "").strip() != p["title"].strip():
        raise InvalidInput("Per eliminare il progetto scrivi esattamente il suo titolo")
    from . import backup

    b = backup.create(kind="pre_delete", project_id=i)
    # il registro dei backup del progetto sopravvive al progetto (il file zip resta comunque nella cartella backup)
    exec("UPDATE backup_runs SET project_id=NULL WHERE project_id=?", (i,))
    exec("UPDATE provider_runs SET project_id=NULL WHERE project_id=?", (i,))
    exec("DELETE FROM projects WHERE id=?", (i,))
    audit(None, "project_deleted", {"project_id": i, "title": p["title"], "backup": b["id"]})
    return {"deleted": i, "title": p["title"], "backup": b["id"]}


def require_project(i):
    p = project(i)
    if not p:
        raise NotFound("Progetto non trovato")
    return p


def projects():
    return rows("SELECT * FROM projects ORDER BY updated_at DESC")


STRUCTURE = {
    "book": [("part", 3), ("chapter", 12)],
    "comic": [("chapter", 4), ("page", 40)],
    "film": [("sequence", 8), ("scene", 24)],
    "animation": [("sequence", 8), ("scene", 24)],
    "music": [("part", 5), ("scene", 8)],
    "audio": [("part", 5), ("scene", 8)],
    "videogame": [("level", 6), ("quest", 12)],
}


LABELS = {
    "part": "Parte",
    "chapter": "Capitolo",
    "page": "Tavola",
    "sequence": "Sequenza",
    "scene": "Scena",
    "level": "Livello",
    "quest": "Missione",
}


def seed_structure(pid, kind, concept):
    parent = None
    for typ, n in STRUCTURE[kind]:
        first = None
        for k in range(1, n + 1):
            i = uid()
            exec(
                "INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    i,
                    pid,
                    parent,
                    typ,
                    k,
                    f"{LABELS.get(typ, typ.title())} {k}",
                    "draft",
                    json.dumps({"brief": concept}),
                    now(),
                    now(),
                ),
            )
            first = first or i
        parent = first


def nodes(pid):
    return rows("SELECT * FROM narrative_nodes WHERE project_id=? ORDER BY parent_id,ordinal", (pid,))


def health():
    from . import providers

    out = {"database": {"ok": True, "path": str(settings.db_file()), **db_status()}}
    for name, prov in providers.registry().items():
        out[name] = prov.health()
    from . import worker_status

    w = worker_status.status()
    out["worker"] = {k: w.get(k) for k in ("ok", "error", "doing", "message", "hint") if w.get(k) is not None}
    return out


# --------------------------------------------------------------------------- job
_current_job: dict = {"id": None, "on_note": None}


def set_current_job(jid, on_note=None):
    _current_job.update(id=jid, on_note=on_note)


def step(done: int, total: int, note: str = "") -> None:
    """Avanzamento dentro una fase lunga (es. inquadratura 5 di 24): la coda mostra la percentuale e il tempo stimato.
    E anche il punto in cui una fase si ferma se l'utente ha premuto FERMA: quello gia fatto resta."""
    jid = _current_job.get("id")
    if not jid:
        return
    j = one("SELECT status FROM jobs WHERE id=?", (jid,))
    if j and j["status"] == "canceled":
        from .errors import JobCanceled

        raise JobCanceled("Fermato dall'utente: il lavoro gia fatto resta, AVVIA PIPELINE riprende da qui")
    frac = max(0.0, min(0.99, done / total)) if total else 0.0
    exec("UPDATE jobs SET progress=?,progress_note=?,progress_at=? WHERE id=?", (round(frac, 4), note[:200], now(), jid))
    cb = _current_job.get("on_note")
    if cb and note:
        try:
            cb(note)
        except Exception:  # noqa: BLE001
            pass


def enqueue(pid, q, typ, payload, status="pending", priority=100):
    i = uid()
    exec(
        "INSERT INTO jobs(id,project_id,queue,type,status,priority,payload_json,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (i, pid, q, typ, status, priority, json.dumps(payload, ensure_ascii=False), now()),
    )
    return one("SELECT * FROM jobs WHERE id=?", (i,))


def jobs(pid=None):
    if pid:
        return rows("SELECT * FROM jobs WHERE project_id=? ORDER BY created_at DESC LIMIT 200", (pid,))
    return rows("SELECT * FROM jobs ORDER BY created_at DESC LIMIT 200")


def retry_job(jid):
    j = one("SELECT * FROM jobs WHERE id=?", (jid,))
    if not j:
        raise NotFound("Job non trovato")
    if j["status"] not in ("failed", "blocked", "canceled"):
        raise InvalidInput(f"Il job e in stato '{j['status']}' e non puo essere ripetuto")
    exec("UPDATE jobs SET status='pending',error=NULL,finished_at=NULL WHERE id=?", (jid,))
    return one("SELECT * FROM jobs WHERE id=?", (jid,))


def cancel_job(jid):
    exec(
        "UPDATE jobs SET status='canceled',finished_at=? WHERE id=? AND status IN ('pending','retrying','blocked','planned')",
        (now(), jid),
    )
    return one("SELECT * FROM jobs WHERE id=?", (jid,))


# --------------------------------------------------------------------------- change set
def change(pid, text, plan):
    i = uid()
    exec(
        "INSERT INTO change_sets VALUES(?,?,?,?,?,?,?)",
        (i, pid, text, "proposed", json.dumps(plan, ensure_ascii=False), now(), None),
    )
    return one("SELECT * FROM change_sets WHERE id=?", (i,))


def apply_change(cid):
    from . import backup as backups, dependencies

    c = one("SELECT * FROM change_sets WHERE id=?", (cid,))
    if not c:
        raise NotFound("Modifica non trovata")
    if c["status"] == "applied":
        raise InvalidInput("Questa modifica e gia stata applicata")
    plan = json.loads(c["plan_json"])
    pid = c["project_id"]
    backups.create(kind="pre_change", project_id=pid, include_assets=False)
    touched = []
    for op in plan.get("operations", []):
        action = op.get("action")
        if action == "remove":
            exec(
                "UPDATE narrative_nodes SET status='stale',updated_at=? WHERE id=? AND project_id=?",
                (now(), op["target"], pid),
            )
            touched.append(op["target"])
        elif action == "update":
            exec(
                "UPDATE narrative_nodes SET content_json=?,updated_at=? WHERE id=? AND project_id=?",
                (json.dumps(op.get("content", {}), ensure_ascii=False), now(), op["target"], pid),
            )
            touched.append(op["target"])
        elif action == "add":
            exec(
                "INSERT INTO narrative_nodes VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    pid,
                    None,
                    op.get("type", "scene"),
                    999,
                    op.get("title", "Nuovo elemento"),
                    "draft",
                    json.dumps(op.get("content", {}), ensure_ascii=False),
                    now(),
                    now(),
                ),
            )
    exec("UPDATE change_sets SET status='applied',applied_at=? WHERE id=?", (now(), cid))
    exec("UPDATE projects SET version=version+1,updated_at=? WHERE id=?", (now(), pid))
    invalidated = dependencies.invalidate(pid, "narrative_node", touched) if touched else []
    audit(pid, "change.applied", {"change_set": cid, "invalidated": len(invalidated)})
    return {**project(pid), "invalidated": invalidated}
