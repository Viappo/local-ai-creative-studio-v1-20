"""Fixture comuni. Ogni test usa una cartella dati temporanea (LACS_HOME): i dati reali non vengono mai toccati.

I motori AI (Ollama, ComfyUI, Piper, Demucs) sono sostituiti da simulatori SOLO nei test, per verificare
la logica dell'app senza GPU. FFmpeg, quando presente, e usato davvero (test marcati 'engine').
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_boot = tempfile.mkdtemp(prefix="lacs_boot_")
os.environ["LACS_HOME"] = _boot  # prima dell'import dell'app

from backend.app import core, providers, settings, workflow_library  # noqa: E402

FFMPEG = shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="FFmpeg non installato")


@pytest.fixture(autouse=True)
def lacs_home(tmp_path, monkeypatch):
    monkeypatch.setenv("LACS_HOME", str(tmp_path / "home"))
    for env in ("OLLAMA_URL", "COMFYUI_URL", "OLLAMA_MODEL", "OLLAMA_EMBED_MODEL"):
        monkeypatch.delenv(env, raising=False)
    # i test non devono mai parlare con un Ollama/ComfyUI vero gia avviato sul PC (autotest di INSTALLA):
    # porte locali chiuse, connessione rifiutata subito (con un Ollama vero alcuni test fallivano o restavano appesi).
    if not os.environ.get("LACS_TEST_REAL_ENGINES"):
        monkeypatch.setenv("OLLAMA_URL", "http://127.0.0.1:9")
        monkeypatch.setenv("COMFYUI_URL", "http://127.0.0.1:9")
    # 1.45: i lavori scaricano da soli i modelli che mancano; nei test mai download veri
    from backend.app import model_manager

    monkeypatch.setattr(model_manager, "ensure", lambda cids, timeout_s=3600: [f"{c}: test" for c in cids])
    settings.reset_cache()
    core.migrate()
    workflow_library.sync_library()
    yield tmp_path / "home"
    settings.reset_cache()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from backend.app.main import app

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def project():
    def make(
        kind="book",
        title="Il faro",
        concept="Una guardiana del faro trova una lettera",
        style="noir",
        target_length="10 pagine",
    ):
        return core.create_project(
            {"kind": kind, "title": title, "concept": concept, "style": style, "target_length": target_length}
        )

    return make


# ----------------------------------------------------------------------------- simulatore Ollama
class FakeLLM:
    def __init__(self):
        self.calls = []
        self.n = 0

    def execute(self, job):
        self.calls.append(job)
        self.n += 1
        cap = job["capability"]
        if cap == "text.embed":
            return {
                "embeddings": [[1.0, 0.0] if "chiave" in t.lower() else [0.0, 1.0] for t in job["texts"]],
                "model": "fake",
            }
        user = job["messages"][-1]["content"]
        if cap == "text.generate":
            if "TESTO DA REVISIONARE:" in user:
                src = user.split("TESTO DA REVISIONARE:\n", 1)[1]
                return {"text": src.replace("pò", "po'").replace("tremava", "vibrava", 1), "model": "fake"}
            body = "\n\n".join(
                f"Paragrafo {self.n}.{i}: Ada sale le scale del faro e osserva il mare in tempesta, ricordando la lettera "
                f"che il padre le aveva lasciato. La luce tremava lenta e lei conta {i + 2} lampi come faceva da bambina."
                for i in range(12)
            )
            return {"text": body, "model": "fake"}
        props = job["schema"].get("properties", {})
        if ("parts" in props or "part_titles" in props or list(props) == ["chapters"]) and (
            "characters" in props or "chapters" in props
        ):
            m = re.search(r"esattamente (\d+) capitoli", user)
            k = int(m.group(1)) if m else 6
            m0 = re.search(r"dal capitolo (\d+)", user)
            off = int(m0.group(1)) - 1 if m0 else 0
            if "part_titles" in props:  # 1.44: progetto a pezzi, prima la bibbia del romanzo
                m = re.search(r"la scaletta dei (\d+) capitoli", user)
                k = int(m.group(1)) if m else 6
            chs = [
                {
                    "title": f"La notte {i + 1}",
                    "pov": "Ada" if i % 2 == 0 else "Bruno",
                    "goal": f"obiettivo {i}",
                    "conflict": "tempesta",
                    "outcome": "scoperta",
                    "time_label": f"Giorno {i + 1}",
                    "location": "Faro di Capo Nero",
                    "clue": "una macchia d'inchiostro sul registro",
                    "beats": [f"beat {i}.1", f"beat {i}.2", f"beat {i}.3"],
                    "subplots": ["La lettera"] if i < 3 else [],
                    "arc_moments": [{"character": "Ada", "change": f"cresce {i}"}],
                }
                for i in range(off, off + k)
            ]
            data = {
                "logline": "Una guardiana del faro scopre un segreto.",
                "premise": "Premessa",
                "characters": [
                    {
                        "name": "Ada",
                        "role": "protagonista",
                        "description": "guardiana",
                        "motivation": "verita",
                        "start_state": "sola",
                        "end_state": "riconciliata",
                        "arc": "dalla chiusura all'apertura",
                        "voice": "frasi corte, ironica, dice spesso 'vediamo'",
                        "secret": "ha bruciato la prima lettera",
                    },
                    {
                        "name": "Bruno",
                        "role": "antagonista",
                        "description": "pescatore",
                        "motivation": "colpa",
                        "start_state": "reticente",
                        "end_state": "confessa",
                        "arc": "redenzione",
                    },
                ],
                "locations": [{"name": "Faro di Capo Nero", "description": "odore di nafta, la lanterna che ronza"}],
                "subplots": [
                    {"name": "La lettera", "description": "Chi l'ha scritta?", "resolution_chapter": 3},
                    {"name": "Il debito", "description": "Bruno nasconde un debito", "resolution_chapter": 99},
                ],
                "parts": [
                    {"title": "Parte prima", "chapters": chs[: k // 2]},
                    {"title": "Parte seconda", "chapters": chs[k // 2 :]},
                ],
            }
            if "part_titles" in props:
                data = {**{x: data[x] for x in ("logline", "premise", "characters", "subplots", "locations")},
                        "central_question": "Chi ha scritto la lettera?", "part_titles": ["Parte prima", "Parte seconda"],
                        "plot_by_act": ["inizio", "colpo di scena", "crisi", "finale"]}
            elif list(props) == ["chapters"]:
                data = {"chapters": chs}
        elif "facts" in props:
            data = {
                "summary": f"Riassunto del capitolo {self.n}.",
                "facts": [{"category": "luogo", "key": "faro", "value": "sull'isola di Capo Nero"}],
            }
        elif "issues" in props and "assessment" in props:
            data = {
                "assessment": "Struttura solida, ritmo lento al centro.",
                "strengths": ["atmosfera"],
                "issues": [
                    {
                        "chapter": 2,
                        "area": "ritmo",
                        "problem": "capitolo statico",
                        "suggestion": "aggiungi un ostacolo",
                        "priority": "media",
                    }
                ],
            }
        elif "issues" in props:
            data = {
                "issues": [
                    {
                        "type": "luogo",
                        "severity": "alta",
                        "quote": "Capo Bianco",
                        "explanation": "Il faro e su Capo Nero",
                        "suggestion": "Sostituire con Capo Nero",
                    }
                ]
            }
        elif "deliverables" in props:
            data = {
                "summary": "Piano",
                "deliverables": [{"name": "Manoscritto", "queue": "text-high", "type": "write"}],
            }
        elif "operations" in props:
            data = {"summary": "Taglio", "operations": []}
        elif "panels" in props:
            m = re.search(r"esattamente (\d+) vignette", user)
            k = int(m.group(1)) if m else 4
            data = {
                "panels": [
                    {
                        "visual_prompt_en": f"medium shot, woman at lighthouse, panel {i}",
                        "staging": [{"name": "Bruno", "position": "left", "action_en": "listening"},
                                    {"name": "Ada", "position": "right", "action_en": "calling out"}] if i % 2 else [],
                        "caption": f"Didascalia {i}",
                        "dialogue": [{"speaker": "Ada", "text": "Chi e la?"}],
                    }
                    for i in range(k)
                ]
            }
        elif "look_en" in props:  # concept del video musicale
            m = re.search(r"esattamente (\d+) scene", user)
            data = {"look_en": "neon city at night, teal and magenta palette, young woman with short red hair",
                    "scenes": [{"prompt_en": f"scene {i} in the rain"} for i in range(int(m.group(1)) if m else 3)]}
        elif "revised" in props:
            draft = json.loads(user.split("vignetta):\n", 1)[1].split("\n\n", 1)[0])
            data = {"revised": [{"caption": (d["caption"] + " (rivista)") if d["caption"] else "",
                                 "dialogue": [{**x, "text": x["text"] + "!"} for x in d["dialogue"]]} for d in draft]}
        elif "illustrations" in props:  # scene da illustrare per capitolo
            nums = [int(n) for n in re.findall(r"^(\d+)\. ", user, re.M)]
            data = {"illustrations": [{"chapter": n, "prompt_en": f"a child explores a lighthouse, scene {n}"} for n in nums]}
        elif "shots" in props and "narration_it" in json.dumps(job["schema"]):  # inquadrature con narrazione
            data = {
                "shots": [
                    {
                        "prompt_en": "slow dolly shot of a lighthouse at night",
                        "narration_it": "Quella notte il faro si accese da solo, e Ada capi che qualcuno la stava chiamando.",
                        "movement": "dolly_in",
                        "shot_size": "WS",
                    }
                ]
            }
        elif "shots" in props and "shot_size" in json.dumps(job["schema"]):  # decoupage tecnico dalla sceneggiatura
            data = {
                "shots": [
                    {
                        "description": "Il faro nella tempesta",
                        "prompt_en": "a lighthouse on a cliff in a storm at night",
                        "shot_size": "EWS",
                        "angle": "low",
                        "movement": "dolly_in",
                        "lens": "24mm",
                        "duration_s": 4,
                        "transition": "fadeblack",
                    },
                    {
                        "description": "Ada sale le scale",
                        "prompt_en": "Ada climbs a spiral staircase with a torch",
                        "shot_size": "MCU",
                        "angle": "eye",
                        "movement": "handheld",
                        "lens": "50mm",
                        "duration_s": 3,
                        "dialogue": "Chi ha acceso la lanterna?",
                        "transition": "cut",
                    },
                ]
            }
        elif "shots" in props:
            data = {"shots": [{"prompt_en": "slow dolly shot of a lighthouse at night"}]}
        elif "int_ext" in props:  # sceneggiatura dalla scena narrativa
            data = {
                "int_ext": "INT.",
                "location": "Faro",
                "time_of_day": "NOTTE",
                "synopsis": "Ada scopre la lanterna accesa",
                "elements": [
                    {"type": "action", "text": "Il vento sbatte contro i vetri. ADA sale la scala."},
                    {"type": "character", "text": "Ada"},
                    {"type": "parenthetical", "text": "sottovoce"},
                    {"type": "dialogue", "text": "Chi ha acceso la lanterna?"},
                    {"type": "transition", "text": "stacco su:"},
                ],
            }
        elif "core_loop" in props:  # GDD del Game Studio
            data = {
                "title": "La luce del faro",
                "genre": "avventura",
                "pitch": "Ada esplora il faro. Ogni stanza nasconde un ricordo.",
                "pillars": ["esplorazione", "dialoghi", "enigmi"],
                "core_loop": "esplora, parla, raccogli, risolvi",
                "controls": "tastiera",
                "art_style": "pixel art",
                "audience": "12+",
                "win_condition": "accendere la lanterna",
                "lose_condition": "nessuna",
                "scope": "3 livelli, 30 minuti",
            }
        elif "quests" in props and "items" in props:  # contenuti di gioco dalla storia
            data = {
                "items": [
                    {"name": "Chiave del faro", "description": "arrugginita", "type": "key"},
                    {"name": "Olio", "description": "per la lanterna", "type": "quest"},
                ],
                "enemies": [{"name": "Granchio", "hp": 2, "damage": 1, "behaviour": "patrol"}],
                "quests": [
                    {
                        "name": "La lanterna",
                        "description": "Riaccendi la luce",
                        "giver": "Ada",
                        "objectives": [
                            {"type": "talk", "target": "Ada", "count": 1, "text": "Parla con Ada"},
                            {"type": "collect", "target": "Olio", "count": 1, "text": "Trova l'olio"},
                            {"type": "talk", "target": "Fantasma", "count": 1, "text": "inesistente"},
                        ],
                        "reward": "Chiave del faro",
                    }
                ],
            }
        elif "nodes" in props and "start" in props:  # albero di dialogo
            data = {
                "start": "n1",
                "nodes": [
                    {
                        "id": "n1",
                        "speaker": "Ada",
                        "text": "Chi sei?",
                        "choices": [
                            {"text": "Un amico", "target": "n2"},
                            {"text": "Nessuno", "target": "n3"},
                            {"text": "Rotto", "target": "n99"},
                        ],
                    },
                    {"id": "n2", "speaker": "Ada", "text": "Allora aiutami.", "next": "n4"},
                    {"id": "n3", "speaker": "Ada", "text": "Vattene."},
                    {"id": "n4", "speaker": "Ada", "text": "Grazie.", "next": "n77"},
                ],
            }
        elif "cast" in props:  # personaggi del fumetto creati dalla sola idea
            data = {"cast": [
                {"name": "Enialys", "role": "protagonista", "description": "giovane mezzo drow e mezzo elfo",
                 "look_en": "Enialys, young man, half drow half high elf, ash-grey skin, long silver-white hair, violet eyes, slim, green hooded cloak"},
                {"name": "Morvak", "role": "antagonista", "description": "l'ombra del villaggio",
                 "look_en": "Morvak, tall gaunt man, pale grey skin, bald, red eyes, black tattered robe"},
            ]}
        elif "looks" in props:  # aspetto fisso dei personaggi del fumetto
            names = re.findall(r"^- ([^(]+) \(", user, re.M)
            data = {"looks": [{"name": n.strip(), "look_en": f"{n.strip()}, young woman, fair skin, short red hair, "
                               "green eyes, slim, blue wool coat with brass buttons, silver lighthouse pendant"}
                              for n in names]}
        elif "lyrics" in props:
            data = {"lyrics": "[verse]\nMare di notte\n[chorus]\nLuce lontana"}
        elif "picks" in props:  # casting: i primi due candidati
            data = {
                "picks": [
                    {"candidate": 0, "reason": "timbro caldo e maturo", "speed": 0.9},
                    {"candidate": 1, "reason": "piu espressiva", "exaggeration": 0.7},
                ]
            }
        elif "cues" in props:  # cue sheet: un'ambienza e un effetto ancorato a una frase del testo
            data = {
                "cues": [
                    {
                        "category": "ambience",
                        "description": "Mare in tempesta",
                        "prompt_en": "stormy sea waves crashing, wind",
                        "anchor_text": "",
                        "duration": 20,
                    },
                    {
                        "category": "foley",
                        "description": "Passi sulle scale di ferro",
                        "prompt_en": "footsteps on iron stairs",
                        "anchor_text": "sale le scale del faro",
                        "duration": 3,
                    },
                ]
            }
        elif "matches" in props:  # QA visivo (modello vision): il prompt indica se simulare un'incoerenza
            ok = "Ada" in user and "images" in job["messages"][-1] and "capelli blu" not in user
            data = {
                "matches": ok,
                "score": 0.9 if ok else 0.3,
                "differences": [] if ok else ["capelli di colore diverso"],
            }
        elif "cast" in props:  # personaggi principali di film, animazione e audio
            data = {
                "cast": [
                    {"name": "Ada", "role": "protagonista", "description": "giovane guardiana del faro, capelli neri",
                     "motivation": "scoprire la verita", "look_en": "young woman, long black hair, blue coat"},
                    {"name": "Bruno", "role": "mentore", "description": "vecchio pescatore", "motivation": "proteggerla",
                     "look_en": "old fisherman, grey beard"},
                ]
            }
        elif "clarification" in props:  # regia unica: piano sugli studi a partire dai riferimenti del contesto
            req = user.split("RICHIESTA DELLA REGIA:\n", 1)[1].lower()
            ctx = user.split("CONTESTO DEL PROGETTO:\n", 1)[1].split("RICHIESTA DELLA REGIA:", 1)[0]

            def ref(pattern):
                m = re.search(r"^\s+([A-Z]\d+(?:\.\d+)?) .*" + pattern, ctx, re.M | re.I)
                return m.group(1) if m else ""

            acts = []
            if "allunga" in req:
                acts.append(
                    {"tool": "film_scene_extend", "target": ref("faro"), "instructions": "allunga", "seconds": 4}
                )
            if "musica" in req:
                acts.append(
                    {
                        "tool": "music_restyle",
                        "target": ref(r"\[nel montaggio\]") or ref(r"stile:"),
                        "instructions": "piu triste",
                        "text": "sad, melancholic, slow piano",
                    }
                )
            if "capitolo" in req:
                acts.append({"tool": "book_revise_chapter", "target": ref("capitolo") or "C1", "instructions": req})
            if "descrizione" in req:
                acts.append(
                    {"tool": "character_update", "target": "Ada", "instructions": req, "text": "Ada, capelli rossi"}
                )
            if "vignetta" in req:
                acts.append(
                    {"tool": "comic_panel_edit", "target": "F1.1", "instructions": "notte", "caption": "Era notte."}
                )
            if "inventa" in req:
                acts.append({"tool": "film_shot_edit", "target": "I99", "instructions": "x"})
                acts.append({"tool": "delete_everything", "target": "", "instructions": "x"})
            data = {
                "summary": "Allungo la scena e cambio la musica" if acts else "",
                "actions": acts,
                "clarification": "" if acts else "Quale scena intendi?",
            }
        elif "answer" in props:
            data = {
                "answer": "Ho controllato il canone.",
                "actions": [{"tool": "review_note", "args": {"note": "Verifica timeline"}, "reason": "continuita"}],
            }
        elif "text" in props and "summary" in props:
            paras = "\n\n".join(
                f"Paragrafo {self.n}.{i}: Ada sale le scale del faro e osserva il mare in tempesta, ricordando la lettera."
                for i in range(4)
            )
            data = {"title": f"Capitolo {self.n}", "text": paras, "summary": f"Riassunto {self.n}"}
        else:
            data = {}
        return {"text": json.dumps(data), "data": data, "model": "fake"}

    def health(self):
        return {"ok": True, "models": ["qwen3:8b", "nomic-embed-text"]}


@pytest.fixture
def fake_llm(monkeypatch):
    f = FakeLLM()
    o = providers.ollama()
    monkeypatch.setattr(o, "execute", f.execute)
    monkeypatch.setattr(o, "health", f.health)
    return f


# ----------------------------------------------------------------------------- simulatore ComfyUI
def _png(color=(30, 60, 120), size=(320, 400)):
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    return b.getvalue()


def _figure_png(size=(384, 576)):
    """Personaggio stilizzato (testa, corpo, gambe) su fondo grigio chiaro uniforme."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", size, (214, 214, 214))
    d = ImageDraw.Draw(img)
    w, h = size
    d.ellipse((w * 0.38, h * 0.05, w * 0.62, h * 0.21), fill=(240, 200, 170), outline=(40, 30, 30), width=3)
    d.rectangle((w * 0.36, h * 0.22, w * 0.64, h * 0.55), fill=(200, 40, 50), outline=(40, 30, 30), width=3)
    d.rectangle((w * 0.38, h * 0.55, w * 0.48, h * 0.9), fill=(40, 60, 140))
    d.rectangle((w * 0.52, h * 0.55, w * 0.62, h * 0.9), fill=(40, 60, 140))
    b = io.BytesIO()
    img.save(b, "PNG")
    return b.getvalue()


