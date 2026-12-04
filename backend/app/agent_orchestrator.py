import json
from . import core, ai, advanced_memory, story, assets, review_notes
from .errors import InvalidInput, NotFound

DEFAULTS = [
    ("Creative Director", "creative strategy", ["memory_search", "story_read"]),
    ("Production Manager", "planning and delivery", ["memory_search", "enqueue"]),
    ("Continuity Supervisor", "canon and continuity", ["memory_search", "story_read", "review_note"]),
    ("Asset Librarian", "asset organization", ["asset_search", "asset_tag"]),
    ("Revision Planner", "safe scoped changes", ["memory_search", "review_note"]),
    ("Quality Controller", "quality validation", ["story_read", "asset_search", "review_note"]),
    ("Export Supervisor", "export readiness", ["asset_search", "review_note"]),
]


def seed():
    t = core.now()
    for name, role, tools in DEFAULTS:
        core.exec(
            "INSERT OR IGNORE INTO agent_definitions(id,name,role,system_prompt,tools_json,input_schema_json,output_schema_json,enabled,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                core.uid(),
                name,
                role,
                f"You are {name}. Work only from supplied project evidence. Propose tools; do not claim execution.",
                json.dumps(tools),
                "{}",
                "{}",
                1,
                t,
                t,
            ),
        )


def agents():
    seed()
    return core.rows("SELECT * FROM agent_definitions WHERE enabled=1 ORDER BY name")


def session(pid, title="Chat progetto"):
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO chat_sessions(id,project_id,title,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
        (i, pid, title, "active", t, t),
    )
    return core.one("SELECT * FROM chat_sessions WHERE id=?", (i,))


def sessions(pid):
    return core.rows("SELECT * FROM chat_sessions WHERE project_id=? ORDER BY updated_at DESC", (pid,))


def messages(sid):
    return core.rows("SELECT * FROM chat_messages WHERE session_id=? ORDER BY created_at", (sid,))


def add_message(sid, role, content, agent=None, ctx=None):
    i = core.uid()
    core.exec(
        "INSERT INTO chat_messages VALUES(?,?,?,?,?,?,?)",
        (i, sid, role, content, agent, json.dumps(ctx or {}, ensure_ascii=False), core.now()),
    )
    core.exec("UPDATE chat_sessions SET updated_at=? WHERE id=?", (core.now(), sid))
    return i


def choose(text):
    t = text.lower()
    if any(x in t for x in ["continuit", "coeren", "canone"]):
        return "Continuity Supervisor"
    if any(x in t for x in ["asset", "immagine", "file", "tag"]):
        return "Asset Librarian"
    if any(x in t for x in ["qualità", "controll", "errore"]):
        return "Quality Controller"
    if any(x in t for x in ["export", "pdf", "cbz"]):
        return "Export Supervisor"
    if any(x in t for x in ["modifica", "riscrivi", "cambia", "taglia"]):
        return "Revision Planner"
    if any(x in t for x in ["piano", "produzione", "batch"]):
        return "Production Manager"
    return "Creative Director"


def context(pid, text):
    return {
        "project": core.project(pid),
        "story": story.get(pid),
        "memory": advanced_memory.hybrid(pid, text, 10),
        "assets": assets.listing(pid)[:20],
    }


def chat(pid, sid, text):
    if not core.one("SELECT id FROM chat_sessions WHERE id=? AND project_id=?", (sid, pid)):
        raise NotFound("Sessione di chat non trovata per questo progetto")
    seed()
    add_message(sid, "user", text)
    name = choose(text)
    a = core.one("SELECT * FROM agent_definitions WHERE name=?", (name,))
    ctx = context(pid, text)
    schema = {
        "type": "object",
        "properties": {
            "answer": {"type": "string"},
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "tool": {"type": "string"},
                        "args": {"type": "object"},
                        "reason": {"type": "string"},
                    },
                    "required": ["tool", "args", "reason"],
                },
            },
        },
        "required": ["answer", "actions"],
    }
    rid = core.uid()
    core.exec(
        "INSERT INTO agent_runs VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            rid,
            pid,
            sid,
            a["id"],
            "running",
            json.dumps({"text": text}, ensure_ascii=False),
            None,
            None,
            None,
            core.now(),
            None,
        ),
    )
    try:
        result = ai.structured(
            a["system_prompt"],
            "Rispondi in italiano. Strumenti proponibili: memory_search, story_read, review_note, asset_tag, enqueue, "
            "write_units, pipeline_start, quality_run.\nREQUEST:\n"
            + text
            + "\nCONTEXT:\n"
            + json.dumps(ctx, ensure_ascii=False, default=str),
            schema,
            project_id=pid,
        )
        core.exec(
            "UPDATE agent_runs SET status='completed',plan_json=?,output_json=?,finished_at=? WHERE id=?",
            (json.dumps(result.get("actions", [])), json.dumps(result), core.now(), rid),
        )
        for act in result.get("actions", []):
            core.exec(
                "INSERT INTO agent_actions VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    core.uid(),
                    rid,
                    act["tool"],
                    json.dumps(act["args"]),
                    "proposed",
                    None,
                    None,
                    core.now(),
                    None,
                ),
            )
        add_message(
            sid,
            "assistant",
            result["answer"],
            name,
            {"run_id": rid, "sources": [x["id"] for x in ctx["memory"]]},
        )
        return {
            "message": result["answer"],
            "agent": name,
            "run_id": rid,
            "actions": core.rows("SELECT * FROM agent_actions WHERE run_id=?", (rid,)),
        }
    except Exception as e:
        core.exec(
            "UPDATE agent_runs SET status='failed',error=?,finished_at=? WHERE id=?",
            (str(e), core.now(), rid),
        )
        raise


def execute(action_id):
    a = core.one(
        "SELECT aa.*,ar.project_id FROM agent_actions aa JOIN agent_runs ar ON ar.id=aa.run_id WHERE aa.id=?",
        (action_id,),
    )
    if not a:
        raise NotFound("Azione non trovata")
    if a["status"] == "executed":
        raise InvalidInput("Azione gia eseguita")
    args = json.loads(a["args_json"])
    result = {}
    if a["tool_name"] == "review_note":
        result = review_notes.add(
            a["project_id"],
            {
                "subject_type": args.get("subject_type", "project"),
                "subject_id": args.get("subject_id", a["project_id"]),
                "note": args["note"],
                "category": args.get("category", "general"),
                "priority": args.get("priority", 100),
            },
        )
    elif a["tool_name"] == "asset_tag":
        assets.tag(args["asset_id"], args["tag"])
        result = {"ok": True}
    elif a["tool_name"] == "enqueue":
        result = core.enqueue(a["project_id"], args.get("queue", "text-high"), args.get("type", "agent_task"), args)
    elif a["tool_name"] == "write_units":
        from . import writer

        result = writer.write_units(a["project_id"], True, args.get("limit"))
    elif a["tool_name"] == "pipeline_start":
        from . import pipelines

        result = pipelines.start(a["project_id"])
    elif a["tool_name"] == "quality_run":
        from . import quality

        result = quality.run(a["project_id"])
    elif a["tool_name"] == "memory_search":
        result = {"results": advanced_memory.hybrid(a["project_id"], args.get("query") or args.get("q") or "", 8)}
    else:
        result = {"read_only": True, "tool": a["tool_name"]}
    core.exec(
        "UPDATE agent_actions SET status='executed',result_json=?,executed_at=? WHERE id=?",
        (json.dumps(result, ensure_ascii=False), core.now(), action_id),
    )
    return result
