"""Uscite del fumetto (sez. 14.6).

- PDF di stampa: tavole a 300 dpi con abbondanza, TrimBox/BleedBox, crocini di taglio facoltativi nell'area di
  servizio (slug), RGB / CMYK / scala di grigi, controllo preflight dedicato.
- PDF digitale e CBZ: tavole rifilate a risoluzione schermo, copertina come prima pagina, ComicInfo.xml con
  lettura manga (YesAndRightToLeft) e doppie pagine marcate.
- Copertina: ebook e stampa (retro + dorso + fronte) riusando il modulo copertine del libro con il formato del fumetto.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from PIL import Image, ImageOps
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas

from . import comic_layout, comics, core, exporters, settings, watermarks
from .errors import InvalidInput

SLUG_MM = 10.0  # area di servizio attorno all'abbondanza per crocini e note
MARK_LEN_MM = 6.0


def safe(s):
    return "".join(c if c.isalnum() or c in " ._-" else "_" for c in s).strip() or "comic"


def _pages(pid):
    rows = core.rows("SELECT * FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,))
    if not rows:
        raise InvalidInput("Nessuna tavola disponibile: pianifica le tavole e genera le vignette")
    return rows


def rendered_pages(pid, mode="screen", dpi=None):
    """Compone tutte le tavole nella modalita richiesta. Restituisce [(page_no, path, report)]."""
    out = []
    for p in _pages(pid):
        r = comics.compose_report(pid, p["id"], mode, dpi)
        out.append((p["page_no"], Path(r["path"]), r))
    return out


def _latest_cover(pid, kind):
    c = core.one("SELECT * FROM covers WHERE project_id=? AND kind=? ORDER BY created_at DESC LIMIT 1", (pid, kind))
    if c:
        f = core.resolve(c["output_path"]) if c["output_path"] else None
        if f and f.exists():
            return f
    return None


def _watermarked(pid, path: Path, target: str) -> Path:
    wm = watermarks.active(pid, target)
    if not wm:
        return path
    tmp = path.parent / f".wm_{target}_{path.name}"
    watermarks.apply(path, wm, tmp)
    return tmp


# --------------------------------------------------------------------------- PDF di stampa
def _crop_marks(c, x0, y0, w, h, bleed):
    """Crocini di taglio sugli angoli del rifilo, fuori dall'abbondanza."""
    c.setLineWidth(0.25)
    c.setStrokeColorRGB(0, 0, 0)
    off = (bleed + 1.0) * mm
    ln = MARK_LEN_MM * mm
    for cx in (x0, x0 + w):
        for cy in (y0, y0 + h):
            sx = -1 if cx == x0 else 1
            sy = -1 if cy == y0 else 1
            c.line(cx + sx * off, cy, cx + sx * (off + ln), cy)  # orizzontale
            c.line(cx, cy + sy * off, cx, cy + sy * (off + ln))  # verticale


def export_print_pdf(pid, crop_marks: bool = True, color_mode: str | None = None, dpi: int | None = None) -> dict:
    m = comic_layout.meta(pid)
    color_mode = color_mode or m["color_mode"]
    if color_mode not in ("rgb", "cmyk", "grayscale"):
        raise InvalidInput("Colore: rgb, cmyk, grayscale")
    tw, th = comic_layout.page_size(pid)
    bleed = float(m["bleed_mm"])
    slug = SLUG_MM if crop_marks else 0.0
    pages = rendered_pages(pid, "print", dpi)
    p = core.project(pid)
    out = core.EX / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / (safe(p["title"]) + "_stampa.pdf")
    W, H = (tw + 2 * (bleed + slug)) * mm, (th + 2 * (bleed + slug)) * mm
    from . import typeset

    typeset.register_fonts()  # font incorporati anche nelle note dell'area di servizio
    part = f.with_name(f".{core.uid()[:8]}.{f.name}")  # scritto a parte e poi sostituito: mai un PDF a meta
    c = rl_canvas.Canvas(str(part), pagesize=(W, H), initialFontName="Montserrat")
    c.setTitle(p["title"])
    c.setAuthor(settings.get("author") or "")
    c.setCreator("Local AI Creative Studio")
    tmp_files = []
    for n, path, _ in pages:
        im = Image.open(path)
        if color_mode == "grayscale":
            im = im.convert("L")
        elif color_mode == "cmyk":
            im = im.convert("CMYK")  # conversione senza profilo ICC: vedi avviso nel preflight
        else:
            im = im.convert("RGB")
        tmp = out / f".print_{core.uid()[:8]}_{n:03}.jpg"  # nome unico: due export insieme non si pestano
        im.save(tmp, "JPEG", quality=95, dpi=im.info.get("dpi", (300, 300)))
        im.close()
        tmp_files.append(tmp)
        x0, y0 = slug * mm, slug * mm
        c.drawImage(str(tmp), x0, y0, width=(tw + 2 * bleed) * mm, height=(th + 2 * bleed) * mm)
        trim = ((slug + bleed) * mm, (slug + bleed) * mm, (slug + bleed + tw) * mm, (slug + bleed + th) * mm)
        c.setTrimBox(trim)
        c.setBleedBox((x0, y0, x0 + (tw + 2 * bleed) * mm, y0 + (th + 2 * bleed) * mm))
        if crop_marks:
            _crop_marks(c, trim[0], trim[1], tw * mm, th * mm, bleed)
            c.setFont("Montserrat", 5)
            c.setFillColorRGB(0, 0, 0)
            c.drawString(
                x0, 2.5 * mm, f"{p['title']} - tavola {n} - {tw}x{th} mm + {bleed} mm abbondanza - {color_mode.upper()}"
            )
        c.showPage()
    c.save()
    core.replace_file(part, f)
    for t in tmp_files:
        t.unlink(missing_ok=True)
    pre = preflight(f, (tw, th), bleed, pages, color_mode)
    d = exporters.register(
        pid,
        "comic_print_pdf",
        "Fumetto PDF stampa",
        f,
        {
            "pages": len(pages),
            "trim_mm": [tw, th],
            "bleed_mm": bleed,
            "crop_marks": crop_marks,
            "color": color_mode,
            "preflight": pre,
        },
    )
    d["preflight"] = pre
    return d


