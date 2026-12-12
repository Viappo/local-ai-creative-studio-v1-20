import json
from . import core, providers, visual_comics, comics, exporters, comic_export


def create(pid, workflow_id, settings=None):
    settings = settings or {}
    pages = core.rows("SELECT id,page_no FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,))
    panels = []
    for p in pages:
        for x in core.rows(
            "SELECT id,panel_no,status,asset_id FROM comic_panels WHERE page_id=? ORDER BY panel_no",
            (p["id"],),
        ):
            if settings.get("skip_generated", True) and x["asset_id"] and x["status"] == "generated":
                continue
            panels.append((p, x))
    bid = core.uid()
    t = core.now()
    priority = int(settings.get("priority", 100))
    core.exec(
        "INSERT INTO comic_batch_runs(id,project_id,workflow_id,status,total_panels,completed_panels,failed_panels,current_panel_id,settings_json,error,created_at,started_at,finished_at,priority) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            bid,
            pid,
            workflow_id,
            "pending",
            len(panels),
            0,
            0,
            None,
            json.dumps(settings),
            None,
            t,
            None,
            None,
            priority,
        ),
    )
    for n, (p, x) in enumerate(panels):
        core.exec(
            "INSERT INTO comic_batch_items(id,batch_id,page_id,panel_id,ordinal,status,attempts,last_error,generation_id,created_at,started_at,finished_at,priority,preview_asset_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (core.uid(), bid, p["id"], x["id"], n, "pending", 0, None, None, t, None, None, priority, None),
        )
    core.audit(pid, "comic_batch.created", {"batch_id": bid, "panels": len(panels)})
    return status(bid)


def status(bid):
    b = core.one("SELECT * FROM comic_batch_runs WHERE id=?", (bid,))
    if not b:
        from .errors import NotFound

        raise NotFound("Batch non trovato")
    b["items"] = core.rows(
        """SELECT i.*,p.panel_no,g.page_no FROM comic_batch_items i JOIN comic_panels p ON p.id=i.panel_id JOIN comic_pages g ON g.id=i.page_id WHERE i.batch_id=? ORDER BY i.ordinal""",
        (bid,),
    )
    return b


def list_(pid):
    return core.rows("SELECT * FROM comic_batch_runs WHERE project_id=? ORDER BY created_at DESC", (pid,))


def pause(bid):
    core.exec("UPDATE comic_batch_runs SET status='paused' WHERE id=? AND status IN ('pending','running')", (bid,))
    return status(bid)


def resume(bid):
    core.exec(
        "UPDATE comic_batch_runs SET status='pending',error=NULL WHERE id=? AND status IN ('paused','failed')",
        (bid,),
    )
    return status(bid)


def cancel(bid):
    if not core.one("SELECT id FROM comic_batch_runs WHERE id=?", (bid,)):
        from .errors import NotFound

        raise NotFound("Batch non trovato")
    core.exec("UPDATE comic_batch_runs SET status='canceled',finished_at=? WHERE id=?", (core.now(), bid))
    core.exec("UPDATE comic_batch_items SET status='canceled' WHERE batch_id=? AND status='pending'", (bid,))
    providers.comfyui().cancel(bid)
    return status(bid)


def retry_failed(bid):
    core.exec(
        "UPDATE comic_batch_items SET status='pending',last_error=NULL WHERE batch_id=? AND status='failed'",
        (bid,),
    )
    core.exec("UPDATE comic_batch_runs SET status='pending',error=NULL,failed_panels=0 WHERE id=?", (bid,))
    return status(bid)


