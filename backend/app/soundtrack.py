"""Narrazione, colonna sonora, sottotitoli e montaggio automatico di film e storie animate.

Dalla sceneggiatura alla consegna senza passaggi manuali:
  1. inquadrature con narrazione in italiano (video_gen.plan_shots);
  2. voce narrante per ogni inquadratura (Piper, gira sulla CPU di qualsiasi PC);
  3. colonna sonora strumentale (ACE-Step in ComfyUI) lunga quanto il film, se il motore musicale e installato;
  4. inquadrature alla durata della narrazione (motion.py su AMD/CPU, video veri su NVIDIA);
  5. montaggio con dissolvenze, voce sopra la musica, sottotitoli italiani (SRT e traccia nel file MP4).
Voce e musica non bloccano mai il film: se un motore manca il video si fa lo stesso e il risultato lo dice.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import core, media, providers, settings, video_gen
from .errors import InvalidInput

TRANSITION_S = 0.5
VOICE_LEAD_S = 0.4
SCORE_TITLE = "Colonna sonora"


def plan(pid) -> dict:
    """Shot list con narrazione dalle scene scritte (una inquadratura per scena se ComfyUI e sulla CPU)."""
    from . import comfy_runtime, comic_batch

    slow = comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2
    return video_gen.plan_shots(pid, per_scene=1 if slow else 2)


def _narrator(pid) -> dict:
    from . import voice

    for v in voice.list_voices(pid):
        if v["name"] == "Narratore":
            return v
    return voice.save_voice(pid, {"name": "Narratore", "language": "it"})


def _duration(path: Path) -> float:
    try:
        info = providers.ffmpeg().probe(path)
        return float((info.get("format") or {}).get("duration") or 0)
    except Exception:  # noqa: BLE001
        return 0.0


def _fill_narration(pid) -> int:
    """Inquadrature senza testo da leggere (il modello a volte lascia vuota narration_it): si usano le frasi della
    scena a cui appartengono, divise tra le sue inquadrature. Cosi ogni film ha voce e sottotitoli."""
    import re

    empty = [s for s in video_gen.shots(pid) if not (s.get("narration") or "").strip()]
    if not empty:
        return 0
    n = 0
    by_node: dict = {}
    for s in video_gen.shots(pid):
        by_node.setdefault(s.get("node_id"), []).append(s)
    for node_id, group in by_node.items():
        if not any(not (x.get("narration") or "").strip() for x in group):
            continue
        node = core.one("SELECT content_json FROM narrative_nodes WHERE id=?", (node_id,)) if node_id else None
        text = (json.loads((node or {}).get("content_json") or "{}").get("text") or "").strip()
        text = re.sub(r"(?m)^\s*(#+|INT\.|EST\.|SCENA\b).*$", "", text)  # titoli e intestazioni di scena
        sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text)) if len(x.strip()) > 3]
        if not sentences:
            continue
        k = len(group)
        per = max(1, min(3, len(sentences) // k))
        for i, s in enumerate(group):
            if (s.get("narration") or "").strip():
                continue
            part = " ".join(sentences[i * per : i * per + per]) or sentences[min(i, len(sentences) - 1)]
            core.exec("UPDATE video_shots SET narration=?,updated_at=? WHERE id=?", (part[:400], core.now(), s["id"]))
            n += 1
    return n


_PS_VOICE = r"""
param([string]$TextFile, [string]$Out)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'it*' } | Select-Object -First 1
if (-not $v) { Write-Output 'NO_ITALIAN_VOICE'; exit 3 }
$s.SelectVoice($v.VoiceInfo.Name)
$s.Rate = -1
$s.SetOutputToWaveFile($Out)
$s.Speak([IO.File]::ReadAllText($TextFile, [Text.Encoding]::UTF8))
$s.Dispose()
Write-Output ('VOICE=' + $v.VoiceInfo.Name)
"""


def windows_voice(text: str, out: Path) -> bool:
    """Voce italiana di Windows (es. Microsoft Elsa), offline e sempre presente nei Windows in italiano: si usa
    quando Piper non e installato o non parte."""
    import subprocess
    import sys
    import tempfile

    if sys.platform != "win32" or not text.strip():
        return False
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        ps1, txt = Path(tmp) / "voce.ps1", Path(tmp) / "testo.txt"
        ps1.write_text(_PS_VOICE, encoding="utf-8-sig")
        txt.write_text(text, encoding="utf-8")
        try:
            p = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1), str(txt), str(out)],
                capture_output=True, text=True, timeout=300, creationflags=0x08000000,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
    return p.returncode == 0 and out.exists() and out.stat().st_size > 1000


def _windows_take(pid, s: dict) -> str | None:
    import tempfile

    from . import assets

    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        wav = Path(tmp) / "voce.wav"
        if not windows_voice(s["narration"], wav):
            return None
        a = assets.ingest(
            pid, f"voce_narratore_{s['ordinal']:03d}.wav", wav.read_bytes(), "audio/wav", "generated-local",
            {"engine": "windows-sapi", "shot_id": s["id"]},
        )
    return a["id"]


def narrate(pid) -> dict:
    """Voce narrante per le inquadrature che non ce l'hanno ancora: Piper, oppure la voce italiana di Windows."""
    from . import voice

    _fill_narration(pid)
    todo = [s for s in video_gen.shots(pid) if (s.get("narration") or "").strip() and not s.get("narration_asset_id")]
    if not todo:
        return {"narrated": 0}
    note = None
    try:
        v = _narrator(pid)
    except Exception as e:  # noqa: BLE001
        v, note = None, f"Piper: {getattr(e, 'message', str(e))[:160]}"
    done, engine = 0, "piper" if v else "windows"
    for i, s in enumerate(todo):
        core.step(i, len(todo) + 1, f"voce narrante {i + 1} di {len(todo)}")
        asset_id = None
        if engine == "piper":
            try:
                asset_id = voice.synthesize(pid, v["id"], s["narration"])["asset_id"]
            except Exception as e:  # noqa: BLE001 - si passa alla voce di Windows
                note, engine = f"Piper: {getattr(e, 'message', str(e))[:160]}", "windows"
        if asset_id is None:
            asset_id = _windows_take(pid, s)
        if asset_id is None:  # senza voce il film si fa lo stesso, con sottotitoli e musica
            return {"narrated": done, "skipped": f"Voce narrante non disponibile ({note or 'nessun motore vocale'})"}
        a = core.one("SELECT path FROM assets WHERE id=?", (asset_id,))
        secs = _duration(core.resolve(a["path"])) if a else 0.0
        core.exec(
            "UPDATE video_shots SET narration_asset_id=?,narration_s=?,updated_at=? WHERE id=?",
            (asset_id, round(secs, 3), core.now(), s["id"]),
        )
        done += 1
    out = {"narrated": done, "voice_engine": engine}
    if engine == "windows" and note:
        out["note_voice"] = f"Voce di Windows usata al posto di Piper ({note})"
    return out


