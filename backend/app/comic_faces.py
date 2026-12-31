"""Ritocco dei volti nella vignetta (1.43.0).

SDXL disegna bene i volti grandi, male quelli piccoli o di meta figura: in CI (26 dic) una vignetta a mezza figura aveva
il viso della protagonista impastato mentre il resto era buono. Come fanno i disegnatori digitali (e ADetailer), si
ritaglia la zona della testa di ogni personaggio in scena, la si ridisegna piu grande con poca forza (img2img, stesso
stile e stesso aspetto del personaggio) e la si rimette al suo posto con i bordi sfumati.

La posizione della testa viene dalla regia della vignetta (comic_staging): niente rilevatore di volti da installare.
Se qualcosa non va, resta la vignetta com'era.
"""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import comic_staging, core, settings

SIZE = 768  # lato del ritaglio ridisegnato
DENOISE = 0.38  # abbastanza per rifare occhi e bocca, poco per cambiare il personaggio
MAX_FACES = 2
SKIP_SHOTS = ("close", "extreme")  # nei primi piani il volto e gia grande e viene bene


def enabled() -> bool:
    # 1.49.1: spento di serie. Sulle vignette dai toni caldi (pareti, legno, pelle) non si riesce a dire con certezza
    # dove sia una testa, e un volto incollato sul corpo rovina la vignetta piu di quanto il ritocco la migliori
    # (fumetto di Erik, 30-31 dic). Si accende da Impostazioni con comic > face_fix = on.
    return str(settings.get("comic", "face_fix") or "off").lower() == "on"


