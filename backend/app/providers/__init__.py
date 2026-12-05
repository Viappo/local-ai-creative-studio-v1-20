"""Provider Layer: i vertical chiedono capacita astratte, non motori specifici (sez. 41)."""

from __future__ import annotations

from ..errors import ProviderUnavailable
from .base import Provider, components_lock, find_executable
from .chatterbox import ChatterboxProvider
from .comfyui import ComfyUIProvider, apply_bindings, set_path
from .media_tools import DemucsProvider, FFmpegProvider, GodotProvider, PiperProvider, RhubarbProvider
from .ollama import OllamaProvider

_REGISTRY: dict[str, Provider] | None = None


def registry() -> dict[str, Provider]:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = {
            p.name: p
            for p in (
                OllamaProvider(),
                ComfyUIProvider(),
                FFmpegProvider(),
                GodotProvider(),
                PiperProvider(),
                DemucsProvider(),
                ChatterboxProvider(),
                RhubarbProvider(),
            )
        }
    return _REGISTRY


def get(name: str) -> Provider:
    return registry()[name]


def for_capability(capability: str, require_healthy: bool = True) -> Provider:
    candidates = [p for p in registry().values() if capability in p.caps]
    if not candidates:
        raise ProviderUnavailable(f"Nessun motore registrato per la capacita '{capability}'")
    if not require_healthy:
        return candidates[0]
    for p in candidates:
        if p.health().get("ok"):
            return p
    names = ", ".join(p.engine for p in candidates)
    raise ProviderUnavailable(
        f"Nessun motore disponibile per '{capability}' ({names} non raggiungibile)",
        hint="Avvia lo Studio con AVVIA.bat o controlla Sistema > Componenti.",
    )


def ollama() -> OllamaProvider:
    return registry()["ollama"]  # type: ignore[return-value]


def comfyui() -> ComfyUIProvider:
    return registry()["comfyui"]  # type: ignore[return-value]


def ffmpeg() -> FFmpegProvider:
    return registry()["ffmpeg"]  # type: ignore[return-value]


def godot() -> GodotProvider:
    return registry()["godot"]  # type: ignore[return-value]


def piper() -> PiperProvider:
    return registry()["piper"]  # type: ignore[return-value]


def demucs() -> DemucsProvider:
    return registry()["demucs"]  # type: ignore[return-value]


def rhubarb() -> RhubarbProvider:
    return registry()["rhubarb"]  # type: ignore[return-value]


def chatterbox() -> ChatterboxProvider:
    return registry()["chatterbox"]  # type: ignore[return-value]


__all__ = [
    "Provider",
    "registry",
    "get",
    "for_capability",
    "ollama",
    "comfyui",
    "ffmpeg",
    "godot",
    "piper",
    "demucs",
    "chatterbox",
    "apply_bindings",
    "set_path",
    "components_lock",
    "find_executable",
]
