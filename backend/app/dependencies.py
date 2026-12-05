"""Dependency Engine (sez. 21): invalidazione mirata degli elementi derivati.

Ogni elemento prodotto (vignetta, ripresa, fotogramma di storyboard, take vocale, disegno del model sheet, copertina,
export...) registra da cosa dipende e per quale *aspetto* (visivo, testo, audio). Quando una fonte canonica cambia:

- si calcola l'impatto prima di applicarlo (anteprima, nessuna scrittura);
- vengono marcati "da aggiornare" solo i discendenti raggiungibili per gli aspetti cambiati (cambiare il carattere
  di un personaggio non tocca le sue vignette, cambiarne l'aspetto non tocca i capitoli);
- ogni marcatura conserva il motivo (cosa e cambiato, quando) e lo stato precedente;
- la rigenerazione rifa solo gli elementi marcati, nell'ordine giusto; gli elementi "da rivedere" (testi) si
  confermano a mano.
"""

from __future__ import annotations

import json

from . import core
from .errors import InvalidInput, NotFound

ASPECTS = ("visual", "text", "audio", "any")
# tipo -> (tabella con colonna status o None, etichetta, mezzo)
TYPES = {
    "narrative_node": ("narrative_nodes", "Testo (scena o capitolo)", "testo"),
    "screenplay_scene": ("screenplay_scenes", "Scena della sceneggiatura", "video"),
    "comic_panel": ("comic_panels", "Vignetta", "fumetto"),
    "cover": (None, "Copertina", "libro"),
    "visual_identity": (None, "Identita visiva (Character Bible)", "fumetto"),
    "storyboard_frame": (None, "Fotogramma di storyboard", "video"),
    "video_shot": ("video_shots", "Inquadratura video", "video"),
    "voice_take": ("voice_takes", "Take vocale", "audio"),
    "music_track": ("music_tracks", "Brano", "musica"),
    "anim_sheet": ("anim_sheets", "Disegno del model sheet", "animazione"),
    "anim_background": ("anim_backgrounds", "Sfondo", "animazione"),
    "anim_keyframe": ("anim_keyframes", "Keyframe", "animazione"),
    "game_portrait": ("game_portraits", "Ritratto di gioco", "gioco"),
    "game_npc": (None, "NPC di gioco", "gioco"),
    "deliverable": ("deliverables", "Export", "export"),
}
STATUS_TABLES = {k: v[0] for k, v in TYPES.items() if v[0]}  # compatibilita
# aspetti toccati da ciascun campo di un personaggio (gli altri campi non invalidano nulla)
CHARACTER_FIELDS = {
    "name": ("visual", "text", "audio"),
    "description": ("visual", "text"),
    "visual_identity_json": ("visual",),
    "role": ("text",),
    "personality_json": ("text", "audio"),
    "motivation": ("text",),
    "continuity_rules_json": ("text", "visual"),
}
LOCATION_FIELDS = {
    "name": ("visual", "text"),
    "description": ("visual", "text"),
    "visual_rules_json": ("visual",),
    "continuity_rules_json": ("text", "visual"),
}
# ordine di rigenerazione: prima cio da cui dipendono gli altri
REGEN_ORDER = [
    "visual_identity",
    "anim_sheet",
    "anim_background",
    "storyboard_frame",
    "comic_panel",
    "anim_keyframe",
    "video_shot",
    "voice_take",
    "music_track",
    "cover",
    "game_portrait",
    "deliverable",
    "screenplay_scene",
    "narrative_node",
]
REVIEW_ONLY = {
    "narrative_node",
    "screenplay_scene",
    "visual_identity",
    "deliverable",
    "cover",
    "game_npc",
    "music_track",
}


def link(pid, source_type, source_id, target_type, target_id, rule="regenerate", aspect="any"):
    if not source_id or not target_id:
        return None
    if aspect not in ASPECTS:
        raise ValueError(f"aspetto non valido: {aspect}")
    ex = core.one(
        "SELECT id,aspect FROM dependencies WHERE project_id=? AND source_type=? AND source_id=? AND target_type=? "
        "AND target_id=?",
        (pid, source_type, source_id, target_type, target_id),
    )
    if ex:
        if ex["aspect"] != aspect and ex["aspect"] != "any":
            core.exec("UPDATE dependencies SET aspect='any' WHERE id=?", (ex["id"],))  # piu aspetti = tutti
        return ex["id"]
    i = core.uid()
    core.exec(
        "INSERT INTO dependencies(id,project_id,source_type,source_id,target_type,target_id,rule,created_at,aspect) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        (i, pid, source_type, source_id, target_type, target_id, rule, core.now(), aspect),
    )
    return i


