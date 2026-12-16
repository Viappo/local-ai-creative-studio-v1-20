"""Adapter per motori a riga di comando: FFmpeg, Godot, Piper (TTS), Demucs (stems)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

from .. import settings
from ..errors import EngineNotInstalled, InvalidInput, ProviderError
from .base import Provider, components_lock, find_executable, require_exe

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _run(cmd, timeout=3600, input_text=None, cwd=None):
    try:
        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            input=input_text,
            cwd=cwd,
            creationflags=NO_WINDOW,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as e:
        raise ProviderError(f"Tempo massimo superato ({timeout}s) per {Path(cmd[0]).name}") from e
    except OSError as e:
        raise ProviderError(f"Impossibile avviare {Path(cmd[0]).name}: {e}") from e
    return p


def playable_h264(args: list[str]) -> list[str]:
    """Ogni H.264 prodotto dallo Studio si apre con il Lettore multimediale di Windows, i telefoni e i browser:
    yuv420p e profilo High. Senza, da immagini RGB (fotogrammi SDXL, PNG) libx264 sceglie yuv444p / High 4:4:4,
    che Windows rifiuta ("impostazioni di codifica non supportate", 0xC00D5212/0x80004005)."""
    if "libx264" not in args or "-pix_fmt" in args or "-pix_fmt:v" in args or len(args) < 2:
        return args
    return [*args[:-1], "-pix_fmt", "yuv420p", "-profile:v", "high", args[-1]]


VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm"}
MEDIA_EXT = VIDEO_EXT | {".m4a", ".mp3", ".wav", ".flac", ".ogg", ".opus", ".aac"}


def _output_path(args: list[str]) -> Path | None:
    """Il file prodotto da FFmpeg (ultimo argomento) se e un file audio/video vero (non '-', null o sequenze %d)."""
    if len(args) < 2 or "%" in args[-1] or args[-1] in ("-", "NUL", "/dev/null"):
        return None
    out = Path(args[-1])
    return out if out.suffix.lower() in MEDIA_EXT else None


def _replace(src: Path, dst: Path):
    """os.replace con qualche tentativo: su Windows il file puo essere aperto per un attimo da un lettore o
    dall'antivirus."""
    for i in range(8):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == 7:
                src.unlink(missing_ok=True)
                raise ProviderError(
                    f"Non riesco a sostituire {dst.name}: e aperto in un altro programma",
                    hint="Chiudi il video nel lettore e riprova",
                ) from None
            time.sleep(1.0)