def shot_duration(s: dict) -> float:
    """La clip dura quanto la sua narrazione (piu un respiro); senza voce, il tempo di lettura del sottotitolo."""
    if s.get("narration_s"):
        return round(max(3.5, float(s["narration_s"]) + VOICE_LEAD_S + 0.8), 2)
    words = len((s.get("narration") or "").split())
    return round(max(4.0, 0.42 * words + 1.2), 2) if words else 4.0


TITLE_S, CREDITS_S = 4.5, 7.0


def titles_on() -> bool:
    return str(settings.get("video", "titles") or "on").lower() != "off"


def estimated_length(pid) -> float:
    sh = video_gen.shots(pid)
    extra = (TITLE_S + CREDITS_S - 2 * TRANSITION_S) if titles_on() and sh else 0.0
    return sum(shot_duration(s) for s in sh) - TRANSITION_S * max(0, len(sh) - 1) + extra


def _score(pid):
    return core.one(
        "SELECT * FROM music_tracks WHERE project_id=? AND title LIKE ? AND status='ready' ORDER BY created_at DESC",
        (pid, SCORE_TITLE + "%"),
    )


def score(pid) -> dict:
    """Colonna sonora strumentale con ACE-Step (ComfyUI). Se il motore manca o si blocca, il film resta senza musica."""
    if _score(pid):
        return {"score": "presente"}
    from . import comfy_runtime, comic_batch, music, workflow_library

    p = core.require_project(pid)
    try:
        wf = workflow_library.default_for("music_track", pid)
        missing = workflow_library.missing_models(wf)
    except Exception as e:  # noqa: BLE001
        return {"score": None, "skipped": getattr(e, "message", str(e))}
    if missing:
        return {"score": None, "skipped": "Modello musicale non installato (profilo MUSIC): film senza musica"}
    if not comfy_runtime.ensure_running():
        return {"score": None, "skipped": "ComfyUI non attivo: film senza musica"}
    length = min(240.0, max(20.0, estimated_length(pid) + 3))
    mood = "warm orchestral, gentle piano and strings" if p["kind"] == "animation" else "cinematic orchestral"
    tr, err = None, None
    for _ in range(3):  # se la GPU si blocca: modalita sicura, poi CPU
        cpu = comic_batch.comfy_backend() == "cpu" or comfy_runtime.level() >= 2
        try:
            tr = music.create(
                pid,
                {
                    "mode": "simple",
                    "title": SCORE_TITLE,
                    "prompt": f"{mood} instrumental film score, {p['style']}, emotional, no vocals",
                    "style": f"{mood}, instrumental, film score, {p['style']}",
                    "instrumental": True,
                    "duration": round(length),
                    "variants": 1,
                    "advanced": {"steps": 27 if cpu else None, "timeout": 5400 if cpu else 1800},
                },
            )
            break
        except Exception as e:  # noqa: BLE001
            err = getattr(e, "message", str(e))
            if not (comfy_runtime.is_gpu_crash(err) and comfy_runtime.level() < 2 and comfy_runtime.degrade(err)["ok"]):
                return {"score": None, "skipped": f"Musica non generata: {err[:200]}"}
    if not tr:
        return {"score": None, "skipped": f"Musica non generata: {(err or '')[:200]}"}
    return {"score": tr[0]["id"] if tr else None}


