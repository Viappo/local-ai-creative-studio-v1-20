"""Video AI vero senza NVIDIA: LTX-Video 2B 0.9.8 distillato (Lightricks) in ComfyUI.

E un modello image-to-video leggero (2 miliardi di parametri, 8 passi) che gira con ComfyUI su GPU AMD (ROCm), su
NVIDIA e, lentamente, sulla CPU. Per ogni inquadratura:
  1. il fotogramma dello storyboard (SDXL) e il primo frame;
  2. LTX-Video genera il movimento (personaggi, camera, ambiente) per circa 3-4 secondi;
  3. se l'inquadratura e piu lunga si prosegue dall'ultimo fotogramma (al massimo 3 pezzi), poi si porta alla durata
     della narrazione con l'interpolazione del movimento.
Se LTX-Video non e installato, si blocca o e troppo lento sulla macchina, il film continua con i fotogrammi chiave
animati (motion.py): non si ferma mai per colpa del motore video.
"""

from __future__ import annotations

import json
import math
import tempfile
import time
from pathlib import Path

from . import assets, comfy_runtime, comic_batch, core, motion, providers, settings, video_gen, workflow_library

WORKFLOW = "video_ltxv_2b_i2v"
FPS = 24
SLOW_LIMIT_S = 1800  # un'inquadratura oltre 30 minuti: il resto del film con i fotogrammi chiave
# 1.45: anche sulla CPU (fisso RX 6600 senza GPU vista da PyTorch). In CI: 15 minuti per inquadratura a 640x384 su
# 4 core; i personaggi si muovono davvero. Oltre 40 minuti per inquadratura si torna alla camera in profondita.
SLOW_LIMIT_CPU_S = 2400
COMPONENTS = ["ltxv-2b-distilled", "t5xxl-fp8"]
NEGATIVE = "worst quality, inconsistent motion, blurry, jittery, distorted, watermark, text"


def workflow(pid=None) -> dict | None:
    try:
        wf = workflow_library.get(WORKFLOW, pid)
    except Exception:  # noqa: BLE001
        return None
    return None if workflow_library.missing_models(wf) else wf


def _mode() -> str:
    """Impostazione video > ltx: 'on' (predefinita: GPU e anche CPU, finche non e troppo lento), 'gpu' (solo con la
    GPU), 'always' (sempre, anche se lento), 'off'."""
    return str(settings.get("video", "ltx") or "on").lower()


def _on_cpu() -> bool:
    return comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2


HYBRID_FROM = 1.6  # oltre questo rallentamento si passa alla ripresa mista (movimento vero + camera in profondita)
HYBRID_SLOW = 1.25


