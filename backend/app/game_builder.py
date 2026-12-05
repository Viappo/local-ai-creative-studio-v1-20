"""Costruzione del progetto Godot 4 dai dati del Game Studio (sez. 20).

Il runtime GDScript (backend/godot_runtime) e uguale per tutti i template e legge data.json: livelli, NPC, oggetti,
nemici, missioni, dialoghi, comandi. Le immagini (ritratti, sfondi, icone) vengono copiate in art/. La visual novel
continua a usare il generatore dedicato dalle scene scritte.
"""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from . import core, exporters, game_design
from .errors import InvalidInput

RUNTIME = core.ROOT / "backend" / "godot_runtime"
RUNTIME_FILES = (
    "game_state.gd",
    "dialogue_box.gd",
    "hud.gd",
    "level_base.gd",
    "actors.gd",
    "world_level.gd",
    "puzzle_level.gd",
    "pointclick_level.gd",
    "main.gd",
    "qa_runner.gd",
)
MOVE = {"left": ["Left", "A"], "right": ["Right", "D"], "up": ["Up", "W"], "down": ["Down", "S"]}
COMMON = {"save": ["F5"], "load": ["F9"], "confirm": ["Enter"], "interact": ["E", "Enter"]}
INPUT = {
    "topdown": {**MOVE, **COMMON, "attack": ["Space", "J"], "use": ["Q"]},
    "platformer": {**MOVE, **COMMON, "jump": ["Space", "W", "Up"], "attack": ["J"], "use": ["Q"]},
    "puzzle": {**MOVE, **COMMON, "undo": ["Z"], "reset": ["R"]},
    "point_click": {**COMMON, "confirm": ["Enter", "Space"], "use": ["Q"]},
}
REQUIRED_INPUT = {
    "topdown": ("left", "right", "up", "down", "interact", "save", "load"),
    "platformer": ("left", "right", "jump", "interact", "save", "load"),
    "puzzle": ("left", "right", "up", "down", "undo", "reset", "save", "load"),
    "point_click": ("confirm", "save", "load"),
}
HELP = {
    "topdown": "Frecce/WASD muovi · E parla/usa · Spazio attacca · Q usa oggetto · F5 salva · F9 carica",
    "platformer": "Frecce/AD muovi · Spazio salta · E interagisci · J attacca · F5 salva · F9 carica",
    "puzzle": "Frecce/WASD muovi · Z annulla · R ricomincia · F5 salva · F9 carica",
    "point_click": "Clic interagisci · clic destro osserva · seleziona un oggetto e cliccalo sulla scena · F5 salva",
}
PROJECT = """config_version=5

[application]
config/name="{name}"
run/main_scene="res://main.tscn"
config/features=PackedStringArray("4.4")

[autoload]
GameState="*res://game_state.gd"

[display]
window/size/viewport_width=1280
window/size/viewport_height=720
window/stretch/mode="canvas_items"
window/stretch/aspect="keep"
"""
MAIN_TSCN = """[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://main.gd" id="1"]

[node name="Main" type="Node2D"]
script = ExtResource("1")
"""


def _copy_asset(pid, aid, art: Path, name: str) -> str:
    if not aid:
        return ""
    a = core.one("SELECT path,mime FROM assets WHERE id=? AND project_id=? AND status='active'", (aid, pid))
    if not a:
        return ""
    src = core.resolve(a["path"])
    if not src.exists():
        return ""
    ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
    shutil.copyfile(src, art / f"{name}{ext}")
    return f"res://art/{name}{ext}"


def _portrait(pid, character_id, expression, art) -> str:
    if not character_id:
        return ""
    g = core.one(
        "SELECT id,asset_id FROM game_portraits WHERE project_id=? AND character_id=? AND expression=? AND "
        "asset_id IS NOT NULL",
        (pid, character_id, expression),
    )
    if not g and expression != "neutral":
        return _portrait(pid, character_id, "neutral", art)
    if g:
        return _copy_asset(pid, g["asset_id"], art, f"ritratto_{character_id[:8]}_{expression}")
    a = core.one(
        "SELECT cutout_asset_id FROM anim_sheets WHERE project_id=? AND character_id=? AND kind='expression' AND "
        "item=? AND cutout_asset_id IS NOT NULL",
        (pid, character_id, expression),
    )
    return _copy_asset(pid, a["cutout_asset_id"], art, f"ritratto_{character_id[:8]}_{expression}") if a else ""