def prepare(pid) -> dict:
    """Fase audio: inquadrature (se mancano), voce narrante e colonna sonora."""
    planned = 0
    if not video_gen.shots(pid):
        planned = plan(pid)["created"]
    out = {"shots_planned": planned, **narrate(pid)}
    s = score(pid)
    out["score"] = s.get("score")
    notes = [x for x in (out.pop("skipped", None), s.get("skipped")) if x]
    if notes:
        out["note"] = "; ".join(notes)
    return out


def _srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _wrap_sub(text: str, n: int = 42) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + len(w) + 1 > n:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    # al massimo due righe per sottotitolo: le altre vanno in un sottotitolo successivo (gestito da chi chiama)
    return "\n".join(lines)


def assemble(pid) -> dict:
    """Rifa la timeline: inquadrature con dissolvenze, voce sopra la musica, sottotitoli. Restituisce il file SRT."""
    sh = [s for s in video_gen.shots(pid) if s["asset_id"] and s["status"] == "generated"]
    if not sh:
        raise InvalidInput("Nessuna inquadratura generata", hint="Esegui prima la fase video della pipeline")
    tl = media.timeline(pid)
    core.exec("DELETE FROM media_clips WHERE timeline_id=? AND track IN ('video','voice','music')", (tl["id"],))
    title_id = credits_id = None
    if titles_on():  # titoli di testa e di coda: se non riescono il film esce senza
        try:
            title_id, credits_id = title_card(pid, sh), credits_card(pid)
        except Exception:  # noqa: BLE001
            title_id = credits_id = None
    starts, t = [], 0.0
    if title_id:
        c = media.add_clip(pid, title_id, "video", TITLE_S)
        media.update_clip(pid, c["id"], {"transition": "dissolve", "transition_s": TRANSITION_S})
        t = TITLE_S - TRANSITION_S
    for i, s in enumerate(sh):
        d = shot_duration(s)
        c = media.add_clip(pid, s["asset_id"], "video", d)
        media.update_clip(pid, c["id"], {"transition": "dissolve", "transition_s": TRANSITION_S})
        starts.append((t, d))
        t += d - (TRANSITION_S if i < len(sh) - 1 or credits_id else 0)
    if credits_id:
        media.add_clip(pid, credits_id, "video", CREDITS_S)
        t += CREDITS_S
    length = t
    cues = []
    for s, (st, d) in zip(sh, starts):
        text = (s.get("narration") or "").strip()
        if s.get("narration_asset_id"):
            media.add_clip(pid, s["narration_asset_id"], "voice", float(s["narration_s"] or d), start=st + VOICE_LEAD_S)
        if text:
            end = st + VOICE_LEAD_S + (float(s["narration_s"]) if s.get("narration_s") else d - 1.0)
            cues.append((st + VOICE_LEAD_S, min(end, st + d), text))
    sc = _score(pid)
    music_id = sc["asset_id"] if sc and sc["asset_id"] else None
    if not music_id:  # ACE-Step assente o fallito: tappeto musicale sintetizzato, il film non resta mai muto
        try:
            music_id = ambient_score(pid, length + 1.0)
        except Exception:  # noqa: BLE001
            music_id = None
    if music_id:
        m = media.add_clip(pid, music_id, "music", length, start=0.0)
        # con la voce la musica si abbassa da sola (ducking nel montaggio): puo restare piu presente nelle pause
        media.update_clip(pid, m["id"], {"volume": (0.4 if sc else 0.45) if cues else 0.6})
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    srt = out / "sottotitoli_it.srt"
    blocks = [
        f"{n}\n{_srt_time(a)} --> {_srt_time(b)}\n{_wrap_sub(txt)}\n" for n, (a, b, txt) in enumerate(cues, start=1)
    ]
    srt.write_text("\n".join(blocks), encoding="utf-8")
    return {"clips": len(sh), "length_s": round(length, 2), "subtitles": str(srt) if cues else None,
            "voice": sum(1 for s in sh if s.get("narration_asset_id")),
            "music": "ace-step" if sc else ("ambient" if music_id else None)}


