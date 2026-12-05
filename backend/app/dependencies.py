"""Dependency Engine (sez. 21): invalidazione mirata degli elementi derivati.

Ogni elemento prodotto (vignetta, ripresa video, take vocale, deliverable, nodo derivato)
registra da cosa dipende. Quando una fonte canonica cambia, vengono marcati 'stale' solo i
discendenti raggiungibili nel grafo, senza rigenerare nulla automaticamente.
"""

from __future__ import annotations

from . import core

STATUS_TABLES = {
    "narrative_node": "narrative_nodes",
    "comic_panel": "comic_panels",
    "voice_take": "voice_takes",
    "video_shot": "video_shots",
    "music_track": "music_tracks",
    "deliverable": "deliverables",
    "anim_sheet": "anim_sheets",
    "anim_background": "anim_backgrounds",
    "anim_keyframe": "anim_keyframes",
}


def link(pid, source_type, source_id, target_type, target_id, rule="regenerate"):
    if not source_id or not target_id:
        return None
    ex = core.one(
        "SELECT id FROM dependencies WHERE project_id=? AND source_type=? AND source_id=? AND target_type=? AND target_id=?",
        (pid, source_type, source_id, target_type, target_id),
    )
    if ex:
        return ex["id"]
    i = core.uid()
    core.exec(
        "INSERT INTO dependencies VALUES(?,?,?,?,?,?,?,?)",
        (i, pid, source_type, source_id, target_type, target_id, rule, core.now()),
    )
    return i


def clear_target(pid, target_type, target_id):
    core.exec(
        "DELETE FROM dependencies WHERE project_id=? AND target_type=? AND target_id=?", (pid, target_type, target_id)
    )


def dependents(pid, source_type, source_ids):
    """Discendenti (transitivi) di una o piu fonti, senza duplicati e senza cicli."""
    seen, out = set(), []
    frontier = [(source_type, s) for s in source_ids]
    while frontier:
        st, sid = frontier.pop()
        for d in core.rows(
            "SELECT target_type,target_id,rule FROM dependencies WHERE project_id=? AND source_type=? AND source_id=?",
            (pid, st, sid),
        ):
            key = (d["target_type"], d["target_id"])
            if key in seen:
                continue
            seen.add(key)
            out.append({"type": d["target_type"], "id": d["target_id"], "rule": d["rule"]})
            frontier.append(key)
    return out


def invalidate(pid, source_type, source_ids):
    items = dependents(pid, source_type, list(source_ids))
    for it in items:
        table = STATUS_TABLES.get(it["type"])
        if table:
            core.exec(f"UPDATE {table} SET status='stale' WHERE id=?", (it["id"],))
    if items:
        core.audit(pid, "dependencies.invalidated", {"source": source_type, "count": len(items)})
    return items


def graph(pid):
    return core.rows("SELECT * FROM dependencies WHERE project_id=? ORDER BY created_at", (pid,))
