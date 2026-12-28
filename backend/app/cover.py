"""Cover Designer (sez. 14, valido per libro e fumetto): copertina ebook e copertina di stampa.

Ebook: JPEG 1600x2560 (rapporto 1:1,6) con illustrazione, velatura per la leggibilita e titolo adattato.
Stampa: PDF unico RETRO | DORSO | FRONTE con abbondanza (bleed) di 3 mm, dorso calcolato dalle pagine e dalla
carta, sinossi sul retro, area bianca per il codice a barre ISBN, testo del dorso solo se lo spessore lo consente.
Preflight: risoluzione effettiva dell'illustrazione (>= 300 dpi), dimensioni, font incorporati.
"""

from __future__ import annotations

import io
import json
import textwrap

from PIL import Image, ImageDraw, ImageFont, ImageOps
from reportlab.lib.colors import Color, HexColor
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from . import book, core, settings, typeset
from .errors import InvalidInput

FONTS = typeset.FONTS
PAPER_MM_PER_PAGE = {"white": 0.0572, "cream": 0.0635, "coated": 0.0508}  # valori tipici print-on-demand
BLEED = 3.0
BARCODE = (50.8, 30.5)  # mm, area standard EAN-13 con margine


def spine_mm(pages: int, paper: str = "cream") -> float:
    return round(pages * PAPER_MM_PER_PAGE.get(paper, 0.0635), 2)


def _font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


def _fit_lines(draw, text, font_name, max_w, max_size, min_size=24, max_lines=4):
    """Dimensione massima a cui il testo sta in max_w su al piu max_lines righe."""
    size = max_size
    while size >= min_size:
        f = _font(font_name, size)
        avg = draw.textlength("abcdefghijklmnopqrstuvwxyz", font=f) / 26
        wrap = max(4, int(max_w / max(1, avg)))
        lines = textwrap.wrap(text, wrap)
        if len(lines) <= max_lines and all(draw.textlength(l, font=f) <= max_w for l in lines):
            return f, lines
        size -= 4
    f = _font(font_name, min_size)
    return f, textwrap.wrap(text, max(4, int(max_w / (min_size * 0.5))))[:max_lines]


def _art(art_asset_id, size, fallback_colors=("#1d2b44", "#6b2737")):
    W, H = size
    if art_asset_id:
        a = core.one("SELECT * FROM assets WHERE id=?", (art_asset_id,))
        if not a:
            raise InvalidInput("Illustrazione di copertina non trovata")
        img = Image.open(core.resolve(a["path"])).convert("RGB")
        return ImageOps.fit(img, (W, H), Image.LANCZOS), img.size
    grad = Image.linear_gradient("L").resize((W, H))
    c1, c2 = Image.new("RGB", (W, H), fallback_colors[0]), Image.new("RGB", (W, H), fallback_colors[1])
    return Image.composite(c2, c1, grad), None


def _overlay(img, top=True, bottom=True):
    W, H = img.size
    shade = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(shade)
    for y in range(H):
        a = 0
        if top and y < H * 0.42:
            a = int(170 * (1 - y / (H * 0.42)))
        if bottom and y > H * 0.72:
            a = max(a, int(190 * ((y - H * 0.72) / (H * 0.28))))
        d.line([(0, y), (W, y)], fill=a)
    black = Image.new("RGB", (W, H), "black")
    return Image.composite(black, img, shade)


def front_image(
    title,
    subtitle,
    author,
    art_asset_id=None,
    size=(1600, 2560),
    text_color="#FFFFFF",
    title_font="Montserrat_700Bold.ttf",
):
    img, art_px = _art(art_asset_id, size)
    img = _overlay(img)
    d = ImageDraw.Draw(img)
    W, H = size
    margin = int(W * 0.08)
    f, lines = _fit_lines(d, title.upper(), title_font, W - 2 * margin, int(W * 0.13), int(W * 0.04))
    y = int(H * 0.07)
    for l in lines:
        tw = d.textlength(l, font=f)
        d.text(((W - tw) / 2, y), l, font=f, fill=text_color)
        y += int(f.size * 1.12)
    if subtitle:
        fs_, sl = _fit_lines(d, subtitle, "EBGaramond_400Regular_Italic.ttf", W - 2 * margin, int(W * 0.05), 20, 2)
        y += int(W * 0.015)
        for l in sl:
            d.text(((W - d.textlength(l, font=fs_)) / 2, y), l, font=fs_, fill=text_color)
            y += int(fs_.size * 1.2)
    if author:
        fa, al = _fit_lines(d, author.upper(), "Montserrat_600SemiBold.ttf", W - 2 * margin, int(W * 0.055), 20, 2)
        y = H - int(H * 0.07) - len(al) * int(fa.size * 1.15)
        for l in al:
            d.text(((W - d.textlength(l, font=fa)) / 2, y), l, font=fa, fill=text_color)
            y += int(fa.size * 1.15)
    return img, art_px