def clear_target(pid, target_type, target_id):
    core.exec(
        "DELETE FROM dependencies WHERE project_id=? AND target_type=? AND target_id=?", (pid, target_type, target_id)
    )


def dependents(pid, source_type, source_ids, aspects=None):
    """Discendenti (transitivi) di una o piu fonti, senza duplicati e senza cicli.

    Gli aspetti filtrano solo il primo passo: un derivato invalidato invalida per intero i suoi derivati."""
    aspects = set(aspects) if aspects else None
    seen, out = set(), []
    frontier = [(source_type, s, 0, None) for s in source_ids]
    while frontier:
        st, sid, depth, via = frontier.pop(0)
        for d in core.rows(
            "SELECT target_type,target_id,rule,aspect FROM dependencies WHERE project_id=? AND source_type=? "
            "AND source_id=?",
            (pid, st, sid),
        ):
            if depth == 0 and aspects is not None and d["aspect"] != "any" and d["aspect"] not in aspects:
                continue
            key = (d["target_type"], d["target_id"])
            if key in seen or key == (source_type, sid):
                continue
            seen.add(key)
            out.append(
                {
                    "type": d["target_type"],
                    "id": d["target_id"],
                    "rule": d["rule"],
                    "aspect": d["aspect"],
                    "depth": depth + 1,
                    "via": via or {"type": st, "id": sid},
                }
            )
            frontier.append((d["target_type"], d["target_id"], depth + 1, {"type": st, "id": sid}))
    return out


def _status(pid, typ, iid):
    table = STATUS_TABLES.get(typ)
    if not table:
        return None
    r = core.one(f"SELECT status FROM {table} WHERE id=?", (iid,))
    return r["status"] if r else None


def _mark(pid, typ, iid, source_type, source_id, rule, event_id, reason):
    prev = _status(pid, typ, iid)
    table = STATUS_TABLES.get(typ)
    if table and prev is None:
        return False  # elemento eliminato nel frattempo
    if table and prev != "stale":
        core.exec(f"UPDATE {table} SET status='stale' WHERE id=?", (iid,))
    core.exec(
        "INSERT INTO stale_marks(id,project_id,target_type,target_id,source_type,source_id,event_id,rule,prev_status,"
        "reason,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (core.uid(), pid, typ, iid, source_type, source_id, event_id, rule, prev, reason, core.now()),
    )
    return True


def invalidate(pid, source_type, source_ids, aspects=None, reason="", dry_run=False):
    """Marca 'da aggiornare' i derivati delle fonti per gli aspetti indicati (None = tutti)."""
    if aspects is not None:
        aspects = [a for a in aspects if a in ASPECTS]
        if not aspects:
            return []
    items = dependents(pid, source_type, list(source_ids), aspects)
    if dry_run or not items:
        return items
    eid = core.uid()
    reason = reason or f"modifica di {label(pid, source_type, list(source_ids)[0]) if source_ids else source_type}"
    done = []
    for it in items:
        if _mark(pid, it["type"], it["id"], it["via"]["type"], it["via"]["id"], it["rule"], eid, reason):
            done.append(it)
    summary = {}
    for it in done:
        summary[it["type"]] = summary.get(it["type"], 0) + 1
    core.exec(
        "INSERT INTO dependency_events VALUES(?,?,?,?,?,?,?,?)",
        (
            eid,
            pid,
            source_type,
            ",".join(source_ids),
            json.dumps(aspects or ["any"]),
            reason,
            json.dumps(summary),
            core.now(),
        ),
    )
    core.audit(pid, "dependencies.invalidated", {"source": source_type, "count": len(done), "aspects": aspects})
    return done


def mark_items(pid, items, source_type, source_id, reason):
    """Marca direttamente alcuni elementi (es. take che contengono un termine di pronuncia cambiato) e i loro derivati."""
    eid = core.uid()
    out = []
    for typ, iid in items:
        if _mark(pid, typ, iid, source_type, source_id, "regenerate", eid, reason):
            out.append({"type": typ, "id": iid, "rule": "regenerate"})
            for d in dependents(pid, typ, [iid]):
                if _mark(pid, d["type"], d["id"], typ, iid, d["rule"], eid, reason):
                    out.append(d)
    if out:
        summary = {}
        for it in out:
            summary[it["type"]] = summary.get(it["type"], 0) + 1
        core.exec(
            "INSERT INTO dependency_events VALUES(?,?,?,?,?,?,?,?)",
            (eid, pid, source_type, source_id, '["any"]', reason, json.dumps(summary), core.now()),
        )
    return out


