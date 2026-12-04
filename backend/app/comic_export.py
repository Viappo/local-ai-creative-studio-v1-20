from pathlib import Path
from PIL import Image, ImageOps
import zipfile, html, xml.etree.ElementTree as ET
from . import settings, core, comics, exporters


def rendered_pages(pid):
    out = []
    for p in core.rows("SELECT id,page_no FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,)):
        f = core.EX / pid / f'comic_page_{p["page_no"]:03}.jpg'
        if not f.exists():
            f = comics.compose(pid, p["id"])
        out.append((p["page_no"], f))
    return out


def export_pdf(pid, dpi=150):
    pages = rendered_pages(pid)
    if not pages:
        raise ValueError("Nessuna tavola disponibile")
    images = []
    for _, path in pages:
        from . import watermarks

        wm = watermarks.active(pid, "pdf")
        src = path
        if wm:
            tmp = core.EX / pid / (".wm_pdf_" + path.name)
            watermarks.apply(path, wm, tmp)
            src = tmp
        im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
        images.append(im)
    out = core.EX / pid
    out.mkdir(parents=True, exist_ok=True)
    p = core.project(pid)
    f = out / (safe(p["title"]) + ".pdf")
    images[0].save(f, "PDF", save_all=True, append_images=images[1:], resolution=float(dpi), quality=92)
    [x.close() for x in images]
    return exporters.register(pid, "comic_pdf", "Comic PDF", f, {"pages": len(pages), "dpi": dpi})


def export_cbz(pid):
    pages = rendered_pages(pid)
    if not pages:
        raise ValueError("Nessuna tavola disponibile")
    out = core.EX / pid
    out.mkdir(parents=True, exist_ok=True)
    p = core.project(pid)
    f = out / (safe(p["title"]) + ".cbz")
    root = ET.Element("ComicInfo")
    ET.SubElement(root, "Title").text = p["title"]
    ET.SubElement(root, "Writer").text = settings.get("author") or ""
    ET.SubElement(root, "Summary").text = p["concept"]
    ET.SubElement(root, "PageCount").text = str(len(pages))
    ET.SubElement(root, "LanguageISO").text = p.get("default_language", "it") if isinstance(p, dict) else "it"
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    with zipfile.ZipFile(f, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("ComicInfo.xml", xml)
        for n, path in pages:
            from . import watermarks

            wm = watermarks.active(pid, "cbz")
            src = path
            if wm:
                tmp = core.EX / pid / (".wm_cbz_" + path.name)
                watermarks.apply(path, wm, tmp)
                src = tmp
            z.write(src, f"{n:04}.jpg")
    return exporters.register(
        pid, "comic_cbz", "Comic CBZ", f, {"pages": len(pages), "mime": "application/vnd.comicbook+zip"}
    )


def export_all(pid, dpi=150):
    return {"pdf": export_pdf(pid, dpi), "cbz": export_cbz(pid)}


def safe(s):
    return "".join(c if c.isalnum() or c in " ._-" else "_" for c in s).strip() or "comic"
