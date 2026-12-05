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
        out["qa"] = {"ok": q.get("ok"), "errors": q.get("errors", []), "returncode": q.get("returncode")}
        out["ok"] = bool(out["ok"]) and bool(q.get("ok"))
        out["errors"] = out["errors"] + q.get("errors", [])
    return out


def run(pid, root: Path | None = None) -> dict:
    root = Path(root or settings.path("exports") / pid / "godot_project")
    if not root.exists():
        return {"status": "missing", "checks": [], "runtime": {"ok": None, "ran": False}}
    mr, sl, nav, sv = missing_resources(root), scene_load(root), navigation(root), save_load(root)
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
    status = (
        "failed"
        if any(c[1] == "failed" for c in checks)
        else "warning" if any(c[1] == "warning" for c in checks) else "passed"
    )
    core.audit(pid, "game.qa", {"status": status})
    return {"status": status, "checks": checks, "runtime": rt}
