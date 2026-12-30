"""QA visivo del fumetto (sez. 14.7 / 20).

Controlli deterministici (sempre disponibili, nessun modello):
  - risoluzione effettiva: vignette ingrandite (upscale) e ritaglio eccessivo (crop_loss);
  - immagini mancanti, vuote o piatte (deviazione standard minima);
  - vignette quasi duplicate (hash percettivo medio 8x8, distanza di Hamming);
  - lettering: testo che non entra, testo fuori dall'area di sicurezza, balloon sovrapposti.
Controllo di identita (facoltativo): un modello vision locale (Ollama), se configurato in Impostazioni confronta la vignetta con la
descrizione e il riferimento del personaggio. Se il modello non e installato il controllo e 'skipped', mai bloccante.
"""

from __future__ import annotations

import json

from PIL import Image, ImageOps, ImageStat

from . import comics, core
from .errors import StudioError

UPSCALE_WARN, UPSCALE_FAIL = 1.5, 2.5
CROP_WARN = 0.45
FLAT_STD = 6.0
DUP_HAMMING = 5


def ahash(img: Image.Image) -> int:
    g = ImageOps.grayscale(img).resize((8, 8), Image.LANCZOS)
    px = list(g.getdata())
    avg = sum(px) / 64
    return sum(1 << i for i, v in enumerate(px) if v >= avg)


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _overlap(a, b) -> float:
    """Area di intersezione / area minore tra due box normalizzati (x, y, w, h)."""
    ix = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    small = min(a[2] * a[3], b[2] * b[3]) or 1e-9
    return ix * iy / small


def _save(pid, page_id, panel_id, check, status, score, details):
    core.exec(
        "INSERT INTO visual_qa VALUES(?,?,?,?,?,?,?,?,?)",
        (core.uid(), pid, page_id, panel_id, check, status, score, json.dumps(details, ensure_ascii=False), core.now()),
    )
    return {
        "page_id": page_id,
        "panel_id": panel_id,
        "check": check,
        "status": status,
        "score": score,
        "details": details,
    }


def _load(asset_id):
    a = core.one("SELECT * FROM assets WHERE id=?", (asset_id,)) if asset_id else None
    if not a:
        return None
    try:
        return ImageOps.exif_transpose(Image.open(core.resolve(a["path"]))).convert("RGB")
    except Exception:  # noqa: BLE001
        return None


