"""Comandi di manutenzione usati da INSTALLA/AGGIORNA/DISINSTALLA e dal launcher.

python -m backend.app.cli <comando> [opzioni]
  info                      versione, percorsi, stato DB (JSON)
  migrate                   applica le migrazioni (con backup automatico se serve)
  backup [--kind K]         backup completo verificabile
  restore ID --yes          ripristino da backup
  hardware                  rilevamento hardware e profilo suggerito (JSON)
  set KEY VALUE             imposta un valore (es. paths.models D:\\Modelli, author "Nome")
  move-data CAT DEST        sposta una categoria di dati con verifica SHA-256
  write-lock FILE           (installer) unisce un frammento JSON al components.lock.json
  comfy-paths COMFY_DIR     scrive extra_model_paths.yaml per usare la cartella modelli configurata
  selftest                  test rapidi in una cartella temporanea (non tocca i dati utente)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_info(_):
    from . import core, settings

    core.migrate()
    _print({"version": settings.app_version(), "settings": settings.public(), "database": core.db_status()})


def cmd_migrate(_):
    from . import core, workflow_library

    done = core.migrate()
    n = workflow_library.sync_library()
    _print({"applied": done, "workflows_synced": n, "database": core.db_status()})


def cmd_backup(a):
    from . import backup, core

    core.migrate()
    _print(backup.create(kind=a.kind, include_assets=not a.db_only))


def cmd_restore(a):
    from . import backup

    _print(backup.restore(a.id, confirm=a.yes, accept_full_db=a.yes))


def cmd_hardware(_):
    from . import hardware

    _print(hardware.detect())


def cmd_set(a):
    from . import settings

    keys = a.key.split(".")
    patch = cur = {}
    for k in keys[:-1]:
        cur[k] = {}
        cur = cur[k]
    value = a.value
    try:
        value = json.loads(value)
    except ValueError:
        pass
    cur[keys[-1]] = value
    settings.save(patch)
    _print(settings.public())


def _sha(p: Path):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_move_data(a):
    """Copia, verifica ogni file con SHA-256, aggiorna le impostazioni; l'originale resta finche l'utente non lo elimina."""
    from . import core, settings

    cat = a.category
    if cat not in settings.PATH_KEYS:
        sys.exit(f"Categoria non valida: {cat}")
    src = settings.path(cat)
    dst = Path(a.dest).expanduser()
    if dst.resolve() == src.resolve():
        sys.exit("La destinazione coincide con la cartella attuale")
    if cat == "database":
        core.migrate()  # assicura file coerente prima della copia
    dst.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(dst).free
    need = sum(f.stat().st_size for f in src.rglob("*") if f.is_file())
    if need > free * 0.95:
        sys.exit(f"Spazio insufficiente: servono {need / 1e9:.1f} GB, liberi {free / 1e9:.1f} GB")
    copied = 0
    for f in src.rglob("*"):
        if not f.is_file():
            continue
        t = dst / f.relative_to(src)
        t.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, t)
        if _sha(f) != _sha(t):
            sys.exit(f"Verifica fallita su {t}: spostamento annullato, impostazioni invariate")
        copied += 1
    settings.save({"paths": {cat: str(dst)}})
    _print(
        {
            "category": cat,
            "from": str(src),
            "to": str(dst),
            "files": copied,
            "note": "Copia verificata. La cartella originale non e stata cancellata: eliminala manualmente quando hai controllato.",
        }
    )


def cmd_write_lock(a):
    from . import settings

    lock_file = settings.path("tools") / "components.lock.json"
    lock = {"components": {}, "profiles": []}
    if lock_file.exists():
        lock = json.loads(lock_file.read_text(encoding="utf-8"))
    frag = json.loads(Path(a.file).read_text(encoding="utf-8-sig"))
    lock.setdefault("components", {}).update(frag.get("components", {}))
    if frag.get("profiles"):
        lock["profiles"] = sorted(set(lock.get("profiles", [])) | set(frag["profiles"]))
    for k in ("release", "updated_at"):
        if frag.get(k):
            lock[k] = frag[k]
    tmp = lock_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(lock, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, lock_file)
    print(str(lock_file))


def cmd_comfy_paths(a):
    from . import settings

    base = settings.path("models") / "comfyui"
    subdirs = [
        "checkpoints",
        "diffusion_models",
        "text_encoders",
        "vae",
        "clip_vision",
        "ipadapter",
        "controlnet",
        "loras",
        "upscale_models",
        "embeddings",
    ]
    for s in subdirs:
        (base / s).mkdir(parents=True, exist_ok=True)
    yaml = (
        "local_ai_creative_studio:\n"
        + f"    base_path: {base.as_posix()}/\n"
        + "".join(f"    {s}: {s}/\n" for s in subdirs)
    )
    yaml += "    unet: diffusion_models/\n    clip: text_encoders/\n"
    target = Path(a.comfy_dir) / "extra_model_paths.yaml"
    target.write_text(yaml, encoding="utf-8")
    print(str(target))


def cmd_selftest(_):
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "LACS_HOME": tmp}
        # -rfE: elenco dei test falliti con il motivo; faulthandler: dopo 5 minuti su un test stampa dove e fermo;
        # limite complessivo di 40 minuti, cosi INSTALLA non resta appeso
        cmd = [sys.executable, "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider", "-o", "faulthandler_timeout=300",
               "-m", "not engine", str(root / "tests")]
        print("Autotest: circa 230 prove, 5-20 minuti a seconda del PC", flush=True)
        try:
            r = subprocess.run(cmd, cwd=root, env=env, timeout=2400)
        except subprocess.TimeoutExpired:
            print("Autotest interrotto: oltre 40 minuti. Vedi sopra il test in corso (faulthandler).", flush=True)
            sys.exit(3)
    sys.exit(r.returncode)


def cmd_acceptance(a):  # noqa: C901
    """Collaudo dalla riga di comando (COLLAUDO.bat): crea o riprende il collaudo del banco, esegue gli scenari
    automatici e scrive il rapporto da inviare."""
    from . import acceptance, core

    core.migrate()
    bench = a.bench if a.bench != "auto" else acceptance.suggest_bench()
    r = core.one(
        "SELECT id FROM acceptance_runs WHERE bench=? AND origin='local' AND status='open' "
        "ORDER BY started_at DESC LIMIT 1",
        (bench,),
    )
    run = acceptance.get_run(r["id"]) if r else acceptance.create_run(bench, "riga di comando")
    print(f"Collaudo {run['bench_label']} ({run['id']})")
    todo = [
        x["scenario"]
        for x in run["results"]
        if x["has_auto"]
        and x["status"] in ("pending", "failed", "blocked")
        and all(st["status"] == "passed" for st in x["steps"])
        and (not a.only or x["scenario"] in a.only)
    ]
    bad = []
    for sid in todo:
        print(f"- {acceptance.SCENARIOS[sid]['label']}...", flush=True)
        acceptance.execute(run["id"], [sid])
        x = acceptance._result(run["id"], sid)
        print(f"  {acceptance.STATUS_LABEL[x['status']]}: {x['message']}", flush=True)
        if x["status"] not in acceptance.OK_STATUSES:
            bad.append(sid)
    if a.report:
        p = acceptance.export_report(run["id"], with_samples=not a.no_samples)
        dest = Path(a.report) if a.report != "auto" else p
        if dest != p:
            dest.mkdir(parents=True, exist_ok=True)
            dest = Path(shutil.copy2(p, dest / p.name))
        print(f"Rapporto: {dest}")
    g = acceptance.get_run(run["id"])
    print(
        f"Scenari obbligatori accettati: {g['required_ok']}/{g['required_total']}"
        + (" - mancano i passi guidati e i giudizi da fare nella pagina Collaudo" if not g["accepted"] else "")
    )
    if a.strict and bad:
        sys.exit(f"Scenari non superati: {', '.join(bad)}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="lacs")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info").set_defaults(f=cmd_info)
    sub.add_parser("migrate").set_defaults(f=cmd_migrate)
    b = sub.add_parser("backup")
    b.add_argument("--kind", default="manual")
    b.add_argument("--db-only", action="store_true")
    b.set_defaults(f=cmd_backup)
    r = sub.add_parser("restore")
    r.add_argument("id")
    r.add_argument("--yes", action="store_true")
    r.set_defaults(f=cmd_restore)
    sub.add_parser("hardware").set_defaults(f=cmd_hardware)
    s = sub.add_parser("set")
    s.add_argument("key")
    s.add_argument("value")
    s.set_defaults(f=cmd_set)
    m = sub.add_parser("move-data")
    m.add_argument("category")
    m.add_argument("dest")
    m.set_defaults(f=cmd_move_data)
    w = sub.add_parser("write-lock")
    w.add_argument("file")
    w.set_defaults(f=cmd_write_lock)
    c = sub.add_parser("comfy-paths")
    c.add_argument("comfy_dir")
    c.set_defaults(f=cmd_comfy_paths)
    sub.add_parser("selftest").set_defaults(f=cmd_selftest)
    ac = sub.add_parser("acceptance", help="collaudo P12: scenari automatici e rapporto")
    ac.add_argument("--bench", default="auto", choices=["auto", "msi", "ryzen", "terzo"])
    ac.add_argument("--only", nargs="*", help="solo questi scenari")
    ac.add_argument("--report", default="auto", help="cartella dove copiare lo zip del rapporto ('' = nessun rapporto)")
    ac.add_argument("--no-samples", action="store_true")
    ac.add_argument("--strict", action="store_true", help="esce con errore se uno scenario eseguito non e superato")
    ac.set_defaults(f=cmd_acceptance)
    a = p.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
