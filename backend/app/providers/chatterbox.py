"""Chatterbox Multilingual (Resemble AI, MIT): TTS espressivo in 23 lingue con clonazione zero-shot da un campione.

Gira in un ambiente Python dedicato ('tts', Python 3.14) perche le sue dipendenze fissano versioni di torch e
transformers incompatibili con ComfyUI. Ogni chiamata elabora un lotto di battute caricando il modello una volta.
L'audio prodotto contiene la filigrana impercettibile Perth prevista dal progetto (uso responsabile).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .. import settings
from ..errors import EngineNotInstalled, InvalidInput, ProviderError
from .base import Provider, components_lock
from .media_tools import _run

RUNNER = Path(__file__).parent / "runners" / "chatterbox_runner.py"
LANGUAGES = (
    "ar",
    "da",
    "de",
    "el",
    "en",
    "es",
    "fi",
    "fr",
    "he",
    "hi",
    "it",
    "ja",
    "ko",
    "ms",
    "nl",
    "no",
    "pl",
    "pt",
    "ru",
    "sv",
    "sw",
    "tr",
    "zh",
)


class ChatterboxProvider(Provider):
    name = "chatterbox"
    engine = "Chatterbox Multilingual"
    license = "MIT (codice e pesi); audio con filigrana Perth"
    caps = ("audio.tts", "audio.voice_clone")

    def python(self) -> str | None:
        return (components_lock().get("chatterbox") or {}).get("python")

    def env(self) -> dict:
        e = dict(os.environ)
        e["HF_HOME"] = str(settings.path("models") / "huggingface")
        e["PYTHONIOENCODING"] = "utf-8"
        return e

    def health(self):
        py = self.python()
        if not py or not Path(py).exists():
            return {"ok": False, "error": "Chatterbox non installato (profilo AUDIO)"}
        p = _run(
            [py, "-c", "import importlib.util,sys;sys.exit(0 if importlib.util.find_spec('chatterbox') else 1)"],
            timeout=60,
        )
        return {
            "ok": p.returncode == 0,
            **({} if p.returncode == 0 else {"error": "pacchetto chatterbox-tts mancante"}),
        }

    def estimate_resources(self, job):
        return {"gpu": True, "vram_gb": 4.0, "ram_gb": 6.0, "disk_gb": 0}

    def validate(self, job):
        problems = super().validate(job)
        if not job.get("items"):
            problems.append("Nessuna battuta da sintetizzare")
        lang = job.get("language", "it")
        if lang not in LANGUAGES:
            problems.append(f"Lingua '{lang}' non supportata da Chatterbox")
        for it in job.get("items", []):
            if not (it.get("text") or "").strip():
                problems.append("Battuta vuota")
            if it.get("reference") and not Path(it["reference"]).exists():
                problems.append("Campione di riferimento mancante")
        return problems

    def execute(self, job):
        py = self.python()
        if not py or not Path(py).exists():
            raise EngineNotInstalled("Chatterbox non installato", hint="INSTALLA/AGGIORNA con il profilo AUDIO")
        payload = {"language": job.get("language", "it"), "items": job["items"]}
        import subprocess

        try:
            p = subprocess.run(
                [py, str(RUNNER)],
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=job.get("timeout", 3600),
                env=self.env(),
            )
        except subprocess.TimeoutExpired as e:
            raise ProviderError("Chatterbox non ha finito entro il tempo massimo") from e
        done = []
        for line in p.stdout.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("event") == "done":
                done.append(ev)
        if p.returncode or len(done) != len(job["items"]):
            if "No module named" in p.stderr:
                raise EngineNotInstalled(
                    "Chatterbox non installato correttamente", hint="AGGIORNA con il profilo AUDIO"
                )
            raise ProviderError(
                "Sintesi Chatterbox non riuscita", details={"stderr": p.stderr[-1200:], "prodotti": len(done)}
            )
        return {"outputs": [d["output"] for d in done], "outputs_meta": done}


def check_reference(path: Path, analysis: dict) -> list[str]:
    """Requisiti del campione per la clonazione: 5-30 s di parlato pulito, senza clipping."""
    problems = []
    d = analysis.get("duration_s", 0)
    if d < 5:
        problems.append(f"Campione troppo breve ({d:.1f} s): servono almeno 5 secondi di parlato")
    if d > 60:
        problems.append(f"Campione troppo lungo ({d:.0f} s): usa 10-30 secondi")
    if analysis.get("clipped_runs"):
        problems.append("Il campione ha clipping digitale")
    if analysis.get("noise_floor_dbfs") is not None and analysis["noise_floor_dbfs"] > -45:
        problems.append("Rumore di fondo alto nel campione: la voce clonata lo riprodurra")
    if analysis.get("empty"):
        problems.append("Campione muto")
    return problems


def validate_language(lang: str):
    if lang not in LANGUAGES:
        raise InvalidInput("Lingua non supportata: " + ", ".join(LANGUAGES))
