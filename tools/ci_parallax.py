"""CI: animazione in profondita (parallasse 2.5D) dalla vignetta vera, con la mappa di profondita calcolata davvero
dal Python di ComfyUI (Depth Anything V2). Stampa profondita e due fotogrammi (inizio, fine) per controllarli a occhio."""

import base64
import io
import subprocess
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import core, parallax, providers  # noqa: E402


def show(name, path_or_img):
    img = path_or_img if isinstance(path_or_img, Image.Image) else Image.open(path_or_img)
    img = img.convert("RGB")
    img.thumbnail((640, 640))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=80)
    print(f"ANTEPRIMA-{name} {base64.b64encode(b.getvalue()).decode()}")


pid, asset_id = sys.argv[1:3]
assert parallax.available(), "parallasse non disponibile (modello o Python di ComfyUI mancanti)"
c = parallax.clip(pid, {"id": "ci", "ordinal": 1, "movement": "orbit"}, asset_id, 4.0)
path = core.resolve(c["path"])
d = float(providers.ffmpeg().probe(path)["format"]["duration"])
print("clip in profondita", d, "s")
assert 3.5 < d < 4.5
dep = core.one("SELECT a.path FROM asset_lineage l JOIN assets a ON a.id=l.child_asset_id WHERE l.parent_asset_id=? "
               "AND l.relation='depth'", (asset_id,))
show("profondita", core.resolve(dep["path"]))
ff = providers.ffmpeg().exe()
for name, ss in (("animazione-inizio", "0.1"), ("animazione-fine", "3.8")):
    jpg = subprocess.run([ff, "-v", "error", "-ss", ss, "-i", str(path), "-frames:v", "1", "-f", "image2", "-c:v", "mjpeg",
                          "-"], capture_output=True, check=True).stdout
    show(name, Image.open(io.BytesIO(jpg)))
