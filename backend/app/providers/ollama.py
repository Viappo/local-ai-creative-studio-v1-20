"""Adapter Ollama: generazione testo, output strutturato, embedding."""

from __future__ import annotations

import json

import httpx

from .. import settings
from ..errors import EngineNotInstalled, ProviderError, ProviderUnavailable
from .base import Provider


class OllamaProvider(Provider):
    name = "ollama"
    engine = "Ollama"
    license = "MIT (runtime); licenza del modello registrata per modello"
    caps = ("text.generate", "text.structured", "text.embed", "vision.structured")

    @property
    def url(self) -> str:
        return settings.get("services", "ollama_url").rstrip("/")

    def _client(self, timeout=10):
        return httpx.Client(timeout=timeout, trust_env=False)

    def health(self) -> dict:
        try:
            with self._client(2) as c:
                v = c.get(self.url + "/api/version").json().get("version")
                models = [m["name"] for m in c.get(self.url + "/api/tags").json().get("models", [])]
            return {"ok": True, "version": v, "url": self.url, "models": models}
        except Exception as e:  # noqa: BLE001 - lo stato e informativo
            return {"ok": False, "url": self.url, "error": _short(e)}

    def installed_models(self) -> list[str]:
        h = self.health()
        return h.get("models", []) if h.get("ok") else []

    def estimate_resources(self, job):
        model = job.get("model") or settings.get("models", "llm")
        size = {"qwen3:4b": 3.0, "qwen3:8b": 6.0, "qwen3:14b": 10.0, "qwen2.5vl:7b": 8.0}.get(model, 6.0)
        return {"gpu": True, "vram_gb": size, "ram_gb": size + 2, "disk_gb": 0}

    def _post(self, path, payload, timeout):
        try:
            with self._client(timeout) as c:
                r = c.post(self.url + path, json=payload)
        except httpx.ConnectError as e:
            raise ProviderUnavailable(
                f"Ollama non raggiungibile su {self.url}",
                hint="Avvia lo Studio con AVVIA.bat (avvia anche Ollama) o controlla l'indirizzo in Sistema > Impostazioni.",
            ) from e
        except httpx.TimeoutException as e:
            raise ProviderError(f"Ollama non ha risposto entro {timeout} secondi") from e
        if r.status_code == 404 and "not found" in r.text.lower():
            model = payload.get("model")
            raise EngineNotInstalled(
                f"Modello '{model}' non presente in Ollama",
                hint=f"Sistema > Componenti > installa '{model}', oppure esegui: ollama pull {model}",
            )
        if r.status_code >= 400:
            raise ProviderError(f"Ollama ha restituito un errore {r.status_code}: {r.text[:300]}")
        return r.json()

    def execute(self, job):
        cap = job["capability"]
        model = job.get("model") or settings.get("models", "embedding" if cap == "text.embed" else "llm")
        if cap == "text.embed":
            data = self._post("/api/embed", {"model": model, "input": job["texts"]}, job.get("timeout", 300))
            return {
                "embeddings": data["embeddings"],
                "model": model,
                "outputs_meta": [{"vectors": len(data["embeddings"])}],
            }
        payload = {
            "model": model,
            "stream": False,
            "think": False,
            "messages": job["messages"],
            "options": {
                k: v
                for k, v in {
                    "temperature": job.get("temperature"),
                    "seed": job.get("seed"),
                    "num_ctx": job.get("num_ctx", 8192),
                }.items()
                if v is not None
            },
        }
        if cap in ("text.structured", "vision.structured"):
            payload["format"] = job["schema"]
        data = self._post("/api/chat", payload, job.get("timeout", 900))
        content = data.get("message", {}).get("content", "")
        out = {
            "text": content,
            "model": model,
            "outputs_meta": [{"chars": len(content), "eval_count": data.get("eval_count")}],
        }
        if cap in ("text.structured", "vision.structured"):
            try:
                out["data"] = json.loads(content)
            except ValueError as e:
                raise ProviderError(
                    "Il modello non ha restituito JSON valido", details={"inizio": content[:200]}
                ) from e
        return out

    def pull(self, model: str, timeout=3600) -> dict:
        return self._post("/api/pull", {"model": model, "stream": False}, timeout)


def _short(e: Exception) -> str:
    s = str(e)
    return s if len(s) < 200 else s[:200] + "..."
