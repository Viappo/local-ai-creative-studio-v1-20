"""Analisi del brano (sez. 17): tempo (BPM), tonalita, struttura in sezioni.

Tutto con numpy sul segnale decodificato da FFmpeg:
- BPM: inviluppo degli attacchi (flusso spettrale) e autocorrelazione, con preferenza per 80-160 BPM;
- tonalita: cromagramma medio confrontato con i profili di Krumhansl-Schmuckler (24 tonalita);
- sezioni: matrice di auto-somiglianza di timbro e armonia, novita con kernel a scacchiera, picchi = confini.
Le sezioni stimate si etichettano con i tag del testo ([verse], [chorus]...) e si correggono a mano nella timeline.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from . import audio_analysis

SR = 22050
N_FFT = 2048
HOP = 512
NOTE_NAMES = ["Do", "Do#", "Re", "Mib", "Mi", "Fa", "Fa#", "Sol", "Lab", "La", "Sib", "Si"]
MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

SECTION_KINDS = {
    "intro": "Intro",
    "verse": "Strofa",
    "pre_chorus": "Pre-ritornello",
    "chorus": "Ritornello",
    "bridge": "Bridge",
    "instrumental": "Strumentale",
    "outro": "Outro",
    "other": "Sezione",
}
TAG_MAP = {
    "intro": "intro",
    "verse": "verse",
    "strofa": "verse",
    "pre-chorus": "pre_chorus",
    "prechorus": "pre_chorus",
    "pre chorus": "pre_chorus",
    "chorus": "chorus",
    "ritornello": "chorus",
    "hook": "chorus",
    "bridge": "bridge",
    "ponte": "bridge",
    "instrumental": "instrumental",
    "solo": "instrumental",
    "break": "instrumental",
    "outro": "outro",
    "finale": "outro",
}


def _stft_mag(x: np.ndarray) -> np.ndarray:
    if x.size < N_FFT:
        x = np.pad(x, (0, N_FFT - x.size))
    k = 1 + (x.size - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(k)[:, None]
    frames = x[idx] * np.hanning(N_FFT)[None, :]
    return np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)  # (frame, bin)


def _onset_env(mag: np.ndarray) -> np.ndarray:
    logm = np.log1p(100 * mag)
    flux = np.maximum(0, np.diff(logm, axis=0)).sum(axis=1)
    flux = np.concatenate(([0.0], flux))
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")  # togli la media locale
    return np.maximum(flux, 0)


def tempo(env: np.ndarray) -> tuple[float, float]:
    """(BPM, confidenza 0-1)."""
    fps = SR / HOP
    if env.size < fps * 4 or not env.any():
        return 0.0, 0.0
    e = env - env.mean()
    n = 1 << (2 * e.size - 1).bit_length()
    ac = np.fft.irfft(np.abs(np.fft.rfft(e, n)) ** 2, n)[: e.size]
    ac /= max(ac[0], 1e-12)
    lags = np.arange(ac.size)
    with np.errstate(divide="ignore"):
        bpm = 60 * fps / np.maximum(lags, 1)
    valid = (bpm >= 60) & (bpm <= 200)
    prior = np.exp(-0.5 * (np.log2(np.maximum(bpm, 1) / 120) / 0.9) ** 2)  # preferenza morbida attorno a 120
    score = np.where(valid, ac * prior, -np.inf)
    lag = int(np.argmax(score))
    if lag < 2 or not np.isfinite(score[lag]):
        return 0.0, 0.0
    a, b, c = ac[lag - 1], ac[lag], ac[min(lag + 1, ac.size - 1)]
    den = a - 2 * b + c
    frac = 0.5 * (a - c) / den if abs(den) > 1e-12 else 0.0
    return round(float(60 * fps / (lag + frac)), 1), round(float(max(0.0, min(1.0, b))), 2)


def chroma(mag: np.ndarray) -> np.ndarray:
    freqs = np.fft.rfftfreq(N_FFT, 1 / SR)
    ok = (freqs >= 55) & (freqs <= 4200)
    pc = (np.round(12 * np.log2(freqs[ok] / 261.6256)) % 12).astype(int)
    m = np.log1p(10 * mag[:, ok])
    out = np.zeros((mag.shape[0], 12), dtype=np.float32)
    for p in range(12):
        out[:, p] = m[:, pc == p].sum(axis=1)
    return out


def key(ch: np.ndarray) -> dict:
    prof = ch.mean(axis=0)
    if not prof.any():
        return {"key": None, "confidence": 0.0}
    best, scores = None, []
    for mode, tpl in (("maggiore", MAJOR), ("minore", MINOR)):
        for t in range(12):
            r = float(np.corrcoef(prof, np.roll(tpl, t))[0, 1])
            scores.append(r)
            if best is None or r > best[0]:
                best = (r, t, mode)
    r, t, mode = best
    srt = sorted(scores, reverse=True)
    return {
        "key": f"{NOTE_NAMES[t]} {mode}",
        "tonic": t,
        "mode": mode,
        "confidence": round(max(0.0, srt[0] - srt[1]) * 5, 2),
    }


def boundaries(mag: np.ndarray, ch: np.ndarray, min_len_s=8.0, max_sections=10) -> list[float]:
    """Confini di sezione (secondi) dalla novita della matrice di auto-somiglianza."""
    fps = SR / HOP
    agg = max(1, int(round(fps * 0.5)))  # una colonna ogni ~0,5 s
    k = mag.shape[0] // agg
    if k < 16:
        return []
    bands = np.array_split(np.log1p(10 * mag[: k * agg]), 24, axis=1)
    timbre = np.stack([b.mean(axis=1) for b in bands], axis=1).reshape(k, agg, 24).mean(axis=1)
    harm = ch[: k * agg].reshape(k, agg, 12).mean(axis=1)
    feat = np.concatenate(
        [(timbre - timbre.mean(0)) / (timbre.std(0) + 1e-6), (harm - harm.mean(0)) / (harm.std(0) + 1e-6)], axis=1
    )
    feat /= np.linalg.norm(feat, axis=1, keepdims=True) + 1e-9
    S = feat @ feat.T
    L = 8  # kernel di 2 x 4 s
    g = np.outer(np.hanning(2 * L), np.hanning(2 * L))
    sign = np.ones((2 * L, 2 * L))
    sign[:L, L:] = sign[L:, :L] = -1
    kern = g * sign
    nov = np.zeros(k)
    Sp = np.pad(S, L, mode="edge")
    for i in range(k):
        nov[i] = float((Sp[i : i + 2 * L, i : i + 2 * L] * kern).sum())
    nov = np.maximum(nov, 0)
    nov /= nov.max() or 1
    secs = agg / fps  # secondi per colonna
    min_gap = int(min_len_s / secs)
    peaks = [i for i in range(1, k - 1) if nov[i] >= nov[i - 1] and nov[i] > nov[i + 1] and nov[i] > 0.25]
    peaks.sort(key=lambda i: -nov[i])
    chosen: list[int] = []
    for p in peaks:
        if p * secs < min_len_s / 2 or (k - p) * secs < min_len_s / 2:
            continue
        if all(abs(p - c) >= min_gap for c in chosen):
            chosen.append(p)
        if len(chosen) >= max_sections - 1:
            break
    return sorted(round(c * secs, 2) for c in chosen)


def lyric_tags(lyrics: str) -> list[dict]:
    """[{kind, label, lyrics}] nell'ordine del testo."""
    out = []
    cur = None
    for line in (lyrics or "").splitlines():
        m = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
        if m:
            raw = m.group(1).strip().lower()
            base = re.sub(r"\s*\d+$", "", raw)
            kind = TAG_MAP.get(base, "other")
            if raw == "instrumental" and not out:
                continue
            cur = {"kind": kind, "label": m.group(1).strip().title(), "lyrics": ""}
            out.append(cur)
        elif cur is not None and line.strip():
            cur["lyrics"] += line.strip() + "\n"
    for s in out:
        s["lyrics"] = s["lyrics"].strip()
    return out


