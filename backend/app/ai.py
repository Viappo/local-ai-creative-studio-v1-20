"""Funzioni LLM di alto livello, sempre tramite Provider Layer (mai chiamate dirette a Ollama)."""

from __future__ import annotations

import json

from . import providers, settings
from .errors import EngineNotInstalled


def structured(system, user, schema, project_id=None, model=None, temperature=None, timeout=900, keep_alive=None):
    r = providers.ollama().run(
        {
            **({"keep_alive": keep_alive} if keep_alive is not None else {}),
            "capability": "text.structured",
            "model": model or settings.get("models", "llm"),
            "schema": schema,
            "temperature": temperature,
            "timeout": timeout,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        },
        project_id=project_id,
    )
    return r["data"]


def vision(system, user, images: list[bytes], schema, project_id=None, model=None, timeout=600):
    """Domanda strutturata a un modello vision locale (Ollama), con immagini allegate al messaggio."""
    import base64

    model = model or settings.get("models", "vision")
    if not model:
        raise EngineNotInstalled(
            "Nessun modello vision tra quelli ammessi (qwen3:8b, gpt-oss:20b, qwen3-coder:30b, nomic-embed-text): "
            "il controllo d'identita dei personaggi viene saltato."
        )
    r = providers.ollama().run(
        {
            "capability": "vision.structured",
            "model": model,
            "schema": schema,
            "temperature": 0,
            "timeout": timeout,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user, "images": [base64.b64encode(b).decode() for b in images]},
            ],
        },
        project_id=project_id,
    )
    return r["data"]


def text(system, user, project_id=None, model=None, temperature=0.8, timeout=1200, num_ctx=16384):
    r = providers.ollama().run(
        {
            "capability": "text.generate",
            "model": model or settings.get("models", "llm"),
            "temperature": temperature,
            "timeout": timeout,
            "num_ctx": num_ctx,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        },
        project_id=project_id,
    )
    return r["text"]


def make_change(project, nodes, text_request):
    schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "operations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["add", "update", "remove"]},
                        "target": {"type": "string"},
                        "type": {"type": "string"},
                        "title": {"type": "string"},
                        "content": {"type": "object"},
                    },
                    "required": ["action", "target"],
                },
            },
        },
        "required": ["summary", "operations"],
    }
    compact = [{"id": n["id"], "type": n["type"], "title": n["title"], "status": n["status"]} for n in nodes]
    return structured(
        "Sei il Revision Planner. Trasforma SOLO la modifica richiesta in operazioni strutturate sui nodi "
        "esistenti (usa gli id forniti). Non toccare elementi non citati. Rispondi in italiano.",
        "Progetto: "
        + json.dumps(project, ensure_ascii=False)
        + "\nStruttura: "
        + json.dumps(compact, ensure_ascii=False)
        + "\nRichiesta: "
        + text_request,
        schema,
        project_id=project["id"],
    )


QUEUES = ["text-high", "image-gpu", "video-gpu", "audio-gpu", "render-cpu", "export", "quality-control"]


def production_plan(project):
    schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "deliverables": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "queue": {"type": "string", "enum": QUEUES},
                        "type": {"type": "string"},
                    },
                    "required": ["name", "queue", "type"],
                },
            },
        },
        "required": ["summary", "deliverables"],
    }
    return structured(
        "Sei il Production Manager. Crea un piano di produzione professionale e realistico, coerente col tipo "
        "di progetto. Rispondi in italiano.",
        "Progetto: " + json.dumps(project, ensure_ascii=False),
        schema,
        project_id=project["id"],
    )
