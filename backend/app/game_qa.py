"""QC dei giochi (sez. 22): risorse mancanti, caricamento delle scene, navigazione della storia, salvataggio e
caricamento, errori a runtime. I controlli statici girano sempre; quelli a runtime con Godot headless quando e
installato (script di QA che percorre tutte le scene e prova salvataggio e ricaricamento).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import core, providers, settings

RES = re.compile(r"res://[^\"'\s\)\]]+")
TEXT_EXT = (".tscn", ".tres", ".gd", ".json", ".godot", ".cfg")


def _res_path(root: Path, res: str) -> Path:
    return root / res[len("res://") :]


def missing_resources(root: Path) -> dict:
    refs, missing = 0, []
    for f in root.rglob("*"):
        if not f.is_file() or f.suffix.lower() not in TEXT_EXT or f.name == "qa_runner.gd":
            continue
        for m in RES.findall(f.read_text(encoding="utf-8", errors="replace")):
            refs += 1
            if not _res_path(root, m).exists():
                missing.append({"file": str(f.relative_to(root)), "resource": m})
    return {"references": refs, "missing": missing}


def scene_load(root: Path) -> dict:
    problems = []
    proj = root / "project.godot"
    if not proj.exists():
        return {"scenes": 0, "problems": ["project.godot mancante"]}
    m = re.search(r'run/main_scene="([^"]+)"', proj.read_text(encoding="utf-8", errors="replace"))
    if not m:
        problems.append("Scena principale non dichiarata in project.godot")
    elif not _res_path(root, m.group(1)).exists():
        problems.append(f"Scena principale {m.group(1)} mancante")
    scenes = list(root.rglob("*.tscn"))
    for s in scenes:
        t = s.read_text(encoding="utf-8", errors="replace")
        if not t.startswith("[gd_scene"):
            problems.append(f"{s.name}: intestazione [gd_scene] mancante")
        for ext in re.findall(r'\[ext_resource[^\]]*path="([^"]+)"', t):
            if not _res_path(root, ext).exists():
                problems.append(f"{s.name}: risorsa esterna {ext} mancante")
        if "[node name=" not in t:
            problems.append(f"{s.name}: nessun nodo")
    return {"scenes": len(scenes), "problems": problems}


def navigation(root: Path) -> dict:
    """Storia percorribile: scene non vuote, id unici, collegamenti (next/choices) verso scene esistenti, nessuna scena
    irraggiungibile dalla prima."""
    f = root / "story.json"
    if not f.exists():
        return {"scenes": 0, "problems": ["story.json mancante"], "unreachable": []}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except ValueError as e:
        return {"scenes": 0, "problems": [f"story.json non valido: {e}"], "unreachable": []}
    sc = data.get("scenes", [])
    problems = []
    ids = [s.get("id") for s in sc]
    if len(set(ids)) != len(ids):
        problems.append("Id di scena duplicati")
    idx = {s.get("id"): i for i, s in enumerate(sc)}
    edges = {}
    for i, s in enumerate(sc):
        if not (s.get("text") or "").strip():
            problems.append(f"Scena {i + 1} '{s.get('title', '')}' senza testo")
        targets = []
        for c in s.get("choices", []) or []:
            targets.append(c.get("target"))
        if s.get("next"):
            targets.append(s["next"])
        bad = [t for t in targets if t not in idx]
        if bad:
            problems.append(f"Scena {i + 1}: collegamenti a scene inesistenti {bad}")
        nxt = [idx[t] for t in targets if t in idx]
        if not s.get("choices") and not s.get("next") and i + 1 < len(sc):
            nxt.append(i + 1)  # visual novel lineare: si prosegue con la successiva
        edges[i] = nxt
    seen, stack = set(), [0] if sc else []
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        stack.extend(edges.get(n, []))
    unreachable = [sc[i].get("title", str(i + 1)) for i in range(len(sc)) if i not in seen]
    if unreachable:
        problems.append(f"{len(unreachable)} scene irraggiungibili")
    return {"scenes": len(sc), "problems": problems, "unreachable": unreachable[:20]}


def save_load(root: Path) -> dict:
    gd = "\n".join(
        f.read_text(encoding="utf-8", errors="replace") for f in root.rglob("*.gd") if f.name != "qa_runner.gd"
    )
    has_save = bool(re.search(r"func\s+save_game", gd))
    has_load = bool(re.search(r"func\s+load_game", gd))
    user = "user://" in gd
    problems = []
    if not has_save or not has_load:
        problems.append("Mancano save_game/load_game")
    if (has_save or has_load) and not user:
        problems.append("Il salvataggio non usa user:// (in un gioco esportato res:// e di sola lettura)")
    return {"save": has_save, "load": has_load, "user_dir": user, "problems": problems}


def runtime(pid, root: Path) -> dict:
    g = providers.godot()
    if not g.exe():
        return {"ok": None, "ran": False, "note": "Godot non installato: controlli a runtime non eseguiti"}
    v = g.run({"capability": "game.validate", "project_dir": str(root)}, project_id=pid)
    out = {"ok": v.get("ok"), "ran": True, "errors": v.get("errors", [])}
    if (root / "qa_runner.gd").exists():
        q = g.run({"capability": "game.qa", "project_dir": str(root)}, project_id=pid)
        line = next((l for l in (q.get("stdout") or "").splitlines() if l.startswith(("QA_OK", "QA_FAIL"))), "")
        out["qa"] = {
            "ok": q.get("ok"),
            "errors": q.get("errors", []),
            "returncode": q.get("returncode"),
            "summary": line,
        }
        out["ok"] = bool(out["ok"]) and bool(q.get("ok"))
        out["errors"] = out["errors"] + q.get("errors", [])
    return out


def run(pid, root: Path | None = None) -> dict:
    root = Path(root or settings.path("exports") / pid / "godot_project")
    if not root.exists():
        return {"status": "missing", "checks": [], "runtime": {"ok": None, "ran": False}}
    data_file = root / "data.json"
    data = json.loads(data_file.read_text(encoding="utf-8")) if data_file.exists() else None
    mr, sl, sv = missing_resources(root), scene_load(root), save_load(root)
    nav = (
        navigation(root) if data is None else {"scenes": len(data.get("levels", [])), "problems": [], "unreachable": []}
    )
    rt = runtime(pid, root)
    checks = [
        (
            "game_missing_resources",
            "failed" if mr["missing"] else "passed",
            {
                "metric": "risorse mancanti",
                "value": len(mr["missing"]),
                "threshold": 0,
                **mr,
                "missing": mr["missing"][:20],
            },
        ),
        (
            "game_scene_load",
            "failed" if sl["problems"] else "passed",
            {"metric": "scene non caricabili", "value": len(sl["problems"]), "threshold": 0, **sl},
        ),
        (
            "game_navigation",
            (
                "failed"
                if any("inesistenti" in p or "irraggiungibili" in p for p in nav["problems"])
                else ("warning" if nav["problems"] else "passed")
            ),
            {"metric": "problemi di navigazione", "value": len(nav["problems"]), "threshold": 0, **nav},
        ),
        (
            "game_save_load",
            "failed" if sv["problems"] else "passed",
            {"metric": "salvataggio/caricamento", "value": len(sv["problems"]), "threshold": 0, **sv},
        ),
        (
            "game_runtime",
            "warning" if rt["ok"] is None else ("passed" if rt["ok"] else "failed"),
            {
                "metric": "errori a runtime",
                "value": len(rt.get("errors", [])) if rt.get("ran") else None,
                "threshold": 0,
                **{k: v for k, v in rt.items() if k != "errors"},
                "errors": rt.get("errors", [])[:20],
            },
        ),
    ]
    if data is not None:  # livelli, dialoghi, missioni e comandi del Game Studio
        checks = [c for c in checks if c[0] != "game_navigation"] + check_game_data(data)
        if rt.get("qa"):
            checks.append(
                (
                    "game_runtime_input",
                    "passed" if rt["qa"].get("ok") else "failed",
                    {
                        "metric": "prove di comando, dialoghi e salvataggio a runtime",
                        "value": rt["qa"].get("summary", ""),
                        "threshold": "QA_OK",
                    },
                )
            )
    status = (
        "failed"
        if any(c[1] == "failed" for c in checks)
        else "warning" if any(c[1] == "warning" for c in checks) else "passed"
    )
    core.audit(pid, "game.qa", {"status": status})
    return {"status": status, "checks": checks, "runtime": rt}


# ============================================================================================ P7/P8: dati di gioco
SOLID = {"topdown": "#~ ", "platformer": "#", "puzzle": "#", "point_click": ""}


def solve_sokoban(rows, max_states=200_000) -> dict:
    """Ricerca in ampiezza sulle spinte (stato = casse + zona raggiungibile dal giocatore): numero minimo di spinte."""
    walls, goals, boxes, player = set(), set(), set(), None
    for y, r in enumerate(rows):
        for x, c in enumerate(r):
            if c == "#":
                walls.add((x, y))
            if c in ".*+":
                goals.add((x, y))
            if c in "$*":
                boxes.add((x, y))
            if c in "@+":
                player = (x, y)
    if player is None or not boxes or len(boxes) != len(goals):
        return {"solvable": False, "reason": "servono un giocatore e tante casse quanti obiettivi"}
    dirs = ((1, 0), (-1, 0), (0, 1), (0, -1))
    # celle "morte": un angolo che non e obiettivo blocca la cassa per sempre
    dead = set()
    xs = [x for r in rows for x in range(len(r))]
    for y in range(len(rows)):
        for x in range(len(rows[y])):
            if (x, y) in walls or (x, y) in goals:
                continue
            horiz = (x - 1, y) in walls or (x + 1, y) in walls
            vert = (x, y - 1) in walls or (x, y + 1) in walls
            if horiz and vert:
                dead.add((x, y))
    del xs

    def reach(p, bx):
        seen = {p}
        st = [p]
        while st:
            c = st.pop()
            for dx, dy in dirs:
                n = (c[0] + dx, c[1] + dy)
                if n not in seen and n not in walls and n not in bx:
                    seen.add(n)
                    st.append(n)
        return seen

    start = frozenset(boxes)
    r0 = reach(player, start)
    seen = {(start, min(r0))}
    frontier = [(start, r0)]
    pushes = 0
    while frontier:
        if any(b == goals for b, _ in frontier):
            return {"solvable": True, "moves": pushes, "states": len(seen)}
        pushes += 1
        nxt = []
        for bx, area in frontier:
            for b in bx:
                for dx, dy in dirs:
                    stand, to = (b[0] - dx, b[1] - dy), (b[0] + dx, b[1] + dy)
                    if stand not in area or to in walls or to in bx or to in dead:
                        continue
                    nb = frozenset(bx - {b} | {to})
                    na = reach(b, nb)
                    key = (nb, min(na))
                    if key in seen:
                        continue
                    seen.add(key)
                    if len(seen) > max_states:
                        return {
                            "solvable": None,
                            "reason": f"oltre {max_states} stati: non verificato",
                            "states": len(seen),
                        }
                    nxt.append((nb, na))
        frontier = nxt
    return {
        "solvable": False,
        "reason": "nessuna sequenza di spinte porta tutte le casse sugli obiettivi",
        "states": len(seen),
    }


def _bfs(start, ok):
    seen = {start}
    st = [start]
    while st:
        x, y = st.pop()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            n = (x + dx, y + dy)
            if n not in seen and ok(n):
                seen.add(n)
                st.append(n)
    return seen


def _platform_reach(tiles, start, jump=4, run=4):
    """Posizioni in piedi raggiungibili: camminare, cadere, saltare fino a 'jump' tile in alto e 'run' di lato."""
    h, w = len(tiles), len(tiles[0])

    def ch(x, y):
        return "#" if not (0 <= x < w) else (" " if y >= h else ("#" if y < 0 else tiles[y][x]))

    def free(x, y):
        return ch(x, y) not in "#"

    def stand(x, y):
        return free(x, y) and ch(x, y) != "^" and (ch(x, y + 1) in "#=")

    def land(x, y):  # cade dalla cella (x,y) fino al primo appoggio
        while y < h + 1 and free(x, y):
            if ch(x, y) == "^":
                return None
            if ch(x, y + 1) in "#=":
                return (x, y)
            y += 1
        return None

    s = land(*start) or start
    seen = {s}
    st = [s]
    while st:
        x, y = st.pop()
        cand = []
        for dx in (-1, 1):
            if free(x + dx, y):
                cand.append(land(x + dx, y))
        for up in range(0, jump + 1):
            if not free(x, y - up):
                break
            for dx in range(-run, run + 1):
                tx, ty = x + dx, y - up
                path_free = all(free(x + (k if dx > 0 else -k), ty) for k in range(0, abs(dx) + 1))
                if path_free and free(tx, ty):
                    cand.append(land(tx, ty))
        for c in cand:
            if c and c not in seen and stand(*c):
                seen.add(c)
                st.append(c)
    return seen


def check_game_data(data: dict) -> list:
    """Controlli statici sui dati del gioco: collisioni, navigazione, dialoghi, missioni, comandi."""
    from .game_builder import REQUIRED_INPUT

    fam = data.get("family", "topdown")
    levels = data.get("levels", [])
    ids = {lv["id"] for lv in levels}
    npcs, items, enemies = data.get("npcs", {}), data.get("items", {}), data.get("enemies", {})
    collisions, nav, warn_nav = [], [], []
    placed_items, placed_enemies, placed_npcs = set(), set(), set()
    puzzle = []
    for lv in levels:
        tiles, name = lv["tiles"], lv["name"]
        h, w = len(tiles), len(tiles[0]) if tiles else 0
        solid = SOLID.get(fam, "#")

        def is_solid(x, y, tiles=tiles, w=w, h=h, solid=solid):
            return not (0 <= x < w and 0 <= y < h) or tiles[y][x] in solid

        ents = lv.get("entities", [])
        for e in ents:
            if e["type"] == "item":
                placed_items.add(e.get("ref"))
            if e["type"] == "enemy":
                placed_enemies.add(e.get("ref"))
            if e["type"] == "npc":
                placed_npcs.add(e.get("ref"))
            if e["type"] == "hotspot" and e.get("props", {}).get("gives_item"):
                placed_items.add(e["props"]["gives_item"])
            ref = e.get("ref")
            kind_map = {"npc": npcs, "item": items, "enemy": enemies}
            if e["type"] in kind_map and ref not in kind_map[e["type"]]:
                nav.append(f"{name}: {e['type']} con riferimento inesistente")
            tl = (e.get("props") or {}).get("to_level")
            if tl and tl not in ids:
                nav.append(f"{name}: collegamento a un livello inesistente")
        if fam in ("topdown", "platformer"):
            players = [e for e in ents if e["type"] == "player"]
            if not players:
                collisions.append(f"{name}: manca il punto di partenza del giocatore")
                continue
            for e in ents:
                if e["type"] in ("player", "npc", "item", "enemy", "door", "exit", "goal", "sign") and is_solid(
                    e["x"], e["y"]
                ):
                    collisions.append(f"{name}: {e['type']} in ({e['x']},{e['y']}) dentro un muro")
            p = (players[0]["x"], players[0]["y"])
            if fam == "topdown":
                edge_open = [x for x in range(w) if not is_solid(x, 0) or not is_solid(x, h - 1)] + [
                    y for y in range(h) if not is_solid(0, y) or not is_solid(w - 1, y)
                ]
                if edge_open:
                    warn_nav.append(f"{name}: bordo della mappa aperto")
                area = _bfs(p, lambda c: not is_solid(*c))
                for e in ents:
                    if e["type"] != "player" and not is_solid(e["x"], e["y"]):
                        near = {(e["x"] + dx, e["y"] + dy) for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))}
                        if not near & area:
                            (nav if e["type"] in ("exit", "goal", "door", "item", "npc") else warn_nav).append(
                                f"{name}: {e['type']} in ({e['x']},{e['y']}) irraggiungibile"
                            )
            else:
                area = _platform_reach(tiles, p)
                cols = {}
                for x, y in area:
                    cols.setdefault(x, set()).add(y)
                for e in ents:
                    if e["type"] in ("goal", "exit", "item", "door"):
                        ok = any(
                            abs(ax - e["x"]) <= 1
                            and 0 <= ay - e["y"] <= 2
                            or abs(ax - e["x"]) <= 1
                            and 0 <= e["y"] - ay <= 4
                            for ax, ay in area
                        )
                        if not ok:
                            (nav if e["type"] in ("goal", "exit", "door") else warn_nav).append(
                                f"{name}: {e['type']} in ({e['x']},{e['y']}) non raggiungibile saltando"
                            )
                if not any(e["type"] in ("goal", "exit") for e in ents) and lv is not levels[-1]:
                    warn_nav.append(f"{name}: nessuna uscita verso il livello successivo")
        elif fam == "puzzle":
            sol = solve_sokoban(tiles)
            puzzle.append({"livello": name, **{k: v for k, v in sol.items() if k != "states"}})
            if sol["solvable"] is False:
                nav.append(f"{name}: puzzle non risolvibile ({sol.get('reason')})")
            elif sol["solvable"] is None:
                warn_nav.append(f"{name}: risolvibilita non verificata ({sol.get('reason')})")
        elif fam == "point_click":
            for e in ents:
                if e["type"] == "hotspot" and (e["x"] + e.get("w", 1) > w or e["y"] + e.get("h", 1) > h):
                    collisions.append(f"{name}: punto interattivo fuori dalla stanza")
            if not any(e["type"] == "hotspot" for e in ents):
                nav.append(f"{name}: stanza senza punti interattivi")
    # dialoghi: collegamenti, raggiungibilita, una fine raggiungibile, riferimenti
    dlg_problems, dlg_warn = [], []
    for did, d in data.get("dialogues", {}).items():
        nodes = d.get("nodes", {})
        if d.get("start") not in nodes:
            dlg_problems.append(f"{d.get('name', did)}: nodo iniziale mancante")
            continue
        edges = {}
        for nid, n in nodes.items():
            t = [c.get("target", "") for c in n.get("choices", [])] + ([n["next"]] if n.get("next") else [])
            bad = [x for x in t if x and x not in nodes]
            if bad:
                dlg_problems.append(f"{d.get('name', did)}: la battuta {nid} punta a {bad} inesistenti")
            edges[nid] = [x for x in t if x in nodes]
            for a in n.get("actions", []):
                if a.get("item") and a["item"] not in items:
                    dlg_problems.append(f"{d.get('name', did)}: oggetto inesistente in un'azione")
                if a.get("quest") and a["quest"] not in data.get("quests", {}):
                    dlg_problems.append(f"{d.get('name', did)}: missione inesistente in un'azione")
        seen = _bfs_graph(d["start"], edges)
        unreached = [n for n in nodes if n not in seen]
        if unreached:
            dlg_warn.append(f"{d.get('name', did)}: {len(unreached)} battute irraggiungibili")
        ends = [n for n in seen if not edges.get(n) or any(a.get("type") == "end" for a in nodes[n].get("actions", []))]
        if not ends:
            dlg_problems.append(f"{d.get('name', did)}: nessuna fine raggiungibile (ciclo)")
    for nid, n in npcs.items():
        if n.get("dialogue") and n["dialogue"] not in data.get("dialogues", {}):
            dlg_problems.append(f"NPC {n['name']}: dialogo inesistente")
    # missioni: obiettivi completabili
    q_problems, q_warn = [], []
    gives = set(placed_items)
    for d in data.get("dialogues", {}).values():
        for n in d.get("nodes", {}).values():
            gives |= {a.get("item") for a in n.get("actions", []) if a.get("type") == "give_item"}
    for en in enemies.values():
        gives |= {l["item"] for l in en.get("loot", [])}
    for q in data.get("quests", {}).values():
        for r in q.get("rewards", []):
            gives.add(r["item"])
    for qid, q in data.get("quests", {}).items():
        for o in q.get("objectives", []):
            t = o.get("target")
            if o["type"] == "talk" and t not in npcs:
                q_problems.append(f"{q['name']}: NPC da incontrare inesistente")
            elif o["type"] == "talk" and fam != "point_click" and t not in placed_npcs:
                q_warn.append(f"{q['name']}: l'NPC da incontrare non e in nessun livello")
            elif o["type"] == "collect" and t not in items:
                q_problems.append(f"{q['name']}: oggetto da raccogliere inesistente")
            elif o["type"] == "collect" and t not in gives:
                q_problems.append(f"{q['name']}: l'oggetto '{items[t]['name']}' non si trova da nessuna parte")
            elif o["type"] == "defeat" and (t not in enemies or t not in placed_enemies):
                q_problems.append(f"{q['name']}: il nemico da sconfiggere non e in nessun livello")
            elif o["type"] == "reach" and t.split(":")[0] not in ids:
                q_problems.append(f"{q['name']}: luogo da raggiungere inesistente")
        if q.get("giver") and q["giver"] not in npcs:
            q_problems.append(f"{q['name']}: chi assegna la missione non esiste")
    # comandi
    need = REQUIRED_INPUT.get(fam, ())
    inp = data.get("input", {})
    missing_inp = [a for a in need if not inp.get(a)]
    keys = {}
    for a, ks in inp.items():
        for k in ks:
            keys.setdefault(k, []).append(a)
    clash = [
        f"{k}: {', '.join(v)}"
        for k, v in keys.items()
        if len(v) > 1 and not set(v) <= {"interact", "confirm", "up", "jump"}
    ]
    return [
        (
            "game_collision",
            "failed" if collisions else "passed",
            {"metric": "problemi di collisione", "value": len(collisions), "threshold": 0, "problemi": collisions[:20]},
        ),
        (
            "game_level_navigation",
            "failed" if nav else ("warning" if warn_nav else "passed"),
            {
                "metric": "elementi irraggiungibili o collegamenti rotti",
                "value": len(nav),
                "threshold": 0,
                "problemi": nav[:20],
                "avvisi": warn_nav[:20],
                **({"puzzle": puzzle} if puzzle else {}),
            },
        ),
        (
            "game_dialogues",
            "failed" if dlg_problems else ("warning" if dlg_warn else "passed"),
            {
                "metric": "dialoghi con problemi",
                "value": len(dlg_problems),
                "threshold": 0,
                "dialoghi": len(data.get("dialogues", {})),
                "problemi": dlg_problems[:20],
                "avvisi": dlg_warn[:20],
            },
        ),
        (
            "game_quests",
            "failed" if q_problems else ("warning" if q_warn else "passed"),
            {
                "metric": "missioni non completabili",
                "value": len(q_problems),
                "threshold": 0,
                "missioni": len(data.get("quests", {})),
                "problemi": q_problems[:20],
                "avvisi": q_warn[:20],
            },
        ),
        (
            "game_input",
            "failed" if missing_inp else ("warning" if clash else "passed"),
            {
                "metric": "comandi mancanti",
                "value": len(missing_inp),
                "threshold": 0,
                "mancanti": missing_inp,
                "conflitti": clash,
                "comandi": len(inp),
            },
        ),
    ]


def _bfs_graph(start, edges):
    seen = {start}
    st = [start]
    while st:
        n = st.pop()
        for m in edges.get(n, []):
            if m not in seen:
                seen.add(m)
                st.append(m)
    return seen


def check_level(pid, level_id) -> dict:
    """Controllo rapido di un livello dall'editor: collisioni, raggiungibilita e (puzzle) risolvibilita."""
    from . import game_builder, game_design

    lv = game_design.get(pid, level_id)
    fam = game_design.family(lv["template"])
    ents = {k: {e["id"]: e for e in game_design.entities(pid, k)} for k in ("npc", "item", "enemy")}
    data = {
        "family": fam,
        "input": game_builder.INPUT[fam],
        "npcs": ents["npc"],
        "items": ents["item"],
        "enemies": ents["enemy"],
        "dialogues": {},
        "quests": {},
        "levels": [{"id": lv["id"], "name": lv["name"], "tiles": lv["tiles"], "entities": lv["entities"]}],
    }
    checks = [c for c in check_game_data(data) if c[0] in ("game_collision", "game_level_navigation")]
    for c in checks:  # collegamenti verso altri livelli: qui si controlla solo questo livello
        if c[0] == "game_level_navigation":
            c[2]["problemi"] = [p for p in c[2]["problemi"] if "livello inesistente" not in p]
    return {
        "checks": [
            {
                "type": a,
                "status": "failed" if d.get("problemi") else ("warning" if d.get("avvisi") else "passed"),
                "details": d,
            }
            for a, _, d in checks
        ]
    }
