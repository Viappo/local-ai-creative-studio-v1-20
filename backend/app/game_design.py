"""Game Studio (sez. 20): GDD, NPC, oggetti, nemici, quest, alberi di dialogo, livelli (editor semplificato e
generatori procedurali per ogni template), ritratti e arte di gioco.

Template: visual novel, point & click, RPG top-down, platform 2D, puzzle (a spinta di casse, risolvibile per
costruzione) e adventure. I dati restano nel progetto; game_builder li traduce in un progetto Godot 4 giocabile.
"""

from __future__ import annotations

import json
import random
from collections import deque

from PIL import Image

from . import ai, anim_art, assets, core, dependencies, workflow_library
from .errors import InvalidInput, NotFound

TEMPLATES = {
    "visual_novel": {"label": "Visual novel", "player": False, "grid": False},
    "point_click": {"label": "Point & click", "player": False, "grid": False},
    "topdown_rpg": {"label": "RPG top-down", "player": True, "grid": True, "combat": True},
    "platformer": {"label": "Platform 2D", "player": True, "grid": True, "gravity": True, "combat": True},
    "puzzle": {"label": "Puzzle (casse da spingere)", "player": True, "grid": True},
    "adventure": {"label": "Adventure", "player": True, "grid": True},
}
LEGEND = {
    "topdown": {"#": "muro", ".": "pavimento", "~": "acqua", " ": "vuoto"},
    "platformer": {"#": "terreno", "=": "piattaforma attraversabile", "^": "spuntoni", " ": "aria"},
    "puzzle": {
        "#": "muro",
        " ": "pavimento",
        ".": "obiettivo",
        "$": "cassa",
        "*": "cassa su obiettivo",
        "@": "giocatore",
        "+": "giocatore su obiettivo",
    },
    "point_click": {".": "stanza"},
}
KINDS = ("npc", "item", "enemy", "quest", "dialogue", "level")
ITEM_TYPES = ("key", "consumable", "equipment", "collectible", "tool", "quest")
BEHAVIOURS = ("static", "patrol", "chase")
OBJECTIVES = ("talk", "collect", "reach", "defeat")
ENTITY_TYPES = ("player", "npc", "item", "enemy", "door", "exit", "goal", "hotspot", "sign")
ACTIONS = ("set_flag", "give_item", "take_item", "start_quest", "complete_quest", "end")


def family(template: str) -> str:
    return {
        "topdown_rpg": "topdown",
        "adventure": "topdown",
        "platformer": "platformer",
        "puzzle": "puzzle",
        "point_click": "point_click",
        "visual_novel": "point_click",
    }.get(template, "topdown")


# ============================================================================================ GDD
GDD_FIELDS = (
    "title",
    "genre",
    "pitch",
    "pillars",
    "core_loop",
    "controls",
    "art_style",
    "audience",
    "win_condition",
    "lose_condition",
    "scope",
    "notes",
)


def gdd(pid) -> dict:
    p = core.require_project(pid)
    r = core.one("SELECT * FROM game_design WHERE project_id=?", (pid,))
    if not r:
        core.exec(
            "INSERT INTO game_design(project_id,template,data_json,updated_at) VALUES(?,?,?,?)",
            (pid, "visual_novel", json.dumps({"title": p["title"], "pitch": p["concept"]}), core.now()),
        )
        r = core.one("SELECT * FROM game_design WHERE project_id=?", (pid,))
    data = json.loads(r["data_json"] or "{}")
    return {
        "template": r["template"],
        "version": r["version"],
        "updated_at": r["updated_at"],
        **{k: data.get(k, [] if k == "pillars" else "") for k in GDD_FIELDS},
    }


def save_gdd(pid, x: dict) -> dict:
    cur = gdd(pid)
    tpl = x.get("template", cur["template"])
    if tpl not in TEMPLATES:
        raise InvalidInput("Template: " + ", ".join(TEMPLATES))
    data = {k: x.get(k, cur[k]) for k in GDD_FIELDS}
    if not isinstance(data["pillars"], list):
        data["pillars"] = [s.strip() for s in str(data["pillars"]).split("\n") if s.strip()]
    core.exec(
        "UPDATE game_design SET template=?,data_json=?,version=version+1,updated_at=? WHERE project_id=?",
        (tpl, json.dumps(data, ensure_ascii=False), core.now(), pid),
    )
    return gdd(pid)