def preflight(path: Path, trim_mm, bleed_mm, pages=None, color_mode="rgb") -> dict:
    """Controlli di stampa: TrimBox/BleedBox, risoluzione effettiva, vignette ingrandite, testo, pagine."""
    from pypdf import PdfReader

    r = PdfReader(str(path))
    problems, warnings = [], []
    tw, th = trim_mm
    for i, pg in enumerate(r.pages, 1):
        t = pg.trimbox
        b = pg.bleedbox
        if abs(float(t.width) - tw * mm) > 1 or abs(float(t.height) - th * mm) > 1:
            problems.append(
                f"Tavola {i}: TrimBox {float(t.width) / mm:.1f}x{float(t.height) / mm:.1f} mm diverso da {tw}x{th} mm"
            )
            break
        if abs(float(b.width) - (tw + 2 * bleed_mm) * mm) > 1:
            problems.append(f"Tavola {i}: BleedBox senza abbondanza di {bleed_mm} mm")
            break
    if bleed_mm < 3:
        warnings.append(f"Abbondanza di {bleed_mm} mm: la maggior parte delle tipografie richiede almeno 3 mm")
    for n, _, rep in pages or []:
        if rep["dpi"] < 300:
            warnings.append(f"Tavola {n}: {rep['dpi']} dpi, per la stampa servono 300 dpi")
        for pn in rep["panels"]:
            if not pn["has_art"]:
                problems.append(f"Tavola {n}, vignetta {pn['panel_no']}: immagine mancante")
            elif pn.get("upscale", 1) > 1.5:
                warnings.append(
                    f"Tavola {n}, vignetta {pn['panel_no']}: immagine ingrandita x{pn['upscale']} (sgranata in stampa)"
                )
        for e in rep["elements"]:
            if e.get("overflow"):
                problems.append(f"Tavola {n}: testo che non entra nel balloon ({e['type']})")
            if e.get("outside_safe"):
                warnings.append(f"Tavola {n}: {e['type']} fuori dall'area di sicurezza (rischio taglio)")
    if color_mode == "cmyk":
        warnings.append(
            "CMYK convertito senza profilo ICC: per la stampa offset chiedi il profilo alla tipografia (es. FOGRA39)"
        )
    if color_mode == "rgb":
        warnings.append("PDF in RGB: va bene per la stampa digitale/print-on-demand, l'offset di solito chiede CMYK")
    n = len(r.pages)
    if n % 4:
        warnings.append(f"{n} tavole: per la spillatura serve un multiplo di 4 pagine (copertina esclusa)")
    return {"ok": not problems, "pages": n, "problems": problems, "warnings": warnings}


# --------------------------------------------------------------------------- PDF digitale e CBZ
def _digital_images(pid, target, dpi=None):
    pages = rendered_pages(pid, "screen", dpi)
    items = []
    cov = _latest_cover(pid, "ebook")
    if cov:
        items.append(("cover", cov, None))
    for n, path, rep in pages:
        items.append((n, _watermarked(pid, path, target), rep))
    return pages, items


