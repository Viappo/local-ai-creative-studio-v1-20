from . import core, settings


def add(pid, x):
    i = core.uid()
    core.exec(
        """INSERT INTO review_notes(id,project_id,subject_type,subject_id,author,note,status,created_at,resolved_at,priority,category,page_id,panel_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            i,
            pid,
            x["subject_type"],
            x["subject_id"],
            x.get("author") or settings.get("author") or "Autore",
            x["note"],
            "open",
            core.now(),
            None,
            int(x.get("priority", 100)),
            x.get("category", "general"),
            x.get("page_id"),
            x.get("panel_id"),
        ),
    )
    return core.one("SELECT * FROM review_notes WHERE id=?", (i,))


def list_(
    pid,
    subject_type=None,
    subject_id=None,
    status=None,
    category=None,
    priority_max=None,
    page_id=None,
    panel_id=None,
    author=None,
    query=None,
):
    sql = "SELECT * FROM review_notes WHERE project_id=?"
    p = [pid]
    for col, val in [
        ("subject_type", subject_type),
        ("subject_id", subject_id),
        ("status", status),
        ("category", category),
        ("page_id", page_id),
        ("panel_id", panel_id),
        ("author", author),
    ]:
        if val is not None:
            sql += f" AND {col}=?"
            p.append(val)
    if priority_max is not None:
        sql += " AND priority<=?"
        p.append(priority_max)
    if query:
        sql += " AND note LIKE ?"
        p.append("%" + query + "%")
    sql += " ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END,priority ASC,created_at DESC"
    return core.rows(sql, tuple(p))


def resolve(nid):
    core.exec("UPDATE review_notes SET status='resolved',resolved_at=? WHERE id=?", (core.now(), nid))
    return core.one("SELECT * FROM review_notes WHERE id=?", (nid,))


def reopen(nid):
    core.exec("UPDATE review_notes SET status='open',resolved_at=NULL WHERE id=?", (nid,))
    return core.one("SELECT * FROM review_notes WHERE id=?", (nid,))