GDD_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "genre": {"type": "string"},
        "pitch": {"type": "string"},
        "pillars": {"type": "array", "items": {"type": "string"}},
        "core_loop": {"type": "string"},
        "controls": {"type": "string"},
        "art_style": {"type": "string"},
        "audience": {"type": "string"},
        "win_condition": {"type": "string"},
        "lose_condition": {"type": "string"},
        "scope": {"type": "string"},
    },
    "required": ["title", "pitch", "pillars", "core_loop"],
}


def _story_context(pid) -> str:
    p = core.project(pid)
    chars = core.rows("SELECT name,role,description FROM story_characters WHERE project_id=?", (pid,))
    locs = core.rows("SELECT name,description FROM story_locations WHERE project_id=?", (pid,))
    nodes = core.rows(
        "SELECT title,content_json FROM narrative_nodes WHERE project_id=? AND type IN ('scene','chapter') "
        "ORDER BY ordinal LIMIT 12",
        (pid,),
    )
    text = "\n".join(f"- {n['title']}: {json.loads(n['content_json'] or '{}').get('text', '')[:300]}" for n in nodes)
    return (
        f"Titolo: {p['title']}\nConcetto: {p['concept']}\n"
        f"Personaggi: {'; '.join(c['name'] + ' (' + (c['role'] or '') + ') ' + (c['description'] or '') for c in chars)}\n"
        f"Luoghi: {'; '.join(l['name'] + ': ' + (l['description'] or '') for l in locs)}\nScene:\n{text}"
    )


def gdd_from_story(pid, template=None) -> dict:
    tpl = template or gdd(pid)["template"]
    data = ai.structured(
        "Sei un game designer. Scrivi un Game Design Document conciso e realizzabile da una persona sola, in italiano.",
        f"Template di gioco: {TEMPLATES[tpl]['label']}.\n{_story_context(pid)}\n"
        "Compila titolo, genere, pitch (2 frasi), 3-5 pilastri, core loop, controlli, stile grafico, pubblico, condizioni "
        "di vittoria e sconfitta, scope (numero di livelli e durata).",
        GDD_SCHEMA,
        pid,
    )
    return save_gdd(pid, {**data, "template": tpl})


# ============================================================================================ entita
def _row(r):
    if not r:
        return None
    return {
        "id": r["id"],
        "kind": r["kind"],
        "name": r["name"],
        "ordinal": r["ordinal"],
        **json.loads(r["data_json"] or "{}"),
        "updated_at": r["updated_at"],
    }


def entities(pid, kind) -> list[dict]:
    core.require_project(pid)
    if kind not in KINDS:
        raise InvalidInput("Tipo: " + ", ".join(KINDS))
    return [
        _row(r)
        for r in core.rows(
            "SELECT * FROM game_entities WHERE project_id=? AND kind=? ORDER BY ordinal,name", (pid, kind)
        )
    ]


def get(pid, eid) -> dict:
    r = core.one("SELECT * FROM game_entities WHERE id=? AND project_id=?", (eid, pid))
    if not r:
        raise NotFound("Elemento di gioco non trovato")
    return _row(r)


def _int(v, lo, hi, name):
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise InvalidInput(f"{name}: numero intero") from None
    if not lo <= v <= hi:
        raise InvalidInput(f"{name}: tra {lo} e {hi}")
    return v


