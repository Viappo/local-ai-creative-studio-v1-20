"""Versione in esecuzione e versioni piu recenti estratte in cartelle vicine.

"Estrai tutto" di Windows crea una cartella nuova per ogni zip, mentre il collegamento sul desktop apre la cartella di
prima: lo Studio continuava a girare con una versione vecchia senza dirlo. Il launcher riallinea collegamenti e
install.json (logs/versions.json); qui l'app controlla anche da sola e mostra un avviso con la cartella giusta.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import settings


def _key(v: str) -> tuple:
    out = []
    for p in (v or "").strip().split("."):
        try:
            out.append(int(p.lstrip("vV")))
        except ValueError:
            out.append(0)
    return tuple(out)


def _app_version(d: Path) -> str | None:
    try:
        if not (d / "backend" / "app" / "main.py").is_file():
            return None
        if not ((d / "bin" / "StudioLauncher.exe").exists() or (d / "bin" / "StudioLauncher").exists()):
            return None
        return (d / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return None


def _subdirs(d: Path) -> list[Path]:
    try:
        return [x for x in sorted(d.iterdir())[:200] if x.is_dir() and not x.name.startswith(".")]
    except OSError:
        return []


def _candidates(root: Path, registered: Path | None) -> list[Path]:
    seen, out = set(), []
    bases = [root] + ([registered] if registered else [])
    for b in bases:
        for top in (b, b.parent, b.parent.parent):  # anche zip nuovi estratti dentro la cartella vecchia
            for d in [top] + _subdirs(top):
                for x in [d] + _subdirs(d):
                    k = str(x).lower()
                    if k not in seen:
                        seen.add(k)
                        out.append(x)
    return out


def check(root: Path | None = None) -> dict:
    root = Path(root or settings.APP_ROOT)
    running = settings.app_version() if root == settings.APP_ROOT else (_app_version(root) or "")
    registered = None
    try:
        info = json.loads((settings.home() / "install.json").read_text(encoding="utf-8"))
        registered = Path(info["app_root"]) if info.get("app_root") else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    best_root, best = root, running
    for d in _candidates(root, registered):
        v = _app_version(d)
        if v and _key(v) > _key(best):
            best_root, best = d, v
    newer = best_root != root
    return {
        "running": {"version": running, "root": str(root)},
        "newest": {"version": best, "root": str(best_root)},
        "newer_available": newer,
        "message": (
            f"Stai usando la versione {running}, ma in {best_root} c'e la {best}. Chiudi lo Studio (anche dall'icona "
            f"vicino all'orologio) e avvia AVVIA.bat da quella cartella: da li in poi il collegamento sul desktop "
            f"apre la versione nuova."
            if newer
            else ""
        ),
    }