class FFmpegProvider(Provider):
    name = "ffmpeg"
    engine = "FFmpeg"
    license = "GPL-3.0 (build BtbN gpl)"
    caps = ("video.edit", "video.render", "audio.edit", "audio.analyze", "media.probe")

    def exe(self):
        return require_exe("ffmpeg", ["ffmpeg.exe", "ffmpeg"], "FFmpeg")

    def probe_exe(self):
        exe = find_executable("ffmpeg", ["ffmpeg.exe", "ffmpeg"])
        if exe:
            for n in ("ffprobe.exe", "ffprobe"):
                cand = Path(exe).with_name(n)
                if cand.exists():
                    return str(cand)
        return find_executable("ffmpeg", ["ffprobe.exe", "ffprobe"])

    def health(self):
        exe = find_executable("ffmpeg", ["ffmpeg.exe", "ffmpeg"])
        if not exe:
            return {"ok": False, "error": "non installato"}
        p = _run([exe, "-version"], timeout=20)
        return {"ok": p.returncode == 0, "path": exe, "version": (p.stdout.splitlines() or [""])[0][:80]}

    def ffmpeg(self, args: list[str], timeout=7200) -> str:
        """Esegue FFmpeg. Il file prodotto si scrive prima in un file temporaneo con nome unico accanto alla
        destinazione e la sostituisce solo se e integro: due lavori sullo stesso file (o un worker riavviato mentre
        FFmpeg scriveva) non possono piu mescolare i dati in un video illeggibile (schermo nero)."""
        args = playable_h264(args)
        out = _output_path(args)
        part = None
        if out is not None:
            part = out.with_name(f".{out.stem}.{uuid.uuid4().hex[:8]}.part{out.suffix}")
            args = [*args[:-1], str(part)]
        try:
            log = self._ffmpeg(args, timeout)
            if part is not None and part.exists():
                if out.suffix.lower() in VIDEO_EXT:
                    bad = self.integrity(part)
                    if bad:
                        raise ProviderError(
                            f"Il video prodotto ({out.name}) e rovinato: {bad[0]}",
                            hint="Il lavoro viene ripetuto automaticamente",
                            details={"problems": bad[:5]},
                        )
                _replace(part, out)
            return log
        finally:
            if part is not None:
                part.unlink(missing_ok=True)

    def integrity(self, path: Path) -> list[str]:
        """Controllo veloce che il video si legga davvero: struttura MP4 (un solo indice 'moov') e decodifica dei
        fotogrammi chiave dall'inizio alla fine. Restituisce i problemi trovati (vuoto = integro)."""
        path = Path(path)
        problems = []
        if path.suffix.lower() in (".mp4", ".mov", ".m4v"):
            problems += _mp4_structure(path)
        exe = find_executable("ffmpeg", ["ffmpeg.exe", "ffmpeg"])
        if exe and not problems:
            p = _run(
                [exe, "-hide_banner", "-nostdin", "-v", "error", "-skip_frame", "nokey", "-i", str(path),
                 "-map", "0:v:0?", "-f", "null", "-"],
                timeout=900,
            )
            errs = [x.strip() for x in (p.stderr or "").splitlines() if x.strip()]
            if p.returncode or errs:
                problems.append(f"fotogrammi illeggibili ({len(errs)} errori di decodifica): {(errs or ['?'])[0][:160]}")
        return problems

    def _ffmpeg(self, args: list[str], timeout=7200) -> str:
        p = _run([self.exe(), "-hide_banner", "-nostdin", *args], timeout=timeout)
        if p.returncode:
            # nel messaggio le ultime righe significative, cosi l'errore si capisce anche senza aprire i dettagli
            lines = [
                x.strip() for x in p.stderr.splitlines() if x.strip() and not x.lstrip().startswith(("frame=", "size="))
            ]
            key = [x for x in lines if re.search(r"(?i)error|invalid|not found|no such|unable|failed", x)]
            pick = list(dict.fromkeys(key[:2] + lines[-2:]))
            tail = " | ".join(pick)[-600:]
            raise ProviderError(
                "FFmpeg ha segnalato un errore" + (f": {tail}" if tail else ""), details={"stderr": p.stderr[-1500:]}
            )
        return p.stderr

    def execute(self, job):
        out = self.ffmpeg(job["args"], job.get("timeout", 7200))
        return {"log": out[-2000:], "outputs_meta": [{"args": job["args"][-1:]}]}

    def probe(self, path: Path) -> dict:
        exe = self.probe_exe()
        if not exe:
            return {}
        p = _run([exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], timeout=60)
        try:
            return json.loads(p.stdout or "{}")
        except ValueError:
            return {}

    def loudness(self, path: Path) -> dict:
        """Loudness integrata (LUFS), true peak, range e silenzi (QC audio sez. 22)."""
        log = self.ffmpeg(
            ["-i", str(path), "-af", "loudnorm=print_format=json,silencedetect=n=-50dB:d=2", "-f", "null", "-"],
            timeout=1800,
        )
        m = re.search(r"\{\s*\"input_i\".*?\}", log, re.S)
        data = json.loads(m.group(0)) if m else {}
        silences = len(re.findall(r"silence_start", log))
        res = {
            "integrated_lufs": _f(data.get("input_i")),
            "true_peak_dbtp": _f(data.get("input_tp")),
            "lra": _f(data.get("input_lra")),
            "threshold": _f(data.get("input_thresh")),
            "silences_over_2s": silences,
        }
        res["clipping_risk"] = res["true_peak_dbtp"] is not None and res["true_peak_dbtp"] > -1.0
        return res