def _duration(data: bytes) -> float:
    p = subprocess.run(
        [FFMPEG, "-v", "error", "-i", "-", "-f", "f32le", "-ac", "1", "-ar", "8000", "-"],
        input=data,
        capture_output=True,
    )
    return len(p.stdout) / 4 / 8000


def _media(kind, tmp, freq=440, seconds=3):
    if not FFMPEG:
        return b"fake-" + kind.encode()
    out = Path(tmp) / ("x.mp4" if kind == "video" else "x.flac")
    src = (
        ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=16:duration=1"]
        if kind == "video"
        else ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}", "-ac", "2"]
    )
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", *src, str(out)], check=True)
    return out.read_bytes()


class FakeComfy:
    def __init__(self):
        self.graphs = []
        self.uploads = {}

    def execute(self, job):
        g = job["graph"]
        self.graphs.append(g)
        classes = {n.get("class_type") for n in g.values()}
        with tempfile.TemporaryDirectory() as tmp:
            if "SaveVideo" in classes:
                f = {
                    "meta": {"filename": "shot_00001.mp4", "type": "output", "kind": "images"},
                    "data": _media("video", tmp),
                }
            elif "SaveAudio" in classes:
                seed = next((n["inputs"].get("seed") for n in g.values() if n.get("class_type") == "KSampler"), 0) or 0
                secs = next(
                    (n["inputs"].get("seconds") for n in g.values() if "LatentAudio" in (n.get("class_type") or "")), 3
                )
                src = next((n["inputs"].get("audio") for n in g.values() if n.get("class_type") == "LoadAudio"), None)
                if src:  # repaint: stessa durata del brano caricato (come il latente codificato)
                    secs = _duration(self.uploads[src])
                f = {
                    "meta": {"filename": "audio_00001.flac", "type": "output", "kind": "audio"},
                    "data": _media("audio", tmp, 200 + int(seed) % 600, min(float(secs or 3), 260)),
                }
            elif "ControlNetApplyAdvanced" in classes:  # personaggio su fondo piatto (model sheet)
                f = {"meta": {"filename": "anim_00001.png", "type": "output", "kind": "images"}, "data": _figure_png()}
            else:
                f = {"meta": {"filename": "comic_00001.png", "type": "output", "kind": "images"}, "data": _png()}
        return {"prompt_id": "p-" + str(len(self.graphs)), "files": [f], "outputs_meta": [f["meta"]]}

    def health(self):
        return {"ok": True}

    def upload_image(self, path):
        name = Path(path).name
        self.uploads[name] = Path(path).read_bytes()
        return name

    def object_info(self):
        return {c: {} for g in self.graphs for c in [n.get("class_type") for n in g.values()]}


