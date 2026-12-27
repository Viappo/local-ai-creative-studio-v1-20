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
            # solo i modelli ammessi (scelta di Stefano): gli altri presenti in Ollama non vengono usati ne mostrati
            allowed = [m for m in models if m.removesuffix(":latest") in settings.ALLOWED_OLLAMA_MODELS or m == "qwen3:latest"]
            return {"ok": True, "version": v, "url": self.url, "models": allowed, "other_models": len(models) - len(allowed)}
        except Exception as e:  # noqa: BLE001 - lo stato e informativo
            return {"ok": False, "url": self.url, "error": _short(e)}

    def installed_models(self) -> list[str]:
        h = self.health()
        return h.get("models", []) if h.get("ok") else []

    def estimate_resources(self, job):
        model = job.get("model") or settings.get("models", "llm")
        size = {"qwen3:8b": 6.0, "gpt-oss:20b": 14.0, "qwen3-coder:30b": 19.0, "nomic-embed-text": 0.5}.get(model, 6.0)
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
                    # contesto abbastanza grande per descrizioni lunghe (circa 3 caratteri per token + risposta)
                    "num_ctx": job.get("num_ctx") or min(32768, max(8192, 1024 * (sum(len(str(m.get("content", ""))) for m in job["messages"]) // 3 // 1024 + 5))),
                }.items()
                if v is not None
            },
        }
        if job.get("keep_alive") is not None:
            payload["keep_alive"] = job["keep_alive"]  # 0 = scarica subito il modello (es. gpt-oss dopo la scaletta)
        if str(model).startswith("gpt-oss"):
            payload["think"] = "low"  # gpt-oss non spegne il ragionamento: al minimo, per non allungare i tempi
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

    def delete_model(self, model: str) -> dict:
        """Rimuove un modello da Ollama (Model Manager)."""
        with self._client(60) as c:
            r = c.request("DELETE", self.url + "/api/delete", json={"model": model})
            if r.status_code not in (200, 404):
                raise ProviderError(f"Ollama non ha rimosso {model}: {r.text[:200]}")
        return {"ok": True}

    def generate_stats(self, model: str, prompt: str, num_predict=96) -> dict:
        """Generazione breve per il collaudo: velocita in token/s misurata da Ollama stesso."""
        d = self._post(
            "/api/generate",
            {
                "model": model,
                "prompt": prompt,
                "stream": False,
                "think": False,
                "options": {"num_predict": num_predict, "seed": 1},
            },
            600,
        )
        n, dur = d.get("eval_count") or 0, (d.get("eval_duration") or 0) / 1e9
        return {"tokens": n, "tokens_per_s": n / dur if dur else 0, "load_s": (d.get("load_duration") or 0) / 1e9}

    def loaded_models(self) -> list[str]:
        try:
            with self._client(5) as c:
                return [m["name"] for m in c.get(self.url + "/api/ps").json().get("models", [])]
        except Exception:  # noqa: BLE001 - informativo
            return []

    def unload_all(self) -> list[str]:
        """Scarica dalla memoria (VRAM) i modelli caricati: keep_alive 0."""
        out = []
        for m in self.loaded_models():
            self._post("/api/generate", {"model": m, "keep_alive": 0}, 60)
            out.append(m)
        return out


def _short(e: Exception) -> str:
    s = str(e)
    return s if len(s) < 200 else s[:200] + "..."