def ebook_cover(pid, art_asset_id=None, text_color="#FFFFFF") -> dict:
    p = core.require_project(pid)
    m = book.meta(pid) if p["kind"] == "book" else {"subtitle": "", "author": settings.get("author") or ""}
    img, art_px = front_image(
        p["title"],
        m.get("subtitle", ""),
        m.get("author") or settings.get("author") or "",
        art_asset_id,
        text_color=text_color,
    )
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / "copertina_ebook.jpg"
    img.save(f, "JPEG", quality=92, dpi=(300, 300))
    warnings = []
    if art_px and (art_px[0] < 1600 or art_px[1] < 2560):
        warnings.append(f"Illustrazione {art_px[0]}x{art_px[1]} px ingrandita: per l'ebook servono almeno 1600x2560 px")
    _record(
        pid,
        "ebook",
        {"text_color": text_color},
        art_asset_id,
        f,
        {"ok": True, "warnings": warnings, "size_px": list(img.size)},
    )
    return {"path": core.relpath(f), "warnings": warnings}


def print_cover(pid, pages: int, art_asset_id=None, text_color="#FFFFFF", back_color="#1d2b44", paper=None) -> dict:
    """Copertina di stampa completa (retro + dorso + fronte) in PDF vettoriale con illustrazione raster."""
    typeset.register_fonts()
    p = core.require_project(pid)
    m = book.meta(pid)
    if p["kind"] == "comic":  # fumetto: formato dalla gabbia, carta patinata
        from . import comic_layout

        tw, th = comic_layout.page_size(pid)
        paper = paper or "coated"
    else:
        tw, th = book.TRIM_SIZES[m["trim_size"]]
        paper = paper or m["paper"]
    sp = spine_mm(pages, paper)
    W = (2 * tw + sp + 2 * BLEED) * mm
    H = (th + 2 * BLEED) * mm
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / "copertina_stampa.pdf"
    c = rl_canvas.Canvas(str(f), pagesize=(W, H), initialFontName="Garamond")
    c.setTitle(p["title"] + " - copertina")
    # fondo continuo
    c.setFillColor(HexColor(back_color))
    c.rect(0, 0, W, H, stroke=0, fill=1)
    # fronte: illustrazione a 300 dpi sull'area fronte + abbondanza
    front_w_mm, front_h_mm = tw + BLEED, th + 2 * BLEED
    px = (int(front_w_mm / 25.4 * 300), int(front_h_mm / 25.4 * 300))
    img, art_px = front_image(
        p["title"],
        m["subtitle"],
        m["author"] or settings.get("author") or "",
        art_asset_id,
        size=px,
        text_color=text_color,
    )
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=93)
    buf.seek(0)
    x_front = (BLEED + tw + sp) * mm
    c.drawImage(ImageReader(buf), x_front, 0, width=front_w_mm * mm, height=front_h_mm * mm)
    # dorso
    tc = HexColor(text_color)
    if sp >= 6:
        c.saveState()
        c.translate((BLEED + tw + sp / 2) * mm, H / 2)
        c.rotate(-90)
        c.setFillColor(tc)
        size = min(sp * 0.55, 14) * mm / mm * 2.2
        c.setFont("Montserrat-SemiBold", min(size, 16))
        spine_text = p["title"].upper() + (f"   {m['author'].upper()}" if m["author"] else "")
        c.drawCentredString(0, -min(size, 16) / 3, spine_text[:80])
        c.restoreState()
    # retro: sinossi e area codice a barre
    c.setFillColor(tc)
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Frame, Paragraph

    syn = m["synopsis"] or m["premise"] or p["concept"]
    style = ParagraphStyle("syn", fontName="Garamond", fontSize=11.5, leading=15.5, textColor=tc)
    fr = Frame(
        (BLEED + 15) * mm, (BLEED + BARCODE[1] + 22) * mm, (tw - 30) * mm, (th - BARCODE[1] - 45) * mm, showBoundary=0
    )
    fr.addFromList([Paragraph(_esc(syn).replace("\n", "<br/>"), style)], c)
    bx, by = (BLEED + tw - 15 - BARCODE[0]) * mm, (BLEED + 15) * mm
    c.setFillColor(Color(1, 1, 1))
    c.rect(bx, by, BARCODE[0] * mm, BARCODE[1] * mm, stroke=0, fill=1)
    c.setFillColor(Color(0.4, 0.4, 0.4))
    c.setFont("Montserrat", 6.5)
    c.drawCentredString(
        bx + BARCODE[0] * mm / 2,
        by + BARCODE[1] * mm / 2,
        ("ISBN " + m["isbn"]) if m["isbn"] else "Area codice a barre ISBN",
    )
    if m["publisher"]:
        c.setFillColor(tc)
        c.setFont("Montserrat", 8)
        c.drawString((BLEED + 15) * mm, (BLEED + 18) * mm, m["publisher"])
    c.showPage()
    c.save()
    warnings = []
    if art_px:
        eff = min(art_px[0] / (front_w_mm / 25.4), art_px[1] / (front_h_mm / 25.4))
        if eff < 290:
            warnings.append(
                f"Risoluzione effettiva dell'illustrazione {eff:.0f} dpi (< 300): in stampa puo risultare sgranata"
            )
    if sp < 6:
        warnings.append(f"Dorso di {sp} mm: troppo sottile per il testo, lasciato vuoto")
    pre = typeset.preflight_pdf(f, (2 * tw + sp, th), bleed_mm=BLEED)
    pre["warnings"] = [w for w in pre["warnings"] if "pagine" not in w] + warnings
    info = {
        "spine_mm": sp,
        "pages": pages,
        "paper": paper,
        "size_mm": [round(2 * tw + sp + 2 * BLEED, 2), th + 2 * BLEED],
        "bleed_mm": BLEED,
    }
    _record(pid, "print", {**info, "text_color": text_color, "back_color": back_color}, art_asset_id, f, pre)
    return {"path": core.relpath(f), **info, "preflight": pre}