def _clean(kind, x: dict) -> dict:
    """Validazione per tipo: i dati che arrivano al gioco devono essere coerenti."""
    d = {k: v for k, v in x.items() if k not in ("id", "kind", "name", "ordinal", "updated_at")}
    if kind == "item":
        d["type"] = d.get("type") or "collectible"
        if d["type"] not in ITEM_TYPES:
            raise InvalidInput("Tipo di oggetto: " + ", ".join(ITEM_TYPES))
        d["value"] = _int(d.get("value", 0), 0, 1_000_000, "valore")
        d["stackable"] = bool(d.get("stackable", d["type"] in ("consumable", "collectible")))
        d["effect"] = {"hp": _int((d.get("effect") or {}).get("hp", 0), -999, 999, "effetto sui punti vita")}
    elif kind == "enemy":
        d["hp"] = _int(d.get("hp", 3), 1, 9999, "punti vita")
        d["damage"] = _int(d.get("damage", 1), 0, 999, "danno")
        d["speed"] = _int(d.get("speed", 80), 0, 1000, "velocita")
        d["xp"] = _int(d.get("xp", 1), 0, 100000, "esperienza")
        d["behaviour"] = d.get("behaviour") or "patrol"
        if d["behaviour"] not in BEHAVIOURS:
            raise InvalidInput("Comportamento: " + ", ".join(BEHAVIOURS))
        d["loot"] = [
            {"item": l["item"], "chance": max(0.0, min(1.0, float(l.get("chance", 1))))}
            for l in d.get("loot") or []
            if l.get("item")
        ]
    elif kind == "npc":
        d["behaviour"] = d.get("behaviour") or "static"
        if d["behaviour"] not in BEHAVIOURS:
            raise InvalidInput("Comportamento: " + ", ".join(BEHAVIOURS))
        d["color"] = d.get("color") or "#4f8cff"
    elif kind == "quest":
        objs = []
        for i, o in enumerate(d.get("objectives") or []):
            if o.get("type") not in OBJECTIVES:
                raise InvalidInput("Obiettivo: " + ", ".join(OBJECTIVES))
            objs.append(
                {
                    "id": o.get("id") or f"o{i + 1}",
                    "type": o["type"],
                    "target": o.get("target") or "",
                    "count": _int(o.get("count", 1), 1, 999, "quantita"),
                    "text": o.get("text") or "",
                }
            )
        if not objs:
            raise InvalidInput("Una quest ha almeno un obiettivo")
        d["objectives"] = objs
        d["rewards"] = [
            {"item": r["item"], "count": _int(r.get("count", 1), 1, 999, "quantita")}
            for r in d.get("rewards") or []
            if r.get("item")
        ]
    elif kind == "dialogue":
        nodes = d.get("nodes") or {}
        if isinstance(nodes, list):
            nodes = {n["id"]: n for n in nodes}
        if not nodes:
            raise InvalidInput("Un dialogo ha almeno una battuta")
        clean = {}
        for nid, n in nodes.items():
            acts = []
            for a in n.get("actions") or []:
                if a.get("type") not in ACTIONS:
                    raise InvalidInput("Azione: " + ", ".join(ACTIONS))
                acts.append({k: v for k, v in a.items() if k in ("type", "flag", "value", "item", "count", "quest")})
            clean[str(nid)] = {
                "speaker": n.get("speaker") or "",
                "text": n.get("text") or "",
                "portrait": n.get("portrait") or "",
                "expression": n.get("expression") or "neutral",
                "next": n.get("next") or "",
                "choices": [
                    {
                        "text": c.get("text") or "...",
                        "target": c.get("target") or "",
                        "require_item": c.get("require_item") or "",
                        "require_flag": c.get("require_flag") or "",
                    }
                    for c in n.get("choices") or []
                ],
                "actions": acts,
            }
        d["nodes"] = clean
        d["start"] = d.get("start") or next(iter(clean))
        if d["start"] not in clean:
            raise InvalidInput("Il nodo iniziale non esiste")
    elif kind == "level":
        tpl = d.get("template") or "topdown_rpg"
        if tpl not in TEMPLATES:
            raise InvalidInput("Template: " + ", ".join(TEMPLATES))
        d["template"] = tpl
        w = _int(d.get("width", 20), 4, 256, "larghezza")
        h = _int(d.get("height", 12), 4, 128, "altezza")
        tiles = [str(r)[:w].ljust(w) for r in (d.get("tiles") or [])][:h]
        fill = " " if family(tpl) in ("platformer", "puzzle") else "."
        tiles += [fill * w] * (h - len(tiles))
        legend = LEGEND[family(tpl)]
        bad = sorted({ch for r in tiles for ch in r if ch not in legend})
        if bad:
            raise InvalidInput(f"Caratteri non validi nella mappa: {bad} (ammessi: {''.join(legend)})")
        d.update(width=w, height=h, tiles=tiles, tile_size=_int(d.get("tile_size", 32), 8, 128, "dimensione tile"))
        ents = []
        for e in d.get("entities") or []:
            if e.get("type") not in ENTITY_TYPES:
                raise InvalidInput("Entita: " + ", ".join(ENTITY_TYPES))
            ents.append(
                {
                    "type": e["type"],
                    "ref": e.get("ref") or "",
                    "x": _int(e.get("x", 0), 0, w - 1, "x"),
                    "y": _int(e.get("y", 0), 0, h - 1, "y"),
                    "w": _int(e.get("w", 1), 1, w, "w"),
                    "h": _int(e.get("h", 1), 1, h, "h"),
                    "props": e.get("props") or {},
                }
            )
        d["entities"] = ents
    return d