def ambient_score(pid, seconds: float) -> str:
    """Tappeto musicale strumentale (accordi d'archi morbidi, basso e arpeggio di piano) calcolato in Python: serve
    quando il motore musicale non c'e. Stesso film, stessa musica (deterministico, quindi l'asset si riusa)."""
    import io
    import wave

    import numpy as np

    from . import assets

    p = core.require_project(pid)
    sr, seconds = 44100, float(max(8.0, min(1800.0, seconds)))
    n = int(sr * seconds)
    t = np.arange(n, dtype=np.float32) / sr
    hz = lambda m: 440.0 * 2 ** ((m - 69) / 12)  # noqa: E731 - nota MIDI -> frequenza
    if p["kind"] == "animation":  # maggiore e luminoso: C G Am F
        prog = [(48, [60, 64, 67]), (43, [59, 62, 67]), (45, [57, 60, 64]), (41, [57, 60, 65])]
    else:  # minore e cinematografico: Am F C G
        prog = [(45, [57, 60, 64]), (41, [57, 60, 65]), (48, [55, 60, 64]), (43, [55, 59, 62])]
    seg = 8.0
    out = np.zeros(n, dtype=np.float32)
    k = 0
    while k * seg < seconds:
        root, chord = prog[k % len(prog)]
        a, b = int(max(0.0, (k * seg - 1.5)) * sr), int(min(seconds, (k + 1) * seg + 1.5) * sr)
        tt = t[a:b] - t[a]
        L = max(1, b - a)
        env = np.sin(np.pi * np.arange(L, dtype=np.float32) / L) ** 0.8  # entra ed esce morbido, si sovrappone
        pad = np.zeros(L, dtype=np.float32)
        for m in chord:
            for det in (-0.12, 0.0, 0.12):  # tre voci leggermente scordate: effetto sezione d'archi
                f = hz(m) * 2 ** (det / 12)
                pad += np.sin(2 * np.pi * f * tt + det).astype(np.float32) * (1.0 + 0.15 * np.sin(2 * np.pi * 0.2 * tt))
        pad += 1.6 * np.sin(2 * np.pi * hz(root) * tt).astype(np.float32)
        out[a:b] += 0.05 * env * pad
        for j in range(8):  # arpeggio di piano: una nota al secondo, decadimento naturale
            st = int((k * seg + j) * sr)
            if st >= n:
                break
            m = chord[j % 3] + (12 if j >= 4 else 0)
            L2 = min(n - st, int(2.5 * sr))
            t2 = np.arange(L2, dtype=np.float32) / sr
            note = np.sin(2 * np.pi * hz(m) * t2) + 0.3 * np.sin(4 * np.pi * hz(m) * t2)
            out[st : st + L2] += 0.06 * np.exp(-2.2 * t2) * note.astype(np.float32)
        k += 1
    # riverbero semplice (eco multiple attenuate) e dissolvenza in apertura e chiusura
    wet = out.copy()
    for d, g in ((0.031, 0.35), (0.047, 0.3), (0.071, 0.25), (0.113, 0.2), (0.173, 0.15)):
        s = int(d * sr)
        wet[s:] += g * out[:-s]
    fade = np.minimum(1.0, np.minimum(t / 2.0, (seconds - t) / 3.0)).clip(0, 1)
    wet *= fade
    wet /= max(1e-6, float(np.abs(wet).max())) / 0.6
    pcm = (wet * 32767).astype("<i2")
    stereo = np.empty(n * 2, dtype="<i2")
    stereo[0::2], stereo[1::2] = pcm, np.roll(pcm, int(0.012 * sr))  # leggero allargamento stereo
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(stereo.tobytes())
    a = assets.ingest(pid, "colonna_sonora_ambiente.wav", buf.getvalue(), "audio/wav", "generated-local",
                      {"engine": "lacs-ambient", "seconds": round(seconds, 1)})
    return a["id"]


