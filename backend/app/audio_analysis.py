"""Analisi audio e QC (sez. 16, 22): loudness, true peak, clipping, silenzi, rumore di fondo, DC offset;
impronta della voce (intonazione, velocita, timbro) per il casting e la coerenza tra take.

Il segnale e decodificato con FFmpeg (PCM float) e analizzato con numpy; loudness integrata e true peak
vengono da FFmpeg (filtro loudnorm, EBU R128 / ITU-R BS.1770).
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

import numpy as np

from . import providers
from .errors import InvalidInput

# Preset di consegna: loudness integrata (LUFS) con tolleranza, true peak massimo (dBTP), rumore di fondo massimo.
PRESETS = {
    "podcast": {"label": "Podcast / web (-16 LUFS)", "lufs": -16.0, "tol": 1.0, "tp": -1.0, "noise_floor": -55.0},
    "audiobook": {
        "label": "Audiolibro ACX/Audible (RMS -20, picco -3 dB)",
        "lufs": -20.0,
        "tol": 2.0,
        "tp": -3.0,
        "noise_floor": -60.0,
        "rms_range": (-23.0, -18.0),
        "head_s": (0.5, 1.0),
        "tail_s": (1.0, 5.0),
    },
    "broadcast": {
        "label": "Broadcast EBU R128 (-23 LUFS)",
        "lufs": -23.0,
        "tol": 0.5,
        "tp": -1.0,
        "noise_floor": -60.0,
    },
    "streaming": {
        "label": "Streaming musicale (-14 LUFS)",
        "lufs": -14.0,
        "tol": 1.0,
        "tp": -1.0,
        "noise_floor": -50.0,
    },
    "film": {"label": "Film / video, dialoghi (-24 LKFS)", "lufs": -24.0, "tol": 2.0, "tp": -2.0, "noise_floor": -60.0},
    "raw": {
        "label": "Materiale di lavoro (solo controlli tecnici)",
        "lufs": None,
        "tol": None,
        "tp": -0.1,
        "noise_floor": None,
    },
}

SR = 48000


def decode(path: Path, sr: int = SR, mono: bool = False) -> np.ndarray:
    """Restituisce un array (canali, campioni) float32 in [-1, 1]."""
    ff = providers.ffmpeg()
    exe = ff.exe()
    if not exe:
        from .errors import EngineNotInstalled

        raise EngineNotInstalled("FFmpeg non installato", hint="INSTALLA/AGGIORNA con il profilo CORE")
    ch = 1 if mono else 2
    p = subprocess.run(
        [
            exe,
            "-v",
            "error",
            "-i",
            str(path),
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            str(ch),
            "-ar",
            str(sr),
            "-",
        ],
        capture_output=True,
        timeout=1800,
    )
    if p.returncode != 0:
        raise InvalidInput("File audio non leggibile", details={"ffmpeg": p.stderr.decode(errors="replace")[-400:]})
    x = np.frombuffer(p.stdout, dtype="<f4")
    if x.size == 0:
        return np.zeros((ch, 0), dtype=np.float32)
    return x[: x.size - x.size % ch].reshape(-1, ch).T.copy()


def _db(v: float) -> float:
    return round(20 * math.log10(max(float(v), 1e-10)), 2)


def frame_rms(mono: np.ndarray, sr: int, win_s=0.05) -> np.ndarray:
    n = max(1, int(sr * win_s))
    k = mono.size // n
    if k == 0:
        return np.array([float(np.sqrt(np.mean(mono**2))) if mono.size else 0.0])
    f = mono[: k * n].reshape(k, n)
    return np.sqrt(np.mean(f**2, axis=1))


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """Intervalli [inizio, fine) dei True consecutivi."""
    if mask.size == 0:
        return []
    d = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    return list(zip(starts.tolist(), ends.tolist()))


def technical(x: np.ndarray, sr: int = SR, silence_db=-50.0, min_silence_s=2.0) -> dict:
    """Misure tecniche dal segnale decodificato."""
    if x.size == 0:
        return {"duration_s": 0.0, "empty": True}
    mono = x.mean(axis=0)
    peak = float(np.max(np.abs(x)))
    clip_mask = np.abs(x).max(axis=0) >= 0.9999
    clipped_runs = [r for r in _runs(clip_mask) if r[1] - r[0] >= 3]
    rms = frame_rms(mono, sr)
    rms_db = 20 * np.log10(np.maximum(rms, 1e-6))  # pavimento a -120 dBFS (silenzio digitale)
    active = rms_db > silence_db
    win = 0.05
    if active.any():
        head = int(np.argmax(active)) * win
        tail = int(np.argmax(active[::-1])) * win  # frame silenziosi dopo l'ultimo attivo
    else:
        head = tail = rms.size * win
    internal = []
    if active.any():
        first, last = int(np.argmax(active)), rms.size - 1 - int(np.argmax(active[::-1]))
        for s, e in _runs(~active[first : last + 1]):
            if (e - s) * win >= min_silence_s:
                internal.append([round((first + s) * win, 2), round((e - s) * win, 2)])
    voiced = rms_db[active] if active.any() else rms_db
    return {
        "duration_s": round(mono.size / sr, 3),
        "channels": int(x.shape[0]),
        "peak_dbfs": _db(peak),
        "rms_dbfs": _db(float(np.sqrt(np.mean(mono**2)))),
        "active_rms_dbfs": (
            round(float(20 * np.log10(np.sqrt(np.mean(10 ** (voiced / 10))) + 1e-12)), 2) if voiced.size else None
        ),
        # rumore di fondo = livello delle pause; senza pause (segnale continuo) non e misurabile
        "noise_floor_dbfs": (
            round(float(np.percentile(rms_db, 5)), 2)
            if float(np.percentile(rms_db, 95) - np.percentile(rms_db, 5)) >= 10
            else None
        ),
        "dc_offset": round(float(mono.mean()), 5),
        "clipped_runs": len(clipped_runs),
        "clipped_at_s": [round(a / sr, 3) for a, _ in clipped_runs[:10]],
        "head_silence_s": round(float(head), 2),
        "tail_silence_s": round(float(tail), 2),
        "internal_silences": internal[:20],
        "empty": peak < 1e-4,
    }


def analyze(path: Path, loudness: bool = True) -> dict:
    x = decode(path)
    out = technical(x)
    if loudness and not out.get("empty"):
        try:
            ln = providers.ffmpeg().loudness(path)
            out.update(
                {
                    "integrated_lufs": ln.get("integrated_lufs"),
                    "true_peak_dbtp": ln.get("true_peak_dbtp"),
                    "lra": ln.get("lra"),
                }
            )
        except Exception as e:  # noqa: BLE001 - la loudness resta assente, il resto del QC vale
            out["loudness_error"] = getattr(e, "message", str(e))
    return out


def check(a: dict, preset: str = "podcast") -> dict:
    """Confronta le misure con un preset di consegna. status: passed | warning | failed."""
    if preset not in PRESETS:
        raise InvalidInput("Preset sconosciuto: " + ", ".join(PRESETS))
    p = PRESETS[preset]
    problems, warnings = [], []
    if a.get("empty"):
        problems.append("Audio vuoto o muto")
    if a.get("clipped_runs"):
        problems.append(f"Clipping digitale in {a['clipped_runs']} punti (primo a {a['clipped_at_s'][0]} s)")
    tp = a.get("true_peak_dbtp")
    if tp is not None and tp > p["tp"]:
        problems.append(f"True peak {tp} dBTP oltre il massimo di {p['tp']} dBTP")
    lufs = a.get("integrated_lufs")
    if p["lufs"] is not None and lufs is not None and abs(lufs - p["lufs"]) > p["tol"]:
        (problems if abs(lufs - p["lufs"]) > 2 * p["tol"] else warnings).append(
            f"Loudness {lufs} LUFS, obiettivo {p['lufs']} ± {p['tol']}"
        )
    if (
        p.get("noise_floor") is not None
        and a.get("noise_floor_dbfs") is not None
        and a["noise_floor_dbfs"] > p["noise_floor"]
    ):
        warnings.append(f"Rumore di fondo {a['noise_floor_dbfs']} dBFS (massimo {p['noise_floor']})")
    if p.get("rms_range") and a.get("rms_dbfs") is not None:
        lo, hi = p["rms_range"]
        if not lo <= a["rms_dbfs"] <= hi:
            problems.append(f"RMS {a['rms_dbfs']} dBFS fuori dall'intervallo {lo}/{hi} dBFS")
    if p.get("head_s"):
        lo, hi = p["head_s"]
        if not lo <= a.get("head_silence_s", 0) <= hi:
            warnings.append(f"Silenzio iniziale {a.get('head_silence_s')} s (richiesto {lo}-{hi} s)")
        lo, hi = p["tail_s"]
        if not lo <= a.get("tail_silence_s", 0) <= hi:
            warnings.append(f"Silenzio finale {a.get('tail_silence_s')} s (richiesto {lo}-{hi} s)")
    if a.get("internal_silences"):
        warnings.append(f"{len(a['internal_silences'])} silenzi interni di almeno 2 s")
    if abs(a.get("dc_offset", 0)) > 0.01:
        warnings.append(f"DC offset {a['dc_offset']}")
    status = "failed" if problems else "warning" if warnings else "passed"
    return {"status": status, "preset": preset, "problems": problems, "warnings": warnings}


# --------------------------------------------------------------------------- impronta della voce
def _f0_track(mono16: np.ndarray, sr=16000, fmin=60.0, fmax=420.0, win=0.04, hop=0.02):
    n, h = int(sr * win), int(sr * hop)
    if mono16.size < n:
        return np.array([])
    k = 1 + (mono16.size - n) // h
    idx = np.arange(n)[None, :] + h * np.arange(k)[:, None]
    fr = mono16[idx] * np.hanning(n)[None, :]
    energy = np.sqrt(np.mean(fr**2, axis=1))
    # >= e non >: in un suono stazionario (vocale tenuta, tono puro) tutti i frame hanno la stessa energia
    keep = energy >= max(1e-4, np.percentile(energy, 30))
    fr = fr[keep]
    if fr.size == 0:
        return np.array([])
    nfft = 1 << (2 * n - 1).bit_length()
    spec = np.fft.rfft(fr, nfft, axis=1)
    acf = np.fft.irfft(np.abs(spec) ** 2, nfft, axis=1)[:, :n]
    acf /= np.maximum(acf[:, :1], 1e-12)
    lo, hi = int(sr / fmax), int(sr / fmin)
    seg = acf[:, lo:hi]
    lag = np.argmax(seg, axis=1)
    strength = seg[np.arange(seg.shape[0]), lag]
    lag = lag + lo
    voiced = strength > 0.45
    if not voiced.any():
        return np.array([])
    # interpolazione parabolica del picco
    l = lag[voiced]
    rows = np.flatnonzero(voiced)
    y0, y1, y2 = acf[rows, l - 1], acf[rows, l], acf[rows, np.minimum(l + 1, n - 1)]
    den = y0 - 2 * y1 + y2
    shift = np.where(np.abs(den) > 1e-9, 0.5 * (y0 - y2) / den, 0.0)
    return sr / (l + shift)


def voice_features(path: Path, text: str | None = None) -> dict:
    """Intonazione (F0 mediana e variabilita), velocita (parole/s sul parlato attivo), timbro (centroide), livello."""
    x = decode(path, sr=16000, mono=True)[0]
    if x.size == 0:
        return {"empty": True}
    f0 = _f0_track(x)
    rms = frame_rms(x, 16000)
    rms_db = 20 * np.log10(np.maximum(rms, 1e-10))
    active_s = float(np.sum(rms_db > max(-50.0, float(np.percentile(rms_db, 95)) - 30)) * 0.05)
    spec = np.abs(np.fft.rfft(x[: min(x.size, 16000 * 60)]))
    freqs = np.fft.rfftfreq(min(x.size, 16000 * 60), 1 / 16000)
    centroid = float(np.sum(freqs * spec) / max(np.sum(spec), 1e-12))
    out = {
        "f0_median_hz": round(float(np.median(f0)), 1) if f0.size else None,
        "f0_iqr_semitones": (
            round(float(12 * np.log2(np.percentile(f0, 75) / np.percentile(f0, 25))), 2) if f0.size > 4 else None
        ),
        "voiced_frames": int(f0.size),
        "active_s": round(active_s, 2),
        "centroid_hz": round(centroid, 1),
        "level_dbfs": _db(float(np.sqrt(np.mean(x**2)))),
    }
    if text:
        import re

        words = len(re.findall(r"\w+", text, re.UNICODE))
        out["words"] = words
        out["words_per_s"] = round(words / active_s, 2) if active_s > 0.3 else None
    return out


def profile_from(features: list[dict]) -> dict:
    """Profilo di riferimento della voce: mediane delle take approvate."""
    keys = ("f0_median_hz", "f0_iqr_semitones", "words_per_s", "centroid_hz", "level_dbfs")
    prof = {}
    for k in keys:
        vals = [f[k] for f in features if f.get(k) is not None]
        if vals:
            prof[k] = round(float(np.median(vals)), 2)
    prof["takes"] = len(features)
    return prof


TOLERANCES = {"f0_semitones": 2.0, "rate_pct": 18.0, "centroid_pct": 25.0, "level_db": 4.0}


def consistency(profile: dict, f: dict) -> dict:
    """Scostamento di una take dal profilo della voce. Nessun profilo = nessun giudizio."""
    if not profile or not profile.get("takes"):
        return {"status": "skipped", "reason": "profilo della voce non ancora definito (approva almeno una take)"}
    issues, d = [], {}
    if profile.get("f0_median_hz") and f.get("f0_median_hz"):
        st = 12 * math.log2(f["f0_median_hz"] / profile["f0_median_hz"])
        d["f0_semitones"] = round(st, 2)
        if abs(st) > TOLERANCES["f0_semitones"]:
            issues.append(f"Intonazione {'piu acuta' if st > 0 else 'piu grave'} di {abs(st):.1f} semitoni")
    if profile.get("words_per_s") and f.get("words_per_s"):
        pct = 100 * (f["words_per_s"] / profile["words_per_s"] - 1)
        d["rate_pct"] = round(pct, 1)
        if abs(pct) > TOLERANCES["rate_pct"]:
            issues.append(f"Velocita {'superiore' if pct > 0 else 'inferiore'} del {abs(pct):.0f}%")
    if profile.get("centroid_hz") and f.get("centroid_hz"):
        pct = 100 * (f["centroid_hz"] / profile["centroid_hz"] - 1)
        d["centroid_pct"] = round(pct, 1)
        if abs(pct) > TOLERANCES["centroid_pct"]:
            issues.append(f"Timbro {'piu brillante' if pct > 0 else 'piu cupo'} ({pct:+.0f}%)")
    if profile.get("level_dbfs") is not None and f.get("level_dbfs") is not None:
        db = f["level_dbfs"] - profile["level_dbfs"]
        d["level_db"] = round(db, 2)
        if abs(db) > TOLERANCES["level_db"]:
            issues.append(f"Livello {db:+.1f} dB rispetto alle altre take")
    return {"status": "warning" if issues else "passed", "deviations": d, "issues": issues}


def peaks(path: Path, buckets: int = 600) -> list[float]:
    """Forma d'onda ridotta (picchi 0..1) per l'interfaccia."""
    x = decode(path, sr=8000, mono=True)[0]
    if x.size == 0:
        return []
    n = max(1, x.size // buckets)
    k = x.size // n
    return np.round(np.abs(x[: k * n]).reshape(k, n).max(axis=1), 3).tolist()
