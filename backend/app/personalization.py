import json
from . import core


def save(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        """INSERT INTO personalization_profiles VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET display_name=excluded.display_name,traits_json=excluded.traits_json,quirks_json=excluded.quirks_json,occasions_json=excluded.occasions_json,relationship_notes=excluded.relationship_notes,cover_title=excluded.cover_title,cover_subtitle=excluded.cover_subtitle,cover_style=excluded.cover_style,updated_at=excluded.updated_at""",
        (
            i,
            pid,
            x["display_name"],
            json.dumps(x.get("traits", []), ensure_ascii=False),
            json.dumps(x.get("quirks", []), ensure_ascii=False),
            json.dumps(x.get("occasions", []), ensure_ascii=False),
            x.get("relationship_notes", ""),
            x.get("cover_title"),
            x.get("cover_subtitle"),
            x.get("cover_style", "bookstore"),
            t,
            t,
        ),
    )
    core.audit(pid, "personalization.saved", {"display_name": x["display_name"]})
    return get(pid)


def get(pid):
    return core.one("SELECT * FROM personalization_profiles WHERE project_id=?", (pid,))


def visual_identity(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        "INSERT INTO visual_identities VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            pid,
            x.get("character_id"),
            x["name"],
            json.dumps(x.get("reference_asset_ids", [])),
            x.get("identity_prompt", ""),
            x.get("negative_prompt", ""),
            json.dumps(x.get("wardrobe", [])),
            json.dumps(x.get("palette", [])),
            int(x.get("approved", False)),
            t,
            t,
        ),
    )
    if x.get("character_id"):
        from . import dependencies

        dependencies.link(pid, "character", x["character_id"], "visual_identity", i, "review", "visual")
    return core.one("SELECT * FROM visual_identities WHERE id=?", (i,))
