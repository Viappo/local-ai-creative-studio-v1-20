from pathlib import Path
import hashlib, json, mimetypes, shutil
from . import core


def classify(filename, content_type=""):
    ext = Path(filename).suffix.lower()
    ct = (content_type or "").lower()
    if ct.startswith("image/") or ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff"}:
        return "image"
    if ct.startswith("video/") or ext in {".mp4", ".mov", ".mkv", ".webm", ".avi"}:
        return "video"
    if ct.startswith("audio/") or ext in {".wav", ".mp3", ".flac", ".ogg", ".m4a"}:
        return "audio"
    if ext in {".pdf", ".docx", ".txt", ".md", ".rtf", ".odt", ".epub"}:
        return "document"
    if ext in {
        ".gd",
        ".tscn",
        ".tres",
        ".godot",
        ".py",
        ".rs",
        ".go",
        ".js",
        ".ts",
        ".json",
        ".yaml",
        ".yml",
    }:
        return "source"
    return "other"


def safe_name(name):
    return "".join(c if c.isalnum() or c in "._- " else "_" for c in Path(name).name).strip() or "asset.bin"


def ingest(pid, filename, data, content_type=None, license_name="user-provided", metadata=None):
    if not core.project(pid):
        raise ValueError("Progetto inesistente")
    sha = hashlib.sha256(data).hexdigest()
    existing = core.one("SELECT * FROM assets WHERE project_id=? AND sha256=?", (pid, sha))
    if existing:
        return {**existing, "deduplicated": True}
    aid = core.uid()
    typ = classify(filename, content_type or "")
    folder = core.AS / pid / typ
    folder.mkdir(parents=True, exist_ok=True)
    name = safe_name(filename)
    path = folder / f"{aid[:8]}_{name}"
    path.write_bytes(data)
    mime = content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
    meta = metadata or {}
    core.exec(
        "INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            aid,
            pid,
            typ,
            name,
            core.relpath(path),
            sha,
            len(data),
            mime,
            license_name,
            "active",
            json.dumps(meta, ensure_ascii=False),
            core.now(),
        ),
    )
    vid = core.uid()
    core.exec(
        "INSERT INTO asset_versions VALUES(?,?,?,?,?,?,?,?,?)",
        (
            vid,
            aid,
            1,
            None,
            core.relpath(path),
            sha,
            len(data),
            json.dumps(meta, ensure_ascii=False),
            core.now(),
        ),
    )
    core.audit(pid, "asset.ingested", {"asset_id": aid, "name": name, "sha256": sha, "type": typ})
    return core.one("SELECT * FROM assets WHERE id=?", (aid,))


def listing(pid, typ=None):
    return core.rows(
        "SELECT * FROM assets WHERE project_id=? AND (? IS NULL OR type=?) ORDER BY created_at DESC",
        (pid, typ, typ),
    )


def attach(asset_id, owner_type, owner_id, role, metadata=None):
    i = core.uid()
    core.exec(
        "INSERT INTO asset_references VALUES(?,?,?,?,?,?,?,?)",
        (
            i,
            asset_id,
            owner_type,
            owner_id,
            role,
            0,
            json.dumps(metadata or {}, ensure_ascii=False),
            core.now(),
        ),
    )
    return core.one("SELECT * FROM asset_references WHERE id=?", (i,))


def remove(asset_id):
    a = core.one("SELECT * FROM assets WHERE id=?", (asset_id,))
    if not a:
        return False
    core.exec("UPDATE assets SET status='deleted' WHERE id=?", (asset_id,))
    core.audit(a["project_id"], "asset.deleted", {"asset_id": asset_id})
    return True


def tag(asset_id, value):
    core.exec("INSERT OR IGNORE INTO asset_tags VALUES(?,?,?)", (asset_id, value.strip().lower(), core.now()))


def untag(asset_id, value):
    core.exec("DELETE FROM asset_tags WHERE asset_id=? AND tag=?", (asset_id, value.strip().lower()))


def search(pid, q=None, typ=None, tag_value=None, status="active"):
    sql = "SELECT DISTINCT a.* FROM assets a LEFT JOIN asset_tags t ON t.asset_id=a.id WHERE a.project_id=?"
    p = [pid]
    if status:
        sql += " AND a.status=?"
        p.append(status)
    if typ:
        sql += " AND a.type=?"
        p.append(typ)
    if tag_value:
        sql += " AND t.tag=?"
        p.append(tag_value.lower())
    if q:
        sql += " AND (a.name LIKE ? OR a.metadata_json LIKE ? OR t.tag LIKE ?)"
        p += ["%" + q + "%"] * 3
    sql += " ORDER BY a.created_at DESC"
    return core.rows(sql, tuple(p))


def collection(pid, name, description=""):
    i = core.uid()
    core.exec(
        "INSERT OR IGNORE INTO asset_collections(id,project_id,name,description,created_at) VALUES(?,?,?,?,?)",
        (i, pid, name, description, core.now()),
    )
    return core.one("SELECT * FROM asset_collections WHERE project_id=? AND name=?", (pid, name))


def add_collection(cid, aid, ordinal=0):
    core.exec("INSERT OR REPLACE INTO asset_collection_items VALUES(?,?,?)", (cid, aid, ordinal))


def lineage(pid, parent, child, relation="derived"):
    i = core.uid()
    core.exec("INSERT INTO asset_lineage VALUES(?,?,?,?,?,?)", (i, pid, parent, child, relation, core.now()))
    return i


def tags(pid):
    return core.rows(
        "SELECT t.tag,COUNT(*) count FROM asset_tags t JOIN assets a ON a.id=t.asset_id WHERE a.project_id=? GROUP BY t.tag ORDER BY count DESC,t.tag",
        (pid,),
    )


def collections(pid):
    return core.rows(
        "SELECT c.*,COUNT(i.asset_id) item_count FROM asset_collections c LEFT JOIN asset_collection_items i ON i.collection_id=c.id WHERE c.project_id=? GROUP BY c.id ORDER BY c.name",
        (pid,),
    )


def collection_items(cid):
    return core.rows(
        "SELECT a.*,i.ordinal FROM asset_collection_items i JOIN assets a ON a.id=i.asset_id WHERE i.collection_id=? ORDER BY i.ordinal,a.name",
        (cid,),
    )


def lineage_for(aid):
    return {
        "parents": core.rows(
            "SELECT l.*,a.name parent_name FROM asset_lineage l JOIN assets a ON a.id=l.parent_asset_id WHERE l.child_asset_id=?",
            (aid,),
        ),
        "children": core.rows(
            "SELECT l.*,a.name child_name FROM asset_lineage l JOIN assets a ON a.id=l.child_asset_id WHERE l.parent_asset_id=?",
            (aid,),
        ),
    }
