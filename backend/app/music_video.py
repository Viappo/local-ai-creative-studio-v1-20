"""Video musicale del brano (1.42.0).

Stefano (20 dic) vuole nella parte audio "i video come questo prodotto": il brano diventa un video da pubblicare.
Come nei video musicali e nei lyric video professionali:

- un mondo visivo unico per tutto il brano (stile, palette, protagonista), scritto una volta dall'LLM locale;
- una scena per ogni parte del brano (strofa, ritornello, bridge...): il ritornello torna con le sue immagini;
- due immagini per scena (campo largo e primo piano) disegnate da ComfyUI con il modello del fumetto, ingrandite;
- tagli a tempo di musica (ogni due battute, dal BPM dell'analisi) con movimenti di camera sempre diversi;
- titolo in apertura e testo cantato in karaoke (parola per parola), sottotitoli bruciati nel video;
- senza ComfyUI il video esce lo stesso: visualizzatore audio su sfondo sfumato con lo stesso karaoke.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path

from . import assets, core, providers, settings
from .errors import InvalidInput

W, H, FPS = 1280, 720, 24
MOVES = ("dolly_in", "pan", "dolly_out", "tracking", "tilt", "orbit", "crane", "zoom_in")
MAX_SCENES = 6


# --------------------------------------------------------------------------- tempi
def _bpm(t) -> float:
    try:
        b = float(json.loads(t.get("analysis_json") or "{}").get("bpm") or 0)
    except (TypeError, ValueError):
        b = 0
    return b if 60 <= b <= 200 else 100.0


def cut_points(duration: float, bpm: float, sections: list[dict]) -> list[tuple[float, float, int]]:
    """Inquadrature (inizio, fine, indice di sezione): un taglio ogni due battute, e sempre all'inizio di una sezione."""
    bar = 4 * 60 / bpm
    step = bar * 2
    while step < 3.0:
        step *= 2
    while step > 8.0:
        step /= 2
    secs = sections or [{"start_s": 0.0, "end_s": duration}]
    out = []
    for i, s in enumerate(secs):
        a, b = float(s["start_s"]), min(float(s["end_s"]), duration)
        if i == len(secs) - 1:
            b = duration
        t = a
        while b - t > 0.05:
            e = min(b, t + step)
            if b - e < step * 0.5:
                e = b  # coda corta: si allunga l'ultima inquadratura della sezione
            out.append((round(t, 3), round(e, 3), i))
            t = e
    if out:
        out[0] = (0.0, out[0][1], out[0][2])
    return out


def _lines(text: str) -> list[str]:
    return [x.strip() for x in (text or "").splitlines() if x.strip() and not re.match(r"^\[.*\]$", x.strip())]