def boxes(staging: list[dict], shot: str, headroom: bool, w: int, h: int, speakers: list[str]) -> list[dict]:
    """Riquadri (quadrati, in pixel) delle teste dei personaggi in scena; prima chi parla."""
    if shot in SKIP_SHOTS:
        return []
    on = [x for x in staging if x["position"] in comic_staging.POSITIONS]
    on.sort(key=lambda x: 0 if any(comic_staging._same(x["name"], s) for s in speakers) else 1)
    out = []
    for x in on[:MAX_FACES]:
        a = comic_staging.anchor(staging, x["name"], shot, headroom)
        if a.get("off"):
            continue
        side = int(min(0.6, max(0.22, a["r"] * 6.4)) * w)
        side = min(side, h)
        cx, cy = int(a["x"] * w), int(a["y"] * h)
        x0 = max(0, min(w - side, cx - side // 2))
        y0 = max(0, min(h - side, cy - side // 2))
        out.append({"name": x["name"], "box": (x0, y0, x0 + side, y0 + side)})
    return out


def located(img: Image.Image, todo: list[dict]) -> list[dict]:
    """1.49: si ritocca solo un viso che c'e davvero. Prima il riquadro veniva dalla regia (testa prevista a sinistra,
    al centro o a destra): se il modello aveva disegnato il personaggio altrove, il ritocco dipingeva un volto sul
    corpo o sullo sfondo ("immagini del volto a caso sul corpo", fumetto di Erik, 30 dic). Ora il riquadro si
    centra sulla testa trovata nel disegno vicino a quella prevista; se non ce n'e, quel volto non si tocca."""
    from . import subject_map

    w, h = img.size
    found = subject_map.heads(img.convert("RGB"))
    out, used = [], set()
    for f in todo:
        x0, y0, x1, y1 = f["box"]
        side = x1 - x0
        cx, cy = (x0 + x1) / 2 / w, (y0 + y1) / 2 / h
        near = [(i, b) for i, b in enumerate(found) if i not in used
                and abs(b["x"] - cx) * w < side * 0.6 and abs(b["y"] - cy) * h < side * 0.6]
        if not near:
            continue
        i, b = min(near, key=lambda t: abs(t[1]["x"] - cx) + abs(t[1]["y"] - cy))
        used.add(i)
        hs = int(min(h, w, max(side * 0.6, b["r"] * h * 2.6)))  # testa e un po' di margine, non il corpo
        nx = int(max(0, min(w - hs, b["x"] * w - hs / 2)))
        ny = int(max(0, min(h - hs, b["y"] * h - hs / 2)))
        out.append({**f, "box": (nx, ny, nx + hs, ny + hs)})
    return out


def _mask(side: int) -> Image.Image:
    m = Image.new("L", (side, side), 0)
    pad = max(2, side // 9)
    ImageDraw.Draw(m).ellipse((pad, pad, side - pad, side - pad), fill=255)
    return m.filter(ImageFilter.GaussianBlur(side / 14))


def paste(base: Image.Image, patch: Image.Image, box: tuple[int, int, int, int]) -> Image.Image:
    side = box[2] - box[0]
    patch = patch.convert(base.mode).resize((side, side), Image.LANCZOS)
    out = base.copy()
    out.paste(patch, box[:2], _mask(side))
    return out


def refine(pid, panel: dict, asset: dict, staging: list[dict], looks: dict, timeout: int = 900) -> dict | None:
    """Ridisegna i volti dei personaggi in scena. Restituisce il nuovo asset (o None se non serviva / non riuscito)."""
    from . import assets, comic_pro, storyboard, visual_comics, workflow_library
    import json

    if not enabled():
        return None
    src = core.resolve(asset["path"])
    base = Image.open(src)
    base.load()
    w, h = base.size
    dialogue = json.loads(panel.get("dialogue_json") or "[]")
    speakers = [d.get("speaker") or "" for d in dialogue]
    shot = comic_staging.shot_type(panel.get("prompt") or "")
    todo = located(base, boxes(staging, shot, bool(dialogue), w, h, speakers))
    if not todo:
        return None
    wf = workflow_library.plain_for("comic_panel", pid)
    pos, neg = comic_pro.style_lock(core.project(pid))
    done, fixed = 0, []
    for f in todo:
        crop = base.crop(f["box"]).convert("RGB").resize((SIZE, SIZE), Image.LANCZOS)
        with tempfile.TemporaryDirectory(dir=settings.path("cache")) as tmp:
            p = Path(tmp) / "volto.png"
            crop.save(p)
            name = visual_comics.upload_reference(p)
        graph = storyboard.img2img_graph(json.loads(wf["workflow_json"]), name, DENOISE)
        if graph is None:
            return None
        look = looks.get(f["name"], "")
        try:
            r = comic_pro.run_safe(
                pid,
                {**wf, "workflow_json": json.dumps(graph)},
                lambda vals, look=look, n=f["name"]: {
                    **vals, "width": SIZE, "height": SIZE, "denoise": DENOISE,
                    "prompt": f"{pos}, close-up of {n}, {look}, detailed expressive face, clear eyes, clean confident "
                              "ink lines, same character, same lighting",
                    "negative_prompt": f"{neg}, deformed face, blurry face, asymmetrical eyes, extra eyes, smudged, "
                                       "melted face, text, speech bubble, panel border"},
                timeout=timeout,
                asset_name=f"volto_{f['name']}"[:40],
                extra_meta={"kind": "face_fix", "panel_id": panel["id"]},
            )
        except Exception:  # noqa: BLE001 - un volto non ritoccato non deve fermare la vignetta
            continue
        patch = Image.open(core.resolve(r["assets"][0]["path"]))
        base = paste(base, patch, f["box"])
        done += 1
        fixed.append(list(f["box"]))
    if not done:
        return None
    buf = io.BytesIO()
    fmt = "PNG" if src.suffix.lower() == ".png" else "JPEG"
    base.convert("RGB").save(buf, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    a = assets.ingest(pid, f"{Path(asset['name']).stem}_volti{src.suffix}", buf.getvalue(),
                      "image/png" if fmt == "PNG" else "image/jpeg", "generated-local",
                      {"panel_id": panel["id"], "face_fix_of": asset["id"], "faces": done, "boxes": fixed})
    if a["id"] == asset["id"]:
        return None  # nessuna differenza (stessi byte): resta la vignetta com'era
    assets.lineage(pid, asset["id"], a["id"], "face_fix")
    return a


def misplaced(pid, panel) -> str | None:
    """1.49: le vignette ritoccate con le versioni precedenti possono avere un volto incollato sul corpo o sullo
    sfondo. Si guarda dove il ritocco ha cambiato l'immagine e se li, nel disegno originale, c'era davvero una testa:
    se no restituisce l'id del disegno originale da rimettere."""
    import numpy as np

    from . import subject_map

    a = core.one("SELECT * FROM assets WHERE id=?", (panel.get("asset_id"),)) if panel.get("asset_id") else None
    meta = json.loads(a["metadata_json"] or "{}") if a else {}
    orig = core.one("SELECT * FROM assets WHERE id=?", (meta.get("face_fix_of"),)) if meta.get("face_fix_of") else None
    if not orig:
        return None
    fixed, base = subject_map.load(core.resolve(a["path"])), subject_map.load(core.resolve(orig["path"]))
    if fixed is None or base is None:
        return None
    if fixed.size != base.size:  # vignetta ritoccata e poi ingrandita per la stampa (1.48)
        fixed = fixed.resize(base.size, Image.LANCZOS)
    w, h = base.size
    if not meta.get("boxes"):
        # 1.49.1: ritocchi fatti fino alla 1.48, dalla sola posizione prevista: non c'e modo di sapere se sono al posto
        # giusto (la differenza tra le immagini non bastava, fumetto di Erik 31 dic). Si torna al disegno originale.
        return orig["id"]
    if meta.get("boxes") and not meta.get("upscaled_from"):
        regions = [(b[0] / w, b[1] / h, b[2] / w, b[3] / h) for b in meta["boxes"]]
    else:  # versioni fino alla 1.48: i riquadri non erano salvati, si trovano dalla differenza
        k = 128 / max(w, h)
        sm = (max(8, int(w * k)), max(8, int(h * k)))
        d = np.abs(np.asarray(fixed.resize(sm), dtype=np.int16) - np.asarray(base.resize(sm), dtype=np.int16))
        regions = []
        for b in subject_map._blobs(d.max(axis=2) > 24, 12):
            ys, xs = b[:, 0], b[:, 1]
            regions.append((xs.min() / sm[0], ys.min() / sm[1], (xs.max() + 1) / sm[0], (ys.max() + 1) / sm[1]))
    found = subject_map.heads(base)
    for x0, y0, x1, y1 in regions:
        if not any(x0 <= hd["x"] <= x1 and y0 <= hd["y"] <= y1 for hd in found):
            return orig["id"]
    return None