def process_one():
    with core.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        b = c.execute(
            "SELECT * FROM comic_batch_runs WHERE status='pending' ORDER BY priority ASC,created_at LIMIT 1"
        ).fetchone()
        if not b:
            c.commit()
            return False
        c.execute(
            "UPDATE comic_batch_runs SET status='running',started_at=COALESCE(started_at,?) WHERE id=?",
            (core.now(), b["id"]),
        )
        c.commit()
        b = dict(b)
    item = core.one(
        "SELECT * FROM comic_batch_items WHERE batch_id=? AND status='pending' ORDER BY priority ASC,ordinal LIMIT 1",
        (b["id"],),
    )
    if not item:
        done = core.one("SELECT COUNT(*) n FROM comic_batch_items WHERE batch_id=? AND status='completed'", (b["id"],))[
            "n"
        ]
        fail = core.one("SELECT COUNT(*) n FROM comic_batch_items WHERE batch_id=? AND status='failed'", (b["id"],))[
            "n"
        ]
        state = "completed" if fail == 0 else "completed_with_errors"
        core.exec(
            "UPDATE comic_batch_runs SET status=?,completed_panels=?,failed_panels=?,current_panel_id=NULL,finished_at=? WHERE id=?",
            (state, done, fail, core.now(), b["id"]),
        )
        compose_all(b["project_id"])
        comic_export.export_all(b["project_id"])
        return True
    core.exec(
        "UPDATE comic_batch_items SET status='running',attempts=attempts+1,started_at=? WHERE id=?",
        (core.now(), item["id"]),
    )
    core.exec("UPDATE comic_batch_runs SET current_panel_id=? WHERE id=?", (item["panel_id"], b["id"]))
    try:
        r = visual_comics.generate_panel(
            b["project_id"],
            item["panel_id"],
            b["workflow_id"],
            json.loads(b["settings_json"]).get("timeout", 900),
        )
        core.exec(
            "UPDATE comic_batch_items SET status='completed',generation_id=?,preview_asset_id=?,finished_at=? WHERE id=?",
            (r["generation_id"], r.get("asset", {}).get("id"), core.now(), item["id"]),
        )
    except Exception as e:
        core.exec(
            "UPDATE comic_batch_items SET status='failed',last_error=?,finished_at=? WHERE id=?",
            (str(e), core.now(), item["id"]),
        )
    done = core.one("SELECT COUNT(*) n FROM comic_batch_items WHERE batch_id=? AND status='completed'", (b["id"],))["n"]
    fail = core.one("SELECT COUNT(*) n FROM comic_batch_items WHERE batch_id=? AND status='failed'", (b["id"],))["n"]
    if done == 0 and fail >= 3:
        # le prime vignette falliscono tutte: e un problema di ComfyUI o dei modelli, non della singola vignetta.
        # Il batch si mette in pausa (si riprende con RIPRENDI o GENERA FUMETTO BATCH) invece di fallire 32 volte.
        err = core.one(
            "SELECT last_error FROM comic_batch_items WHERE batch_id=? AND status='failed' ORDER BY finished_at DESC LIMIT 1",
            (b["id"],),
        )["last_error"]
        core.exec("UPDATE comic_batch_items SET status='pending' WHERE batch_id=? AND status='failed'", (b["id"],))
        core.exec(
            "UPDATE comic_batch_runs SET completed_panels=0,failed_panels=?,status='paused',error=? WHERE id=?",
            (fail, f"Le prime {fail} vignette non sono state disegnate: {err}", b["id"]),
        )
        return True
    core.exec(
        "UPDATE comic_batch_runs SET completed_panels=?,failed_panels=?,status='pending' WHERE id=?",
        (done, fail, b["id"]),
    )
    return True


def drawing_problem(pid):
    """Vignette senza disegno e ultimo errore del batch (None se sono tutte disegnate)."""
    row = core.one(
        "SELECT COUNT(*) n, SUM(CASE WHEN p.asset_id IS NULL THEN 1 ELSE 0 END) m "
        "FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE g.project_id=?",
        (pid,),
    )
    total, missing = row["n"] or 0, row["m"] or 0
    if not total or not missing:
        return None
    b = core.one("SELECT id,status,error FROM comic_batch_runs WHERE project_id=? ORDER BY created_at DESC LIMIT 1", (pid,))
    err = b["error"] if b else None
    if b and not err:
        e = core.one(
            "SELECT last_error FROM comic_batch_items WHERE batch_id=? AND last_error IS NOT NULL "
            "ORDER BY finished_at DESC LIMIT 1",
            (b["id"],),
        )
        err = e["last_error"] if e else None
    return {"missing": missing, "total": total, "error": err, "batch_status": b["status"] if b else None}


def compose_all(pid):
    for p in core.rows("SELECT id FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,)):
        try:
            f = comics.compose(pid, p["id"])
            exporters.register(pid, "comic_page", "Comic page", f)
        except Exception:
            pass


def set_priority(bid, priority):
    core.exec("UPDATE comic_batch_runs SET priority=? WHERE id=?", (int(priority), bid))
    core.exec("UPDATE comic_batch_items SET priority=? WHERE batch_id=? AND status='pending'", (int(priority), bid))
    return status(bid)


def set_item_priority(bid, item_id, priority):
    core.exec("UPDATE comic_batch_items SET priority=? WHERE id=? AND batch_id=?", (int(priority), item_id, bid))
    return status(bid)


def queue_view():
    return core.rows(
        "SELECT id,project_id,status,priority,total_panels,completed_panels,failed_panels,created_at FROM comic_batch_runs WHERE status IN ('pending','running','paused') ORDER BY CASE status WHEN 'running' THEN 0 ELSE 1 END,priority,created_at"
    )