def changed_aspects(before: dict, after: dict, fields: dict) -> list[str]:
    asp = set()
    for f, a in fields.items():
        if (before or {}).get(f) != (after or {}).get(f):
            asp.update(a)
    return sorted(asp)


def character_changed(pid, before: dict | None, after: dict) -> list:
    if not before:
        return []
    asp = changed_aspects(before, after, CHARACTER_FIELDS)
    if not asp:
        return []
    fields = [f.replace("_json", "") for f in CHARACTER_FIELDS if before.get(f) != after.get(f)]
    return invalidate(
        pid, "character", [after["id"]], asp, f"personaggio {after['name']}: cambiato {', '.join(fields)}"
    )


def location_changed(pid, before: dict | None, after: dict) -> list:
    if not before:
        return []
    asp = changed_aspects(before, after, LOCATION_FIELDS)
    return invalidate(pid, "location", [after["id"]], asp, f"luogo {after['name']}: modificato") if asp else []


def refreshed(pid, typ, iid, resolution="regenerated"):
    """Dopo una rigenerazione: chiude le marcature dell'elemento e rende da riesportare gli export che lo includono."""
    core.exec(
        "UPDATE stale_marks SET resolved_at=?,resolution=? WHERE project_id=? AND target_type=? AND target_id=? "
        "AND resolved_at IS NULL",
        (core.now(), resolution, pid, typ, iid),
    )
    outs = [d for d in dependents(pid, typ, [iid]) if d["type"] == "deliverable"]
    if outs:
        eid = core.uid()
        for d in outs:
            _mark(pid, "deliverable", d["id"], typ, iid, "review", eid, f"{label(pid, typ, iid)} rigenerato")
    return outs


def resolve(pid, typ, iid, resolution="reviewed"):
    """Conferma a mano un elemento da rivedere (es. un capitolo che resta valido): torna allo stato precedente."""
    marks = core.rows(
        "SELECT * FROM stale_marks WHERE project_id=? AND target_type=? AND target_id=? AND resolved_at "
        "IS NULL ORDER BY created_at",
        (pid, typ, iid),
    )
    table = STATUS_TABLES.get(typ)
    if not marks and (not table or _status(pid, typ, iid) != "stale"):
        raise NotFound("L'elemento non e da aggiornare")
    if table and _status(pid, typ, iid) == "stale":
        prev = next((m["prev_status"] for m in marks if m["prev_status"] and m["prev_status"] != "stale"), None)
        core.exec(f"UPDATE {table} SET status=? WHERE id=?", (prev or "draft", iid))
    core.exec(
        "UPDATE stale_marks SET resolved_at=?,resolution=? WHERE project_id=? AND target_type=? AND target_id=? "
        "AND resolved_at IS NULL",
        (core.now(), resolution, pid, typ, iid),
    )
    return {"type": typ, "id": iid, "status": _status(pid, typ, iid)}


def is_stale(pid, typ, iid) -> bool:
    if STATUS_TABLES.get(typ):
        return _status(pid, typ, iid) == "stale"
    return bool(
        core.one(
            "SELECT 1 FROM stale_marks WHERE project_id=? AND target_type=? AND target_id=? AND " "resolved_at IS NULL",
            (pid, typ, iid),
        )
    )