def _mp4_structure(path: Path) -> list[str]:
    """Box di primo livello di un MP4: un solo 'moov', 'mdat' presente e dentro il file."""
    import struct

    try:
        size_total = path.stat().st_size
        boxes = []
        with open(path, "rb") as f:
            pos = 0
            while pos < size_total and len(boxes) < 64:
                f.seek(pos)
                h = f.read(16)
                if len(h) < 8:
                    break
                size, kind = struct.unpack(">I4s", h[:8])
                if size == 1 and len(h) == 16:
                    size = struct.unpack(">Q", h[8:16])[0]
                elif size == 0:
                    size = size_total - pos
                if size < 8:
                    return [f"struttura MP4 non valida a {pos} byte"]
                boxes.append((kind.decode("latin-1"), pos, size))
                pos += size
    except OSError as e:
        return [f"file non leggibile: {e}"]
    kinds = [b[0] for b in boxes]
    out = []
    if kinds.count("moov") != 1:
        out.append(f"indice MP4 ripetuto o mancante ({kinds.count('moov')} 'moov'): file scritto da due processi insieme")
    if "mdat" not in kinds:
        out.append("dati video mancanti ('mdat')")
    elif pos > size_total:
        out.append("file troncato: mancano dati alla fine")
    return out


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class GodotProvider(Provider):
    name = "godot"
    engine = "Godot"
    license = "MIT"
    caps = ("game.validate", "game.qa")

    def exe(self):
        return find_executable("godot", ["Godot*_console.exe", "godot.exe", "godot4", "godot", "Godot*.exe"])

    def health(self):
        exe = self.exe()
        if not exe:
            return {"ok": False, "error": "non installato"}
        p = _run([exe, "--version"], timeout=30)
        return {"ok": p.returncode == 0, "path": exe, "version": p.stdout.strip()[:60]}

    def execute(self, job):
        exe = self.exe()
        if not exe:
            raise EngineNotInstalled("Godot non installato", hint="Profilo GAME in INSTALLA/AGGIORNA")
        if job.get("capability") == "game.qa":  # percorso automatico delle scene + salvataggio/caricamento
            _run([exe, "--headless", "--path", str(job["project_dir"]), "--import"], timeout=300)  # immagini importate
            p = _run(
                [exe, "--headless", "--path", str(job["project_dir"]), "--script", "res://qa_runner.gd"], timeout=180
            )
            out = p.stdout + p.stderr
            errors = [l for l in out.splitlines() if "ERROR" in l or "SCRIPT ERROR" in l]
            return {
                "ok": p.returncode == 0 and "QA_OK" in out and not errors,
                "returncode": p.returncode,
                "errors": errors[:50],
                "stdout": p.stdout[-2000:],
                "outputs_meta": [{"errors": len(errors)}],
            }
        p = _run([exe, "--headless", "--path", str(job["project_dir"]), "--quit-after", "3"], timeout=120)
        errors = [l for l in (p.stdout + p.stderr).splitlines() if "ERROR" in l or "SCRIPT ERROR" in l]
        return {
            "ok": p.returncode == 0 and not errors,
            "errors": errors[:50],
            "stdout": p.stdout[-2000:],
            "stderr": p.stderr[-2000:],
            "outputs_meta": [{"errors": len(errors)}],
        }


class PiperProvider(Provider):
    """TTS locale Piper (piper1-gpl), eseguito come processo separato."""

    name = "piper"
    engine = "Piper TTS"
    license = "GPL-3.0 (runtime); licenza per voce nel MODEL_CARD"
    caps = ("audio.tts",)

    def python(self):
        entry = components_lock().get("piper") or {}
        return entry.get("python") or sys.executable

    def voices_dir(self) -> Path:
        d = settings.path("models") / "piper"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def voices(self) -> list[dict]:
        out = []
        for f in sorted(self.voices_dir().glob("*.onnx")):
            cfg = f.with_suffix(".onnx.json")
            meta = {}
            if cfg.exists():
                try:
                    meta = json.loads(cfg.read_text(encoding="utf-8"))
                except ValueError:
                    pass
            out.append(
                {
                    "id": f.stem,
                    "path": str(f),
                    "language": (meta.get("language") or {}).get("code"),
                    "speakers": len(meta.get("speaker_id_map") or {}) or 1,
                    "sample_rate": (meta.get("audio") or {}).get("sample_rate"),
                }
            )
        return out

    def available(self) -> bool:
        p = _run([self.python(), "-c", "import piper"], timeout=60)
        return p.returncode == 0

    def health(self):
        try:
            ok = self.available()
        except ProviderError as e:
            return {"ok": False, "error": e.message}
        return {
            "ok": ok,
            "voices": [v["id"] for v in self.voices()],
            **({} if ok else {"error": "pacchetto piper-tts non installato"}),
        }

    def execute(self, job):
        voice = job["voice"]
        model = self.voices_dir() / f"{voice}.onnx"
        if not model.exists():
            raise EngineNotInstalled(f"Voce '{voice}' non installata", hint="Profilo AUDIO in INSTALLA/AGGIORNA")
        out = Path(job["output"])
        cmd = [self.python(), "-m", "piper", "-m", str(model), "-f", str(out)]
        for flag, key in (
            ("--length-scale", "length_scale"),
            ("--noise-scale", "noise_scale"),
            ("--noise-w-scale", "noise_w"),
            ("--sentence-silence", "sentence_silence"),
            ("-s", "speaker"),
        ):
            if job.get(key) is not None:
                cmd += [flag, str(job[key])]
        p = _run(cmd, timeout=job.get("timeout", 1800), input_text=job["text"])
        if p.returncode or not out.exists():
            if "No module named piper" in p.stderr:
                raise EngineNotInstalled("Piper TTS non installato", hint="Profilo AUDIO in INSTALLA/AGGIORNA")
            raise ProviderError("Sintesi vocale non riuscita", details={"stderr": p.stderr[-1000:]})
        return {"output": str(out), "outputs_meta": [{"file": out.name, "bytes": out.stat().st_size}]}


