"""Modalita offline e verifica offline (sez. 26, 40).

Modalita offline (impostazione `offline`): il backend e il worker non aprono connessioni verso Internet; solo i
servizi locali (127.0.0.1: Ollama, ComfyUI, l'app stessa) restano raggiungibili. Ogni tentativo bloccato viene
registrato. Il supervisore avvia inoltre i motori con le variabili che impediscono a Hugging Face e Transformers di
scaricare qualcosa.

Verifica offline (VERIFY OFFLINE): per Chat, RAG, Libro, Fumetto, Audio, Musica, Video, Animazione, Gioco, Export,
Backup e Ripristino si esegue una prova reale con il blocco della rete attivo. Le generazioni pesanti (immagini,
musica, video, animazione) si eseguono solo su richiesta; altrimenti si verifica che motore e modelli siano locali e
pronti. Esiti: ok (eseguita offline), pronto (motore e modelli locali presenti, generazione non eseguita),
non disponibile (manca un motore o un modello), errore.
"""

from __future__ import annotations

import ipaddress
import json
import os
import shutil
import socket
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import core, settings
from .errors import StudioError

FUNCTIONS = (
    "chat",
    "rag",
    "book",
    "comic",
    "audio",
    "music",
    "video",
    "animation",
    "game",
    "export",
    "backup",
    "restore",
)
LABELS = {
    "chat": "Chat",
    "rag": "RAG (memoria del progetto)",
    "book": "Libro",
    "comic": "Fumetto",
    "audio": "Audio e voce",
    "music": "Musica",
    "video": "Video",
    "animation": "Animazione",
    "game": "Gioco",
    "export": "Export (DOCX, PDF, EPUB)",
    "backup": "Backup",
    "restore": "Ripristino",
}
STATUS_LABEL = {
    "ok": "Funziona offline",
    "ready": "Pronto (motori locali)",
    "not_available": "Non disponibile",
    "failed": "Errore",
}


class OfflineBlocked(OSError):
    """Connessione verso Internet bloccata dalla modalita offline."""


_orig_connect = socket.socket.connect
_orig_connect_ex = socket.socket.connect_ex
_orig_getaddrinfo = socket.getaddrinfo
_lock = threading.Lock()
_depth = 0
blocked: list[dict] = []


def is_local(host) -> bool:
    if host is None:
        return True
    h = str(host).strip("[]").lower()
    if h in ("localhost", "ip6-localhost", "") or h.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(h.split("%")[0])
        return ip.is_loopback or ip.is_unspecified
    except ValueError:
        return False


def _record(host, port):
    blocked.append({"host": str(host), "port": port, "at": core.now()})
    del blocked[:-200]


def _guard_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not is_local(address[0]):
        _record(address[0], address[1])
        raise OfflineBlocked(f"modalita offline: connessione a {address[0]}:{address[1]} bloccata")
    return _orig_connect(self, address)


def _guard_connect_ex(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6) and not is_local(address[0]):
        _record(address[0], address[1])
        return 101  # ENETUNREACH
    return _orig_connect_ex(self, address)


def _guard_getaddrinfo(host, port, *a, **k):
    if not is_local(host):
        _record(host, port)
        raise OfflineBlocked(f"modalita offline: risoluzione di {host} bloccata")
    return _orig_getaddrinfo(host, port, *a, **k)


PROXY_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
_saved_env: dict = {}


def install():
    """Blocca le connessioni non locali. Disattiva anche i proxy: un proxy su 127.0.0.1 porterebbe fuori i dati."""
    global _depth
    with _lock:
        _depth += 1
        if _depth == 1:
            socket.socket.connect = _guard_connect
            socket.socket.connect_ex = _guard_connect_ex
            socket.getaddrinfo = _guard_getaddrinfo
            _saved_env.clear()
            for k in PROXY_VARS + ("NO_PROXY", "no_proxy"):
                if k in os.environ:
                    _saved_env[k] = os.environ[k]
            for k in PROXY_VARS:
                os.environ.pop(k, None)
            os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"


