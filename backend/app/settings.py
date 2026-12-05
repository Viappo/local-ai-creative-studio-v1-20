"""Configurazione utente e percorsi dati (sez. 34, 39 del documento master).

Nessun percorso della macchina di sviluppo e codificato: tutto deriva da
- variabile d'ambiente LACS_HOME (cartella di configurazione), oppure
- %LOCALAPPDATA%\\LocalAICreativeStudio su Windows, ~/.local/share/local-ai-creative-studio altrove.

Il file settings.json in quella cartella puo spostare ogni categoria di dati su
un altro disco (SSD esterno, NAS supportato) senza toccare l'applicazione.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]
APP_NAME = "LocalAICreativeStudio"
_lock = threading.RLock()
_cache: dict | None = None

PATH_KEYS = ("database", "assets", "exports", "backups", "cache", "logs", "models", "tools")

DEFAULTS: dict = {
    "schema": 1,
    "paths": {},  # vuoto = default sotto la cartella home
    "services": {
        "ollama_url": "http://127.0.0.1:11434",
        "comfyui_url": "http://127.0.0.1:8188",
        "app_host": "127.0.0.1",
        "app_port": 8080,
    },
    "models": {
        "llm": "qwen3:8b",
        "llm_fast": "qwen3:4b",
        "embedding": "nomic-embed-text",
        "vision": "qwen2.5vl:7b",
        "piper_voice": "it_IT-paola-medium",
    },
    "workflows": {
        "comic_panel": "comic_sdxl_txt2img",
        "video_shot": "video_wan21_t2v_1_3b",
        "music_track": "music_ace_step_v1",
        "sound_effect": "sfx_stable_audio_3_small",
        "music_repaint": "music_ace_step_repaint",
        "video_i2v": "video_wan22_ti2v_5b_i2v",
        "video_reference": "video_wan21_vace_reference_1_3b",
        "anim_character": "anim_character_sdxl_openpose",
        "anim_character_ref": "anim_character_sdxl_ipadapter_openpose",
        "anim_inbetween": "anim_inbetween_wan21_vace_1_3b",
        "anim_background": "comic_sdxl_txt2img",
    },
    "profile": "auto",  # auto | basic | balanced | quality
    "mode": "LOCAL",  # LOCAL | HYBRID | CLOUD (solo LOCAL attivo in questa release)
    "author": "",
    "language": "it",
    "backup": {"retention": 20, "include_assets": True},
    "telemetry": False,
}


def home() -> Path:
    env = os.environ.get("LACS_HOME")
    if env:
        return Path(env).expanduser().resolve()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "local-ai-creative-studio"


def settings_file() -> Path:
    return home() / "settings.json"


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(force: bool = False) -> dict:
    global _cache
    with _lock:
        if _cache is not None and not force:
            return _cache
        data = {}
        f = settings_file()
        if f.exists():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
        cfg = _merge(DEFAULTS, data)
        # variabili d'ambiente storiche (compatibilita v1.20)
        env_map = {
            "OLLAMA_URL": ("services", "ollama_url"),
            "COMFYUI_URL": ("services", "comfyui_url"),
            "OLLAMA_MODEL": ("models", "llm"),
            "OLLAMA_EMBED_MODEL": ("models", "embedding"),
        }
        for env, (sec, key) in env_map.items():
            if os.environ.get(env):
                cfg[sec][key] = os.environ[env]
        _cache = cfg
        return cfg


def save(patch: dict) -> dict:
    """Unisce `patch` alle impostazioni salvate e scrive settings.json in modo atomico."""
    with _lock:
        f = settings_file()
        current = {}
        if f.exists():
            try:
                current = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                current = {}
        merged = _merge(current, patch)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, f)
        return load(force=True)


def get(section: str, key: str | None = None, default=None):
    cfg = load()
    val = cfg.get(section, default)
    if key is None:
        return val
    return (val or {}).get(key, default)


def path(kind: str) -> Path:
    """Restituisce (e crea) la cartella configurata per una categoria di dati."""
    if kind not in PATH_KEYS:
        raise KeyError(kind)
    configured = (load().get("paths") or {}).get(kind)
    if configured:
        p = Path(configured).expanduser()
    elif kind == "database":
        p = home() / "data"
    else:
        p = home() / kind
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_file() -> Path:
    return path("database") / "studio.db"


def app_version() -> str:
    f = APP_ROOT / "VERSION"
    return f.read_text(encoding="utf-8").strip() if f.exists() else "dev"


def public() -> dict:
    """Impostazioni visibili in UI, con i percorsi effettivi risolti."""
    cfg = copy.deepcopy(load())
    cfg["resolved_paths"] = {k: str(path(k)) for k in PATH_KEYS}
    cfg["home"] = str(home())
    cfg["app_root"] = str(APP_ROOT)
    cfg["version"] = app_version()
    return cfg


def reset_cache():
    global _cache
    with _lock:
        _cache = None
