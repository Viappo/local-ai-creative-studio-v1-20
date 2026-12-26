"""CI: anteprime JPEG in base64 nel log (vignetta e tavola impaginata) per controllare a occhio disegno e lettering."""

import base64
import io
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import comics, core  # noqa: E402


def preview(name, path, width=640):
    img = Image.open(path).convert("RGB")
    img = img.resize((width, round(width * img.height / img.width)))
    b = io.BytesIO()
    img.save(b, "JPEG", quality=82)
    print(f"ANTEPRIMA-{name} {base64.b64encode(b.getvalue()).decode()}")


if __name__ == "__main__":
    pid, asset_id, page_id = sys.argv[1:4]
    a = core.one("SELECT path FROM assets WHERE id=?", (asset_id,))
    preview("vignetta", core.resolve(a["path"]))
    # 1.43: la vignetta prima del ritocco dei volti, per confronto
    r = core.one("SELECT parent_asset_id FROM asset_lineage WHERE child_asset_id=? AND relation='face_fix'", (asset_id,))
    if r:
        b = core.one("SELECT path FROM assets WHERE id=?", (r["parent_asset_id"],))
        preview("vignetta-prima-dei-volti", core.resolve(b["path"]))
    print("volti ritoccati:", bool(r))
    preview("tavola", comics.compose(pid, page_id, "screen"))