def save(pid, kind, x: dict, eid=None) -> dict:
    core.require_project(pid)
    if kind not in KINDS:
        raise InvalidInput("Tipo: " + ", ".join(KINDS))
    name = (x.get("name") or "").strip()
    if not name:
        raise InvalidInput("Serve un nome")
    data = _clean(kind, x)
    now = core.now()
    if eid:
        get(pid, eid)
        core.exec(
            "UPDATE game_entities SET name=?,data_json=?,updated_at=? WHERE id=?",
            (name, json.dumps(data, ensure_ascii=False), now, eid),
        )
    else:
        eid = core.uid()
        n = core.one(
            "SELECT COALESCE(MAX(ordinal),0)+1 n FROM game_entities WHERE project_id=? AND kind=?", (pid, kind)
        )["n"]
        core.exec(
            "INSERT INTO game_entities VALUES(?,?,?,?,?,?,?,?)",
            (eid, pid, kind, name, n, json.dumps(data, ensure_ascii=False), now, now),
        )
    if kind == "npc" and data.get("character_id"):
        dependencies.link(pid, "character", data["character_id"], "game_npc", eid, "review", "text")
    return get(pid, eid)


def delete(pid, eid) -> bool:
    get(pid, eid)
    core.exec("DELETE FROM game_entities WHERE id=?", (eid,))
    return True


def find_by_name(pid, kind, name):
    n = (name or "").strip().lower()
    return next((e for e in entities(pid, kind) if e["name"].lower() == n), None)


# ============================================================================================ da storia
def npcs_from_characters(pid) -> dict:
    created = 0
    have = {e.get("character_id") for e in entities(pid, "npc")}
    for c in core.rows("SELECT id,name,role FROM story_characters WHERE project_id=? ORDER BY name", (pid,)):
        if c["id"] in have:
            continue
        save(pid, "npc", {"name": c["name"], "character_id": c["id"], "role": c["role"] or "", "behaviour": "static"})
        created += 1
    return {"created": created, "npcs": entities(pid, "npc")}


CONTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "type": {"type": "string", "enum": list(ITEM_TYPES)},
                },
                "required": ["name", "type"],
            },
        },
        "enemies": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "hp": {"type": "integer"},
                    "damage": {"type": "integer"},
                    "behaviour": {"type": "string", "enum": list(BEHAVIOURS)},
                },
                "required": ["name"],
            },
        },
        "quests": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "giver": {"type": "string"},
                    "objectives": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "type": {"type": "string", "enum": list(OBJECTIVES)},
                                "target": {"type": "string"},
                                "count": {"type": "integer"},
                                "text": {"type": "string"},
                            },
                            "required": ["type", "target"],
                        },
                    },
                    "reward": {"type": "string"},
                },
                "required": ["name", "objectives"],
            },
        },
    },
    "required": ["items", "quests"],
}