def _card_clip(pid, png: Path, seconds: float, name: str, movement: str) -> str:
    """Immagine -> clip MP4 1280x720 con un lento movimento di camera e dissolvenze."""
    import tempfile

    from . import assets, motion

    frames = int(round(seconds * motion.FPS))
    vf = motion.kenburns_filter(movement, frames) + f",fade=t=in:st=0:d=0.8,fade=t=out:st={seconds - 1.0:.2f}:d=1.0"
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        out = Path(tmp) / "card.mp4"
        providers.ffmpeg().ffmpeg(["-y", "-i", str(png), "-vf", vf, "-frames:v", str(frames), "-c:v", "libx264",
                                   "-preset", "veryfast", "-crf", "18", "-movflags", "+faststart", str(out)], timeout=600)
        a = assets.ingest(pid, name, out.read_bytes(), "video/mp4", "generated-local", {"mode": "titles"})
    return a["id"]


def _centered(d, lines, fonts, y, fill=(255, 255, 255), gap=1.25, shadow=True, W=1280):
    for line, f in zip(lines, fonts):
        w = d.textlength(line, font=f)
        if shadow:
            d.text(((W - w) / 2 + 3, y + 3), line, font=f, fill=(0, 0, 0))
        d.text(((W - w) / 2, y), line, font=f, fill=fill)
        y += int(f.size * gap)
    return y


