import json
from . import core, providers, visual_comics, comics, exporters, comic_export
from . import settings as settings_mod


def panel_workflow(pid, workflow_id=None) -> dict:
    """Workflow da usare per disegnare le vignette: solo workflow di tipo vignetta (immagine). Un workflow video,
    musica o animazione scelto per sbaglio (o rimasto da una versione precedente) viene sostituito dal predefinito."""
    from . import workflow_library

    if workflow_id:
        try:
            wf = workflow_library.get(workflow_id, pid)
            if wf["kind"] == "comic_panel":
                return wf
        except Exception:  # noqa: BLE001
            pass
    return workflow_library.default_for("comic_panel", pid)


def comfy_backend() -> str:
    """Backend reale di ComfyUI (cuda, rocm, cpu) dall'installazione; '' se sconosciuto."""
    try:
        f = settings_mod.path("tools") / "components.lock.json"
        return (json.loads(f.read_text(encoding="utf-8")).get("components", {}).get("comfyui") or {}).get("backend") or ""
    except (OSError, ValueError):
        return ""


def panel_values(timeout: int) -> tuple[dict, int]:
    """Parametri per l'hardware: ComfyUI sulla CPU disegna una vignetta SDXL 896x1152 a 30 passi in oltre mezz'ora,
    quindi su CPU si usa una risoluzione e un numero di passi ridotti e un tempo massimo piu lungo; in modalita GPU
    sicura (--lowvram, attenzione a blocchi) serve piu tempo che in quella normale."""
    from . import comfy_runtime

    if comfy_backend() == "cpu" or comfy_runtime.level() >= 2:
        return {"width": 640, "height": 832, "steps": 18}, max(int(timeout or 0), 3600)
    if comfy_runtime.level() == 1:
        return {}, max(int(timeout or 0), 1800)
    return {}, int(timeout or 900)


def fix_wrong_workflows() -> int:
    """Batch creati con un workflow che non disegna vignette (es. video): annullati, con il motivo."""
    n = 0
    for b in core.rows(
        "SELECT b.id FROM comic_batch_runs b LEFT JOIN visual_workflows w ON w.id=b.workflow_id "
        "WHERE b.status IN ('pending','running','paused','failed') AND (w.kind IS NULL OR w.kind!='comic_panel')"
    ):
        core.exec(
            "UPDATE comic_batch_runs SET status='canceled',finished_at=?,error=? WHERE id=?",
            (core.now(), "Annullato: il workflow scelto non disegna vignette. Premi AVVIA PIPELINE o GENERA INTERO FUMETTO", b["id"]),
        )
        core.exec("UPDATE comic_batch_items SET status='canceled' WHERE batch_id=? AND status!='completed'", (b["id"],))
        n += 1
    return n


def create(pid, workflow_id, settings=None):
    settings = settings or {}
    workflow_id = panel_workflow(pid, workflow_id)["id"]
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
    from . import comfy_runtime

    if not comfy_runtime.ensure_running():
        core.exec(
            "UPDATE comic_batch_runs SET status='paused',error=? WHERE id=?",
            ("ComfyUI non riparte nemmeno sulla CPU: vedi Sistema > Motori > ComfyUI", b["id"]),
        )
        return True
    core.exec(
        "UPDATE comic_batch_items SET status='running',attempts=attempts+1,started_at=? WHERE id=?",
        (core.now(), item["id"]),
    )
    core.exec("UPDATE comic_batch_runs SET current_panel_id=? WHERE id=?", (item["panel_id"], b["id"]))
    try:
        vals, tmo = panel_values(json.loads(b["settings_json"]).get("timeout", 900))
        r = visual_comics.generate_panel(
            b["project_id"],
            item["panel_id"],
            panel_workflow(b["project_id"], b["workflow_id"])["id"],
            tmo,
            values=vals,
        )
        core.exec(
            "UPDATE comic_batch_items SET status='completed',generation_id=?,preview_asset_id=?,finished_at=? WHERE id=?",
            (r["generation_id"], r.get("asset", {}).get("id"), core.now(), item["id"]),
        )
    except Exception as e:
        err = getattr(e, "message", None) or str(e)
        if _held(b["id"]):
            # 1.45: batch messo in pausa o riparazione di ComfyUI in corso mentre la vignetta si disegnava: la vignetta
            # torna in coda e ComfyUI non si riavvia (prima il riavvio automatico partiva in mezzo all'installazione)
            core.exec(
                "UPDATE comic_batch_items SET status='pending',attempts=MAX(0,attempts-1),last_error=? WHERE id=?",
                (err[:300], item["id"]),
            )
            return True
        if comfy_runtime.is_gpu_crash(err) and comfy_runtime.level() < 2 and comfy_runtime.can_restart():
            # la GPU si e bloccata (driver, VRAM, TDR di Windows): modalita piu sicura, riavvio e stessa vignetta
            r = comfy_runtime.degrade(err)
            core.exec(
                "UPDATE comic_batch_items SET status='pending',attempts=MAX(0,attempts-1),last_error=? WHERE id=?",
                (r["message"], item["id"]),
            )
            core.exec(f"UPDATE comic_batch_runs SET status={_KEEP_PAUSE},error=? WHERE id=?", (r["message"], b["id"]))
            return True
        core.exec(
            "UPDATE comic_batch_items SET status='failed',last_error=?,finished_at=? WHERE id=?",
            (err, core.now(), item["id"]),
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
        f"UPDATE comic_batch_runs SET completed_panels=?,failed_panels=?,status={_KEEP_PAUSE} WHERE id=?",
        (done, fail, b["id"]),
    )
    return True


# a fine vignetta il batch torna in coda, ma se nel frattempo l'utente (o una riparazione) l'ha messo in pausa resta in pausa
_KEEP_PAUSE = "CASE WHEN status='paused' THEN 'paused' ELSE 'pending' END"


def _held(bid) -> bool:
    from . import comfy_doctor

    r = core.one("SELECT status FROM comic_batch_runs WHERE id=?", (bid,))
    return bool((r and r["status"] == "paused") or comfy_doctor._repair_state.get("running"))


def reuse_or_create(pid, workflow_id, settings=None):
    """Pipeline: riprende un batch del progetto rimasto a meta (in pausa o in coda) invece di crearne un altro."""
    b = core.one(
        "SELECT id FROM comic_batch_runs WHERE project_id=? AND status IN ('pending','running','paused','failed') "
        "ORDER BY created_at DESC LIMIT 1",
        (pid,),
    )
    if b:
        core.exec("UPDATE comic_batch_items SET status='pending' WHERE batch_id=? AND status IN ('failed','running')", (b["id"],))
        core.exec(
            "UPDATE comic_batch_runs SET status='pending',error=NULL,workflow_id=? WHERE id=?",
            (panel_workflow(pid, workflow_id)["id"], b["id"]),
        )
        core.exec(
            "UPDATE comic_batch_runs SET total_panels=(SELECT COUNT(*) FROM comic_batch_items WHERE batch_id=?) WHERE id=?",
            (b["id"], b["id"]),
        )
        return status(b["id"])
    return create(pid, workflow_id, settings)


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
    from . import comic_pro

    try:
        comic_pro.letter_all(pid)  # didascalie e balloon dalla sceneggiatura (solo sulle tavole senza lettering)
    except Exception:  # noqa: BLE001 - il lettering non deve impedire l'impaginazione
        pass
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