# ------------------------------------------------------------------------------------------------- etichette
LABEL_SQL = {
    "narrative_node": "SELECT type||' '||ordinal||' - '||title l FROM narrative_nodes WHERE id=?",
    "screenplay_scene": "SELECT 'Scena '||ordinal||' '||int_ext||' '||location l FROM screenplay_scenes WHERE id=?",
    "comic_panel": "SELECT 'Tavola '||g.page_no||', vignetta '||p.panel_no l FROM comic_panels p JOIN comic_pages g "
    "ON g.id=p.page_id WHERE p.id=?",
    "video_shot": "SELECT 'Inquadratura '||ordinal l FROM video_shots WHERE id=?",
    "storyboard_frame": "SELECT 'Storyboard inquadratura '||ordinal l FROM video_shots WHERE id=?",
    "voice_take": "SELECT 'Take '||take_no||': '||substr(text,1,40) l FROM voice_takes WHERE id=?",
    "music_track": "SELECT title l FROM music_tracks WHERE id=?",
    "anim_sheet": "SELECT c.name||' - '||s.kind||'/'||s.item l FROM anim_sheets s JOIN story_characters c "
    "ON c.id=s.character_id WHERE s.id=?",
    "anim_background": "SELECT name l FROM anim_backgrounds WHERE id=?",
    "anim_keyframe": "SELECT 'Keyframe '||k.position||' inquadratura '||s.ordinal l FROM anim_keyframes k JOIN "
    "video_shots s ON s.id=k.shot_id WHERE k.id=?",
    "deliverable": "SELECT title l FROM deliverables WHERE id=?",
    "visual_identity": "SELECT name l FROM visual_identities WHERE id=?",
    "cover": "SELECT 'Copertina '||kind l FROM covers WHERE id=?",
    "character": "SELECT name l FROM story_characters WHERE id=?",
    "location": "SELECT name l FROM story_locations WHERE id=?",
    "voice": "SELECT 'Voce '||name l FROM voices WHERE id=?",
    "game_portrait": "SELECT 'Ritratto di '||c.name||' ('||g.expression||')' l FROM game_portraits g JOIN story_characters c "
    "ON c.id=g.character_id WHERE g.id=?",
    "game_npc": "SELECT 'NPC '||name l FROM game_entities WHERE id=?",
}


def label(pid, typ, iid) -> str:
    q = LABEL_SQL.get(typ)
    if q:
        try:
            r = core.one(q, (iid,))
        except Exception:  # noqa: BLE001 - tabella di una fase non installata
            r = None
        if r and r["l"]:
            return r["l"]
    if typ == "anim_style":
        return "stile dell'animazione"
    return TYPES.get(typ, (None, typ))[1]


def _describe(pid, items):
    for it in items:
        it["label"] = label(pid, it["type"], it["id"])
        it["type_label"] = TYPES.get(it["type"], (None, it["type"], ""))[1]
        it["medium"] = TYPES.get(it["type"], (None, "", "altro"))[2]
        if it.get("via"):
            it["via"]["label"] = label(pid, it["via"]["type"], it["via"]["id"])
    return items


def preview(pid, source_type, source_ids, aspects=None) -> dict:
    """Analisi d'impatto: cosa diventerebbe da aggiornare, senza toccare nulla."""
    items = _describe(pid, dependents(pid, source_type, list(source_ids), aspects))
    by = {}
    for it in items:
        by.setdefault(it["type"], {"type": it["type"], "label": it["type_label"], "count": 0, "regenerate": 0})
        by[it["type"]]["count"] += 1
        by[it["type"]]["regenerate"] += it["rule"] == "regenerate"
    total = core.one("SELECT COUNT(DISTINCT target_type||target_id) n FROM dependencies WHERE project_id=?", (pid,))[
        "n"
    ]
    return {
        "source": {"type": source_type, "ids": list(source_ids)},
        "aspects": aspects or ["any"],
        "items": items,
        "by_type": sorted(by.values(), key=lambda x: REGEN_ORDER.index(x["type"]) if x["type"] in REGEN_ORDER else 99),
        "untouched": max(0, total - len(items)),
    }


def stale_items(pid) -> list[dict]:
    """Tutti gli elementi da aggiornare, con il motivo piu recente; chiude le marcature gia superate."""
    core.require_project(pid)
    out = {}
    for typ, table in STATUS_TABLES.items():
        try:
            if typ == "comic_panel":
                rows = core.rows(
                    "SELECT p.id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE "
                    "g.project_id=? AND p.status='stale'",
                    (pid,),
                )
            else:
                rows = core.rows(f"SELECT id FROM {table} WHERE project_id=? AND status='stale'", (pid,))
        except Exception:  # noqa: BLE001
            continue
        for r in rows:
            out[(typ, r["id"])] = {"type": typ, "id": r["id"]}
    marks = core.rows(
        "SELECT * FROM stale_marks WHERE project_id=? AND resolved_at IS NULL ORDER BY created_at DESC", (pid,)
    )
    for m in marks:
        key = (m["target_type"], m["target_id"])
        if STATUS_TABLES.get(m["target_type"]) and key not in out:  # rigenerato o modificato altrove: superata
            core.exec("UPDATE stale_marks SET resolved_at=?,resolution='superseded' WHERE id=?", (core.now(), m["id"]))
            continue
        it = out.setdefault(key, {"type": m["target_type"], "id": m["target_id"]})
        it.setdefault("reasons", []).append(
            {
                "reason": m["reason"],
                "at": m["created_at"],
                "rule": m["rule"],
                "source": {"type": m["source_type"], "id": m["source_id"]},
            }
        )
    items = _describe(pid, list(out.values()))
    for it in items:
        it.setdefault("reasons", [])
        it["rule"] = (
            it["reasons"][0]["rule"] if it["reasons"] else ("review" if it["type"] in REVIEW_ONLY else "regenerate")
        )
        it["regenerable"] = it["type"] not in REVIEW_ONLY
    items.sort(key=lambda x: (REGEN_ORDER.index(x["type"]) if x["type"] in REGEN_ORDER else 99, x["label"]))
    return items


