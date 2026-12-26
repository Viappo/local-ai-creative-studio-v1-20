"""CI: LTX-Video 2B vero su ComfyUI (CPU) dallo stesso fotogramma, con lo stesso seme, due volte: con le parole
chiave di prima della 1.43 e con la descrizione del movimento della 1.43. Stampa 4 fotogrammi di ciascuna clip e
quanto si muovono, per vedere a occhio se i personaggi si muovono davvero."""

import base64
import io
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import assets, core, ltx_video, motion_prompt, providers, video_gen, workflow_library  # noqa: E402

ROOT = Path(__file__).resolve().parent
p = core.create_project({"kind": "film", "title": "LTX", "concept": "Enialys e Bran sulla scogliera", "style": "fantasy",
                         "target_length": "1 minuto"})
pid = p["id"]
still = assets.ingest(pid, "fotogramma.jpg", (ROOT / "ci_data" / "fotogramma_film.jpg").read_bytes(), "image/jpeg",
                      "generated-local", {})
shot = {"id": "ci", "ordinal": 1, "shot_size": "MS", "angle": "eye", "movement": "dolly_in",
        "prompt": "a young red-haired woman warrior and an old bearded man in a grey cloak talk on a cliff at sunset",
        "description": "She turns to him, worried; he raises a hand to stop her; the wind moves their hair and cloaks",
        "dialogue": "Il villaggio... devo tornare!"}
wf = ltx_video.workflow(pid)
assert wf, "LTX-Video non installato: " + str(ltx_video.unavailable_reason(pid))
vals, timeout, _ = ltx_video.values()
print("valori LTX sulla CPU:", vals)
OLD = (f"{shot['prompt']}, {video_gen.grammar(shot)}, cinematic motion, characters move naturally, "
       "smooth camera movement, high quality")
NEW = motion_prompt.template(shot, "fantasy film")
ff = providers.ffmpeg().exe()


def frames(path, n=4):
    d = float(providers.ffmpeg().probe(path)["format"]["duration"])
    out = []
    for i in range(n):
        jpg = subprocess.run([ff, "-v", "error", "-ss", f"{d * i / n + 0.05:.2f}", "-i", str(path), "-frames:v", "1",
                              "-f", "image2", "-c:v", "mjpeg", "-"], capture_output=True, check=True).stdout
        out.append(Image.open(io.BytesIO(jpg)).convert("RGB"))
    return out, d


for name, prompt in (("prima", OLD), ("descrizione", NEW)):
    print(f"--- prompt {name}: {prompt}")
    t0 = time.time()
    r = workflow_library.run(pid, wf, {**vals, "seed": 42, "prompt": prompt, "negative_prompt": motion_prompt.NEGATIVE,
                                       "start_image": video_gen._upload_asset(still["id"])},
                             timeout=timeout, asset_name=f"ltx_{name}")
    path = core.resolve(r["assets"][0]["path"])
    fs, d = frames(path)
    a = [np.asarray(f.resize((160, 96)), dtype=np.int16) for f in fs]
    moto = [float(np.abs(a[i + 1] - a[i]).mean()) for i in range(len(a) - 1)]
    print(f"LTX {name}: {time.time() - t0:.0f} s, clip {d:.1f} s, movimento tra fotogrammi {[round(m, 1) for m in moto]}")
    w, h = fs[0].size
    strip = Image.new("RGB", (w * 4 + 30, h), "white")
    for i, f in enumerate(fs):
        strip.paste(f, (i * (w + 10), 0))
    strip.thumbnail((1280, 400))
    b = io.BytesIO()
    strip.save(b, "JPEG", quality=80)
    print(f"ANTEPRIMA-ltx-{name} {base64.b64encode(b.getvalue()).decode()}")
