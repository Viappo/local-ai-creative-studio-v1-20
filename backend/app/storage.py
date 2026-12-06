"""Storage Manager (sez. 39): dischi, volumi e cartelle dei dati.

- rilevamento di unita e volumi (interni, rimovibili, di rete), spazio libero e disponibilita;
- prova di idoneita di una cartella: scrittura, latenza, velocita e blocco di SQLite (per i NAS);
- spostamento guidato di una categoria su un altro disco con verifica SHA-256 prima/dopo: l'originale resta finche
  l'utente non lo elimina;
- dischi scollegati: la categoria risulta "scollegata", nessun file viene scritto altrove e nulla viene cancellato;
  i lavori che ne hanno bisogno attendono e ripartono quando il disco torna;
- ricollegamento guidato dopo un cambio della lettera dell'unita o del punto di montaggio, con conferma;
- il database resta su un disco interno: niente dischi di rete o rimovibili per SQLite.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import string
import sys
import threading
import time
from pathlib import Path

from . import core, settings
from .errors import Conflict, InvalidInput, NotFound

# log e database restano sul disco interno (servono anche quando un disco esterno manca)
MOVABLE = ("assets", "exports", "backups", "cache", "models", "tools")
LABELS = {
    "database": "Database e metadati",
    "assets": "Asset dei progetti",
    "exports": "Export e rendering",
    "backups": "Backup",
    "cache": "Cache e file temporanei",
    "models": "Modelli AI",
    "logs": "Log",
    "tools": "Motori e strumenti",
}
NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "sshfs", "fuse.sshfs", "afpfs", "9p", "davfs"}
REAL_FS = NETWORK_FS | {
    "ext2",
    "ext3",
    "ext4",
    "xfs",
    "btrfs",
    "zfs",
    "f2fs",
    "vfat",
    "exfat",
    "ntfs",
    "ntfs3",
    "fuseblk",
    "hfsplus",
    "apfs",
    "overlay",
}
_running: dict[str, str] = {}


# ------------------------------------------------------------------------------------------------- volumi
def _win_volumes() -> list[dict]:
    import ctypes

    k32 = ctypes.windll.kernel32
    out = []
    types = {2: "rimovibile", 3: "interno", 4: "rete", 5: "ottico", 6: "ram"}
    mask = k32.GetLogicalDrives()
    for i, letter in enumerate(string.ascii_uppercase):
        if not mask & (1 << i):
            continue
        root = f"{letter}:\\"
        t = types.get(k32.GetDriveTypeW(root), "sconosciuto")
        label = ctypes.create_unicode_buffer(261)
        fs = ctypes.create_unicode_buffer(261)
        serial = ctypes.c_uint32()
        ok = k32.GetVolumeInformationW(root, label, 261, ctypes.byref(serial), None, None, fs, 261)
        if not ok:
            out.append({"root": root, "type": t, "label": "", "fs": "", "id": None, "online": False})
            continue
        try:
            u = shutil.disk_usage(root)
            total, free = u.total, u.free
        except OSError:
            total = free = 0
        out.append(
            {
                "root": root,
                "type": t,
                "label": label.value,
                "fs": fs.value,
                "id": f"{serial.value:08X}",
                "online": True,
                "total_gb": round(total / 1e9, 1),
                "free_gb": round(free / 1e9, 1),
            }
        )
    return out


def _posix_volumes() -> list[dict]:
    out, seen = [], set()
    try:
        lines = Path("/proc/mounts").read_text().splitlines()
    except OSError:
        lines = []
    for line in lines:
        parts = line.split()
        if len(parts) < 3:
            continue
        dev, mnt, fs = parts[0], parts[1].replace("\\040", " "), parts[2]
        if fs not in REAL_FS or mnt in seen or mnt.startswith(("/proc", "/sys", "/dev", "/run/credentials")):
            continue
        seen.add(mnt)
        if fs in NETWORK_FS:
            t = "rete"
        elif _removable(dev):
            t = "rimovibile"
        else:
            t = "interno"
        try:
            u = shutil.disk_usage(mnt)
            st = os.stat(mnt)
            vid = f"{os.major(st.st_dev)}:{os.minor(st.st_dev)}"
        except OSError:
            continue
        out.append(
            {
                "root": mnt,
                "type": t,
                "label": Path(dev).name,
                "fs": fs,
                "id": vid,
                "online": True,
                "total_gb": round(u.total / 1e9, 1),
                "free_gb": round(u.free / 1e9, 1),
            }
        )
    return out


def _removable(dev: str) -> bool:
    name = Path(dev).name
    for cand in (name, name.rstrip("0123456789"), name.split("p")[0] if name.startswith("nvme") else name):
        f = Path("/sys/block") / cand / "removable"
        if f.exists():
            return f.read_text().strip() == "1"
    return False


def volumes() -> list[dict]:
    return _win_volumes() if sys.platform == "win32" else _posix_volumes()


def volume_of(p: Path, vols: list[dict] | None = None) -> dict | None:
    """Volume che contiene un percorso (il punto di montaggio piu lungo che lo precede)."""
    vols = vols if vols is not None else volumes()
    s = os.path.normcase(str(Path(p).absolute()))
    best = None
    for v in vols:
        r = os.path.normcase(v["root"])
        if s == r.rstrip("\\/") or s.startswith(r.rstrip("\\/") + os.sep) or s.startswith(r):
            if best is None or len(r) > len(best["root"]):
                best = v
    return best


# ------------------------------------------------------------------------------------------------- stato
def _install_id() -> str:
    iid = (settings.load().get("storage_meta") or {}).get("install_id")
    if not iid:
        iid = core.uid()
        settings.save({"storage_meta": {"install_id": iid}})
    return iid


def overview() -> dict:
    vols = volumes()
    cats = []
    db_vol = None
    for k in settings.PATH_KEYS:
        conf = settings._configured(k)
        p = conf or settings.default_path(k)
        reason = settings.offline_reason(k)
        v = None if reason else volume_of(p, vols)
        if k == "database":
            db_vol = v
        row = {
            "kind": k,
            "label": LABELS[k],
            "path": str(p),
            "custom": conf is not None,
            "online": reason is None,
            "offline_reason": reason,
            "volume": v,
            "movable": k in MOVABLE,
            "registered": (settings.load().get("storage") or {}).get(k),
        }
        if not reason and p.exists():
            row["size_gb"] = round(_size(p) / 1e9, 2)
        cats.append(row)
    warnings = []
    by = {c["kind"]: c for c in cats}
    for k in ("backups",):
        c = by[k]
        if (
            c["volume"]
            and c["volume"].get("id")
            and any(by[o]["volume"] and by[o]["volume"].get("id") == c["volume"]["id"] for o in ("database", "assets"))
        ):
            warnings.append(
                "I backup sono sullo stesso disco del database o degli asset: se quel disco si guasta si perdono "
                "anche i backup. Sposta i backup su un secondo disco o un NAS."
            )
    if db_vol and db_vol["type"] in ("rete", "rimovibile"):
        warnings.append("Il database e su un disco " + db_vol["type"] + ": riportalo su un disco interno.")
    offline = [c["kind"] for c in cats if not c["online"]]
    return {
        "categories": cats,
        "volumes": vols,
        "warnings": warnings,
        "offline": offline,
        "candidates": {k: relink_candidates(k) for k in offline},
        "tasks": tasks(10),
    }


def _size(p: Path, limit_files=200000) -> int:
    total = 0
    for i, f in enumerate(p.rglob("*")):
        if i > limit_files:
            break
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


# ------------------------------------------------------------------------------------------------- idoneita
def check_location(dest: str, kind: str | None = None) -> dict:
    """Prova pratica di una cartella: scrittura, latenza, velocita, blocco di SQLite e tipo di disco."""
    p = Path(dest).expanduser()
    if not p.is_absolute():
        raise InvalidInput("Indica un percorso completo (es. E:\\LACS\\asset)")
    if p.anchor and not Path(p.anchor).exists():
        raise InvalidInput(f"L'unita {p.anchor} non esiste o non e collegata")
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise InvalidInput(f"Impossibile creare la cartella: {e}") from e
    v = volume_of(p)
    out = {
        "path": str(p),
        "volume": v,
        "writable": False,
        "latency_ms": None,
        "write_mbps": None,
        "sqlite_lock_ok": None,
        "free_gb": round(shutil.disk_usage(p).free / 1e9, 1),
    }
    probe = p / f".lacs-probe-{core.uid()}"
    try:
        lat = []
        for i in range(10):
            t0 = time.perf_counter()
            with open(probe, "wb") as f:
                f.write(os.urandom(4096))
                f.flush()
                os.fsync(f.fileno())
            lat.append((time.perf_counter() - t0) * 1000)
        data = os.urandom(8 << 20)
        t0 = time.perf_counter()
        with open(probe, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        out["write_mbps"] = round(8 / max(time.perf_counter() - t0, 1e-6), 1)
        if hashlib.sha256(probe.read_bytes()).digest() != hashlib.sha256(data).digest():
            raise OSError("i dati riletti non corrispondono a quelli scritti")
        out["writable"] = True
        out["latency_ms"] = round(sorted(lat)[len(lat) // 2], 2)
    except OSError as e:
        out["error"] = str(e)
    finally:
        try:
            probe.unlink()
        except OSError:
            pass
    if out["writable"]:
        out["sqlite_lock_ok"] = _sqlite_lock_test(p)
    out["suitable"] = _suitability(out)
    if kind:
        out["kind"] = kind
        out["ok_for_kind"] = out["suitable"].get(kind, {"ok": False})["ok"]
    return out


def _sqlite_lock_test(p: Path) -> bool:
    """Su alcune condivisioni di rete i lock di SQLite non funzionano: due connessioni scriverebbero insieme."""
    f = p / f".lacs-lock-{core.uid()}.db"
    try:
        a = sqlite3.connect(f, timeout=0.2, isolation_level=None)
        b = sqlite3.connect(f, timeout=0.2, isolation_level=None)
        a.execute("CREATE TABLE t(x)")
        a.execute("BEGIN EXCLUSIVE")
        a.execute("INSERT INTO t VALUES(1)")
        try:
            b.execute("BEGIN EXCLUSIVE")
            b.execute("INSERT INTO t VALUES(2)")
            ok = False  # la seconda connessione non doveva poter scrivere
            b.execute("ROLLBACK")
        except sqlite3.OperationalError:
            ok = True
        a.execute("ROLLBACK")
        a.close()
        b.close()
        return ok
    except sqlite3.Error:
        return False
    finally:
        for suffix in ("", "-journal", "-wal", "-shm"):
            try:
                Path(str(f) + suffix).unlink()
            except OSError:
                pass


def _suitability(c: dict) -> dict:
    t = (c.get("volume") or {}).get("type", "sconosciuto")
    lat = c.get("latency_ms") or 0
    res = {}
    for k in settings.PATH_KEYS:
        why = []
        if not c["writable"]:
            why.append("la cartella non e scrivibile")
        if k == "database":
            if t in ("rete", "rimovibile"):
                why.append(f"disco {t}: il database deve stare su un disco interno affidabile")
            if c.get("sqlite_lock_ok") is False:
                why.append("i blocchi di SQLite non funzionano su questo disco")
            if lat > 50:
                why.append(f"latenza alta ({lat:.0f} ms)")
        elif k in ("assets", "exports", "models", "cache", "tools") and lat > 200:
            why.append(f"latenza troppo alta per lavorare ({lat:.0f} ms)")
        if k in ("tools",) and t == "rete":
            why.append("i motori non vanno eseguiti da un disco di rete")
        res[k] = {"ok": not why, "reasons": why}
    if t in ("rete", "rimovibile"):
        res["_note"] = {
            "ok": True,
            "reasons": [
                f"disco {t}: se viene scollegato le categorie che contiene risultano "
                "scollegate fino al ricollegamento (nessun dato viene cancellato)"
            ],
        }
    return res


# ------------------------------------------------------------------------------------------------- spostamento
def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _task(kind, action, source="", dest="", message="") -> str:
    tid = core.uid()
    core.exec(
        "INSERT INTO storage_tasks(id,kind,action,source,dest,status,message,created_at) VALUES(?,?,?,?,?,?,?,?)",
        (tid, kind, action, source, dest, "running", message, core.now()),
    )
    return tid


def _finish(tid, ok, message="", error=None):
    core.exec(
        "UPDATE storage_tasks SET status=?,progress=?,message=?,error=?,finished_at=? WHERE id=?",
        ("done" if ok else "failed", 1.0 if ok else 0, message, error, core.now(), tid),
    )


def tasks(limit=30) -> list[dict]:
    return core.rows("SELECT * FROM storage_tasks ORDER BY created_at DESC LIMIT ?", (limit,))


def task(tid) -> dict:
    t = core.one("SELECT * FROM storage_tasks WHERE id=?", (tid,))
    if not t:
        raise NotFound("Operazione non trovata")
    return t


def write_marker(kind: str, folder: Path, volume: dict | None) -> dict:
    meta = {"kind": kind, "install_id": _install_id(), "created_at": core.now(), "app": "LocalAICreativeStudio"}
    (folder / settings.MARKER).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    root = (volume or {}).get("root") or folder.anchor or "/"
    try:
        rel = str(folder.absolute().relative_to(Path(root)))
    except ValueError:
        rel = ""
    return {
        "marker": True,
        "volume_id": (volume or {}).get("id"),
        "volume_label": (volume or {}).get("label"),
        "volume_root": root,
        "relative": rel,
        "type": (volume or {}).get("type"),
        "since": core.now(),
    }


def move(kind: str, dest: str, background=True, force=False) -> dict:
    """Copia la categoria nella nuova cartella verificando ogni file, poi aggiorna le impostazioni."""
    if kind == "database":
        raise InvalidInput(
            "Il database si sposta con lo Studio chiuso: AGGIORNA.bat -SpostaDati (o il comando move-data)",
            hint="Tienilo su un disco interno: evita dischi rimovibili e cartelle di rete.",
        )
    if kind not in MOVABLE:
        raise InvalidInput("Categoria non valida")
    if kind in _running:
        raise Conflict("Spostamento gia in corso per questa categoria")
    src = settings.path(kind)  # solleva StorageOffline se l'origine non e collegata
    d = Path(dest).expanduser()
    if d.resolve() == src.resolve():
        raise InvalidInput("La destinazione coincide con la cartella attuale")
    try:
        d.resolve().relative_to(src.resolve())
        raise InvalidInput("La destinazione non puo stare dentro la cartella attuale")
    except ValueError:
        pass
    chk = check_location(str(d), kind)
    if not chk["ok_for_kind"] and not force:
        raise InvalidInput(
            "Cartella non adatta: " + "; ".join(chk["suitable"][kind]["reasons"]), details={"check": chk}
        )
    if any(x.name != settings.MARKER for x in d.iterdir()) and not force:
        raise InvalidInput("La cartella di destinazione non e vuota", hint="Scegli una cartella vuota o nuova.")
    files = [f for f in src.rglob("*") if f.is_file() and f.name != settings.MARKER]
    need = sum(f.stat().st_size for f in files)
    if need > shutil.disk_usage(d).free * 0.95:
        raise InvalidInput(f"Spazio insufficiente: servono {need / 1e9:.1f} GB, liberi {chk['free_gb']} GB")
    tid = _task(kind, "move", str(src), str(d), f"{len(files)} file da copiare")
    core.exec("UPDATE storage_tasks SET files_total=?,bytes_total=? WHERE id=?", (len(files), need, tid))
    _running[kind] = tid
    if background:
        threading.Thread(target=_do_move, args=(tid, kind, src, d, files, chk), daemon=True).start()
    else:
        _do_move(tid, kind, src, d, files, chk)
    return task(tid)


def _do_move(tid, kind, src: Path, d: Path, files, chk):
    copied = []
    try:
        done_b = 0
        for i, f in enumerate(files, 1):
            t = d / f.relative_to(src)
            t.parent.mkdir(parents=True, exist_ok=True)
            before = _sha(f)
            shutil.copy2(f, t)
            if _sha(t) != before:
                raise OSError(f"verifica SHA-256 non superata su {t}")
            copied.append(t)
            done_b += f.stat().st_size
            if i % 20 == 0 or i == len(files):
                core.exec(
                    "UPDATE storage_tasks SET files_done=?,bytes_done=?,progress=? WHERE id=?",
                    (i, done_b, i / max(1, len(files)), tid),
                )
        reg = write_marker(kind, d, chk.get("volume"))
        settings.save({"paths": {kind: str(d)}, "storage": {kind: reg}})
        core.audit(None, "storage.move", {"kind": kind, "from": str(src), "to": str(d), "files": len(files)})
        _finish(
            tid,
            True,
            f"{len(files)} file copiati e verificati. La cartella originale ({src}) non e stata "
            "cancellata: eliminala tu quando hai controllato.",
        )
    except Exception as e:  # noqa: BLE001 - copia annullata: impostazioni invariate
        for t in copied:
            try:
                t.unlink()
            except OSError:
                pass
        _finish(tid, False, error=f"Spostamento annullato, impostazioni invariate: {e}")
    finally:
        _running.pop(kind, None)


# ------------------------------------------------------------------------------------------------- ricollegamento
def relink_candidates(kind: str) -> list[dict]:
    """Dove si trova ora la cartella di una categoria scollegata (stesso marcatore su un'altra unita)."""
    conf = settings._configured(kind)
    reg = (settings.load().get("storage") or {}).get(kind) or {}
    if conf is None:
        return []
    iid = (settings.load().get("storage_meta") or {}).get("install_id")
    rel = reg.get("relative")
    if rel is None:
        rel = str(Path(*conf.parts[1:])) if len(conf.parts) > 1 else ""
    out = []
    for v in volumes():
        if not v.get("online"):
            continue
        cand = Path(v["root"]) / rel
        m = cand / settings.MARKER
        try:  # su alcuni volumi (es. partizioni di sistema) anche il solo controllo e vietato
            if os.path.normcase(str(cand)) == os.path.normcase(str(conf)) or not m.is_file():
                continue
            meta = json.loads(m.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if meta.get("kind") == kind and (not iid or meta.get("install_id") == iid):
            out.append(
                {
                    "path": str(cand),
                    "volume": v,
                    "same_volume": bool(reg.get("volume_id")) and v.get("id") == reg.get("volume_id"),
                }
            )
    return out


def relink(kind: str, new_path: str, confirm: bool = False) -> dict:
    """Aggiorna il percorso di una categoria dopo un cambio di lettera o di punto di montaggio (con conferma)."""
    if not confirm:
        raise InvalidInput("Serve la conferma dell'utente per cambiare il percorso dei dati")
    p = Path(new_path).expanduser()
    m = p / settings.MARKER
    if not m.is_file():
        raise InvalidInput(
            "In questa cartella non ci sono i dati dello Studio per questa categoria (marcatore assente)"
        )
    meta = json.loads(m.read_text(encoding="utf-8"))
    iid = (settings.load().get("storage_meta") or {}).get("install_id")
    if meta.get("kind") != kind or (iid and meta.get("install_id") != iid):
        raise InvalidInput("Il marcatore appartiene a un'altra categoria o a un'altra installazione")
    old = settings._configured(kind)
    reg = write_marker(kind, p, volume_of(p))
    reg["marker"] = True
    settings.save({"paths": {kind: str(p)}, "storage": {kind: reg}})
    tid = _task(kind, "relink", str(old or ""), str(p))
    _finish(tid, True, "Percorso aggiornato")
    core.audit(None, "storage.relink", {"kind": kind, "from": str(old), "to": str(p)})
    requeued = requeue_waiting()
    return {"ok": True, "kind": kind, "path": str(p), "requeued_jobs": requeued, "task": task(tid)}


def requeue_waiting() -> int:
    """Rimette in coda i lavori fermi per un disco scollegato, se ora tutte le categorie sono raggiungibili."""
    if any(settings.offline_reason(k) for k in settings.PATH_KEYS):
        return 0
    rows = core.rows("SELECT id,result_json FROM jobs WHERE status='blocked'")
    n = 0
    for r in rows:
        try:
            reason = json.loads(r["result_json"] or "{}").get("reason")
        except ValueError:
            reason = None
        if reason == "disco_scollegato":
            core.exec("UPDATE jobs SET status='queued',error=NULL,finished_at=NULL WHERE id=?", (r["id"],))
            n += 1
    return n


def adopt_unregistered() -> list[str]:
    """Cartelle personalizzate scelte all'installazione (es. -CartellaModelli D:\\Modelli) ancora senza marcatore:
    se sono raggiungibili ricevono il marcatore, cosi da quel momento un disco scollegato viene riconosciuto."""
    done = []
    reg_all = settings.load().get("storage") or {}
    for k in settings.PATH_KEYS:
        conf = settings._configured(k)
        if conf is None or (reg_all.get(k) or {}).get("marker") or k == "database":
            continue
        if settings.offline_reason(k) or not conf.is_dir():
            continue
        try:
            reg = write_marker(k, conf, volume_of(conf))
        except OSError:
            continue
        settings.save({"storage": {k: reg}})
        done.append(k)
    return done
