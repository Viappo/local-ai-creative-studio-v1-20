"""Riassunto leggibile di uno o piu rapporti di collaudo (zip esportati dalla pagina Collaudo).

Uso:
  python tools/acceptance_summary.py LACS_collaudo_msi_*.zip [altri zip...]

Stampa in Markdown, per ogni rapporto: PC, versione, firma, esito, scenari con esito, tempi, picco di VRAM,
problemi e giudizi; poi la matrice fase x banco (come la pagina Collaudo) e l'elenco di cosa correggere.
Verifica lo SHA-256 di rapporto.json. Non richiede l'app installata (solo la libreria standard).
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

STATUS = {
    "passed": "superato",
    "failed": "NON SUPERATO",
    "blocked": "bloccato",
    "declared": "limite dichiarato",
    "skipped": "saltato",
    "pending": "non eseguito",
    "queued": "non eseguito",
    "running": "interrotto",
}
PHASES = ["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10", "P11"]


def load(path: Path) -> dict:
    if path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    with zipfile.ZipFile(path) as z:
        raw = z.read("rapporto.json")
        names = z.namelist()
        if "rapporto.sha256" in names:
            want = z.read("rapporto.sha256").decode().split()[0]
            if hashlib.sha256(raw).hexdigest() != want:
                raise SystemExit(f"{path.name}: rapporto.json modificato dopo l'esportazione (SHA-256 diverso)")
        rep = json.loads(raw)
        rep["_samples"] = [n for n in names if n.startswith("campioni/")]
    return rep


def summary(rep: dict) -> str:
    m = rep.get("machine") or {}
    out = [
        f"## {rep['bench_label']} - versione {rep['version']}",
        "",
        f"- PC: GPU {m.get('gpu') or 'nessuna dedicata'}, {m.get('vram_gb')} GB VRAM, {m.get('ram_gb')} GB RAM, "
        f"backend {', '.join(m.get('backends') or [])}; impronta {rep.get('fingerprint')}",
        f"- Release: {(rep.get('release') or {}).get('label')}",
        f"- Esito: {'ACCETTATO' if rep['accepted'] else 'non ancora accettato'} "
        f"({rep['required_ok']}/{rep['required_total']} scenari obbligatori)",
        f"- Periodo: {rep['started_at']} -> {rep.get('generated_at')}; campioni nello zip: {len(rep.get('_samples', []))}",
        "",
        "| Scenario | Esito | Giudizio | Tempo | VRAM | Dettaglio |",
        "|---|---|---|---|---|---|",
    ]
    for x in rep["results"]:
        mt = x.get("metrics") or {}
        msg = (x.get("message") or "").replace("|", "/").replace("\n", " ")[:160]
        rv = {"approved": "approvato", "rejected": "DA RIFARE"}.get(x.get("review") or "", "-")
        if x.get("review_note"):
            rv += f": {x['review_note'][:80]}"
        out.append(
            f"| {x['label']}{'' if x['required'] else ' (facolt.)'} | {STATUS.get(x['status'], x['status'])} | {rv} | "
            f"{round(x['seconds']) if x.get('seconds') else '-'} s | {mt.get('vram_peak_gb', '-')} | {msg} |"
        )
    return "\n".join(out)


def matrix(reps: list[dict]) -> str:
    latest = {}
    for r in sorted(reps, key=lambda r: r["started_at"]):
        latest[r["bench"]] = r
    benches = ["msi", "ryzen", "terzo"]
    out = ["## Matrice fase x banco", "", "| Fase | " + " | ".join(benches) + " |", "|---" * (len(benches) + 1) + "|"]
    for ph in PHASES:
        row = []
        for b in benches:
            r = latest.get(b)
            if not r:
                row.append("da collaudare")
                continue
            need = [x for x in r["results"] if ph in x["phases"] and x["required"]]
            if not need:
                row.append("-")
                continue
            ok = [x for x in need if x.get("accepted")]
            row.append("superato" if len(ok) == len(need) else f"{len(ok)}/{len(need)}")
        out.append(f"| {ph} | " + " | ".join(row) + " |")
    return "\n".join(out)


def todo(reps: list[dict]) -> str:
    out = ["## Da correggere o completare", ""]
    for r in reps:
        for x in r["results"]:
            if x.get("accepted") or (not x["required"] and x["status"] in ("pending", "skipped")):
                continue
            why = x.get("message") or ""
            if x.get("review") == "rejected":
                why = "giudizio: " + (x.get("review_note") or "")
            elif x["status"] == "passed" and not x.get("review"):
                why = "manca il giudizio"
            out.append(f"- [{r['bench']}] {x['label']}: {STATUS.get(x['status'], x['status'])} - {why[:200]}")
    return "\n".join(out if len(out) > 2 else out + ["- nulla"])


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    reps = [load(Path(a)) for a in argv[1:]]
    print("\n\n".join([summary(r) for r in reps] + [matrix(reps), todo(reps)]))


if __name__ == "__main__":
    main(sys.argv)