@pytest.fixture
def fake_comfy(monkeypatch, lacs_home):
    f = FakeComfy()
    c = providers.comfyui()
    from backend.app import comic_faces

    # ritocco dei volti (1.43) spento nei test generici: aggiunge un img2img per personaggio dopo ogni vignetta;
    # i test della 1.43 lo riaccendono
    monkeypatch.setattr(comic_faces, "enabled", lambda: False)
    for name in ("execute", "health", "upload_image", "object_info"):
        monkeypatch.setattr(c, name, getattr(f, name))
    # i workflow richiedono i file dei modelli: li creiamo vuoti nella cartella modelli temporanea
    for d in workflow_library.library_files():
        for rel in d.get("models", []):
            p = settings.path("models") / "comfyui" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"0")
    # macchina simulata con GPU NVIDIA da 12 GB: la verifica preventiva delle risorse non dipende dal PC dei test
    from backend.app import compat

    monkeypatch.setattr(compat, "machine", lambda force=False: FAKE_HW)
    return f


FAKE_HW = {
    "os": "Windows 11 (test)",
    "cpu": {"name": "CPU di test", "cores": 8, "threads": 16},
    "ram": {"total_gb": 32.0, "available_gb": 20.0},
    "gpus": [
        {
            "vendor": "NVIDIA",
            "name": "GeForce RTX di test",
            "vram_total_gb": 12.0,
            "vram_free_gb": 11.0,
            "driver": "580.00",
            "dedicated": True,
        }
    ],
    "backends": ["cuda", "cpu"],
    "best_dedicated_vram_gb": 12.0,
    "suggested_profile": "balanced",
}