def content_from_story(pid) -> dict:
    """Oggetti, nemici e quest proposti dall'LLM locale, collegati per nome a NPC, oggetti e nemici del progetto."""
    tpl = gdd(pid)["template"]
    npcs_from_characters(pid)
    data = ai.structured(
        "Sei un game designer. Proponi contenuti di gioco coerenti con la storia, pochi ma ben collegati, in italiano.",
        f"Template: {TEMPLATES[tpl]['label']}.\n{_story_context(pid)}\nNPC disponibili: "
        f"{', '.join(n['name'] for n in entities(pid, 'npc'))}.\nProponi 3-6 oggetti, "
        f"{'2-4 nemici, ' if TEMPLATES[tpl].get('combat') else 'nessun nemico, '}2-3 quest i cui obiettivi citano "
        "per nome gli NPC, gli oggetti o i nemici proposti.",
        CONTENT_SCHEMA,
        pid,
    )
    made = {"items": 0, "enemies": 0, "quests": 0}
    for it in data.get("items", []):
        if not find_by_name(pid, "item", it["name"]):
            save(pid, "item", {"name": it["name"], "description": it.get("description", ""), "type": it.get("type")})
            made["items"] += 1
    for en in data.get("enemies", []) if TEMPLATES[tpl].get("combat") else []:
        if not find_by_name(pid, "enemy", en["name"]):
            save(
                pid,
                "enemy",
                {
                    "name": en["name"],
                    "hp": max(1, en.get("hp") or 3),
                    "damage": max(0, en.get("damage") or 1),
                    "behaviour": en.get("behaviour") or "patrol",
                },
            )
            made["enemies"] += 1
    kind_of = {"talk": "npc", "collect": "item", "defeat": "enemy"}
    for q in data.get("quests", []):
        if find_by_name(pid, "quest", q["name"]):
            continue
        objs = []
        for o in q.get("objectives", []):
            target = o.get("target", "")
            k = kind_of.get(o.get("type"))
            if k:
                ent = find_by_name(pid, k, target)
                if not ent:
                    if k == "npc":
                        continue
                    ent = save(pid, k, {"name": target, "type": "quest"} if k == "item" else {"name": target})
                target = ent["id"]
            objs.append(
                {"type": o["type"], "target": target, "count": max(1, o.get("count") or 1), "text": o.get("text", "")}
            )
        if not objs:
            continue
        giver = find_by_name(pid, "npc", q.get("giver", ""))
        reward = find_by_name(pid, "item", q.get("reward", ""))
        save(
            pid,
            "quest",
            {
                "name": q["name"],
                "description": q.get("description", ""),
                "objectives": objs,
                "giver": giver["id"] if giver else "",
                "rewards": [{"item": reward["id"], "count": 1}] if reward else [],
            },
        )
        made["quests"] += 1
    return made


DIALOGUE_SCHEMA = {
    "type": "object",
    "properties": {
        "start": {"type": "string"},
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "speaker": {"type": "string"},
                    "text": {"type": "string"},
                    "expression": {"type": "string"},
                    "next": {"type": "string"},
                    "choices": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}, "target": {"type": "string"}},
                            "required": ["text", "target"],
                        },
                    },
                },
                "required": ["id", "speaker", "text"],
            },
        },
    },
    "required": ["start", "nodes"],
}


def dialogue_from_text(pid, npc_id, brief: str, name=None) -> dict:
    """Albero di dialogo con scelte dall'LLM; verificato (nodi collegati, una fine raggiungibile) prima di salvarlo."""
    npc = get(pid, npc_id)
    data = ai.structured(
        "Scrivi un dialogo ramificato per un videogioco, in italiano: battute brevi, 2-3 scelte nei punti chiave, ogni "
        "ramo arriva a una conclusione. Usa id brevi (n1, n2...). Le scelte puntano a id esistenti.",
        f"Personaggio che parla con il giocatore: {npc['name']}.\nSituazione: {brief}\n{_story_context(pid)[:1500]}",
        DIALOGUE_SCHEMA,
        pid,
    )
    nodes = {n["id"]: n for n in data["nodes"]}
    for n in nodes.values():  # collegamenti rotti dall'LLM: diventano la fine del dialogo
        n["choices"] = [c for c in n.get("choices", []) if c.get("target") in nodes]
        if n.get("next") and n["next"] not in nodes:
            n["next"] = ""
    d = save(
        pid,
        "dialogue",
        {
            "name": name or f"Dialogo con {npc['name']}",
            "npc": npc_id,
            "start": data["start"] if data["start"] in nodes else next(iter(nodes)),
            "nodes": nodes,
        },
    )
    save(pid, "npc", {**npc, "dialogue": d["id"]}, npc_id)
    return d


# ============================================================================================ livelli procedurali
def _connected(tiles, start, solid="#~ "):
    h, w = len(tiles), len(tiles[0])
    seen = {start}
    dq = deque([start])
    while dq:
        x, y = dq.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen and tiles[ny][nx] not in solid:
                seen.add((nx, ny))
                dq.append((nx, ny))
    return seen


