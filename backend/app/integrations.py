"""Compatibilita v1.20: le integrazioni passano ora dal Provider Layer (backend/app/providers)."""

from __future__ import annotations

from pathlib import Path

from . import providers
from .errors import StudioError


def ffmpeg(args):
    return providers.ffmpeg().ffmpeg(list(args))


def godot_exe():
    return providers.godot().exe()


def godot_check(project_dir: Path):
    if not Path(project_dir).exists():
        return {"ok": False, "error": "Progetto Godot non ancora esportato: genera prima i deliverable"}
    try:
        return providers.godot().run({"capability": "game.validate", "project_dir": str(project_dir)})
    except StudioError as e:
        return {"ok": False, "error": e.message, "hint": e.hint}