def run(pid, page_id=None, identity=False) -> dict:
    """Esegue il QA su tutte le tavole (o su una). Restituisce i risultati e un riepilogo."""
    core.require_project(pid)
    q = "SELECT * FROM comic_pages WHERE project_id=?" + (" AND id=?" if page_id else "") + " ORDER BY page_no"
    pages = core.rows(q, (pid, page_id) if page_id else (pid,))
    core.exec(
        "DELETE FROM visual_qa WHERE project_id=?" + (" AND page_id=?" if page_id else ""),
        (pid, page_id) if page_id else (pid,),
    )
    results, hashes = [], []
    for pg in pages:
        rep = comics.compose_report(pid, pg["id"], "screen")
        panels = {p["panel_no"]: p for p in core.rows("SELECT * FROM comic_panels WHERE page_id=?", (pg["id"],))}
        for info in rep["panels"]:
            panel = panels.get(info["panel_no"])
            pid_ = panel["id"] if panel else None
            label = {"tavola": pg["page_no"], "vignetta": info["panel_no"]}
            if not info["has_art"]:
                results.append(_save(pid, pg["id"], pid_, "missing_art", "failed", 0, label))
                continue
            up = info.get("upscale", 1)
            # in schermo la scala e relativa a 200 dpi: riportata alla stampa (dpi del progetto)
            from . import comic_layout

            up_print = round(up * comic_layout.meta(pid)["dpi"] / rep["dpi"], 2)
            st = "failed" if up_print > UPSCALE_FAIL else "warning" if up_print > UPSCALE_WARN else "passed"
            results.append(
                _save(
                    pid,
                    pg["id"],
                    pid_,
                    "resolution",
                    st,
                    round(1 / max(up_print, 1e-6), 3),
                    {**label, "upscale_print": up_print},
                )
            )
            cl = info.get("crop_loss", 0)
            results.append(
                _save(
                    pid,
                    pg["id"],
                    pid_,
                    "crop",
                    "warning" if cl > CROP_WARN else "passed",
                    round(1 - cl, 3),
                    {**label, "crop_loss": cl},
                )
            )
            img = _load(panel["asset_id"]) if panel else None
            if img is None:
                continue
            std = sum(ImageStat.Stat(ImageOps.grayscale(img)).stddev)
            results.append(
                _save(
                    pid,
                    pg["id"],
                    pid_,
                    "flat_image",
                    "failed" if std < FLAT_STD else "passed",
                    round(std, 2),
                    {**label, "stddev": round(std, 2)},
                )
            )
            h = ahash(img)
            for other_label, other_h in hashes:
                dist = hamming(h, other_h)
                if dist <= DUP_HAMMING:
                    results.append(
                        _save(
                            pid,
                            pg["id"],
                            pid_,
                            "near_duplicate",
                            "warning",
                            dist,
                            {**label, "simile_a": other_label, "distanza": dist},
                        )
                    )
                    break
            hashes.append((label, h))
            if identity and panel:
                results.append(identity_check(pid, pg, panel, img))
        els = rep["elements"]
        for e in els:
            lab = {"tavola": pg["page_no"], "elemento": e["type"], "element_id": e["id"]}
            if e.get("overflow"):
                results.append(_save(pid, pg["id"], None, "lettering_overflow", "failed", e.get("pt"), lab))
            if e.get("outside_safe"):
                results.append(_save(pid, pg["id"], None, "outside_safe_area", "warning", None, lab))
        for i, a in enumerate(els):
            for b in els[i + 1 :]:
                if "sfx" in (a["type"], b["type"]):
                    continue
                ov = _overlap(a["box_norm"], b["box_norm"])
                if ov > 0.08:
                    results.append(
                        _save(
                            pid,
                            pg["id"],
                            None,
                            "balloon_overlap",
                            "warning",
                            round(ov, 2),
                            {"tavola": pg["page_no"], "elementi": [a["id"], b["id"]], "sovrapposizione": round(ov, 2)},
                        )
                    )
    summary = {s: sum(1 for r in results if r["status"] == s) for s in ("passed", "warning", "failed", "skipped")}
    return {"results": results, "summary": summary, "ok": summary["failed"] == 0}


def latest(pid, page_id=None):
    q = "SELECT * FROM visual_qa WHERE project_id=?" + (" AND page_id=?" if page_id else "") + " ORDER BY created_at"
    out = core.rows(q, (pid, page_id) if page_id else (pid,))
    for r in out:
        r["details"] = json.loads(r.pop("details_json") or "{}")
    return out


IDENTITY_SCHEMA = {
    "type": "object",
    "properties": {
        "matches": {"type": "boolean"},
        "score": {"type": "number"},
        "differences": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["matches", "score", "differences"],
}


def _characters_in(pid, panel):
    text = " ".join([panel["prompt"] or "", panel["caption"] or "", panel["dialogue_json"] or ""]).lower()
    return [
        c for c in core.rows("SELECT * FROM story_characters WHERE project_id=?", (pid,)) if c["name"].lower() in text
    ]


def identity_check(pid, page, panel, img) -> dict:
    from . import ai

    label = {"tavola": page["page_no"], "vignetta": panel["panel_no"]}
    chars = _characters_in(pid, panel)
    if not chars:
        return _save(
            pid, page["id"], panel["id"], "identity", "skipped", None, {**label, "motivo": "nessun personaggio citato"}
        )
    import io

    def jpeg(im):
        im = im.copy()
        im.thumbnail((768, 768))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=85)
        return b.getvalue()

    images = [jpeg(img)]
    refs = []
    for c in chars:
        vi = core.one(
            "SELECT reference_asset_ids_json FROM visual_identities WHERE project_id=? AND (character_id=? OR name=?) "
            "ORDER BY approved DESC, updated_at DESC LIMIT 1",
            (pid, c["id"], c["name"]),
        )
        ids = json.loads(vi["reference_asset_ids_json"] or "[]") if vi else []
        r = _load(ids[0]) if ids else None
        if r is not None:
            images.append(jpeg(r))
            refs.append(c["name"])
    desc = "\n".join(f"- {c['name']}: {c['description']}" for c in chars)
    user = (
        "La prima immagine e una vignetta di fumetto"
        + (", le successive sono i riferimenti dei personaggi" if refs else "")
        + f".\nPersonaggi attesi nella vignetta e loro aspetto canonico:\n{desc}\n"
        "Valuta se l'aspetto dei personaggi visibili e coerente (capelli, abiti, colori, tratti). "
        "score da 0 a 1; differences: elenco breve in italiano delle incoerenze."
    )
    try:
        r = ai.vision(
            "Sei un supervisore di continuita visiva per fumetti. Rispondi solo in JSON.",
            user,
            images,
            IDENTITY_SCHEMA,
            project_id=pid,
        )
    except StudioError as e:
        return _save(pid, page["id"], panel["id"], "identity", "skipped", None, {**label, "motivo": e.message})
    score = max(0.0, min(1.0, float(r.get("score", 0))))
    st = "passed" if r.get("matches") and score >= 0.6 else "warning"
    return _save(
        pid,
        page["id"],
        panel["id"],
        "identity",
        st,
        round(score, 2),
        {**label, "personaggi": [c["name"] for c in chars], "differenze": r.get("differences", [])[:6]},
    )