def lyric_timing(sections: list[dict], track_lyrics: str, duration: float) -> list[dict]:
    """Righe del testo con inizio e fine: dentro la loro sezione, distribuite in proporzione alla lunghezza.
    Senza testo per sezione si usano le sezioni cantate (non intro/outro/strumentali) in ordine."""
    out = []
    if any(_lines(s.get("lyrics")) for s in sections):
        groups = [(s, _lines(s.get("lyrics"))) for s in sections]
    else:
        lines = _lines(track_lyrics if track_lyrics != "[instrumental]" else "")
        sung = [s for s in sections if s.get("kind") not in ("intro", "outro", "instrumental", "break")] or sections
        if not lines:
            return []
        if not sung:
            sung = [{"start_s": 0, "end_s": duration}]
        per = max(1, -(-len(lines) // len(sung)))
        groups = [(s, lines[i * per:(i + 1) * per]) for i, s in enumerate(sung)]
    for s, lines in groups:
        if not lines:
            continue
        a, b = float(s["start_s"]) + 0.4, float(s["end_s"]) - 0.2
        if b - a < 1:
            continue
        weights = [max(8, len(x)) for x in lines]
        tot = sum(weights)
        t = a
        for line, w in zip(lines, weights):
            d = (b - a) * w / tot
            out.append({"text": line, "start": round(t, 2), "end": round(t + d - 0.05, 2)})
            t += d
    return out


def _ts(t: float) -> str:
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


def _ass_text(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")")


def ass(title: str, artist: str, lines: list[dict], duration: float) -> str:
    """Titolo in apertura e karaoke: le parole si colorano a tempo (\\kf, durata in centesimi di secondo)."""
    head = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1280\nPlayResY: 720\nWrapStyle: 0\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding\n"
        # karaoke: parola gia cantata gialla oro (Primary), ancora da cantare bianca (Secondary); BGR in ASS
        "Style: Lyric,Montserrat SemiBold,46,&H0031C5F7,&H00FFFFFF,&H00101010,&H96000000,0,0,0,0,100,100,1,0,1,3,2,2,"
        "80,80,56,1\n"
        "Style: Title,Montserrat SemiBold,72,&H00FFFFFF,&H00FFFFFF,&H00101010,&H96000000,0,0,0,0,100,100,2,0,1,4,3,5,"
        "80,80,40,1\n"
        "Style: Artist,Montserrat SemiBold,34,&H00E0E0E0,&H00FFFFFF,&H00101010,&H96000000,0,0,0,0,100,100,3,0,1,2,2,5,"
        "80,80,40,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    ev = []
    t_end = min(4.0, max(2.0, duration * 0.2))
    ev.append(f"Dialogue: 1,{_ts(0.3)},{_ts(t_end)},Title,,0,0,0,,{{\\fad(500,600)}}{_ass_text(title.upper())}")
    if artist:
        ev.append(f"Dialogue: 1,{_ts(0.8)},{_ts(t_end)},Artist,,0,0,0,,{{\\fad(500,600)\\pos(640,430)}}"
                  f"{_ass_text(artist)}")
    for ln in lines:
        words = ln["text"].split()
        if not words:
            continue
        cs = max(1, int((ln["end"] - ln["start"] - 0.25) * 100))
        tot = sum(len(w) + 1 for w in words)
        parts = []
        for w in words:
            parts.append(f"{{\\kf{max(5, int(cs * (len(w) + 1) / tot))}}}{_ass_text(w)} ")
        ev.append(f"Dialogue: 0,{_ts(ln['start'] - 0.25)},{_ts(ln['end'] + 0.2)},Lyric,,0,0,0,,"
                  f"{{\\fad(180,180)}}{{\\k25}}{''.join(parts).rstrip()}")
    return head + "\n".join(ev) + "\n"


def _filter_path(p: Path) -> str:
    """Percorso dentro un filtro FFmpeg (subtitles): barre in avanti, ':' e apici protetti (anche su Windows)."""
    s = p.resolve().as_posix().replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return f"'{s}'"


# --------------------------------------------------------------------------- immagini
def visual_plan(pid, t, sections: list[dict]) -> dict:
    """Mondo visivo del brano e una scena per sezione (stessa etichetta = stessa scena, il ritornello torna)."""
    from . import ai

    p = core.require_project(pid)
    labels = []
    for s in sections:
        key = (s.get("kind") or "other") if s.get("kind") in ("chorus", "pre_chorus", "hook") else (s.get("label") or "")
        if key not in labels:
            labels.append(key)
    labels = labels[:MAX_SCENES] or ["brano"]
    schema = {
        "type": "object",
        "properties": {
            "look_en": {"type": "string"},
            "scenes": {"type": "array", "items": {"type": "object", "properties": {"prompt_en": {"type": "string"}},
                                                  "required": ["prompt_en"]}},
        },
        "required": ["look_en", "scenes"],
    }
    lyr = "\n".join(f"[{s.get('label')}] {s.get('lyrics') or ''}".strip() for s in sections)[:3000]
    try:
        d = ai.structured(
            "Sei un regista di video musicali professionista.",
            f"BRANO: {t['title']}\nSTILE MUSICALE: {t['style']}\nIDEA DEL PROGETTO: {p['concept']}\n"
            f"TESTO PER SEZIONI:\n{lyr or t['lyrics']}\n\n"
            f"Scrivi il concept visivo del video. look_en = in inglese, mondo visivo unico per tutto il video: "
            f"ambientazione, palette di colori, luce, epoca e, se serve, un protagonista descritto con precisione "
            f"(viso, capelli, abiti) che resta uguale. scenes = esattamente {len(labels)} scene, una per parte del "
            f"brano in quest'ordine: {', '.join(labels)}. Per ognuna prompt_en = in inglese, un'immagine forte e "
            "cinematografica che racconta quella parte del testo (luogo, azione, emozione), senza testo scritto.",
            schema,
            project_id=pid,
        )
        from . import english

        scenes = english.ensure(pid, [x.get("prompt_en", "") for x in d.get("scenes") or []])
        look = d.get("look_en", "")
    except Exception:  # noqa: BLE001 - senza LLM: scene dal titolo e dallo stile
        scenes, look = [], ""
    while len(scenes) < len(labels):
        scenes.append(f"{t['title']}, {t['style']}, evocative scene {len(scenes) + 1}")
    return {"look": look or f"{t['style']} music video", "labels": labels, "scenes": scenes[: len(labels)]}


def scene_of(sections: list[dict], labels: list[str], i: int) -> int:
    s = sections[i] if i < len(sections) else {}
    key = (s.get("kind") or "other") if s.get("kind") in ("chorus", "pre_chorus", "hook") else (s.get("label") or "")
    return labels.index(key) if key in labels else i % max(1, len(labels))


def _image(pid, tid, scene: int, variant: int, prompt: str) -> str:
    """Immagine 16:9 della scena (riusata se c'e gia: un video interrotto riparte da dove era)."""
    from . import comic_pro, comic_staging, workflow_library

    tag = f"mv:{tid}:{scene}:{variant}"
    old = core.one("SELECT id FROM assets WHERE project_id=? AND metadata_json LIKE ?", (pid, f'%"{tag}"%'))
    if old:
        return old["id"]
    wf = workflow_library.plain_for("comic_panel", pid)
    graph = comic_staging.with_upscale(json.loads(wf["workflow_json"]), 1.5)
    wf = {**wf, "workflow_json": json.dumps(graph)}
    shot = ("wide establishing shot" if variant == 0 else "close-up shot, shallow depth of field")
    r = comic_pro.run_safe(
        pid,
        wf,
        lambda vals: {**comic_pro.size_for(16 / 9, vals), "prompt": f"cinematic music video still, {shot}, {prompt}, "
                      "professional cinematography, dramatic lighting, rich color grading, high detail",
                      "negative_prompt": "text, letters, watermark, logo, subtitles, low quality, blurry, deformed, "
                      "comic panel, speech bubble, split screen"},
        timeout=3600,
        asset_name=f"videoclip_scena{scene + 1}_{variant + 1}",
        extra_meta={"music_video_still": tag},
    )
    return r["assets"][0]["id"]


def _backdrop(pid, tmp: Path, t) -> Path:
    """Sfondo sfumato dai colori del titolo (senza ComfyUI)."""
    from PIL import Image, ImageDraw, ImageFilter

    h = abs(hash(t["title"])) % 360
    import colorsys

    c1 = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(h / 360, 0.7, 0.35))
    c2 = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(((h + 60) % 360) / 360, 0.8, 0.12))
    img = Image.new("RGB", (W // 4, H // 4), c2)
    d = ImageDraw.Draw(img)
    for y in range(H // 4):
        k = y / (H // 4)
        d.line([(0, y), (W // 4, y)], fill=tuple(int(c1[i] * (1 - k) + c2[i] * k) for i in range(3)))
    d.ellipse((W // 16, H // 16, W // 4 - W // 16, H // 4 - H // 16), fill=c1)
    img = img.filter(ImageFilter.GaussianBlur(18)).resize((W, H))
    out = tmp / "fondo.png"
    img.save(out)
    return out


# --------------------------------------------------------------------------- montaggio
def make(pid, tid=None, images: bool | None = None) -> dict:
    """Video musicale del brano (il preferito, o l'ultimo). images=None: immagini se ComfyUI e il modello ci sono."""
    from . import comfy_runtime, motion, music, workflow_library

    if tid is None:
        ts = music.tracks(pid)
        if not ts:
            raise InvalidInput("Prima crea un brano")
        tid = next((x["id"] for x in ts if x.get("favorite")), ts[0]["id"])
    t = music.track(pid, tid)
    src = music._src(pid, t)
    dur = float(music._duration(t))
    if not music.sections(pid, tid):
        try:
            music.analyze(pid, tid)
            t = music.track(pid, tid)
        except Exception:  # noqa: BLE001 - senza analisi: un'unica sezione
            pass
    sections = music.sections(pid, tid)
    cuts = cut_points(dur, _bpm(t), sections)
    lyrics = lyric_timing(sections, t["lyrics"] or "", dur)
    note = None
    if images is None:
        try:
            images = (not workflow_library.missing_models(workflow_library.plain_for("comic_panel", pid))
                      and comfy_runtime.ensure_running())
        except Exception:  # noqa: BLE001
            images = False
        if not images:
            note = "ComfyUI o il modello immagini non disponibili: video con visualizzatore audio"
    ff = providers.ffmpeg()
    p = core.require_project(pid)
    with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
        tmp = Path(tmp)
        if images:
            plan = visual_plan(pid, t, sections)
            pics: dict[tuple[int, int], Path] = {}
            n_shots = len(cuts)
            segs = []
            for k, (a, b, si) in enumerate(cuts):
                core.step(k, n_shots, f"inquadratura {k + 1} di {n_shots}")
                sc = scene_of(sections, plan["labels"], si)
                var = k % 2
                if (sc, var) not in pics:
                    aid = _image(pid, tid, sc, var, f"{plan['look']}, {plan['scenes'][sc]}")
                    pics[(sc, var)] = core.resolve(core.one("SELECT path FROM assets WHERE id=?", (aid,))["path"])
                frames = max(2, int(round((b - a) * FPS)))
                seg = tmp / f"s{k:03d}.mp4"
                ff.ffmpeg(["-y", "-i", str(pics[(sc, var)]), "-vf", motion.kenburns_filter(MOVES[k % len(MOVES)], frames),
                           "-frames:v", str(frames), "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf",
                           "19", "-pix_fmt", "yuv420p", str(seg)], timeout=1800)
                segs.append(seg)
            lst = tmp / "lista.txt"
            lst.write_text("".join(f"file '{s.name}'\n" for s in segs), encoding="utf-8")
            body = tmp / "immagini.mp4"
            ff.ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(body)], timeout=1800)
            video_in = ["-i", str(body)]
            base_vf = "format=yuv420p"
        else:
            bg = _backdrop(pid, tmp, t)
            video_in = ["-loop", "1", "-framerate", str(FPS), "-i", str(bg)]
            # onda del suono sopra lo sfondo, a tempo con la musica
            base_vf = None
        sub = tmp / "testo.ass"
        sub.write_text(ass(t["title"].split(" (v")[0], p["title"] if p["title"] != t["title"] else "", lyrics, dur),
                       encoding="utf-8")
        fonts = tmp / "fonts"
        fonts.mkdir()
        for f in (core.ROOT / "assets" / "fonts").glob("Montserrat*.ttf"):
            shutil.copy(f, fonts / f.name)
        subs = f"subtitles={_filter_path(sub)}:fontsdir={_filter_path(fonts)}"
        out = tmp / "video_musicale.mp4"
        if base_vf:
            fc = f"[0:v]{base_vf},{subs}[v]"
        else:
            fc = (f"[1:a]showwaves=s={W}x{H // 3}:mode=cline:rate={FPS}:colors=white@0.85,format=rgba[w];"
                  f"[0:v][w]overlay=0:{H // 3}:shortest=1,format=yuv420p,{subs}[v]")
        args = ["-y", *video_in, "-i", str(src), "-filter_complex", fc, "-map", "[v]", "-map", "1:a",
                "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac",
                "-b:a", "256k", "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out)]
        try:
            ff.ffmpeg(args, timeout=3600)
        except Exception as e:  # noqa: BLE001 - FFmpeg senza libass o percorso strano: video senza karaoke
            note = ((note + "; ") if note else "") + f"testo karaoke non applicato ({getattr(e, 'message', str(e))[:120]})"
            fc = fc.replace(f",{subs}", "")
            args[args.index("-filter_complex") + 1] = fc
            ff.ffmpeg(args, timeout=3600)
        safe = re.sub(r"[^\w -]", "", t["title"])[:60]
        a = assets.ingest(pid, f"Video musicale - {safe}.mp4", out.read_bytes(),
                          "video/mp4", "generated-local",
                          {"kind": "music_video", "track_id": tid, "shots": len(cuts), "lyric_lines": len(lyrics),
                           "images": bool(images)})
    return {"asset": a, "shots": len(cuts), "lyric_lines": len(lyrics), "images": bool(images),
            **({"note": note} if note else {})}