def uninstall():
    global _depth
    with _lock:
        _depth = max(0, _depth - 1)
        if _depth == 0:
            socket.socket.connect = _orig_connect
            socket.socket.connect_ex = _orig_connect_ex
            socket.getaddrinfo = _orig_getaddrinfo
            for k in PROXY_VARS + ("NO_PROXY", "no_proxy"):
                os.environ.pop(k, None)
            os.environ.update(_saved_env)
            _saved_env.clear()


def active() -> bool:
    return _depth > 0


@contextmanager
def guard():
    """Blocco della rete per la durata del blocco (si somma alla modalita offline, se attiva)."""
    install()
    try:
        yield
    finally:
        uninstall()


_mode_installed = False


def apply_setting():
    """Applica l'impostazione `offline` al processo corrente (backend o worker)."""
    global _mode_installed
    want = bool(settings.load().get("offline"))
    if want and not _mode_installed:
        install()
        _mode_installed = True
    elif not want and _mode_installed:
        uninstall()
        _mode_installed = False
    return {"offline": want, "guard_active": active(), "blocked": blocked[-20:]}


def set_mode(on: bool) -> dict:
    settings.save({"offline": bool(on)})
    core.audit(None, "offline.mode", {"offline": bool(on)})
    return apply_setting()


def status() -> dict:
    return {
        "offline": bool(settings.load().get("offline")),
        "guard_active": active(),
        "blocked": blocked[-50:],
        "last_run": last_run(),
    }