def _upscale(pid, panel, factor: float) -> str | None:
    """Ingrandisce il disegno di una vignetta (Lanczos e nitidezza): nuova versione dell'immagine, la vecchia resta
    nell'archivio del progetto."""
    import io

    from PIL import ImageFilter

    from . import assets

    a = core.one("SELECT path,metadata_json FROM assets WHERE id=?", (panel["asset_id"],))
    if not a:
        return None
    with Image.open(core.resolve(a["path"])) as im:
        im = im.convert("RGB")
        w, h = im.size
        big = im.resize((int(w * factor), int(h * factor)), Image.LANCZOS)
        big = big.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    b = io.BytesIO()
    big.save(b, "PNG")
    meta = {**json.loads(a["metadata_json"] or "{}"), "upscaled_from": panel["asset_id"], "upscale": factor}
    new = assets.ingest(pid, f"vignetta_{panel['id'][:8]}_x{factor:g}.png", b.getvalue(), "image/png", "generated", meta)
    core.exec("UPDATE comic_panels SET asset_id=?,updated_at=? WHERE id=?", (new["id"], core.now(), panel["id"]))
    return new["id"]


def repair(pid, redraw_limit: int = 8) -> dict:
    """1.48: invece di fermare la consegna con "N vignette con difetti: aprile in EDITOR TAVOLE e rigenerale" (PC di
    Stefano, 29 dic, "Erik e Il Samurai Calciatore") lo Studio ripara da solo quello che puo: vignette troppo piccole
    per la stampa ingrandite, vignette vuote o piatte ridisegnate. Restituisce cosa ha fatto."""
    import math

    res = run(pid)
    done = {"ingrandite": 0, "ridisegnate": 0, "errori": []}
    by_panel: dict[str, set] = {}
    info: dict[str, dict] = {}
    for r in res["results"]:
        if r["status"] != "failed" or not r.get("panel_id"):
            continue
        by_panel.setdefault(r["panel_id"], set()).add(r["check"])
        info[r["panel_id"]] = r
    redraw = 0
    for panel_id, checks in by_panel.items():
        panel = core.one("SELECT * FROM comic_panels WHERE id=?", (panel_id,))
        if not panel:
            continue
        try:
            if checks & {"missing_art", "flat_image"}:
                if redraw >= redraw_limit:
                    continue
                from . import visual_comics

                visual_comics.generate_panel(pid, panel_id, timeout=3600)
                redraw += 1
                done["ridisegnate"] += 1
            elif "resolution" in checks and panel["asset_id"]:
                up = float((info[panel_id].get("details") or {}).get("upscale_print") or 3)
                factor = min(4.0, max(2.0, math.ceil(up / 1.4 * 2) / 2))
                if _upscale(pid, panel, factor):
                    done["ingrandite"] += 1
        except Exception as e:  # noqa: BLE001
            done["errori"].append(getattr(e, "message", str(e))[:160])
    if done["ingrandite"] or done["ridisegnate"]:
        core.audit(pid, "visual_qa.repair", done)
    return done
