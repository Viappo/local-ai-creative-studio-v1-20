"""Adapter ComfyUI: esecuzione di workflow API (immagini, video, musica)."""

from __future__ import annotations

import json
import time
import urllib.parse
import uuid
from pathlib import Path

import httpx

from .. import settings
from ..errors import EngineNotInstalled, ProviderError, ProviderUnavailable
from .base import Provider


class ComfyUIProvider(Provider):
    name = "comfyui"
    engine = "ComfyUI"
    license = "GPL-3.0 (runtime); licenza del modello registrata per workflow"
    caps = ("image.generate", "video.generate", "audio.music", "workflow.run")

    @property
    def url(self) -> str:
        return settings.get("services", "comfyui_url").rstrip("/")

    def _client(self, timeout=30):
        return httpx.Client(timeout=timeout, trust_env=False)

    def _req(self, method, path, timeout=30, **kw):
        try:
            with self._client(timeout) as c:
                r = c.request(method, self.url + path, **kw)
        except httpx.ConnectError as e:
            raise ProviderUnavailable(
                f"ComfyUI non raggiungibile su {self.url}",
                hint="Avvia lo Studio con AVVIA.bat (avvia anche ComfyUI) o verifica Sistema > Componenti.",
            ) from e
        except httpx.TimeoutException as e:
            raise ProviderError(f"ComfyUI non ha risposto entro {timeout} secondi") from e
        return r

    def health(self) -> dict:
        try:
            with self._client(2) as c:
                s = c.get(self.url + "/system_stats").json()
            devices = [
                {
                    "name": d.get("name"),
                    "type": d.get("type"),
                    "vram_total": d.get("vram_total"),
                    "vram_free": d.get("vram_free"),
                }
                for d in s.get("devices", [])
            ]
            return {
                "ok": True,
                "url": self.url,
                "version": s.get("system", {}).get("comfyui_version"),
                "devices": devices,
            }
        except Exception as e:  # noqa: BLE001
            out = {"ok": False, "url": self.url, "error": str(e)[:200]}
            reason = _log_reason()
            if reason:
                out["error"] = reason
            return out

    def free(self) -> dict:
        """Chiede a ComfyUI di scaricare i modelli e liberare la VRAM (endpoint /free)."""
        r = self._req("POST", "/free", timeout=30, json={"unload_models": True, "free_memory": True})
        return {"ok": r.status_code < 400, "status": r.status_code}

    def object_info(self) -> dict:
        r = self._req("GET", "/object_info", timeout=30)
        r.raise_for_status()
        return r.json()

    def upload_image(self, path: Path) -> str:
        with open(path, "rb") as f:
            r = self._req(
                "POST", "/upload/image", timeout=120, files={"image": (Path(path).name, f, "application/octet-stream")}
            )
        if r.status_code >= 400:
            raise ProviderError(f"Caricamento immagine di riferimento rifiutato: {r.text[:200]}")
        j = r.json()
        return j.get("name") or j.get("filename")

    def queue(self, graph: dict) -> str:
        r = self._req("POST", "/prompt", timeout=60, json={"prompt": graph, "client_id": str(uuid.uuid4())})
        if r.status_code >= 400:
            try:
                err = r.json()
            except ValueError:
                err = {"error": r.text[:500]}
            missing = _missing_files(err)
            if missing:
                raise EngineNotInstalled(
                    "Modelli mancanti per questo workflow: " + ", ".join(missing),
                    hint="Esegui AGGIORNA.bat con il profilo corretto o installa i modelli da Sistema > Componenti.",
                    details=err,
                )
            raise ProviderError("ComfyUI ha rifiutato il workflow", details=err)
        pid = r.json().get("prompt_id")
        if not pid:
            raise ProviderError("ComfyUI non ha restituito un prompt_id")
        return pid

    def history(self, prompt_id: str) -> dict:
        r = self._req("GET", "/history/" + prompt_id, timeout=30)
        return r.json() if r.status_code == 200 else {}

    def fetch(self, meta: dict) -> bytes:
        q = urllib.parse.urlencode(
            {"filename": meta["filename"], "subfolder": meta.get("subfolder", ""), "type": meta.get("type", "output")}
        )
        r = self._req("GET", "/view?" + q, timeout=300)
        if r.status_code >= 400:
            raise ProviderError(f"Impossibile scaricare l'output {meta['filename']}")
        return r.content

    def cancel(self, run_id: str) -> bool:
        try:
            self._req("POST", "/interrupt", timeout=5, json={})
            return True
        except Exception:  # noqa: BLE001
            return False

    def wait(self, prompt_id: str, timeout: int = 900, poll: float = 2.0) -> list[dict]:
        start = time.time()
        while time.time() - start < timeout:
            h = self.history(prompt_id)
            item = h.get(prompt_id)
            if item:
                status = item.get("status", {})
                if status.get("status_str") == "error":
                    msgs = [m for m in status.get("messages", []) if m and m[0] == "execution_error"]
                    detail = msgs[0][1] if msgs else {}
                    raise ProviderError(
                        "Errore durante l'esecuzione del workflow: "
                        + str(detail.get("exception_message", "")).strip()[:300],
                        details={"node": detail.get("node_type")},
                    )
                outs = []
                for node_id, out in item.get("outputs", {}).items():
                    for key in ("images", "gifs", "videos", "audio"):
                        for meta in out.get(key, []) or []:
                            if isinstance(meta, dict) and meta.get("filename"):
                                outs.append({**meta, "kind": key, "node": node_id})
                if outs:
                    return outs
                if status.get("completed"):
                    raise ProviderError("Workflow completato senza output")
            time.sleep(poll)
        self.cancel("")
        raise ProviderError(f"Tempo massimo superato ({timeout}s): generazione interrotta")

    def execute(self, job):
        graph = job["graph"]
        pid = self.queue(graph)
        outs = self.wait(pid, int(job.get("timeout", 900)))
        files = [{"meta": m, "data": self.fetch(m)} for m in outs]
        return {"prompt_id": pid, "files": files, "outputs_meta": [{**m} for m in outs]}