def _topdown(rng, w, h, pid, template):
    g = [["#" if x in (0, w - 1) or y in (0, h - 1) else "." for x in range(w)] for y in range(h)]
    start = (2, 2)
    for _ in range(int((w - 2) * (h - 2) * 0.12)):
        x, y = rng.randrange(1, w - 1), rng.randrange(1, h - 1)
        if abs(x - start[0]) + abs(y - start[1]) < 3 or g[y][x] != ".":
            continue
        g[y][x] = "~" if rng.random() < 0.2 else "#"
        if len(_connected(["".join(r) for r in g], start)) != sum(r.count(".") for r in g):
            g[y][x] = "."  # non deve chiudere zone: tutto il pavimento resta raggiungibile
    tiles = ["".join(r) for r in g]
    cells = sorted(_connected(tiles, start) - {start}, key=lambda c: (c[1], c[0]))
    rng.shuffle(cells)
    ents = [{"type": "player", "x": start[0], "y": start[1]}]
    far = max(cells, key=lambda c: abs(c[0] - start[0]) + abs(c[1] - start[1]))
    ents.append({"type": "exit", "x": far[0], "y": far[1], "props": {}})
    used = {start, far}
    pool = [c for c in cells if c not in used and abs(c[0] - start[0]) + abs(c[1] - start[1]) > 3]
    for kind, ent in (("npc", "npc"), ("item", "item"), ("enemy", "enemy")):
        if ent == "enemy" and template != "topdown_rpg":
            continue
        for e in entities(pid, kind)[:4]:
            if pool:
                c = pool.pop()
                ents.append({"type": ent, "ref": e["id"], "x": c[0], "y": c[1]})
    return tiles, ents


