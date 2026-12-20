import json
from . import core


def get(pid, page_id):
    p = core.one("SELECT * FROM comic_pages WHERE id=? AND project_id=?", (page_id, pid))
    if not p:
        return None
    p["layout"] = json.loads(p["layout_json"])
    p["panels"] = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,))
    p["elements"] = core.rows("SELECT * FROM board_elements WHERE page_id=? ORDER BY z_index", (page_id,))
    from . import comic_layout

    p["geometry"] = comic_layout.page_layout(pid, p)  # poligoni normalizzati anche per i layout v1.20
    p["meta"] = comic_layout.meta(pid)
    p["size_mm"] = list(comic_layout.page_size(pid))
    return p


def snapshot(pid, page_id, reason="manual"):
    data = get(pid, page_id)
    n = core.one("SELECT COALESCE(MAX(revision),0)+1 n FROM board_revisions WHERE page_id=?", (page_id,))["n"]
    i = core.uid()
    core.exec(
        "INSERT INTO board_revisions VALUES(?,?,?,?,?,?,?)",
        (i, pid, page_id, n, json.dumps(data, ensure_ascii=False), reason, core.now()),
    )
    return i


def save_layout(pid, page_id, layout):
    snapshot(pid, page_id, "before-layout")
    core.exec(
        "UPDATE comic_pages SET layout_json=?,updated_at=? WHERE id=? AND project_id=?",
        (json.dumps(layout, ensure_ascii=False), core.now(), page_id, pid),
    )
    return get(pid, page_id)


def save_panel(pid, panel_id, x):
    p = core.one(
        "SELECT p.*,g.project_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE p.id=?",
        (panel_id,),
    )
    if not p or p["project_id"] != pid:
        from .errors import NotFound

        raise NotFound("Vignetta non trovata")
    snapshot(pid, p["page_id"], "before-panel")
    core.exec(
        "UPDATE comic_panels SET prompt=?,caption=?,dialogue_json=?,asset_id=?,updated_at=? WHERE id=?",
        (
            x.get("prompt", p["prompt"]),
            x.get("caption", p["caption"]),
            json.dumps(x.get("dialogue", json.loads(p["dialogue_json"])), ensure_ascii=False),
            x.get("asset_id", p["asset_id"]),
            core.now(),
            panel_id,
        ),
    )
    if x.get("staging") is not None:
        from . import comic_layout, comic_staging

        rtl = comic_layout.meta(pid)["reading_direction"] == "rtl"
        dialogue = x.get("dialogue", json.loads(p["dialogue_json"]))
        comic_staging.save(panel_id, comic_staging.normalize(x["staging"], dialogue, rtl))
    out = core.one("SELECT * FROM comic_panels WHERE id=?", (panel_id,))
    from . import comic_staging

    return {**out, "staging": comic_staging.get(panel_id)}


def element(pid, page_id, x):
    i = x.get("id") or core.uid()
    t = core.now()
    ex = core.one("SELECT * FROM board_elements WHERE id=?", (i,))
    snapshot(pid, page_id, "before-element")
    if ex:
        core.exec(
            "UPDATE board_elements SET panel_id=?,element_type=?,content=?,x=?,y=?,width=?,height=?,z_index=?,style_json=?,updated_at=? WHERE id=?",
            (
                x.get("panel_id"),
                x["element_type"],
                x.get("content", ""),
                x["x"],
                x["y"],
                x["width"],
                x["height"],
                x.get("z_index", 10),
                json.dumps(x.get("style", {})),
                t,
                i,
            ),
        )
    else:
        core.exec(
            "INSERT INTO board_elements VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                i,
                page_id,
                x.get("panel_id"),
                x["element_type"],
                x.get("content", ""),
                x["x"],
                x["y"],
                x["width"],
                x["height"],
                x.get("z_index", 10),
                json.dumps(x.get("style", {})),
                t,
                t,
            ),
        )
    return core.one("SELECT * FROM board_elements WHERE id=?", (i,))


def delete_element(pid, eid):
    e = core.one(
        "SELECT e.*,p.project_id FROM board_elements e JOIN comic_pages p ON p.id=e.page_id WHERE e.id=?",
        (eid,),
    )
    if not e:
        return False
    snapshot(pid, e["page_id"], "before-delete-element")
    core.exec("DELETE FROM board_elements WHERE id=?", (eid,))
    return True


def revisions(page_id):
    return core.rows(
        "SELECT id,revision,reason,created_at FROM board_revisions WHERE page_id=? ORDER BY revision DESC",
        (page_id,),
    )


def restore(pid, page_id, rid):
    r = core.one("SELECT * FROM board_revisions WHERE id=? AND page_id=?", (rid, page_id))
    if not r:
        from .errors import NotFound

        raise NotFound("Revisione non trovata")
    data = json.loads(r["snapshot_json"])
    snapshot(pid, page_id, "before-restore")
    core.exec(
        "UPDATE comic_pages SET layout_json=?,updated_at=? WHERE id=?",
        (json.dumps(data["layout"]), core.now(), page_id),
    )
    core.exec("DELETE FROM board_elements WHERE page_id=?", (page_id,))
    for e in data["elements"]:
        core.exec(
            "INSERT INTO board_elements VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                e["id"],
                page_id,
                e["panel_id"],
                e["element_type"],
                e["content"],
                e["x"],
                e["y"],
                e["width"],
                e["height"],
                e["z_index"],
                e["style_json"],
                e["created_at"],
                core.now(),
            ),
        )
    return get(pid, page_id)
