"""Model Manager (sez. 23 e 42): l'utente non gestisce cartelle e file a mano.

Per ogni modello: nome, motore, installato, versione, dimensione, VRAM, licenza, checksum, percorso, stato.
Dall'app si installano e aggiornano i modelli Hugging Face (SHA-256 verificato contro quello pubblicato) e Ollama,
si verificano i file installati (corrotti o modificati) e si rimuovono i modelli, con avviso se un workflow
predefinito li usa. Gli strumenti (motori, runtime) restano gestiti da INSTALLA/AGGIORNA.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import urllib.request
from pathlib import Path

from . import components, core, providers, settings
from .errors import Conflict, InvalidInput, NotFound

MODEL_TYPES = ("hf", "ollama")
ENGINE_TYPES = ("pip",)  # motori con pesi propri: mostrati, gestiti dall'installer
_lock = threading.Lock()
_running: dict[str, str] = {}  # componente -> id dell'operazione in corso
CHUNK = 1 << 20


# ------------------------------------------------------------------------------------------------- lock file
def _lock_file() -> Path:
    return settings.path("tools") / "components.lock.json"


def _read_lock() -> dict:
    f = _lock_file()
    if not f.exists():
        return {"components": {}, "profiles": []}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except ValueError:
        d = {}
    d.setdefault("components", {})
    return d


def _write_lock_entry(cid, entry: dict | None):
    """Scrive (o toglie) una voce del lock con lo stesso formato dell'installer, in modo atomico."""
    with _lock:
        d = _read_lock()
        if entry is None:
            d["components"].pop(cid, None)
        else:
            d["components"][cid] = {**entry, "installed_at": core.now()[:19]}
        f = _lock_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)


# ------------------------------------------------------------------------------------------------- catalogo
def _dest(spec) -> Path:
    base = settings.path("models")
    if "dest" in spec:
        return base / "comfyui" / spec["dest"]
    return base / spec["dest_root"] / spec["file"].split("/")[-1]


def _used_by() -> dict:
    """Quali workflow della libreria usano ciascun file di modello (e quali sono i predefiniti)."""
    from . import workflow_library

    defaults = set((settings.get("workflows") or {}).values())
    out = {}
    for wf in workflow_library.library_files():
        for rel in wf.get("models", []):
            out.setdefault(rel, []).append({"workflow": wf["name"], "default": wf["name"] in defaults})
    return out


def _requirements(spec, model=None) -> dict:
    r = dict(spec.get("requirements") or {})
    by = r.pop("by_model", None)
    if by and model in by:
        r["vram_gb"], r["vram_rec_gb"], r["ram_gb"] = by[model]
    return r


def models(include_engines=True) -> list[dict]:
    st = {c["id"]: c for c in components.status()["components"]}
    m = components.manifest()
    lock = _read_lock()["components"]
    used = _used_by()
    out = []
    for cid, spec in m["components"].items():
        if spec["type"] not in MODEL_TYPES and not (include_engines and spec["type"] in ENGINE_TYPES):
            continue
        s = st.get(cid, {})
        entry = lock.get(cid) or {}
        req = _requirements(spec, s.get("model"))
        row = {
            "id": cid,
            "name": spec["label"],
            "type": spec["type"],
            "engine": req.get("engine") or spec["type"],
            "installed": s.get("state") == "installato",
            "state": s.get("state"),
            "version": entry.get("version") or s.get("version"),
            "manifest_version": _manifest_version(spec, s),
            "size_mb": spec.get("size_mb"),
            "vram_gb": req.get("vram_gb"),
            "vram_rec_gb": req.get("vram_rec_gb"),
            "ram_gb": req.get("ram_gb"),
            "backends": req.get("backends", []),
            "cpu_fallback": req.get("cpu_fallback"),
            "precision": req.get("precision"),
            "license": spec.get("license"),
            "checksum": entry.get("sha256"),
            "verified_at": entry.get("verified_at"),
            "path": s.get("path"),
            "model": s.get("model"),
            "optional": spec.get("optional", False),
            "managed_in_app": spec["type"] in MODEL_TYPES,
            "profiles": [p for p in m["profiles"] if cid in components.expand_profile(p, m)],
            "task": _running.get(cid),
        }
        if spec["type"] == "hf":
            f = _dest(spec)
            rel = spec.get("dest")
            row["used_by"] = used.get(rel, []) if rel else []
            if f.exists():
                row["size_mb"] = round(f.stat().st_size / (1 << 20), 1)
        else:
            row["used_by"] = []
        row["status"] = _status(row, entry)
        out.append(row)
    return out


