"""CI: fumetto regalo dalla foto con i modelli veri (DreamShaper XL Turbo + IP-Adapter Plus SDXL su ComfyUI, CPU).

La "foto" della persona e un ritratto fotografico generato qui (in CI non ci sono foto vere). Dalla foto lo Studio
disegna il ritratto del protagonista, poi due vignette con abiti, pose e luoghi diversi: il volto deve restare
quello della foto, mentre il resto cambia con la storia. Stampa foto, ritratto, vignette e tavola in base64."""

import base64
import io
import json
import sys
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import board_editor, comic_pro, comics, core, gifts, identity_control, workflow_library  # noqa: E402


def show(name, path):
    img = Image.open(path).convert("RGB")
    img.thumbnail((640, 640))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=80)
    print(f"ANTEPRIMA-{name} {base64.b64encode(b.getvalue()).decode()}")


# 1. la foto di prova: un ritratto fotografico qualsiasi, in maglietta, in casa
tmp = core.create_project({"kind": "comic", "title": "Foto di prova", "concept": "foto", "style": "foto", "target_length": "1 pagina"})
wf = workflow_library.get(workflow_library.PRO_COMIC_WORKFLOW, tmp["id"])
t0 = time.time()
r = workflow_library.run(tmp["id"], wf, {
    # 1.49: un bambino, come il fumetto di Erik (30 dic): deve restare bambino e somigliare (modello dei volti)
    "prompt": "photo of a smiling 9 year old boy, round face, short brown hair, blue beanie, grey t-shirt, "
              "sitting on a sofa at home, natural light, realistic photograph, 35mm",
    "negative_prompt": "drawing, cartoon, illustration, text", "width": 768, "height": 896, "steps": 8}, timeout=3600,
    asset_name="foto_prova")
photo_path = core.resolve(core.one("SELECT path FROM assets WHERE id=?", (r["assets"][0]["id"],))["path"])
print(f"foto di prova in {time.time() - t0:.0f} s")
show("regalo-foto", photo_path)

# 2. il regalo, come dalla pagina Regalo: nome, tema, foto
# 1.52: il viso segnato sulla foto, come fa l'utente nella pagina Regalo (qui: dove lo trova il rilevatore, o la parte
# alta al centro)
from PIL import Image as _I  # noqa: E402
from backend.app import subject_map  # noqa: E402

_hs = subject_map.heads(_I.open(photo_path).convert("RGB"))
if _hs:
    _h = _hs[0]
    _box = [_h["x"] - _h["r"] * 896 / 768, _h["y"] - _h["r"], _h["x"] + _h["r"] * 896 / 768, _h["y"] + _h["r"]]
else:
    _box = [0.3, 0.06, 0.7, 0.4]
print("viso segnato:", [round(v, 3) for v in _box])
g = gifts.create({"format": "fumetto", "name": "Marco", "age": "9", "theme": "il giro del mondo in mongolfiera",
                  "pages": 1, "face_boxes": [_box]},
                 ("marco.jpg", Path(photo_path).read_bytes(), "image/jpeg"), start=False)
pid = g["project"]["id"]
t0 = time.time()
s = comic_pro.model_sheet(pid)
print("ritratto dalla foto:", s, f"{time.time() - t0:.0f} s")
assert s and s.get("from_photo"), "il ritratto dalla foto non e stato disegnato"
sheet = core.one("SELECT path FROM assets WHERE id=?", (s["asset_id"],))
show("regalo-ritratto", core.resolve(sheet["path"]))

# 3. due momenti diversi della storia: abiti, posa e luogo cambiano, il volto no
comics.plan(pid, 1, 2)
pg = comics.pages(pid)[0]
scenes = [
    ("wide shot, Marco in a red aviator jacket and leather cap climbs into the basket of a striped hot air balloon in "
     "a green meadow at dawn, waving, excited", "La partenza, all'alba.", [{"speaker": "Marco", "text": "Si parte!"}],
     "climbing into the basket, waving, big smile"),
    ("medium shot, Marco in a light linen shirt and straw hat rides a camel among the desert dunes near the pyramids "
     "at sunset, laughing, holding a map", "Tre giorni dopo, in Egitto.", [{"speaker": "Marco", "text": "La mappa diceva a destra..."}],
     "riding a camel, laughing, holding a map"),
]
for panel, (prompt, cap, dlg, act) in zip(pg["panels"], scenes):
    board_editor.save_panel(pid, panel["id"], {"prompt": prompt, "caption": cap, "dialogue": dlg,
                                               "staging": [{"name": "Marco", "position": "center", "action_en": act}]})
from backend.app import visual_comics  # noqa: E402

for i, panel in enumerate(pg["panels"]):
    t0 = time.time()
    r = visual_comics.generate_panel(pid, panel["id"], timeout=5400)
    a = core.one("SELECT path,metadata_json FROM assets WHERE id=?", (r["asset"]["id"],))
    meta = json.loads(a["metadata_json"])
    print(f"vignetta {i + 1} in {time.time() - t0:.0f} s, riferimenti:", meta.get("identity_controls"),
          "prompt:", (meta.get("prompt") or "")[:300])
    assert identity_control.bindings_for(pid, "ipadapter")["reference_asset_id"] == s["asset_id"], "la vignetta non usa il ritratto"
    show(f"regalo-vignetta-{i + 1}", core.resolve(a["path"]))
comic_pro.letter_all(pid)
show("regalo-tavola", comics.compose(pid, pg["id"], "screen"))