def _parallax_tail(pid, shot: dict, last_clip: Path, seconds: float, tmp: Path) -> Path | None:
    from . import parallax

    if seconds < 0.5 or not parallax.ensure_model():
        return None
    try:
        last = _last_frame(pid, last_clip, shot["ordinal"], 9)
        dep = core.one("SELECT path FROM assets WHERE id=?", (parallax.depth_asset(pid, last),))
        a = core.one("SELECT path FROM assets WHERE id=?", (last,))
        out = tmp / "coda.mp4"
        mv = shot.get("movement") or "dolly_in"
        parallax.render(core.resolve(a["path"]), core.resolve(dep["path"]), "dolly_in" if mv == "static" else mv,
                        max(FPS // 2, int(round(seconds * FPS))), out, strength=0.6)
        return out
    except Exception:  # noqa: BLE001 - senza coda si rallenta come prima
        return None


def _state_file() -> Path:
    return settings.path("logs") / "ltx_state.json"


def state() -> dict:
    """Quello che lo Studio ha imparato su LTX-Video in questo PC: tempo medio per inquadratura, errori di fila.
    Con una nuova versione dello Studio si riparte da zero (puo essere stato corretto)."""
    try:
        st = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return st if st.get("version") == settings.app_version() else {}


def _save(st: dict) -> None:
    st["version"] = settings.app_version()
    try:
        _state_file().write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def record_speed(seconds: float) -> None:
    st = state()
    n = int(st.get("shots") or 0)
    st["avg_s"] = round(((st.get("avg_s") or 0) * min(n, 9) + seconds) / (min(n, 9) + 1), 1)  # media mobile
    st.update(shots=n + 1, failures=0, last_s=round(seconds, 1), backend=comic_batch.comfy_backend(), at=time.time())
    _save(st)


def record_failure(msg: str) -> None:
    st = state()
    st.update(failures=int(st.get("failures") or 0) + 1, last_error=msg[:300], at=time.time())
    _save(st)


def unavailable_reason(pid=None) -> str | None:
    """Perche LTX-Video non si usa su questo PC (None se si usa)."""
    mode = _mode()
    if mode == "off":
        return "LTX-Video spento in Impostazioni: inquadrature con i fotogrammi chiave animati"
    if workflow(pid) is None:
        return "LTX-Video non installato (AGGIORNA.bat, profilo VIDEO): inquadrature con i fotogrammi chiave animati"
    if mode == "always":
        return None
    if _on_cpu() and mode == "gpu":
        return "ComfyUI lavora sulla CPU e LTX-Video e impostato solo per la GPU: camera in profondita"
    st = state()
    if (st.get("avg_s") or 0) > limit_s() and st.get("backend") == comic_batch.comfy_backend():
        return (f"LTX-Video troppo lento su questo PC (in media {st['avg_s'] / 60:.0f} min per inquadratura): "
                "fotogrammi chiave animati. Per riprovarlo: Impostazioni, video > ltx = always")
    if int(st.get("failures") or 0) >= 2:
        return (f"LTX-Video si e fermato due volte di fila ({(st.get('last_error') or '')[:120]}): fotogrammi chiave "
                "animati. Si riprova da solo dopo un aggiornamento o con video > ltx = always")
    return None


def limit_s() -> int:
    return SLOW_LIMIT_CPU_S if _on_cpu() else SLOW_LIMIT_S


def ensure_installed(pid=None) -> list[str]:
    """1.45: se LTX-Video manca lo scarica (circa 11 GB, una volta sola) prima di girare il film."""
    if _mode() == "off" or workflow(pid) is not None:
        return []
    from . import model_manager

    return model_manager.ensure(COMPONENTS)


def available(pid=None) -> bool:
    """LTX-Video si usa se i modelli sono installati, ComfyUI ha la GPU, e su questo PC non si e dimostrato troppo
    lento o instabile (vedi unavailable_reason)."""
    return unavailable_reason(pid) is None


def reset_learning() -> None:
    """Dopo un aggiornamento dello Studio o di ComfyUI si riprova LTX-Video da capo."""
    _state_file().unlink(missing_ok=True)


def values() -> tuple[dict, int, int]:
    """(valori, timeout, pezzi massimi): sulla CPU risoluzione e durata piu piccole e un solo pezzo."""
    if _on_cpu():
        return {"width": 640, "height": 384, "length": 65, "steps": 8, "fps": FPS}, 5400, 1
    return {"width": 768, "height": 512, "length": 97, "steps": 8, "fps": FPS}, 1800, 3


def _last_frame(pid, video: Path, ordinal: int, i: int) -> str:
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        png = Path(tmp) / "ultimo.png"
        providers.ffmpeg().ffmpeg(["-y", "-sseof", "-0.2", "-i", str(video), "-frames:v", "1", "-update", "1",
                                   str(png)], timeout=120)
        a = assets.ingest(pid, f"shot_{ordinal:03d}_ltx{i}_ultimo.png", png.read_bytes(), "image/png",
                          "generated-local", {"from_video": str(video.name)})
    return a["id"]


def make_shot(pid, shot: dict, duration: float, style_hint: str = "") -> dict:
    """Genera l'inquadratura con LTX-Video. Restituisce {'clip', 'seconds'} (tempo impiegato)."""
    t0 = time.time()
    wf = workflow(pid)
    if wf is None:
        raise RuntimeError("LTX-Video non installato")
    still = motion.ensure_still(pid, shot, style_hint)
    vals, timeout, max_parts = values()
    seg_s = vals["length"] / FPS
    parts = min(max_parts, max(1, math.ceil(float(duration) / (seg_s * 1.6))))
    from . import motion_prompt

    prompt = motion_prompt.cached(pid, shot, style_hint)  # 1.43: il movimento raccontato, non parole chiave
    start, segs = still, []
    for i in range(parts):
        r = workflow_library.run(
            pid, wf,
            {**vals, "prompt": prompt, "negative_prompt": motion_prompt.NEGATIVE, "start_image": video_gen._upload_asset(start)},
            timeout=timeout, asset_name=f"shot_{shot['ordinal']:03d}_ltx{i}",
            extra_meta={"shot_id": shot["id"], "engine": "ltx-video", "part": i},
        )
        a = r["assets"][0]
        f = core.resolve(a["path"])
        segs.append(f)
        if i < parts - 1:
            start = _last_frame(pid, f, shot["ordinal"], i)
    frames = max(FPS, int(round(float(duration) * FPS)))
    total = 0.0
    for f in segs:
        info = providers.ffmpeg().probe(f)
        total += float((info.get("format") or {}).get("duration") or seg_s)
    factor = max(1.0, float(duration) / max(0.5, total))
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        out = Path(tmp) / "clip.mp4"
        args = []
        for f in segs:
            args += ["-i", str(f)]
        tail = None
        if factor > HYBRID_FROM:
            # 1.45: sulla CPU la clip e di 2,7 s e rallentarla fino alla durata della battuta (anche 3 volte) dava un
            # effetto moviola. Ora il movimento vero va quasi a velocita normale, poi la ripresa continua dall'ultimo
            # fotogramma con la camera in profondita.
            tail = _parallax_tail(pid, shot, segs[-1], float(duration) - total * HYBRID_SLOW, Path(tmp))
            if tail is not None:
                factor = HYBRID_SLOW
        chain = "".join(f"[{i}:v]" for i in range(len(segs))) + f"concat=n={len(segs)}:v=1:a=0,"
        chain += f"setpts={factor:.4f}*PTS," if factor > 1.01 else ""
        # piu lenta della narrazione: si rallenta con l'interpolazione del movimento (fluida, niente scatti)
        chain += (f"scale=640:360:force_original_aspect_ratio=increase,crop=640:360,"
                  f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
                  if factor > 1.15 else f"fps={FPS},")
        chain += (f"scale={motion.OUT_W}:{motion.OUT_H}:force_original_aspect_ratio=increase:flags=lanczos,"
                  f"crop={motion.OUT_W}:{motion.OUT_H},setsar=1")
        if tail is not None:
            args += ["-i", str(tail)]
            chain += (f"[a];[{len(segs)}:v]fps={FPS},scale={motion.OUT_W}:{motion.OUT_H},setsar=1[b];"
                      "[a][b]concat=n=2:v=1:a=0")
        chain += (f",tpad=stop_mode=clone:stop_duration={float(duration) + 2:.2f},"
                  "format=yuv420p[v]")  # l'ultimo fotogramma si ripete: la clip arriva sempre alla durata esatta
        providers.ffmpeg().run(
            {"capability": "video.render",
             "args": ["-y", *args, "-filter_complex", chain, "-map", "[v]", "-frames:v", str(frames),
                      "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(out)],
             "timeout": 1800},
            project_id=pid,
        )
        clip = assets.ingest(
            pid, f"shot_{shot['ordinal']:03d}_ltx.mp4", out.read_bytes(), "video/mp4", "generated-local",
            {"shot_id": shot["id"], "mode": "ltx-video", "parts": len(segs), "source": still,
             "slowdown": round(factor, 2), "hybrid": tail is not None},
        )
    assets.lineage(pid, still, clip["id"], "animated")
    core.exec(
        "UPDATE video_shots SET asset_id=?,status='generated',error=NULL,fps=?,frames=?,duration_s=?,updated_at=? "
        "WHERE id=?",
        (clip["id"], FPS, frames, round(float(duration), 3), core.now(), shot["id"]),
    )
    try:
        from . import proxies

        proxies.ensure(pid, clip["id"])
    except Exception:  # noqa: BLE001
        pass
    secs = round(time.time() - t0, 1)
    record_speed(secs)
    return {"clip": clip, "seconds": secs}
