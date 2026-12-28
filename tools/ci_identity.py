"""CI: volti fissi con IP-Adapter vero (DreamShaper XL Turbo + IP-Adapter Plus SDXL su ComfyUI, CPU).

Scheda del protagonista e del comprimario, poi una vignetta con tutti e due: ognuno deve avere il volto della sua
scheda, ciascuno nella sua area. Stampa schede, vignetta prima e dopo il ritocco dei volti e tavola in base64."""

import base64
import io
import json
import sys
import time
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import (  # noqa: E402
    board_editor, comic_pro, comic_staging, comics, core, story, visual_comics, workflow_library)

_reg = comic_staging.regionalize


def _spy(graph, *a, **k):
    g = _reg(graph, *a, **k)
    ipas = [v for v in g.values() if "IPAdapter" in v.get("class_type", "") and "attn_mask" in v.get("inputs", {})]
    print("nodi IP-Adapter con maschera:", len(ipas), "riferimenti comprimari:", list((k.get("extra_refs") or {})))
    return g


comic_staging.regionalize = _spy


def show(name, path):
    img = Image.open(path).convert("RGB")
    img.thumbnail((640, 640))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=80)
    print(f"ANTEPRIMA-{name} {base64.b64encode(b.getvalue()).decode()}")


p = core.create_project({"kind": "comic", "title": "Identita", "concept": "Enialys e il vecchio Bran sulla scogliera",
                         "style": "fumetto fantasy", "target_length": "1 pagina"})
pid = p["id"]
story.upsert_character(pid, {"name": "Enialys", "role": "protagonista",
                             "description": "young man, half drow half high elf, ash-grey skin, long silver-white hair, pointed ears, violet eyes, slender athletic build, dark leather ranger armor with hooded green cloak, two rapiers at the hips, longbow on the back"})
story.upsert_character(pid, {"name": "Bran", "role": "mentore",
                             "description": "old man, long white beard, bald head, grey hooded cloak, wooden staff"})
for n in (workflow_library.PRO_IDENTITY_WORKFLOW, workflow_library.IDENTITY_WORKFLOW):
    try:
        print(n, "modelli mancanti:", workflow_library.missing_models(workflow_library.get(n, pid)))
    except Exception as e:  # noqa: BLE001
        print(n, "non disponibile:", e)
t0 = time.time()
s = comic_pro.model_sheet(pid)
print("schede:", s, f"{time.time() - t0:.0f} s")
sheets = core.rows("SELECT path,metadata_json FROM assets WHERE project_id=? AND metadata_json LIKE '%character_sheet%'",
                   (pid,))
assert len(sheets) == 2, f"attese 2 schede, trovate {len(sheets)}"
for i, a in enumerate(sheets):
    show(f"scheda-{i + 1}", core.resolve(a["path"]))
comics.plan(pid, 1, 1)
pg = comics.pages(pid)[0]
panel = pg["panels"][0]
board_editor.save_panel(pid, panel["id"], {
    "prompt": "medium shot, Enialys and old Bran talk on a windswept cliff at sunset, burning village in the valley",
    "caption": "Quella sera Enialys capi che niente sarebbe stato come prima.",
    "dialogue": [{"speaker": "Enialys", "text": "Il villaggio... devo tornare!"},
                 {"speaker": "Bran", "text": "Se scendi adesso, non tornerai."}],
    "staging": [{"name": "Enialys", "position": "left", "action_en": "determined, facing right"},
                {"name": "Bran", "position": "right", "action_en": "worried, raising a hand"}]})
t0 = time.time()
r = visual_comics.generate_panel(pid, panel["id"], timeout=5400)
print(f"vignetta con IP-Adapter in {time.time() - t0:.0f} s, seme {r['seed']}")
gen = core.one("SELECT workflow_id FROM visual_generations WHERE id=?", (r["generation_id"],))
print("workflow usato:", gen and gen["workflow_id"])
a = core.one("SELECT path,metadata_json FROM assets WHERE id=?", (r["asset"]["id"],))
meta = json.loads(a["metadata_json"])
print("riferimenti volto applicati:", meta.get("identity_controls"), "ritocco:", bool(meta.get("face_fix_of")))
show("vignetta-identita", core.resolve(a["path"]))
if meta.get("face_fix_of"):
    b = core.one("SELECT path FROM assets WHERE id=?", (meta["face_fix_of"],))
    show("vignetta-identita-prima-dei-volti", core.resolve(b["path"]))
comic_pro.letter_all(pid)
show("tavola-identita", comics.compose(pid, pg["id"], "screen"))