# ------------------------------------------------------------------------------------------------- verifica
class _Skip(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _need(cond, message):
    if not cond:
        raise _Skip("not_available", message)


def _ollama_model(kind):
    from . import providers

    o = providers.ollama()
    h = o.health()
    _need(h.get("ok"), "Ollama non avviato o non installato")
    model = settings.get("models", kind)
    names = h.get("models", [])
    _need(model in names or f"{model}:latest" in names, f"modello {model} non installato")
    return model


class _Scratch:
    """Progetto temporaneo per le prove: tutto viene eliminato alla fine (righe, asset, export)."""

    def __init__(self):
        self.ids = []

    def project(self, kind, title):
        p = core.create_project(
            {
                "kind": kind,
                "title": f"[Verifica offline] {title}",
                "concept": "Prova locale",
                "style": "",
                "target_length": "breve",
            }
        )
        self.ids.append(p["id"])
        return p

    def cleanup(self):
        for pid in self.ids:
            for cat in ("assets", "exports"):
                try:
                    shutil.rmtree(settings.path(cat) / pid, ignore_errors=True)
                except StudioError:
                    pass
            try:
                core.exec("DELETE FROM projects WHERE id=?", (pid,))
            except Exception:  # noqa: BLE001
                pass


def _check_chat(ctx):
    from . import ai

    model = _ollama_model("llm")
    t = ai.text("Rispondi in una parola.", "Scrivi solo: pronto", model=model, temperature=0, timeout=300, num_ctx=2048)
    _need(t and t.strip(), "risposta vuota")
    return "ok", f"risposta di {model} ricevuta"


def _check_rag(ctx):
    from . import memory

    _ollama_model("embedding")
    p = ctx["scratch"].project("book", "RAG")
    memory.index(p["id"], "nota", "n1", "Il faro di Capo Nero si accende ogni sera alle otto.")
    hits = memory.search(p["id"], "quando si accende il faro?", 3)
    _need(hits, "nessun risultato dalla ricerca")
    return "ok", "indicizzazione e ricerca semantica eseguite"


def _book_project(ctx):
    from . import book

    if "book_pid" in ctx:
        return ctx["book_pid"]
    p = ctx["scratch"].project("book", "Libro")
    ch = book.add_chapter(p["id"], title="Capitolo di prova")
    cid = ch["id"] if isinstance(ch, dict) else ch
    book.save_text(p["id"], cid, "Il faro si accese.\n\nLa notte era calma e il mare respirava piano. " * 20)
    ctx["book_pid"] = p["id"]
    return p["id"]


def _check_book(ctx):
    from . import typeset

    pid = _book_project(ctx)
    out = Path(tempfile.mkdtemp(dir=settings.path("cache"))) / "libro.pdf"
    r = typeset.build_pdf(pid, out)
    _need(out.exists() and out.stat().st_size > 1000, "PDF non prodotto")
    shutil.rmtree(out.parent, ignore_errors=True)
    return "ok", f"impaginazione di stampa eseguita ({r.get('pages', '?')} pagine, font inclusi)"


def _check_export(ctx):
    from . import exporters

    pid = _book_project(ctx)
    out = exporters.book(pid, with_print_cover=False)
    types = sorted({d["type"] for d in out})
    _need({"book_docx", "book_pdf", "book_epub"} <= set(types), "export incompleto: " + ", ".join(types))
    return "ok", "DOCX, PDF ed EPUB prodotti"


def _check_audio(ctx):
    from . import providers

    pp = providers.piper()
    h = pp.health()
    _need(h.get("ok"), "Piper non installato (profilo AUDIO)")
    voice = settings.get("models", "piper_voice")
    _need(voice in h.get("voices", []), f"voce {voice} non installata")
    out = Path(tempfile.mkdtemp(dir=settings.path("cache"))) / "voce.wav"
    pp.run({"capability": "audio.tts", "voice": voice, "text": "Prova della voce offline.", "output": str(out)})
    ok = out.exists() and out.stat().st_size > 1000
    ctx["voice_wav"] = out if ok else None
    _need(ok, "nessun audio prodotto")
    return "ok", f"sintesi vocale con {voice}"


def _workflow_ready(key, heavy, ctx, values):
    from . import providers, workflow_library

    name = settings.get("workflows", key)
    try:
        wf = workflow_library.get(name)
    except StudioError:
        raise _Skip("not_available", f"workflow {name} non presente") from None
    miss = workflow_library.missing_models(wf)
    _need(not miss, "modelli mancanti: " + ", ".join(Path(m).name for m in miss[:3]))
    h = providers.comfyui().health()
    _need(h.get("ok"), "ComfyUI non avviato o non installato")
    if not heavy:
        return "ready", f"ComfyUI locale e modelli di {name} presenti (generazione non eseguita)"
    p = ctx["scratch"].project("comic" if key == "comic_panel" else "film", key)
    r = workflow_library.run(p["id"], wf, values, timeout=1800, asset_name="verifica_offline")
    _need(r.get("assets"), "nessun output")
    return "ok", f"generazione eseguita con {name}"


def _check_comic(ctx):
    return _workflow_ready(
        "comic_panel",
        ctx["heavy"],
        ctx,
        {"prompt": "a lighthouse at night, comic panel", "seed": 1, "steps": 12, "width": 768, "height": 768},
    )


def _check_music(ctx):
    return _workflow_ready(
        "music_track",
        ctx["heavy"],
        ctx,
        {"prompt": "calm piano", "lyrics": "[instrumental]", "duration": 10, "seed": 1},
    )


def _check_video(ctx):
    return _workflow_ready("video_shot", ctx["heavy"], ctx, {"prompt": "waves on a beach", "seed": 1, "frames": 17})


def _check_animation(ctx):
    from . import providers

    rh = providers.rhubarb()
    _need(rh.health().get("ok"), "Rhubarb (lip sync) non installato (profilo ANIMATION)")
    st, msg = _workflow_ready("anim_character", ctx["heavy"], ctx, {"prompt": "cartoon fox, model sheet", "seed": 1})
    return st, "Rhubarb presente; " + msg


def _check_game(ctx):
    from . import game_builder, game_design

    p = ctx["scratch"].project("videogame", "Gioco")
    game_design.save_gdd(p["id"], {"template": "puzzle"})
    game_design.generate_level(p["id"], "puzzle", name="Verifica", seed=3)
    r = game_builder.build(p["id"], "puzzle")
    qa = r.get("qa") or {}
    rt = qa.get("runtime") or {}
    if not rt.get("ran"):
        _need(qa.get("status") != "failed", "controllo statico del gioco non superato")
        return "ready", "progetto Godot generato e controllato; Godot non installato (prova a runtime non eseguita)"
    _need(rt.get("ok"), "il gioco non parte in Godot: " + "; ".join(rt.get("errors", [])[:2]))
    return "ok", "progetto Godot generato e avviato in Godot senza finestra"


def _check_backup(ctx):
    from . import backup

    r = backup.create(kind="offline_check", include_assets=False)
    ctx["backup_id"] = r["id"]
    v = backup.verify(r["id"])
    _need(v["ok"], "backup non integro")
    return "ok", f"backup creato e verificato ({r['files']} file)"


def _check_restore(ctx):
    from . import backup

    _need(ctx.get("backup_id"), "nessun backup da provare")
    r = backup.restore_test(ctx["backup_id"], trigger="offline_check")
    try:
        backup.delete(ctx["backup_id"])
    except StudioError:
        pass
    _need(r["ok"], "; ".join(r["problems"]) or "prova non superata")
    return "ok", "ripristino in una cartella temporanea e controllo del database superati"


CHECKS = {
    "chat": _check_chat,
    "rag": _check_rag,
    "book": _check_book,
    "comic": _check_comic,
    "audio": _check_audio,
    "music": _check_music,
    "video": _check_video,
    "animation": _check_animation,
    "game": _check_game,
    "export": _check_export,
    "backup": _check_backup,
    "restore": _check_restore,
}


def verify(functions: list[str] | None = None, heavy: bool = False) -> dict:
    """Esegue la verifica offline con il blocco della rete attivo e registra l'esito di ogni funzione."""
    run_id = core.uid()
    ctx = {"heavy": heavy, "scratch": _Scratch()}
    results = []
    started = time.time()
    with guard():
        try:
            for fn in functions or FUNCTIONS:
                if fn not in CHECKS:
                    continue
                n0 = len(blocked)
                t0 = time.perf_counter()
                try:
                    status, msg = CHECKS[fn](ctx)
                except _Skip as e:
                    status, msg = e.status, e.message
                except OfflineBlocked as e:
                    status, msg = "failed", f"ha tentato una connessione esterna: {e}"
                except StudioError as e:
                    status, msg = "failed", e.message
                except Exception as e:  # noqa: BLE001 - esito registrato
                    status, msg = "failed", f"{type(e).__name__}: {e}"
                attempts = blocked[n0:]
                if attempts and status == "ok":
                    status, msg = "failed", msg + f" (ma ha tentato {len(attempts)} connessioni esterne)"
                row = {
                    "function": fn,
                    "label": LABELS[fn],
                    "status": status,
                    "status_label": STATUS_LABEL[status],
                    "message": msg,
                    "blocked_connections": len(attempts),
                    "hosts": sorted({a["host"] for a in attempts}),
                    "seconds": round(time.perf_counter() - t0, 2),
                }
                core.exec(
                    "INSERT INTO offline_checks(id,run_id,function,status,message,blocked_connections,details_json,"
                    "created_at) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        core.uid(),
                        run_id,
                        fn,
                        status,
                        msg,
                        len(attempts),
                        json.dumps({"hosts": row["hosts"], "seconds": row["seconds"], "heavy": heavy}),
                        core.now(),
                    ),
                )
                results.append(row)
        finally:
            ctx["scratch"].cleanup()
    summary = {s: sum(1 for r in results if r["status"] == s) for s in STATUS_LABEL}
    return {
        "run_id": run_id,
        "heavy": heavy,
        "results": results,
        "summary": summary,
        "seconds": round(time.time() - started, 1),
        "network_attempts": sum(r["blocked_connections"] for r in results),
    }


def last_run() -> dict | None:
    r = core.one("SELECT run_id,MAX(created_at) at FROM offline_checks")
    if not r or not r["run_id"]:
        return None
    rows = core.rows("SELECT * FROM offline_checks WHERE run_id=? ORDER BY rowid", (r["run_id"],))
    for x in rows:
        x.update(json.loads(x.pop("details_json") or "{}"))
        x["label"] = LABELS.get(x["function"], x["function"])
        x["status_label"] = STATUS_LABEL.get(x["status"], x["status"])
    return {"run_id": r["run_id"], "at": r["at"], "results": rows}