def _regenerate_one(pid, typ, iid):
    from . import animation, storyboard, video_gen, visual_comics, voice

    if typ == "comic_panel":
        visual_comics.generate_panel(pid, iid)
    elif typ == "video_shot":
        video_gen.generate(pid, iid)
    elif typ == "storyboard_frame":
        storyboard.generate_frame(pid, iid)
    elif typ == "anim_sheet":
        s = animation.get_item(pid, iid)
        animation.generate_item(pid, s["character_id"], s["kind"], s["item"])
    elif typ == "anim_background":
        animation.generate_background(pid, iid)
    elif typ == "anim_keyframe":
        k = core.one("SELECT * FROM anim_keyframes WHERE id=?", (iid,))
        animation.make_keyframe(pid, k["shot_id"], k["position"])
    elif typ == "game_portrait":
        from . import game_design

        game_design.regenerate_portrait(pid, iid)
    elif typ == "voice_take":
        t = core.one("SELECT * FROM voice_takes WHERE id=? AND project_id=?", (iid, pid))
        voice.synthesize(pid, t["voice_id"], t["text"], t["node_id"])
        core.exec("UPDATE voice_takes SET status='superseded' WHERE id=?", (iid,))
    else:
        raise InvalidInput(f"{TYPES.get(typ, (None, typ))[1]}: va rivisto a mano")
    refreshed(pid, typ, iid)


def regenerate(pid, types=None, ids=None, limit=50) -> dict:
    """Rigenera SOLO gli elementi da aggiornare (filtrabili per tipo o id), nell'ordine delle dipendenze."""
    todo = [it for it in stale_items(pid) if it["regenerable"]]
    if types:
        todo = [it for it in todo if it["type"] in types]
    if ids:
        todo = [it for it in todo if it["id"] in ids]
    done, errors = [], []
    for it in todo[:limit]:
        if not is_stale(pid, it["type"], it["id"]):
            continue  # gia rigenerato come effetto di un altro elemento
        try:
            _regenerate_one(pid, it["type"], it["id"])
            done.append({"type": it["type"], "id": it["id"], "label": it["label"]})
        except Exception as e:  # noqa: BLE001 - si prosegue con gli altri
            errors.append(
                {"type": it["type"], "id": it["id"], "label": it["label"], "error": getattr(e, "message", str(e))}
            )
            if getattr(e, "status", 0) in (501, 503):  # motore assente: inutile insistere
                break
    return {"regenerated": done, "errors": errors, "remaining": len([i for i in stale_items(pid) if i["regenerable"]])}


def events(pid, limit=50) -> list[dict]:
    out = core.rows("SELECT * FROM dependency_events WHERE project_id=? ORDER BY created_at DESC LIMIT ?", (pid, limit))
    for e in out:
        e["aspects"] = json.loads(e.pop("aspects_json") or "[]")
        e["summary"] = json.loads(e.pop("summary_json") or "{}")
        e["source_label"] = label(pid, e["source_type"], e["source_id"].split(",")[0])
    return out


def graph(pid):
    return core.rows("SELECT * FROM dependencies WHERE project_id=? ORDER BY created_at", (pid,))


def graph_summary(pid) -> dict:
    edges = core.rows(
        "SELECT source_type,target_type,aspect,rule,COUNT(*) n FROM dependencies WHERE project_id=? "
        "GROUP BY source_type,target_type,aspect,rule ORDER BY n DESC",
        (pid,),
    )
    nodes = {}
    for e in edges:
        for t in (e["source_type"], e["target_type"]):
            nodes.setdefault(t, {"type": t, "label": TYPES.get(t, (None, LABEL_NAMES.get(t, t)))[1]})
    return {"nodes": list(nodes.values()), "edges": edges}


LABEL_NAMES = {
    "character": "Personaggio",
    "location": "Luogo",
    "voice": "Voce",
    "anim_style": "Stile animazione",
    "project": "Progetto",
    "book_meta": "Dati del libro",
}