def analyze(path: Path, lyrics: str = "") -> dict:
    x = audio_analysis.decode(path, sr=SR, mono=True)[0]
    dur = x.size / SR
    if x.size == 0:
        return {"duration_s": 0.0, "empty": True}
    mag = _stft_mag(x)
    bpm, conf = tempo(_onset_env(mag))
    ch = chroma(mag)
    k = key(ch)
    bnd = boundaries(mag, ch)
    edges = [0.0, *bnd, round(dur, 2)]
    tags = lyric_tags(lyrics)
    sections = []
    for i in range(len(edges) - 1):
        t = tags[i] if i < len(tags) else None
        kind = (
            t["kind"]
            if t
            else (
                "intro" if i == 0 and len(edges) > 3 else "outro" if i == len(edges) - 2 and len(edges) > 3 else "other"
            )
        )
        sections.append(
            {
                "ordinal": i + 1,
                "kind": kind,
                "label": (t["label"] if t else f"{SECTION_KINDS[kind]} {i + 1}"),
                "start_s": edges[i],
                "end_s": edges[i + 1],
                "lyrics": t["lyrics"] if t else "",
                "estimated": True,
            }
        )
    return {
        "duration_s": round(dur, 2),
        "bpm": bpm,
        "bpm_confidence": conf,
        **k,
        "boundaries_s": bnd,
        "sections": sections,
        "lyric_sections": len(tags),
    }