def _missing_files(err: dict) -> list[str]:
    out = []
    for node in (err.get("node_errors") or {}).values():
        for e in node.get("errors", []):
            det = str(e.get("details", ""))
            if "not in list" in str(e.get("message", "")) or "not in list" in det:
                out.append(det.split(":")[-1].strip() or det)
    return sorted(set(x for x in out if x))


def set_path(obj, path, value):
    cur = obj
    for key in path[:-1]:
        cur = cur[str(key)] if isinstance(cur, dict) and str(key) in cur else cur[key]
    cur[str(path[-1]) if isinstance(cur, dict) else path[-1]] = value


def apply_bindings(graph: dict, bindings: dict, values: dict) -> dict:
    """Applica i valori ai nodi indicati dai binding ({nome: [nodo, 'inputs', campo]})."""
    g = json.loads(json.dumps(graph))
    for name, value in values.items():
        path = bindings.get(name)
        if isinstance(path, list) and value is not None:
            set_path(g, path, value)
    return g


def _log_reason() -> str | None:
    """Ultima riga utile di logs/comfyui.log (scritto dal launcher): dice perche ComfyUI non e partito."""
    try:
        f = settings.path("logs") / "comfyui.log"
        if not f.exists():
            return None
        with open(f, "rb") as fh:
            fh.seek(max(0, f.stat().st_size - 20000))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    stale = _stale_backend()
    if stale:
        return stale
    for line in reversed(lines):
        t = line.strip()
        if t.startswith("==== ") and " avvio " in t:
            break  # solo l'ultimo avvio: errori di avvii precedenti non contano piu
        if t and ("Error" in t or "error:" in t or "Exception" in t):
            return ("ComfyUI non parte: " + t)[:300]
    return None


def _stale_backend() -> str | None:
    """ComfyUI installato con DirectML (fino alla 1.35): non puo partire con ComfyUI 0.47, va rifatto l'ambiente."""
    try:
        f = settings.path("tools") / "components.lock.json"
        e = json.loads(f.read_text(encoding="utf-8")).get("components", {}).get("comfyui") or {}
    except (OSError, ValueError):
        return None
    if e.get("backend") == "directml" or "--directml" in (e.get("launch_args") or []):
        return (
            "ComfyUI in riparazione (era installato con DirectML, non piu supportato): segui la finestra separata, "
            "al termine parte da solo. Se la finestra non c'e, chiudi lo Studio e lancia RIPARA_COMFYUI.bat"
        )
    return None
