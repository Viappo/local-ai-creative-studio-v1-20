"""Impaginazione editoriale del libro (PDF per la stampa) e preflight.

- formati editoriali (15x21, A5, 6x9 in, ...), margini speculari con rilegatura che cresce con lo spessore
- frontespizio, colophon/copyright, dedica, indice con numeri di pagina
- ogni capitolo inizia su pagina dispari (recto), testatine (titolo libro a sinistra, capitolo a destra)
- numeri di pagina esterni, nessun numero sulle aperture di capitolo
- font OFL incorporati (EB Garamond), testo giustificato con sillabazione assente ma controllo vedove/orfane
- preflight: dimensioni pagina, font incorporati, numero pagine, capitoli presenti
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Spacer
from reportlab.platypus import Image as RLImage
from reportlab.platypus.flowables import Flowable
from reportlab.platypus.tableofcontents import TableOfContents

from . import book, core

FONTS = core.ROOT / "assets" / "fonts"
_registered = False


def register_fonts():
    global _registered
    if _registered:
        return
    for name, file in {
        "Garamond": "EBGaramond_400Regular.ttf",
        "Garamond-Italic": "EBGaramond_400Regular_Italic.ttf",
        "Garamond-SemiBold": "EBGaramond_600SemiBold.ttf",
        "Garamond-Bold": "EBGaramond_700Bold.ttf",
        "Garamond-BoldItalic": "EBGaramond_700Bold_Italic.ttf",
        "Montserrat": "Montserrat_400Regular.ttf",
        "Montserrat-SemiBold": "Montserrat_600SemiBold.ttf",
        "Montserrat-Bold": "Montserrat_700Bold.ttf",
        "CourierPrime": "CourierPrime_400Regular.ttf",
        "CourierPrime-Bold": "CourierPrime_700Bold.ttf",
        "CourierPrime-Italic": "CourierPrime_400Italic.ttf",
    }.items():
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFontFamily(
        "Garamond", normal="Garamond", bold="Garamond-Bold", italic="Garamond-Italic", boldItalic="Garamond-BoldItalic"
    )
    _registered = True


class BlankMarker(Flowable):
    """Pagina volutamente bianca: niente testatina ne numero."""

    width = height = 0

    def draw(self):
        pass


class ChapterMarker(Flowable):
    """Segnaposto invisibile: registra titolo e numero del capitolo per testatine e indice."""

    def __init__(self, number, title):
        super().__init__()
        self.number, self.title = number, title
        self.width = self.height = 0

    def draw(self):
        pass


def _illustration(path, max_w, max_h):
    from PIL import Image as PILImage

    with PILImage.open(path) as im:
        w, h = im.size
    k = min(max_w / w, max_h / h)
    img = RLImage(str(path), width=w * k, height=h * k)
    img.hAlign = "CENTER"
    return img


def margins(trim_w_mm, pages):
    gutter = 13 if pages < 150 else 16 if pages < 300 else 19 if pages < 500 else 22
    return {"inner": gutter, "outer": 13, "top": 17, "bottom": 19}


def build_pdf(pid, out_path: Path, chapters=None, settings_override=None, pad_to: int = 4) -> dict:
    register_fonts()
    m = {**book.meta(pid), **(settings_override or {})}
    p = core.project(pid)
    chs = chapters if chapters is not None else [c for c in book.chapters(pid, with_text=True) if c["text"].strip()]
    if not chs:
        from .errors import InvalidInput

        raise InvalidInput("Nessun capitolo scritto da impaginare")
    tw, th = book.TRIM_SIZES[m["trim_size"]]
    W, H = tw * mm, th * mm
    est_pages = sum(book.words(c["text"]) for c in chs) / 330 + 8
    mg = margins(tw, est_pages)
    fs = float(m["body_font_size"] or 11)
    title = p["title"]
    author = m["author"] or ""

    body = ParagraphStyle(
        "body",
        fontName="Garamond",
        fontSize=fs,
        leading=fs * 1.32,
        alignment=TA_JUSTIFY,
        firstLineIndent=fs * 1.2,
        allowWidows=0,
        allowOrphans=0,
        splitLongWords=1,
    )
    first = ParagraphStyle("first", parent=body, firstLineIndent=0)
    scene = ParagraphStyle(
        "scene", parent=body, alignment=TA_CENTER, firstLineIndent=0, spaceBefore=fs * 0.6, spaceAfter=fs * 0.6
    )
    ch_num = ParagraphStyle(
        "chnum", fontName="Garamond-Italic", fontSize=fs * 1.1, alignment=TA_CENTER, leading=fs * 1.6
    )
    ch_title = ParagraphStyle(
        "chtitle",
        fontName="Garamond-SemiBold",
        fontSize=fs * 1.9,
        leading=fs * 2.4,
        alignment=TA_CENTER,
        spaceAfter=fs * 2.5,
    )
    centered = ParagraphStyle("c", fontName="Garamond", fontSize=fs, leading=fs * 1.4, alignment=TA_CENTER)
    small = ParagraphStyle("s", fontName="Garamond", fontSize=fs * 0.8, leading=fs * 1.05, alignment=TA_LEFT)
    toc_title = ParagraphStyle(
        "tt", fontName="Garamond-SemiBold", fontSize=fs * 1.6, alignment=TA_CENTER, spaceAfter=fs * 2
    )

    class Doc(BaseDocTemplate):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.chapter_starts = {}
            self.current_chapter = ""
            self.no_folio = set()

        def beforeDocument(self):
            # multiBuild esegue piu passaggi: lo stato va azzerato a ogni passaggio
            self.chapter_starts, self.current_chapter, self.no_folio = {}, "", set()

        def afterFlowable(self, f):
            if isinstance(f, BlankMarker):
                self.no_folio.add(self.page)
                return
            if isinstance(f, ChapterMarker):
                pg = self.page
                self.chapter_starts[f.number] = pg
                self.current_chapter = f.title
                self.no_folio.add(pg)
                self.notify("TOCEntry", (0, f"{f.number}. {html.escape(f.title)}", pg))

    pages_marker = {"front_end": 0}

    def frame(odd):
        left = (mg["inner"] if odd else mg["outer"]) * mm
        return Frame(
            left,
            mg["bottom"] * mm,
            W - (mg["inner"] + mg["outer"]) * mm,
            H - (mg["top"] + mg["bottom"]) * mm,
            id="odd" if odd else "even",
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )

    def decorate(canv, doc):
        pg = doc.page
        if pg <= pages_marker["front_end"] or pg in doc.no_folio:
            return
        canv.saveState()
        canv.setFont("Garamond-Italic", fs * 0.82)
        y_head = H - (mg["top"] - 7) * mm
        y_foot = (mg["bottom"] - 9) * mm
        odd = pg % 2 == 1
        if odd:
            if doc.current_chapter:
                canv.drawRightString(W - mg["outer"] * mm, y_head, doc.current_chapter[:70])
            canv.setFont("Garamond", fs * 0.9)
            canv.drawRightString(W - mg["outer"] * mm, y_foot, str(pg))
        else:
            canv.drawString(mg["outer"] * mm, y_head, title[:70])
            canv.setFont("Garamond", fs * 0.9)
            canv.drawString(mg["outer"] * mm, y_foot, str(pg))
        canv.restoreState()

    def make_story(blank_before, tail=0):
        st = []
        # occhiello (p.1), retro bianco (p.2), frontespizio (p.3), colophon (p.4)
        st += [
            Spacer(1, H * 0.25),
            Paragraph(html.escape(title), ParagraphStyle("o", parent=centered, fontSize=fs * 1.4)),
            PageBreak(),
            Spacer(1, 1),
            PageBreak(),
        ]
        st += [Spacer(1, H * 0.12)]
        if author:
            st.append(Paragraph(html.escape(author), ParagraphStyle("a", parent=centered, fontSize=fs * 1.3)))
        st += [
            Spacer(1, fs * 3),
            Paragraph(
                html.escape(title),
                ParagraphStyle("t", parent=centered, fontName="Garamond-SemiBold", fontSize=fs * 2.6, leading=fs * 3.1),
            ),
        ]
        if m.get("subtitle"):
            st += [
                Spacer(1, fs),
                Paragraph(
                    html.escape(m["subtitle"]),
                    ParagraphStyle("st", parent=centered, fontName="Garamond-Italic", fontSize=fs * 1.3),
                ),
            ]
        if m.get("publisher"):
            st += [Spacer(1, H * 0.35), Paragraph(html.escape(m["publisher"]), centered)]
        st.append(PageBreak())
        col = [
            f"{html.escape(title)}" + (f" - {html.escape(author)}" if author else ""),
            html.escape(m.get("edition") or ""),
        ]
        if m.get("copyright_text"):
            col.append(html.escape(m["copyright_text"]))
        elif author:
            col.append(f"Copyright {core.now()[:4]} {html.escape(author)}. Tutti i diritti riservati.")
        if m.get("isbn"):
            col.append("ISBN " + html.escape(m["isbn"]))
        if m.get("publisher"):
            col.append(html.escape(m["publisher"]))
        st += [Spacer(1, H * 0.55)] + [Paragraph(x, small) for x in col if x] + [PageBreak()]
        if m.get("dedication"):
            st += [
                Spacer(1, H * 0.25),
                Paragraph("<i>" + html.escape(m["dedication"]) + "</i>", centered),
                PageBreak(),
                Spacer(1, 1),
                PageBreak(),
            ]
        toc = TableOfContents()
        toc.levelStyles = [ParagraphStyle("toc0", fontName="Garamond", fontSize=fs, leading=fs * 1.5, leftIndent=0)]
        from reportlab.platypus import TableStyle

        toc.tableStyle = TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), "Garamond", fs),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ]
        )
        st += [Paragraph("Indice", toc_title), toc]
        for c in chs:
            st.append(PageBreak())
            if blank_before.get(c["number"]):
                st += [BlankMarker(), PageBreak()]
            st += [
                ChapterMarker(c["number"], c["title"]),
                Spacer(1, H * 0.12),
                Paragraph(f"Capitolo {c['number']}", ch_num),
            ]
            if not re.fullmatch(r"(Capitolo|Chapter)\s*\d+", c["title"].strip()):
                st.append(Paragraph(html.escape(c["title"]), ch_title))
            else:
                st.append(Spacer(1, fs * 2.5))
            if c.get("illustration_path") and Path(c["illustration_path"]).exists():
                st.append(_illustration(c["illustration_path"], W - (mg["inner"] + mg["outer"]) * mm, H * 0.42))
                st.append(Spacer(1, fs * 1.2))
            first_para = True
            for para in book._paras(c["text"]):
                if re.fullmatch(r"[*#\s]{1,9}|(\* ?){3}", para):
                    st.append(Paragraph("*&nbsp;&nbsp;*&nbsp;&nbsp;*", scene))
                    first_para = True
                    continue
                txt = html.escape(para).replace("\n", "<br/>")
                st.append(Paragraph(txt, first if first_para else body))
                first_para = False
        for _ in range(tail):  # pagine bianche finali per arrivare a un multiplo di 4 (segnature di stampa)
            st += [PageBreak(), BlankMarker()]
        return st

    def build(blank_before, tail=0):
        from reportlab import rl_config

        rl_config.canvas_basefontname = "Garamond"  # evita il riferimento a Helvetica non incorporato
        d = Doc(
            str(out_path),
            pagesize=(W, H),
            title=title,
            author=author,
            subject=m.get("logline") or "",
            creator="Local AI Creative Studio",
            leftMargin=0,
            rightMargin=0,
            topMargin=0,
            bottomMargin=0,
            initialFontName="Garamond",
            initialFontSize=fs,
        )
        d.addPageTemplates(
            [
                PageTemplate(id="odd", frames=[frame(True)], onPageEnd=decorate, autoNextPageTemplate="even"),
                PageTemplate(id="even", frames=[frame(False)], onPageEnd=decorate, autoNextPageTemplate="odd"),
            ]
        )
        pages_marker["front_end"] = 4 + (2 if m.get("dedication") else 0)
        d.multiBuild(make_story(blank_before, tail))
        return d

    # 1a impaginazione senza pagine bianche: la lunghezza di ogni capitolo non dipende da dove inizia
    # (gabbie identiche su pagine pari e dispari), quindi le bianche necessarie si calcolano in un passaggio.
    doc = build({})
    starts = [doc.chapter_starts[c["number"]] for c in chs]
    blank_before, shift = {}, 0
    for k, c in enumerate(chs):
        cur = starts[k] + shift
        if cur % 2 == 0:
            blank_before[c["number"]] = True
            shift += 1
    if blank_before:
        doc = build(blank_before)
        for _ in range(3):  # verifica (es. indice cresciuto di una pagina): correzione mirata
            bad = [c["number"] for c in chs if doc.chapter_starts[c["number"]] % 2 == 0]
            if not bad:
                break
            n = bad[0]
            blank_before[n] = not blank_before.get(n, False)
            doc = build(blank_before)
    if pad_to and doc.page % pad_to:
        doc = build(blank_before, pad_to - doc.page % pad_to)
    return {
        "pages": doc.page,
        "chapter_starts": dict(doc.chapter_starts),
        "trim_mm": [tw, th],
        "margins_mm": mg,
        "font_size": fs,
    }


def preflight_pdf(path: Path, trim_mm, expected_chapters: int | None = None, bleed_mm: float = 0) -> dict:
    """Controlli di stampa: formato pagina, font incorporati, pagine, capitoli."""
    from pypdf import PdfReader

    r = PdfReader(str(path))
    problems, warnings = [], []
    w_exp, h_exp = (trim_mm[0] + 2 * bleed_mm) * mm, (trim_mm[1] + 2 * bleed_mm) * mm
    for i, pg in enumerate(r.pages, 1):
        w, h = float(pg.mediabox.width), float(pg.mediabox.height)
        if abs(w - w_exp) > 1 or abs(h - h_exp) > 1:
            problems.append(f"Pagina {i}: formato {w / mm:.1f}x{h / mm:.1f} mm diverso da {trim_mm[0]}x{trim_mm[1]} mm")
            break
    fonts, not_embedded = set(), set()
    for pg in r.pages:
        res = pg.get("/Resources") or {}
        for f in (res.get("/Font") or {}).values():
            f = f.get_object()
            name = str(f.get("/BaseFont"))
            fonts.add(name)
            desc = f.get("/FontDescriptor")
            if f.get("/Subtype") == "/Type0":
                desc = f["/DescendantFonts"][0].get_object().get("/FontDescriptor")
            desc = desc.get_object() if desc else {}
            if not any(k in desc for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                not_embedded.add(name)
    if not_embedded:
        problems.append("Font non incorporati: " + ", ".join(sorted(not_embedded)))
    n = len(r.pages)
    if n % 2:
        warnings.append(f"Numero di pagine dispari ({n}): la tipografia aggiungera una pagina bianca")
    if n % 4:
        warnings.append(f"{n} pagine: molti stampatori richiedono un multiplo di 4 (segnature)")
    if expected_chapters is not None:
        text = " ".join((pg.extract_text() or "") for pg in r.pages[: min(n, 12)])
        if "Indice" not in text:
            warnings.append("Indice non trovato nelle prime pagine")
    return {"ok": not problems, "pages": n, "problems": problems, "warnings": warnings, "fonts": sorted(fonts)}