class DemucsProvider(Provider):
    """Separazione stems (voce, batteria, basso, altro) con Demucs nel venv di ComfyUI (torch)."""

    name = "demucs"
    engine = "Demucs"
    license = "MIT"
    caps = ("audio.stems",)

    def python(self):
        entry = components_lock().get("demucs") or components_lock().get("comfyui") or {}
        return entry.get("python")

    def health(self):
        py = self.python()
        if not py or not Path(py).exists():
            return {"ok": False, "error": "non installato"}
        p = _run([py, "-c", "import demucs"], timeout=60)
        return {"ok": p.returncode == 0, **({} if p.returncode == 0 else {"error": "pacchetto demucs assente"})}

    def execute(self, job):
        py = self.python()
        if not py or not Path(py).exists():
            raise EngineNotInstalled("Demucs non installato", hint="Profilo MUSIC in INSTALLA/AGGIORNA")
        outdir = Path(job["output_dir"])
        outdir.mkdir(parents=True, exist_ok=True)
        cmd = [
            py,
            "-m",
            "demucs",
            "-n",
            job.get("model", "htdemucs"),
            "-o",
            str(outdir),
            "--mp3" if job.get("mp3") else "--float32",
        ]
        if job.get("two_stems"):
            cmd += ["--two-stems", job["two_stems"]]
        cmd.append(str(job["input"]))
        env_device = os.environ.get("LACS_DEMUCS_DEVICE")
        if env_device:
            cmd[3:3] = ["-d", env_device]
        torch_home = settings.path("models") / "torch"
        p = _run(cmd, timeout=job.get("timeout", 3600), env={"TORCH_HOME": str(torch_home)})
        if p.returncode:
            raise ProviderError("Separazione stems non riuscita", details={"stderr": p.stderr[-1000:]})
        stems = sorted(str(f) for f in outdir.rglob("*") if f.suffix in (".wav", ".mp3"))
        if not stems:
            raise ProviderError("Demucs non ha prodotto file")
        return {"stems": stems, "outputs_meta": [{"stems": len(stems)}]}

    def validate(self, job):
        problems = super().validate(job)
        if not Path(job.get("input", "")).exists():
            problems.append("File audio di ingresso inesistente")
        return problems


def ensure(provider: Provider, ok_key="ok"):
    h = provider.health()
    if not h.get(ok_key):
        raise InvalidInput(f"{provider.engine} non disponibile: {h.get('error')}")
    return h


class RhubarbProvider(Provider):
    """Rhubarb Lip Sync (MIT): dall'audio del dialogo le forme di bocca di Preston Blair (A-H, X) con i tempi."""

    name = "rhubarb"
    engine = "Rhubarb Lip Sync"
    license = "MIT"
    caps = ("audio.lipsync",)

    def exe(self):
        return find_executable("rhubarb", ["rhubarb.exe", "rhubarb"])

    def health(self):
        exe = self.exe()
        if not exe:
            return {"ok": False, "error": "non installato"}
        p = _run([exe, "--version"], timeout=30)
        return {"ok": p.returncode == 0, "path": exe, "version": (p.stdout or p.stderr).strip()[:60]}

    def execute(self, job):
        exe = self.exe()
        if not exe:
            raise EngineNotInstalled("Rhubarb Lip Sync non installato", hint="Profilo ANIMATION in INSTALLA/AGGIORNA")
        out = Path(job["out"])
        cmd = [exe, "-f", "json", "-o", str(out), "--extendedShapes", "GHX", "--machineReadable"]
        if job.get("recognizer"):
            cmd += ["-r", job["recognizer"]]  # pocketSphinx (inglese) o phonetic (qualsiasi lingua)
        if job.get("dialog_file"):
            cmd += ["-d", str(job["dialog_file"])]
        cmd.append(str(job["audio"]))
        p = _run(cmd, timeout=job.get("timeout", 1800))
        if p.returncode != 0 or not out.exists():
            raise ProviderError("Rhubarb non ha prodotto il risultato: " + (p.stderr or p.stdout)[-400:])
        data = json.loads(out.read_text(encoding="utf-8"))
        cues = [
            {"start": float(c["start"]), "end": float(c["end"]), "value": c["value"]} for c in data.get("mouthCues", [])
        ]
        return {"cues": cues, "outputs_meta": [{"cues": len(cues)}]}