def title_card(pid, shots) -> str:
    """Titolo di testa sul primo fotogramma del film, scurito."""
    import tempfile

    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

    from . import cover

    p = core.require_project(pid)
    W, H = 1280, 720
    still = next((s.get("storyboard_asset_id") for s in shots if s.get("storyboard_asset_id")), None)
    a = core.one("SELECT path FROM assets WHERE id=?", (still,)) if still else None
    if a and core.resolve(a["path"]).exists():
        img = Image.open(core.resolve(a["path"])).convert("RGB")
        sc = max(W / img.width, H / img.height)
        img = img.resize((int(img.width * sc) + 1, int(img.height * sc) + 1), Image.LANCZOS)
        img = img.crop(((img.width - W) // 2, (img.height - H) // 2, (img.width - W) // 2 + W, (img.height - H) // 2 + H))
        img = ImageEnhance.Brightness(img.filter(ImageFilter.GaussianBlur(3))).enhance(0.45)
    else:
        img = Image.new("RGB", (W, H), (8, 10, 16))
    d = ImageDraw.Draw(img)
    title = (p["title"] or "Film").upper()
    size = 96
    while size > 40:
        f = cover._font("Montserrat_700Bold.ttf", size)
        lines = _poster_lines(d, title, f, W - 160)
        if len(lines) <= 2 and all(d.textlength(x, font=f) <= W - 160 for x in lines):
            break
        size -= 6
    sub = "un film di animazione" if p["kind"] == "animation" else "un film"
    fs = cover._font("Montserrat_400Regular.ttf", 30)
    y = H / 2 - len(lines) * size * 0.62 - 10
    y = _centered(d, lines, [f] * len(lines), y, gap=1.1)
    _centered(d, [sub.upper()], [fs], y + 18, fill=(205, 215, 230))
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        png = Path(tmp) / "titolo.png"
        img.save(png)
        return _card_clip(pid, png, TITLE_S, "titolo_di_testa.mp4", "dolly_in")


def credits_card(pid) -> str:
    """Titoli di coda: personaggi, voce, musica e chi l'ha fatto."""
    import tempfile

    from PIL import Image, ImageDraw

    from . import cover

    p = core.require_project(pid)
    W, H = 1280, 720
    img = Image.new("RGB", (W, H), (6, 8, 12))
    d = ImageDraw.Draw(img)
    fb, fr, fs = (cover._font("Montserrat_700Bold.ttf", 44), cover._font("Montserrat_400Regular.ttf", 28),
                  cover._font("Montserrat_400Regular.ttf", 22))
    chars = [c["name"] for c in core.rows("SELECT name FROM story_characters WHERE project_id=? ORDER BY rowid", (pid,))]
    lines, fonts = [(p["title"] or "Film").upper()], [fb]
    if chars:
        lines += ["", "PERSONAGGI", ", ".join(chars[:8])]
        fonts += [fs, fs, fr]
    sc = _score(pid)
    lines += ["", "VOCE NARRANTE E MUSICA", "voce sintetica italiana · " + ("colonna sonora originale" if sc else "musica d'ambiente")]
    fonts += [fs, fs, fr]
    lines += ["", "Realizzato in locale con Local AI Creative Studio"]
    fonts += [fs, fr]
    lines = [x if d.textlength(x, font=f) <= W - 120 else x[:80] + "..." for x, f in zip(lines, fonts)]
    total = sum(int(f.size * 1.35) for f in fonts)
    _centered(d, lines, fonts, (H - total) / 2, gap=1.35, shadow=False)
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        png = Path(tmp) / "coda.png"
        img.save(png)
        return _card_clip(pid, png, CREDITS_S, "titoli_di_coda.mp4", "static")


def poster(pid):
    """Locandina del film (1080x1600 JPG) dal fotogramma piu rappresentativo, con titolo e stile."""
    from PIL import Image, ImageDraw

    from . import cover, exporters

    p = core.require_project(pid)
    stills = [
        s["storyboard_asset_id"]
        for s in video_gen.shots(pid)
        if s.get("storyboard_asset_id")
    ]
    if not stills:
        return None
    a = core.one("SELECT path FROM assets WHERE id=?", (stills[len(stills) // 3],))  # un'inquadratura del primo atto
    if not a:
        return None
    W, H = 1080, 1600
    img = Image.open(core.resolve(a["path"])).convert("RGB")
    scale = max(W / img.width, H / img.height)
    img = img.resize((int(img.width * scale) + 1, int(img.height * scale) + 1), Image.LANCZOS)
    left, top = (img.width - W) // 2, (img.height - H) // 3
    img = img.crop((left, top, left + W, top + H))
    shade = Image.new("L", (1, H))
    for y in range(H):  # sfumatura scura in basso per il titolo
        shade.putpixel((0, y), int(245 * min(1.0, max(0.0, (y - H * 0.40) / (H * 0.45))) ** 1.1))
    img = Image.composite(Image.new("RGB", (W, H), (8, 10, 16)), img, shade.resize((W, H)))
    d = ImageDraw.Draw(img)
    title = (p["title"] or "Film").upper()
    size = 120
    while size > 44:
        f = cover._font("Montserrat_700Bold.ttf", size)
        lines = _poster_lines(d, title, f, W - 140)
        if len(lines) <= 3 and all(d.textlength(x, font=f) <= W - 140 for x in lines):
            break
        size -= 8
    y = H - 230 - len(lines) * int(size * 1.08)
    for line in lines:
        w = d.textlength(line, font=f)
        d.text(((W - w) / 2 + 3, y + 4), line, font=f, fill=(0, 0, 0))  # ombra: leggibile su ogni immagine
        d.text(((W - w) / 2, y), line, font=f, fill=(255, 255, 255))
        y += int(size * 1.08)
    sub = " · ".join(x for x in [(p.get("style") or "").strip(), "un film di animazione" if p["kind"] == "animation" else "un film"] if x)
    fs = cover._font("Montserrat_400Regular.ttf", 34)
    w = d.textlength(sub.upper(), font=fs)
    d.text(((W - w) / 2, H - 170), sub.upper(), font=fs, fill=(200, 210, 225))
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f_out = out / "locandina.jpg"
    img.save(f_out, "JPEG", quality=92)
    return exporters.register(pid, "film_poster", "Locandina (JPG 1080x1600)", f_out, {"width": W, "height": H})


def _poster_lines(d, text, font, maxw):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def trailer(pid, seconds: float = 30.0):
    """Trailer (MP4 720p, circa 30 s): momenti di 8 inquadrature distribuite nel film, sulla colonna sonora,
    e il cartello con il titolo alla fine. Formato riproducibile ovunque (H.264 yuv420p + AAC)."""
    from PIL import Image, ImageDraw

    from . import cover, exporters

    p = core.require_project(pid)
    clips = []
    for s in video_gen.shots(pid):
        a = core.one("SELECT path FROM assets WHERE id=?", (s["asset_id"],)) if s.get("asset_id") else None
        if a and core.resolve(a["path"]).exists():
            clips.append(core.resolve(a["path"]))
    if len(clips) < 2:
        return None
    n = min(8, len(clips))
    pick = [clips[round(i * (len(clips) - 1) / max(1, n - 1))] for i in range(n)]
    card_s = 3.5
    seg = max(2.0, min(4.0, (seconds - card_s) / n))
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    card = out / "trailer_titolo.png"
    img = Image.new("RGB", (1280, 720), (6, 8, 12))
    d = ImageDraw.Draw(img)
    title = (p["title"] or "Film").upper()
    size = 84
    while size > 36:
        f = cover._font("Montserrat_700Bold.ttf", size)
        lines = _poster_lines(d, title, f, 1100)
        if len(lines) <= 2 and all(d.textlength(x, font=f) <= 1100 for x in lines):
            break
        size -= 6
    y = 360 - len(lines) * size * 0.6
    for line in lines:
        d.text(((1280 - d.textlength(line, font=f)) / 2, y), line, font=f, fill=(255, 255, 255))
        y += size * 1.1
    fs = cover._font("Montserrat_400Regular.ttf", 28)
    sub = "PROSSIMAMENTE"
    d.text(((1280 - d.textlength(sub, font=fs)) / 2, y + 30), sub, font=fs, fill=(170, 185, 205))
    img.save(card)
    args, parts = [], []
    for i, c in enumerate(pick):
        args += ["-i", str(c)]
        parts.append(
            f"[{i}:v]trim=0:{seg:.2f},setpts=PTS-STARTPTS,scale=1280:720:force_original_aspect_ratio=increase,"
            f"crop=1280:720,fps=24,format=yuv420p,fade=t=in:st=0:d=0.3,fade=t=out:st={seg - 0.3:.2f}:d=0.3[v{i}]"
        )
    args += ["-loop", "1", "-t", f"{card_s}", "-i", str(card)]
    parts.append(f"[{n}:v]scale=1280:720,fps=24,format=yuv420p,fade=t=in:st=0:d=0.5[v{n}]")
    parts.append("".join(f"[v{i}]" for i in range(n + 1)) + f"concat=n={n + 1}:v=1:a=0[vout]")
    total = seg * n + card_s
    sc = _score(pid)
    maps = ["-map", "[vout]"]
    if sc and sc.get("asset_id"):
        a = core.one("SELECT path FROM assets WHERE id=?", (sc["asset_id"],))
        if a and core.resolve(a["path"]).exists():
            args += ["-i", str(core.resolve(a["path"]))]
            parts.append(
                f"[{n + 1}:a]atrim=0:{total:.2f},asetpts=PTS-STARTPTS,afade=t=in:d=1,"
                f"afade=t=out:st={total - 2:.2f}:d=2,aformat=sample_rates=48000:channel_layouts=stereo[aout]"
            )
            maps += ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    f_out = out / "trailer.mp4"
    providers.ffmpeg().ffmpeg(
        ["-y", *args, "-filter_complex", ";".join(parts), *maps, "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-t", f"{total:.2f}", "-movflags", "+faststart", str(f_out)],
        timeout=1800,
    )
    card.unlink(missing_ok=True)
    return exporters.register(pid, "film_trailer", f"Trailer (MP4 720p, {round(total)} s)", f_out,
                              {"duration_s": round(total, 2), "shots": n})


def render_final(pid) -> dict:
    """Montaggio e master MP4 con sottotitoli; registra anche il file SRT tra le consegne."""
    from . import exporters

    a = assemble(pid)
    srt = Path(a["subtitles"]) if a["subtitles"] else None
    d = media.render(pid, preset="hd720", subtitles=srt, require_audio=True)
    d["soundtrack"] = {k: a[k] for k in ("voice", "music", "length_s")}
    if srt:
        exporters.register(pid, "subtitles_srt", "Sottotitoli in italiano (SRT)", srt, {"lines": srt.read_text(
            encoding="utf-8").count(" --> ")})
    for extra in (poster, trailer):  # locandina e trailer: se non riescono il film esce lo stesso
        try:
            extra(pid)
        except Exception:  # noqa: BLE001
            pass
    core.audit(pid, "film.rendered", json.loads(json.dumps(d["soundtrack"])))
    return d
