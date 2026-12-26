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
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import comic_staging, core, settings

SIZE = 768  # lato del ritaglio ridisegnato
DENOISE = 0.38  # abbastanza per rifare occhi e bocca, poco per cambiare il personaggio
MAX_FACES = 2
SKIP_SHOTS = ("close", "extreme")  # nei primi piani il volto e gia grande e viene bene


def enabled() -> bool:
    return str(settings.get("comic", "face_fix") or "on").lower() != "off"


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
    todo = boxes(staging, shot, bool(dialogue), w, h, speakers)
    if not todo:
        return None
    wf = workflow_library.plain_for("comic_panel", pid)
    pos, neg = comic_pro.style_lock(core.project(pid))
    done = 0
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
    if not done:
        return None
    buf = io.BytesIO()
    fmt = "PNG" if src.suffix.lower() == ".png" else "JPEG"
    base.convert("RGB").save(buf, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    a = assets.ingest(pid, f"{Path(asset['name']).stem}_volti{src.suffix}", buf.getvalue(),
                      "image/png" if fmt == "PNG" else "image/jpeg", "generated-local",
                      {"panel_id": panel["id"], "face_fix_of": asset["id"], "faces": done})
    if a["id"] == asset["id"]:
        return None  # nessuna differenza (stessi byte): resta la vignetta com'era
    assets.lineage(pid, asset["id"], a["id"], "face_fix")
    return a
