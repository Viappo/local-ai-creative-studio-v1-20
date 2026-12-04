import json, hashlib
from . import core


def digest(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def get(pid):
    bible = core.one("SELECT * FROM story_bibles WHERE project_id=? ORDER BY version DESC LIMIT 1", (pid,))
    return {
        "bible": bible,
        "characters": core.rows("SELECT * FROM story_characters WHERE project_id=? ORDER BY name", (pid,)),
        "locations": core.rows("SELECT * FROM story_locations WHERE project_id=? ORDER BY name", (pid,)),
        "facts": core.rows("SELECT * FROM story_facts WHERE project_id=? ORDER BY category,fact_key", (pid,)),
    }


def save_bible(pid, x):
    prev = core.one("SELECT * FROM story_bibles WHERE project_id=? ORDER BY version DESC LIMIT 1", (pid,))
    v = (prev["version"] + 1) if prev else 1
    i = core.uid()
    payload = {
        "canon_summary": x.get("canon_summary", ""),
        "themes": x.get("themes", []),
        "tone": x.get("tone", ""),
        "genres": x.get("genres", []),
        "rules": x.get("rules", {}),
    }
    core.exec(
        "INSERT INTO story_bibles VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            pid,
            v,
            prev["id"] if prev else None,
            x.get("title", "Story Bible"),
            payload["canon_summary"],
            json.dumps(payload["themes"], ensure_ascii=False),
            payload["tone"],
            json.dumps(payload["genres"], ensure_ascii=False),
            json.dumps(payload["rules"], ensure_ascii=False),
            "draft",
            digest(payload),
            core.now(),
            None,
        ),
    )
    core.audit(pid, "story_bible.saved", {"id": i, "version": v})
    return core.one("SELECT * FROM story_bibles WHERE id=?", (i,))


def upsert_character(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        """INSERT INTO story_characters(id,project_id,name,role,description,personality_json,motivation,visual_identity_json,continuity_rules_json,status,version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,name) DO UPDATE SET role=excluded.role,description=excluded.description,personality_json=excluded.personality_json,motivation=excluded.motivation,visual_identity_json=excluded.visual_identity_json,continuity_rules_json=excluded.continuity_rules_json,version=story_characters.version+1,updated_at=excluded.updated_at""",
        (
            i,
            pid,
            x["name"],
            x.get("role", ""),
            x.get("description", ""),
            json.dumps(x.get("personality", {}), ensure_ascii=False),
            x.get("motivation", ""),
            json.dumps(x.get("visual_identity", {}), ensure_ascii=False),
            json.dumps(x.get("continuity_rules", []), ensure_ascii=False),
            "active",
            1,
            t,
            t,
        ),
    )
    core.audit(pid, "character.upserted", {"name": x["name"]})
    return core.one("SELECT * FROM story_characters WHERE project_id=? AND name=?", (pid, x["name"]))


def upsert_location(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        """INSERT INTO story_locations VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,name) DO UPDATE SET description=excluded.description,visual_rules_json=excluded.visual_rules_json,continuity_rules_json=excluded.continuity_rules_json,version=story_locations.version+1,updated_at=excluded.updated_at""",
        (
            i,
            pid,
            x["name"],
            x.get("description", ""),
            json.dumps(x.get("visual_rules", {}), ensure_ascii=False),
            json.dumps(x.get("continuity_rules", []), ensure_ascii=False),
            1,
            t,
            t,
        ),
    )
    core.audit(pid, "location.upserted", {"name": x["name"]})
    return core.one("SELECT * FROM story_locations WHERE project_id=? AND name=?", (pid, x["name"]))


def upsert_fact(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        """INSERT INTO story_facts VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,category,fact_key) DO UPDATE SET fact_value=excluded.fact_value,source_type=excluded.source_type,source_id=excluded.source_id,status=excluded.status,updated_at=excluded.updated_at""",
        (
            i,
            pid,
            x["category"],
            x["key"],
            x["value"],
            x.get("source_type"),
            x.get("source_id"),
            "canon",
            t,
            t,
        ),
    )
    return core.one(
        "SELECT * FROM story_facts WHERE project_id=? AND category=? AND fact_key=?",
        (pid, x["category"], x["key"]),
    )


def object_upsert(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        """INSERT INTO story_objects VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,name) DO UPDATE SET description=excluded.description,properties_json=excluded.properties_json,continuity_rules_json=excluded.continuity_rules_json,version=story_objects.version+1,updated_at=excluded.updated_at""",
        (
            i,
            pid,
            x["name"],
            x.get("description", ""),
            json.dumps(x.get("properties", {})),
            json.dumps(x.get("continuity_rules", [])),
            1,
            t,
            t,
        ),
    )
    return core.one("SELECT * FROM story_objects WHERE project_id=? AND name=?", (pid, x["name"]))


def relationship(pid, x):
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO story_relationships VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            pid,
            x["source_type"],
            x["source_id"],
            x["target_type"],
            x["target_id"],
            x["relation"],
            x.get("description", ""),
            "active",
            t,
            t,
        ),
    )
    return core.one("SELECT * FROM story_relationships WHERE id=?", (i,))


def timeline(pid, x):
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO story_timeline VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            pid,
            int(x["ordinal"]),
            x["title"],
            x.get("description", ""),
            x.get("time_label", ""),
            json.dumps(x.get("participants", [])),
            x.get("location_id"),
            "canon",
            t,
            t,
        ),
    )
    return core.one("SELECT * FROM story_timeline WHERE id=?", (i,))


def advanced(pid):
    x = get(pid)
    x["objects"] = core.rows("SELECT * FROM story_objects WHERE project_id=? ORDER BY name", (pid,))
    x["relationships"] = core.rows("SELECT * FROM story_relationships WHERE project_id=? ORDER BY created_at", (pid,))
    x["timeline"] = core.rows("SELECT * FROM story_timeline WHERE project_id=? ORDER BY ordinal", (pid,))
    return x