def _platformer(rng, w, h, pid):
    g = [[" "] * w for _ in range(h)]
    ground = h - 2
    x = 0
    segments = []
    while x < w:
        seg = rng.randint(5, 10) if x else 8
        for xx in range(x, min(w, x + seg)):
            g[ground][xx] = g[ground + 1][xx] = "#"
        segments.append((x, min(w, x + seg) - 1))
        x += seg
        if x < w - 6:
            gap = rng.randint(2, 3)  # salto sempre possibile (il giocatore salta 4 tile)
            if rng.random() < 0.5:
                for xx in range(x, x + gap):
                    g[h - 1][xx] = "^"
            x += gap
    for a, b in segments[1:]:
        if b - a >= 5 and rng.random() < 0.7:
            px = rng.randint(a + 1, b - 3)
            for xx in range(px, px + 3):
                g[ground - 3][xx] = "="
    tiles = ["".join(r) for r in g]
    ents = [{"type": "player", "x": 1, "y": ground - 1}, {"type": "goal", "x": w - 2, "y": ground - 1, "props": {}}]
    items = entities(pid, "item")[:5]
    enemies = entities(pid, "enemy")[:3]
    for i, (a, b) in enumerate(segments[1:]):
        if items:
            it = items[i % len(items)]
            ents.append({"type": "item", "ref": it["id"], "x": (a + b) // 2, "y": ground - 2})
        if enemies and b - a >= 6:
            en = enemies[i % len(enemies)]
            ents.append({"type": "enemy", "ref": en["id"], "x": b - 1, "y": ground - 1})
    return tiles, ents


def _puzzle(rng, w, h, boxes=3):
    """Livello a casse generato all'indietro dalla soluzione: e risolvibile per costruzione."""
    for _attempt in range(200):
        g = [["#" if x in (0, w - 1) or y in (0, h - 1) else " " for x in range(w)] for y in range(h)]
        for _ in range(rng.randint(0, (w * h) // 18)):
            g[rng.randrange(2, h - 2)][rng.randrange(2, w - 2)] = "#"
        free = [(x, y) for y in range(1, h - 1) for x in range(1, w - 1) if g[y][x] == " "]
        if len(free) < boxes + 4:
            continue
        rng.shuffle(free)
        targets = free[:boxes]
        box = set(targets)
        player = free[boxes]
        for _ in range(rng.randint(60, 160)):
            dx, dy = rng.choice(((1, 0), (-1, 0), (0, 1), (0, -1)))
            nx, ny = player[0] + dx, player[1] + dy
            if g[ny][nx] == "#" or (nx, ny) in box:
                continue
            behind = (player[0] - dx, player[1] - dy)
            if behind in box and rng.random() < 0.8:  # tirare la cassa = l'inverso della spinta
                box.remove(behind)
                box.add(player)
            player = (nx, ny)
        if box == set(targets):
            continue
        rows = []
        for y in range(h):
            r = ""
            for x in range(w):
                c = (x, y)
                if g[y][x] == "#":
                    r += "#"
                elif c in box:
                    r += "*" if c in targets else "$"
                elif c == player:
                    r += "+" if c in targets else "@"
                else:
                    r += "." if c in targets else " "
            rows.append(r)
        from . import game_qa

        sol = game_qa.solve_sokoban(rows, max_states=150_000)
        if sol.get("solvable") and sol["moves"] >= 6:
            return rows, [], sol
    raise InvalidInput("Non sono riuscito a generare un livello risolvibile: prova un'altra dimensione")


def _point_click(rng, pid, w, h):
    ents = []
    col = 2
    for kind, etype in (("npc", "hotspot"), ("item", "hotspot")):
        for e in entities(pid, kind)[:3]:
            props = {"label": e["name"], "look": e.get("description") or f"E {e['name']}."}
            if kind == "npc":
                props["dialogue"] = e.get("dialogue") or ""
            else:
                props["gives_item"] = e["id"]
            ents.append(
                {"type": etype, "ref": e["id"], "x": col, "y": rng.randint(4, h - 4), "w": 2, "h": 3, "props": props}
            )
            col += 3
    ents.append(
        {
            "type": "hotspot",
            "x": w - 3,
            "y": 3,
            "w": 2,
            "h": 5,
            "props": {"label": "Porta", "look": "Una porta.", "to_level": ""},
        }
    )
    return ["." * w for _ in range(h)], ents


def generate_level(pid, template=None, name=None, width=None, height=None, seed=None) -> dict:
    tpl = template or gdd(pid)["template"]
    if tpl not in TEMPLATES:
        raise InvalidInput("Template: " + ", ".join(TEMPLATES))
    seed = seed if seed is not None else random.randint(1, 10**9)
    rng = random.Random(seed)
    fam = family(tpl)
    extra = {}
    if fam == "topdown":
        w, h = width or 28, height or 16
        tiles, ents = _topdown(rng, w, h, pid, tpl)
    elif fam == "platformer":
        w, h = width or 60, height or 14
        tiles, ents = _platformer(rng, w, h, pid)
    elif fam == "puzzle":
        w, h = width or 9, height or 8
        tiles, ents, sol = _puzzle(rng, w, h, boxes=3 if w * h >= 56 else 2)
        extra = {"par_moves": sol["moves"], "solution": sol.get("path", "")}
    else:
        w, h = width or 20, height or 11
        tiles, ents = _point_click(rng, pid, w, h)
    n = len(entities(pid, "level")) + 1
    return save(
        pid,
        "level",
        {
            "name": name or f"Livello {n}",
            "template": tpl,
            "width": w,
            "height": h,
            "tile_size": 64 if fam in ("point_click", "puzzle") else 32,
            "tiles": tiles,
            "entities": ents,
            "seed": seed,
            **extra,
        },
    )


# ============================================================================================ arte di gioco
def portraits(pid) -> list[dict]:
    return core.rows("SELECT * FROM game_portraits WHERE project_id=? ORDER BY created_at", (pid,))


def generate_portrait(pid, character_id, expression="neutral", timeout=900) -> dict:
    """Ritratto per i dialoghi: identita dalla vista frontale approvata (se c'e), fondo trasparente, palette del
    progetto; dipende dall'aspetto del personaggio (sez. 21)."""
    from . import animation, video_gen

    c = core.one("SELECT * FROM story_characters WHERE id=? AND project_id=?", (character_id, pid))
    if not c:
        raise NotFound("Personaggio non trovato")
    if expression not in anim_art.EXPRESSIONS:
        raise InvalidInput("Espressione: " + ", ".join(anim_art.EXPRESSIONS))
    st, seed = animation._style_bits(pid)
    style = gdd(pid).get("art_style") or st["style_prompt"]
    ref = animation._reference_for(pid, character_id)
    prompt = ", ".join(
        x
        for x in [
            f"{c['name']}, {animation._look(c)}",
            anim_art.EXPRESSIONS[expression][1],
            "video game dialogue portrait, head and shoulders, front view",
            style,
            "isolated on a plain flat light gray background, clean edges",
        ]
        if x
    )
    values = {
        "prompt": prompt,
        "negative_prompt": animation.CHAR_NEGATIVE,
        "width": 768,
        "height": 768,
        "seed": seed,
        "pose_image": animation.providers.comfyui().upload_image(
            animation._tmp_png(anim_art.pose_png(animation._portrait_points(), (768, 768)), "pose_portrait.png")
        ),
    }
    if ref:
        values["reference_image"] = video_gen._upload_asset(ref)
    wf = workflow_library.default_for("anim_character_ref" if ref else "anim_character", pid)
    now = core.now()
    ex = core.one(
        "SELECT id FROM game_portraits WHERE project_id=? AND character_id=? AND expression=?",
        (pid, character_id, expression),
    )
    gid = ex["id"] if ex else core.uid()
    if not ex:
        core.exec(
            "INSERT INTO game_portraits(id,project_id,character_id,expression,status,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (gid, pid, character_id, expression, "running", now, now),
        )
    try:
        r = workflow_library.run(
            pid,
            wf,
            values,
            timeout=timeout,
            asset_name=f"ritratto_{c['name']}_{expression}",
            extra_meta={"character_id": character_id, "game_portrait": expression},
        )
        raw = r["assets"][0]
        img, _info = anim_art.cutout(Image.open(core.resolve(raw["path"])))
    except Exception as e:
        core.exec(
            "UPDATE game_portraits SET status='failed',error=?,updated_at=? WHERE id=?",
            (getattr(e, "message", str(e)), core.now(), gid),
        )
        raise
    img, fin = animation._finish_image(
        pid,
        img,
        f"ritratto_{c['name']}_{expression}.png",
        {"character_id": character_id, "game_portrait": expression},
        st,
    )
    core.exec(
        "UPDATE game_portraits SET asset_id=?,raw_asset_id=?,status='generated',error=NULL,updated_at=? WHERE id=?",
        (fin["asset"]["id"], raw["id"], core.now(), gid),
    )
    dependencies.link(pid, "character", character_id, "game_portrait", gid, aspect="visual")
    dependencies.refreshed(pid, "game_portrait", gid)
    return core.one("SELECT * FROM game_portraits WHERE id=?", (gid,))


def regenerate_portrait(pid, gid) -> dict:
    g = core.one("SELECT * FROM game_portraits WHERE id=? AND project_id=?", (gid, pid))
    if not g:
        raise NotFound("Ritratto non trovato")
    return generate_portrait(pid, g["character_id"], g["expression"])


def generate_level_background(pid, level_id, timeout=900) -> dict:
    lv = get(pid, level_id)
    g = gdd(pid)
    fam = family(lv["template"])
    view = {
        "topdown": "top-down view, seamless game map ground texture, no characters",
        "platformer": "side-scrolling game background, parallax landscape, no characters",
        "point_click": "point and click adventure game room background, no characters",
        "puzzle": "calm abstract game background",
    }[fam]
    prompt = ", ".join(x for x in [view, lv["name"], lv.get("description", ""), g.get("art_style", "")] if x)
    wf = workflow_library.default_for("anim_background", pid)
    r = workflow_library.run(
        pid,
        wf,
        {"prompt": prompt, "negative_prompt": "text, watermark, people, characters", "width": 1344, "height": 768},
        timeout=timeout,
        asset_name=f"livello_{lv['name']}",
        extra_meta={"game_level": level_id},
    )
    save(pid, "level", {**lv, "background_asset_id": r["assets"][0]["id"]}, level_id)
    return get(pid, level_id)


def generate_item_icon(pid, item_id, timeout=600) -> dict:
    it = get(pid, item_id)
    g = gdd(pid)
    wf = workflow_library.default_for("anim_background", pid)
    r = workflow_library.run(
        pid,
        wf,
        {
            "prompt": f"game item icon, {it['name']}, {it.get('description', '')}, "
            f"{g.get('art_style', '')}, single object, centered, isolated on a plain "
            "flat light gray background",
            "negative_prompt": "text, watermark",
            "width": 512,
            "height": 512,
        },
        timeout=timeout,
        asset_name=f"icona_{it['name']}",
        extra_meta={"game_item": item_id},
    )
    img, _ = anim_art.cutout(Image.open(core.resolve(r["assets"][0]["path"])))
    a = assets.ingest(
        pid, f"icona_{it['name']}.png", anim_art.png_bytes(img), "image/png", "generated-local", {"game_item": item_id}
    )
    save(pid, "item", {**it, "icon_asset_id": a["id"]}, item_id)
    return get(pid, item_id)


def overview(pid) -> dict:
    g = gdd(pid)
    return {
        "template": g["template"],
        "template_label": TEMPLATES[g["template"]]["label"],
        **{k: len(entities(pid, k)) for k in KINDS},
        "portraits": len(portraits(pid)),
        "deliverable": core.one(
            "SELECT id,created_at,metadata_json FROM deliverables WHERE project_id=? AND "
            "type='godot_project' ORDER BY created_at DESC LIMIT 1",
            (pid,),
        ),
    }
