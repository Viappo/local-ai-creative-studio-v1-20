import hashlib, json, re, sqlite3
from . import core


def chunk_text(text, size=1000, overlap=150):
    text = (text or "").strip()
    out = []
    pos = 0
    while pos < len(text):
        end = min(len(text), pos + size)
        piece = text[pos:end].strip()
        if piece:
            out.append(piece)
        if end == len(text):
            break
        pos = max(pos + 1, end - overlap)
    return out


def index(pid, source_type, source_id, text):
    count = 0
    for n, piece in enumerate(chunk_text(text)):
        h = hashlib.sha256(piece.encode()).hexdigest()
        i = core.uid()
        try:
            core.exec(
                "INSERT INTO memory_chunks VALUES(?,?,?,?,?,?,?,?)",
                (i, pid, source_type, source_id, n, piece, h, core.now()),
            )
            core.exec("INSERT INTO memory_fts VALUES(?,?,?)", (i, pid, piece))
            count += 1
        except sqlite3.IntegrityError:
            pass  # stesso contenuto gia indicizzato nel progetto
    return count


def rebuild(pid):
    core.exec("DELETE FROM memory_fts WHERE project_id=?", (pid,))
    core.exec("DELETE FROM memory_chunks WHERE project_id=?", (pid,))
    p = core.project(pid)
    n = index(pid, "project", pid, p["concept"] + "\n" + p["style"])
    from . import story

    s = story.get(pid)
    if s["bible"]:
        n += index(pid, "story_bible", s["bible"]["id"], s["bible"]["canon_summary"])
    for c in s["characters"]:
        n += index(
            pid,
            "character",
            c["id"],
            c["name"] + " " + c["role"] + " " + c["description"] + " " + c["motivation"],
        )
    for l in s["locations"]:
        n += index(pid, "location", l["id"], l["name"] + " " + l["description"])
    for f in s["facts"]:
        n += index(pid, "fact", f["id"], f["category"] + " " + f["fact_key"] + " " + f["fact_value"])
    for node in core.nodes(pid):
        if node["status"] == "archived":
            continue
        try:
            c = json.loads(node["content_json"] or "{}")
        except ValueError:
            continue
        body = c.get("text") or c.get("summary") or ""
        if body:
            n += index(pid, "node", node["id"], node["title"] + "\n" + body)
    return n


def search(pid, query, limit=12):
    words = [w for w in re.findall(r"[\w]+", query, flags=re.UNICODE) if len(w) > 1]
    if not words:
        return []
    terms = " OR ".join('"' + w.replace('"', "") + '"' for w in words[:32])
    try:
        return core.rows(
            "SELECT m.* FROM memory_fts f JOIN memory_chunks m ON m.id=f.chunk_id WHERE memory_fts MATCH ? AND f.project_id=? ORDER BY rank LIMIT ?",
            (terms, pid, limit),
        )
    except sqlite3.OperationalError:
        return []