def game_data(pid, template, root: Path) -> dict:
    fam = game_design.family(template)
    art = root / "art"
    art.mkdir(parents=True, exist_ok=True)
    levels = [lv for lv in game_design.entities(pid, "level") if game_design.family(lv["template"]) == fam]
    if not levels:
        for i in range(2):
            game_design.generate_level(pid, template, name=f"Livello {i + 1}")
        levels = [lv for lv in game_design.entities(pid, "level") if game_design.family(lv["template"]) == fam]
    npcs, items, enemies, quests, dialogues = {}, {}, {}, {}, {}
    for n in game_design.entities(pid, "npc"):
        npcs[n["id"]] = {
            "name": n["name"],
            "dialogue": n.get("dialogue", ""),
            "color": n.get("color", "#4f8cff"),
            "line": n.get("line", ""),
            "character_id": n.get("character_id", ""),
            "portrait": _portrait(pid, n.get("character_id"), "neutral", art),
            "sprite": _copy_asset(pid, n.get("sprite_asset_id"), art, f"npc_{n['id'][:8]}"),
        }
    for it in game_design.entities(pid, "item"):
        items[it["id"]] = {k: it.get(k) for k in ("name", "description", "type", "value", "stackable", "effect")}
        items[it["id"]]["icon"] = _copy_asset(pid, it.get("icon_asset_id"), art, f"oggetto_{it['id'][:8]}")
    for en in game_design.entities(pid, "enemy"):
        enemies[en["id"]] = {k: en.get(k) for k in ("name", "hp", "damage", "speed", "behaviour", "xp", "loot")}
    for q in game_design.entities(pid, "quest"):
        quests[q["id"]] = {k: q.get(k) for k in ("name", "description", "giver", "objectives", "rewards")}
    by_name = {n["name"].lower(): n for n in npcs.values()}
    for d in game_design.entities(pid, "dialogue"):
        nodes = {}
        for nid, n in d["nodes"].items():
            who = by_name.get((n.get("speaker") or "").lower())
            nodes[nid] = {
                **n,
                "portrait": _portrait(pid, who["character_id"], n.get("expression") or "neutral", art) if who else "",
            }
        dialogues[d["id"]] = {"name": d["name"], "start": d["start"], "nodes": nodes}
    out_levels = []
    for lv in levels:
        out_levels.append(
            {
                "id": lv["id"],
                "name": lv["name"],
                "family": fam,
                "tile_size": lv["tile_size"],
                "tiles": lv["tiles"],
                "entities": lv["entities"],
                "par_moves": lv.get("par_moves", 0),
                "background": _copy_asset(pid, lv.get("background_asset_id"), art, f"livello_{lv['id'][:8]}"),
            }
        )
    g = game_design.gdd(pid)
    return {
        "template": template,
        "family": fam,
        "title": g["title"] or core.project(pid)["title"],
        "combat": bool(game_design.TEMPLATES[template].get("combat")),
        "start_level": out_levels[0]["id"],
        "player": {"hp": 5},
        "input": INPUT[fam],
        "help": HELP[fam],
        "levels": out_levels,
        "npcs": npcs,
        "items": items,
        "enemies": enemies,
        "quests": quests,
        "dialogues": dialogues,
        "win_on_quests": template in ("adventure", "point_click") and bool(quests),
        "intro_dialogue": g.get("intro_dialogue", "") if isinstance(g, dict) else "",
    }


def build(pid, template=None) -> dict:
    """Scrive il progetto Godot, lo comprime, lo controlla (QA statico e, se Godot c'e, a runtime) e lo registra."""
    tpl = template or game_design.gdd(pid)["template"]
    if tpl not in game_design.TEMPLATES:
        raise InvalidInput("Template: " + ", ".join(game_design.TEMPLATES))
    if tpl == "visual_novel":
        d = exporters.game(pid)[0]
        return {**d, "template": tpl}
    root = exporters._out(pid) / "godot_project"
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    data = game_data(pid, tpl, root)
    title = data["title"].replace('"', "'")
    (root / "project.godot").write_text(PROJECT.format(name=title), encoding="utf-8")
    (root / "main.tscn").write_text(MAIN_TSCN, encoding="utf-8")
    for f in RUNTIME_FILES:
        shutil.copyfile(RUNTIME / f, root / f)
    (root / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (root / "LEGGIMI.txt").write_text(
        f"{title}\nTemplate: {game_design.TEMPLATES[tpl]['label']}\nApri la cartella con Godot 4 (Importa) e premi F5.\n"
        f"Comandi: {data['help']}\nGenerato da Local AI Creative Studio.\n",
        encoding="utf-8",
    )
    z = exporters._out(pid) / "godot_project.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as a:
        for f in sorted(root.rglob("*")):
            if f.is_file() and ".godot" not in f.relative_to(root).parts:
                a.write(f, f.relative_to(root))
    from . import game_qa

    qa = game_qa.run(pid, root)
    sources = [
        ("narrative_node", r["id"])
        for r in core.rows("SELECT id FROM narrative_nodes WHERE project_id=? AND status!='archived'", (pid,))
    ]
    sources += [
        ("game_portrait", r["id"]) for r in core.rows("SELECT id FROM game_portraits WHERE project_id=?", (pid,))
    ]
    d = exporters.register(
        pid,
        "godot_project",
        f"Progetto Godot ({game_design.TEMPLATES[tpl]['label']})",
        z,
        {
            "template": tpl,
            "levels": len(data["levels"]),
            "npcs": len(data["npcs"]),
            "items": len(data["items"]),
            "enemies": len(data["enemies"]),
            "quests": len(data["quests"]),
            "dialogues": len(data["dialogues"]),
            "qa": qa["status"],
            "validated": qa["runtime"].get("ok"),
            "errors": qa["runtime"].get("errors", [])[:20],
        },
        sources=sources,
    )
    return {**d, "template": tpl, "qa": qa}