def export_pdf(pid, dpi=None):
    """PDF digitale (lettura a schermo): tavole rifilate, copertina in testa se presente."""
    pages, items = _digital_images(pid, "pdf", dpi)
    images = [ImageOps.exif_transpose(Image.open(path)).convert("RGB") for _, path, _ in items]
    out = core.EX / pid
    p = core.project(pid)
    f = out / (safe(p["title"]) + ".pdf")
    res = float(pages[0][2]["dpi"])
    part = f.with_name(f".{core.uid()[:8]}.{f.name}")
    images[0].save(
        part,
        "PDF",
        save_all=True,
        append_images=images[1:],
        resolution=res,
        quality=90,
        title=p["title"],
        author=settings.get("author") or "",
    )
    for x in images:
        x.close()
    core.replace_file(part, f)
    return exporters.register(
        pid, "comic_pdf", "Fumetto PDF digitale", f, {"pages": len(pages), "dpi": res, "cover": items[0][0] == "cover"}
    )


def comic_info(pid, pages, has_cover) -> bytes:
    p = core.project(pid)
    m = comic_layout.meta(pid)
    root = ET.Element(
        "ComicInfo",
        {"xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance", "xmlns:xsd": "http://www.w3.org/2001/XMLSchema"},
    )
    ET.SubElement(root, "Title").text = p["title"]
    ET.SubElement(root, "Series").text = p["title"]
    ET.SubElement(root, "Number").text = "1"
    ET.SubElement(root, "Summary").text = p["concept"] or ""
    ET.SubElement(root, "Writer").text = settings.get("author") or ""
    ET.SubElement(root, "PageCount").text = str(len(pages) + (1 if has_cover else 0))
    ET.SubElement(root, "LanguageISO").text = (p.get("default_language") if isinstance(p, dict) else None) or "it"
    ET.SubElement(root, "Format").text = comic_layout.FORMATS[m["format"]][2]
    ET.SubElement(root, "BlackAndWhite").text = "Yes" if m["color_mode"] == "grayscale" else "No"
    ET.SubElement(root, "Manga").text = "YesAndRightToLeft" if m["reading_direction"] == "rtl" else "No"
    ET.SubElement(root, "Notes").text = "Creato con Local AI Creative Studio"
    pg = ET.SubElement(root, "Pages")
    idx = 0
    if has_cover:
        ET.SubElement(pg, "Page", {"Image": "0", "Type": "FrontCover"})
        idx = 1
    for n, _, rep in pages:
        a = {"Image": str(idx), "ImageWidth": str(rep["size_px"][0]), "ImageHeight": str(rep["size_px"][1])}
        page = core.one("SELECT layout_json FROM comic_pages WHERE project_id=? AND page_no=?", (pid, n))
        if json.loads((page or {}).get("layout_json") or "{}").get("spread"):
            a["DoublePage"] = "True"
        ET.SubElement(pg, "Page", a)
        idx += 1
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def export_cbz(pid, dpi=None):
    pages, items = _digital_images(pid, "cbz", dpi)
    has_cover = items[0][0] == "cover"
    out = core.EX / pid
    p = core.project(pid)
    f = out / (safe(p["title"]) + ".cbz")
    part = f.with_name(f".{core.uid()[:8]}.{f.name}")
    with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("ComicInfo.xml", comic_info(pid, pages, has_cover))
        for i, (_, path, _) in enumerate(items):
            z.write(path, f"{i:04}{path.suffix.lower()}")
    core.replace_file(part, f)
    return exporters.register(
        pid,
        "comic_cbz",
        "Fumetto CBZ",
        f,
        {"pages": len(pages), "cover": has_cover, "mime": "application/vnd.comicbook+zip"},
    )


# --------------------------------------------------------------------------- copertina
def make_cover(pid, kind="ebook", art_asset_id=None, text_color="#FFFFFF", back_color="#1d2b44") -> dict:
    from . import cover

    if not art_asset_id:  # predefinita: la prima vignetta della prima tavola
        a = core.one(
            "SELECT p.asset_id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id "
            "WHERE g.project_id=? AND p.asset_id IS NOT NULL ORDER BY g.page_no,p.panel_no LIMIT 1",
            (pid,),
        )
        art_asset_id = a["asset_id"] if a else None
    if kind == "ebook":
        return cover.ebook_cover(pid, art_asset_id, text_color)
    n = len(_pages(pid))
    return cover.print_cover(pid, n + n % 2, art_asset_id, text_color, back_color, paper="coated")


def export_all(pid, dpi=None, print_pdf=True):
    r = {"pdf": export_pdf(pid, dpi), "cbz": export_cbz(pid, dpi)}
    if print_pdf:
        r["print_pdf"] = export_print_pdf(pid)
    return r
