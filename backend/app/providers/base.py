"""Contratto comune dei provider AI/media (sez. 41 del documento master).

capabilities()        -> capacita supportate
estimate_resources(j) -> stima risorse e prerequisiti
validate(j)           -> elenco problemi (vuoto = ok)
execute(j)            -> esegue e restituisce gli output
get_status(run_id)    -> stato registrato
cancel(run_id)        -> annullamento controllato (se il motore lo consente)
collect_outputs(id)   -> output, metadati e log

`run(job)` avvolge validate+execute e registra ogni esecuzione in provider_runs.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from .. import core, settings
from ..errors import EngineNotInstalled, InvalidInput, StudioError


def components_lock() -> dict:
    """Stato dei componenti scritto dall'installer (tools/components.lock.json)."""
    f = settings.path("tools") / "components.lock.json"
    if not f.exists():
        return {}
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("components", {})
    except (OSError, ValueError):
        return {}


def find_executable(component: str, names: list[str]) -> str | None:
    """Prima l'eseguibile installato dall'installer, poi il PATH di sistema."""
    entry = components_lock().get(component) or {}
    for key in ("exe", "path"):
        p = entry.get(key)
        if p and Path(p).exists() and Path(p).is_file():
            return str(p)
    tools = settings.path("tools") / component
    if tools.exists():
        for n in names:
            for cand in tools.rglob(n):
                if cand.is_file():
                    return str(cand)
    for n in names:
        w = shutil.which(n)
        if w:
            return w
    return None


class Provider:
    name = "base"
    engine = "base"
    license = ""
    caps: tuple[str, ...] = ()

    # --- contratto -----------------------------------------------------------------
    def capabilities(self) -> list[str]:
        return list(self.caps)

    def health(self) -> dict:  # pragma: no cover - sovrascritto
        return {"ok": False}

    def estimate_resources(self, job: dict) -> dict:
        return {"gpu": False, "vram_gb": 0, "ram_gb": 0.5, "disk_gb": 0}

    def validate(self, job: dict) -> list[str]:
        problems = []
        if job.get("capability") not in self.caps:
            problems.append(f"{self.name} non supporta la capacita '{job.get('capability')}'")
        return problems

    def execute(self, job: dict) -> dict:  # pragma: no cover - sovrascritto
        raise NotImplementedError

    def get_status(self, run_id: str) -> dict | None:
        return core.one("SELECT * FROM provider_runs WHERE id=?", (run_id,))

    def cancel(self, run_id: str) -> bool:
        return False

    def collect_outputs(self, run_id: str) -> dict:
        r = self.get_status(run_id)
        if not r:
            return {}
        return {"outputs": json.loads(r["outputs_json"] or "[]"), "error": r["error"], "log": r["log"]}

    # --- esecuzione tracciata ----------------------------------------------------------
    def run(self, job: dict, project_id: str | None = None) -> dict:
        problems = self.validate(job)
        if problems:
            raise InvalidInput("; ".join(problems))
        rid = core.uid()
        params = {k: v for k, v in job.items() if k not in ("graph", "images", "texts", "messages")}
        core.exec(
            "INSERT INTO provider_runs(id,project_id,provider,capability,model,params_json,seed,status,license,started_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                rid,
                project_id,
                self.name,
                job.get("capability"),
                job.get("model"),
                json.dumps(params, ensure_ascii=False, default=str)[:20000],
                job.get("seed"),
                "running",
                job.get("license") or self.license,
                core.now(),
            ),
        )
        t0 = time.time()
        try:
            result = self.execute({**job, "run_id": rid})
        except StudioError as e:
            core.exec(
                "UPDATE provider_runs SET status='failed',error=?,duration_s=?,finished_at=? WHERE id=?",
                (e.message, round(time.time() - t0, 3), core.now(), rid),
            )
            raise
        except Exception as e:
            core.exec(
                "UPDATE provider_runs SET status='failed',error=?,duration_s=?,finished_at=? WHERE id=?",
                (f"{type(e).__name__}: {e}", round(time.time() - t0, 3), core.now(), rid),
            )
            raise
        outputs = result.get("outputs_meta", result.get("outputs", []))
        core.exec(
            "UPDATE provider_runs SET status='completed',outputs_json=?,duration_s=?,finished_at=? WHERE id=?",
            (json.dumps(outputs, ensure_ascii=False, default=str)[:20000], round(time.time() - t0, 3), core.now(), rid),
        )
        result["run_id"] = rid
        return result


def require_exe(component: str, names: list[str], label: str) -> str:
    exe = find_executable(component, names)
    if not exe:
        raise EngineNotInstalled(
            f"{label} non installato",
            hint="Esegui AGGIORNA.bat con il profilo che lo include, oppure Sistema > Componenti.",
        )
    return exe