def _esc(s):
    import html

    return html.escape(s or "")


def _record(pid, kind, settings_, art, path, pre):
    from . import dependencies

    cid = core.uid()
    dependencies.link(pid, "book_meta", pid, "cover", cid, aspect="text")
    if art:
        dependencies.link(pid, "cover_art", art, "cover", cid, aspect="visual")
    core.exec(
        "INSERT INTO covers VALUES(?,?,?,?,?,?,?,?)",
        (
            cid,
            pid,
            kind,
            json.dumps(settings_, ensure_ascii=False),
            art,
            core.relpath(path),
            json.dumps(pre, ensure_ascii=False),
            core.now(),
        ),
    )


def generate_art(pid, prompt=None, timeout=900, values=None):
    """Illustrazione di copertina con il workflow immagini predefinito (ComfyUI, SDXL), formato verticale."""
    from . import workflow_library

    p = core.require_project(pid)
    m = book.meta(pid) if p["kind"] == "book" else {"genre": p["style"], "logline": p["concept"]}
    wf = workflow_library.default_for("comic_panel", pid)
    from . import visual_comics

    graph = json.loads(wf["workflow_json"])  # 1.47: con un riferimento (variante IP-Adapter) si passa il volto vero
    if visual_comics.apply_identity_controls(pid, graph, json.loads(wf["bindings_json"] or "{}")):
        visual_comics._tame_identity(graph, 1)
        wf = {**wf, "workflow_json": json.dumps(graph)}
    prompt = prompt or (
        f"book cover illustration, {m.get('genre') or p['style']}, {m.get('logline') or p['concept']}, "
        "cinematic lighting, highly detailed, professional cover art, no text, no letters"
    )
    r = workflow_library.run(
        pid,
        wf,
        {
            "prompt": prompt,
            "negative_prompt": "text, letters, watermark, logo, signature, frame, border",
            "width": 832,
            "height": 1216,
            **(values or {}),
        },
        timeout=timeout,
        asset_name="copertina_arte",
        extra_meta={"kind": "cover_art"},
    )
    return r["assets"][0]


def latest(pid):
    return core.rows("SELECT * FROM covers WHERE project_id=? ORDER BY created_at DESC LIMIT 10", (pid,))