@pytest.fixture
def fake_chatterbox(monkeypatch):
    """Chatterbox simulato: una sinusoide per battuta; 'ACUTO' nel testo alza l'intonazione (test di coerenza)."""
    c = providers.chatterbox()
    calls = []

    def execute(job):
        calls.append(job)
        for it in job["items"]:
            f0 = 330 if "ACUTO" in it["text"] else 150
            dur = max(1.5, 0.35 * len(it["text"].split()))
            subprocess.run(
                [
                    FFMPEG,
                    "-y",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={f0}:duration={dur}",
                    "-af",
                    "volume=0.6",
                    "-ar",
                    "24000",
                    it["output"],
                ],
                check=True,
            )
        return {"outputs": [i["output"] for i in job["items"]], "outputs_meta": []}

    monkeypatch.setattr(c, "execute", execute)
    monkeypatch.setattr(c, "health", lambda: {"ok": True})
    c.calls = calls
    return c


@pytest.fixture
def fake_piper(monkeypatch):
    p = providers.piper()

    def execute(job):
        out = Path(job["output"])
        if FFMPEG:
            subprocess.run(
                [FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", str(out)],
                check=True,
            )
        else:  # senza FFmpeg: la stessa sinusoide a 220 Hz scritta in Python (l'analisi della voce resta valida)
            import math
            import struct
            import wave

            sr = 22050
            frames = b"".join(
                struct.pack("<h", int(12000 * math.sin(2 * math.pi * 220 * i / sr))) for i in range(sr * 2)
            )
            with wave.open(str(out), "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr), w.writeframes(frames)
        return {"output": str(out), "outputs_meta": []}

    monkeypatch.setattr(p, "execute", execute)
    voices = p.voices_dir()
    (voices / "it_IT-paola-medium.onnx").write_bytes(b"0")
    return p