def _manifest_version(spec, s):
    if spec["type"] == "hf":
        return f"{spec['repo']}@{spec.get('rev', 'main')}"
    return spec.get("tag") or spec.get("ref") or spec.get("version") or s.get("model")


def _status(row, entry) -> str:
    if row["task"]:
        return "in corso"
    if not row["installed"]:
        return "non installato" if row["state"] != "Ollama spento" else "Ollama spento"
    if entry.get("corrupt"):
        return "corrotto"
    if row["type"] == "hf" and entry.get("version") and entry["version"] != row["manifest_version"]:
        return "da aggiornare"
    return "installato"


def get(cid) -> dict:
    for r in models():
        if r["id"] == cid:
            return r
    raise NotFound("Modello non trovato nel manifest")


def disk() -> dict:
    root = settings.path("models")
    total = sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) if root.exists() else 0
    u = shutil.disk_usage(root if root.exists() else settings.home())
    return {
        "path": str(root),
        "used_gb": round(total / (1 << 30), 2),
        "free_gb": round(u.free / (1 << 30), 1),
        "total_gb": round(u.total / (1 << 30), 1),
    }


# ------------------------------------------------------------------------------------------------- operazioni
def _task(cid, action, message="") -> str:
    tid = core.uid()
    core.exec(
        "INSERT INTO model_tasks(id,component,action,status,message,created_at) VALUES(?,?,?,?,?,?)",
        (tid, cid, action, "running", message, core.now()),
    )
    return tid


def _finish(tid, ok=True, message="", error=None):
    core.exec(
        "UPDATE model_tasks SET status=?,progress=?,message=?,error=?,finished_at=? WHERE id=?",
        ("done" if ok else "failed", 1.0 if ok else 0, message, error, core.now(), tid),
    )


def tasks(limit=30) -> list[dict]:
    return core.rows("SELECT * FROM model_tasks ORDER BY created_at DESC LIMIT ?", (limit,))


def task(tid) -> dict:
    t = core.one("SELECT * FROM model_tasks WHERE id=?", (tid,))
    if not t:
        raise NotFound("Operazione non trovata")
    return t


def _hf_sha256(spec) -> str | None:
    """SHA-256 pubblicato da Hugging Face per i file LFS (header X-Linked-Etag), come fa l'installer."""
    url = f"https://huggingface.co/{spec['repo']}/resolve/{spec.get('rev', 'main')}/{spec['file']}"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    req = urllib.request.Request(url, method="HEAD")
    try:
        r = urllib.request.build_opener(NoRedirect).open(req, timeout=30)
        h = r.headers
    except urllib.error.HTTPError as e:  # il 302 verso il CDN porta comunque gli header
        h = e.headers
    etag = (h.get("X-Linked-Etag") or "").strip('"')
    return etag if len(etag) == 64 else None


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "LACS-ModelManager"}), timeout=60)


def _download(tid, url, dest: Path, expected_sha: str | None) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    h = hashlib.sha256()
    done = 0
    with _open(url) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        core.exec("UPDATE model_tasks SET bytes_total=? WHERE id=?", (total, tid))
        while True:
            chunk = r.read(CHUNK)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if done % (32 * CHUNK) < CHUNK:
                core.exec(
                    "UPDATE model_tasks SET bytes_done=?,progress=? WHERE id=?",
                    (done, done / total if total else 0, tid),
                )
    got = h.hexdigest()
    if expected_sha and got != expected_sha:
        part.unlink(missing_ok=True)
        raise InvalidInput(
            f"SHA-256 non corrispondente ({got[:12]}... invece di {expected_sha[:12]}...): file scartato"
        )
    os.replace(part, dest)
    return got


def _install_hf(tid, cid, spec):
    expected = _hf_sha256(spec)
    if not expected and spec["file"].endswith(".safetensors"):
        raise InvalidInput("Hugging Face non ha restituito lo SHA-256: download annullato per sicurezza")
    url = f"https://huggingface.co/{spec['repo']}/resolve/{spec.get('rev', 'main')}/{spec['file']}"
    dest = _dest(spec)
    got = _download(tid, url, dest, expected)
    # 1.45: anche i file piccoli di accompagnamento (config.json ecc., es. Depth Anything): prima solo l'installer
    for extra in spec.get("extra_files") or []:
        x_url = f"https://huggingface.co/{spec['repo']}/resolve/{spec.get('rev', 'main')}/{extra}"
        _download(tid, x_url, dest.parent / extra.split("/")[-1], None)
    _write_lock_entry(
        cid,
        {
            "version": f"{spec['repo']}@{spec.get('rev', 'main')}",
            "path": str(dest),
            "sha256": got,
            "files": [{"path": str(dest), "sha256": got}],
            "license": spec.get("license"),
            "source": "model-manager",
        },
    )
    return f"Installato in {dest} (SHA-256 verificato)"


def _install_ollama(tid, cid, spec):
    model = get(cid)["model"] or spec.get("model")
    if not providers.ollama().health().get("ok"):
        raise InvalidInput("Ollama non e avviato: avvia l'app con il launcher o esegui AGGIORNA")
    providers.ollama().pull(model)
    return f"Modello {model} scaricato da Ollama"


def _run(tid, cid, fn, *args):
    try:
        msg = fn(tid, cid, *args)
        _finish(tid, True, msg)
    except Exception as e:  # noqa: BLE001 - l'errore resta sull'operazione
        _finish(tid, False, error=getattr(e, "message", str(e)))
    finally:
        _running.pop(cid, None)


def install(cid, background=True, action="install") -> dict:
    spec = components.manifest()["components"].get(cid)
    if not spec:
        raise NotFound("Componente non trovato nel manifest")
    if spec["type"] not in MODEL_TYPES:
        raise InvalidInput(f"{spec['label']}: si installa con AGGIORNA.bat (motore o strumento, non un modello)")
    if cid in _running:
        raise Conflict("Operazione gia in corso per questo modello")
    if settings.load().get("offline"):
        raise InvalidInput(
            "Modalita offline attiva: i download sono disattivati",
            hint="Disattiva la modalita offline in Dischi e offline per scaricare modelli.",
        )
    fn = _install_hf if spec["type"] == "hf" else _install_ollama
    tid = _task(cid, action, "download in corso")
    _running[cid] = tid
    if background:
        threading.Thread(target=_run, args=(tid, cid, fn, spec), daemon=True).start()
    else:
        _run(tid, cid, fn, spec)
    return task(tid)


def update(cid, background=True) -> dict:
    m = get(cid)
    if m["status"] not in ("da aggiornare", "corrotto") and m["installed"]:
        raise InvalidInput("Il modello e gia alla versione del manifest")
    return install(cid, background, "update")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(cid) -> dict:
    """Ricalcola lo SHA-256 del file e lo confronta con quello registrato all'installazione."""
    spec = components.manifest()["components"].get(cid)
    if not spec:
        raise NotFound("Componente non trovato nel manifest")
    tid = _task(cid, "verify")
    lock = _read_lock()["components"].get(cid) or {}
    if spec["type"] == "ollama":
        ok = get(cid)["installed"]
        _finish(
            tid, ok, "presente in Ollama (Ollama verifica i propri blob)" if ok else "", None if ok else "non presente"
        )
        return {"ok": ok, "status": "installato" if ok else "non installato", "task": task(tid)}
    if spec["type"] != "hf":
        _finish(tid, True, "verificato da Sistema > Componenti (installer)")
        return {"ok": True, "status": "gestito dall'installer", "task": task(tid)}
    f = _dest(spec)
    if not f.exists():
        _finish(tid, False, error="file mancante")
        return {"ok": False, "status": "non installato", "task": task(tid)}
    got = sha256_file(f)
    want = lock.get("sha256")
    if not want:  # installato a mano: si registra il riferimento
        _write_lock_entry(
            cid,
            {
                "version": f"{spec['repo']}@{spec.get('rev', 'main')}",
                "path": str(f),
                "sha256": got,
                "license": spec.get("license"),
                "source": "registrato dal Model Manager",
                "verified_at": core.now(),
            },
        )
        _finish(tid, True, "SHA-256 registrato come riferimento")
        return {"ok": True, "status": "registrato", "sha256": got, "task": task(tid)}
    ok = got == want
    _write_lock_entry(cid, {**lock, "verified_at": core.now(), "corrupt": not ok})
    _finish(
        tid,
        ok,
        "SHA-256 corrispondente" if ok else "",
        None if ok else f"SHA-256 diverso: {got[:12]}... atteso {want[:12]}...",
    )
    return {"ok": ok, "status": "installato" if ok else "corrotto", "sha256": got, "expected": want, "task": task(tid)}


def remove(cid, force=False) -> dict:
    """Rimuove un modello; se un workflow predefinito lo usa serve force (le funzioni che lo usano si bloccano)."""
    spec = components.manifest()["components"].get(cid)
    if not spec:
        raise NotFound("Componente non trovato nel manifest")
    if spec["type"] not in MODEL_TYPES:
        raise InvalidInput(f"{spec['label']}: si rimuove con l'installer")
    if cid in _running:
        raise Conflict("Operazione in corso su questo modello")
    m = get(cid)
    users = [u["workflow"] for u in m["used_by"] if u["default"]]
    if users and not force:
        raise Conflict(
            "Il modello e usato dai workflow predefiniti: " + ", ".join(users),
            hint="Conferma per rimuoverlo comunque: quelle funzioni risulteranno bloccate finche non lo reinstalli",
        )
    tid = _task(cid, "remove")
    freed = 0
    if spec["type"] == "hf":
        f = _dest(spec)
        if f.exists():
            freed = f.stat().st_size
            f.unlink()
    else:
        providers.ollama().delete_model(m["model"])
        freed = int((spec.get("size_mb") or 0) * (1 << 20))
    _write_lock_entry(cid, None)
    _finish(tid, True, f"Liberati {freed / (1 << 30):.2f} GB")
    return {"ok": True, "freed_gb": round(freed / (1 << 30), 2), "blocked_workflows": users, "task": task(tid)}


def ensure(cids: list[str], timeout_s: int = 3600) -> list[str]:
    """1.45: scarica subito (in primo piano) i modelli che mancano per un lavoro, es. Depth Anything per l'animazione
    o LTX-Video per i film. Restituisce gli errori (vuoto se e tutto pronto). Sul PC di Stefano AGGIORNA.bat non era
    stato rilanciato dopo la 1.43: il corto usava ancora le immagini ferme perche mancavano i modelli."""
    errors = []
    if settings.load().get("offline"):
        return ["modalita offline: download disattivati"]
    for cid in cids:
        try:
            if get(cid)["installed"]:
                continue
            t = install(cid, background=False)
            if t.get("status") not in ("completed", "done", "ok") and t.get("error"):
                errors.append(f"{cid}: {t['error']}")
        except Exception as e:  # noqa: BLE001 - il lavoro prosegue con il motore di ripiego
            errors.append(f"{cid}: {getattr(e, 'message', str(e))[:200]}")
    return errors
