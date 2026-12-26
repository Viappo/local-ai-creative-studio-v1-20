"""Deliverable finali. Nessun output dimostrativo: se manca il contenuto reale lo si dichiara."""

from __future__ import annotations

import html
import json
import re
import zipfile
from pathlib import Path

from . import core, quality, settings
from .errors import InvalidInput, NotImplementedYet


def register(pid, typ, title, path, meta=None, sources=None):
    t = core.now()
    rel = core.relpath(Path(path))
    old = core.one("SELECT id FROM deliverables WHERE project_id=? AND type=? AND path=? ORDER BY created_at DESC "
                   "LIMIT 1", (pid, typ, rel))
    if old:
        # 1.43: lo stesso file riesportato (rendering, controllo qualita, esportazione) e la stessa consegna aggiornata,
        # non una riga in piu: prima il fumetto mostrava ogni tavola tre volte tra le consegne
        i = old["id"]
        core.exec("UPDATE deliverables SET title=?,status='ready',version=version+1,metadata_json=?,updated_at=? "
                  "WHERE id=?", (title, json.dumps(meta or {}, ensure_ascii=False), t, i))
    else:
        i = core.uid()
        core.exec(
            "INSERT INTO deliverables VALUES(?,?,?,?,?,?,?,?,?,?)",
            (i, pid, typ, title, "ready", rel, 1, json.dumps(meta or {}, ensure_ascii=False), t, t),
        )
    from . import dependencies

    try:
        for st, sid in sources if sources is not None else _auto_sources(pid, typ, meta or {}):
            dependencies.link(pid, st, sid, "deliverable", i, "review")
    except Exception:  # noqa: BLE001 - le dipendenze non devono mai bloccare un export
        pass
    return core.one("SELECT * FROM deliverables WHERE id=?", (i,))


def _auto_sources(pid, typ, meta) -> list[tuple[str, str]]:
    """Da cosa e fatto un export: se una di queste fonti cambia o viene rigenerata, l'export va rifatto (sez. 21)."""
    q = None
    if typ.startswith("book_") or typ == "godot_project":
        q = (
            "narrative_node",
            "SELECT id FROM narrative_nodes WHERE project_id=? AND status NOT IN ('archived')"
            + (" AND type='chapter'" if typ.startswith("book_") else ""),
        )
    elif typ.startswith("comic_"):
        q = ("comic_panel", "SELECT p.id FROM comic_panels p JOIN comic_pages g ON g.id=p.page_id WHERE g.project_id=?")
    elif typ in ("video_master", "video_preview"):
        q = (
            "video_shot",
            "SELECT s.id FROM video_shots s JOIN media_clips c ON c.asset_id=s.asset_id JOIN "
            "media_timelines t ON t.id=c.timeline_id WHERE s.project_id=? AND t.project_id=s.project_id",
        )
    elif typ == "animatic":
        q = ("video_shot", "SELECT id FROM video_shots WHERE project_id=?")
    elif typ.startswith("screenplay_"):
        q = ("screenplay_scene", "SELECT id FROM screenplay_scenes WHERE project_id=?")
    elif typ == "storyboard_pdf":
        q = ("storyboard_frame", "SELECT id FROM video_shots WHERE project_id=? AND storyboard_asset_id IS NOT NULL")
    elif typ == "background_bible":
        q = ("anim_background", "SELECT id FROM anim_backgrounds WHERE project_id=? AND asset_id IS NOT NULL")
    elif typ == "character_model_sheet" and meta.get("character_id"):
        return [
            ("anim_sheet", r["id"])
            for r in core.rows(
                "SELECT id FROM anim_sheets WHERE project_id=? AND character_id=?", (pid, meta["character_id"])
            )
        ]
    elif typ in ("audio_master_wav", "audio_master_mp3"):
        q = ("voice_take", "SELECT id FROM voice_takes WHERE project_id=? AND status='approved'")
    if not q:
        return []
    return [(q[0], r["id"]) for r in core.rows(q[1], (pid,))]


def safe(s):
    return "".join(c if c.isalnum() or c in " ._-" else "_" for c in s).strip() or "progetto"


def _out(pid) -> Path:
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    return out


def _author():
    return settings.get("author") or ""


# --------------------------------------------------------------------------- libro
def book_chapters(pid):
    """Capitoli attivi nell'ordine di lettura, con testo (delegato al modulo book)."""
    from . import book as book_mod

    return book_mod.chapters(pid, with_text=True)


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def _docx(pid, p, m, written, dest: Path):
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    from . import book as book_mod

    tw, th = book_mod.TRIM_SIZES[m["trim_size"]]
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(tw), Mm(th)
    sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin = Mm(16), Mm(13), Mm(17), Mm(19)
    mirror = OxmlElement("w:mirrorMargins")
    doc.settings.element.append(mirror)
    author = m["author"] or _author()
    doc.core_properties.author = author
    doc.core_properties.title = p["title"]
    normal = doc.styles["Normal"]
    normal.font.name = "EB Garamond"
    normal.font.size = Pt(float(m["body_font_size"] or 11))
    normal.paragraph_format.first_line_indent = Mm(4)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    def centered(text, size=None, italic=False, bold=False):
        para = doc.add_paragraph()
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        para.paragraph_format.first_line_indent = Mm(0)
        r = para.add_run(text)
        r.italic, r.bold = italic, bold
        if size:
            r.font.size = Pt(size)
        return para

    def page_break():
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    if author:
        centered(author, 14)
    centered(p["title"], 26, bold=True)
    if m["subtitle"]:
        centered(m["subtitle"], 14, italic=True)
    if m["publisher"]:
        centered(m["publisher"], 11)
    page_break()
    for line in [
        p["title"] + (f" - {author}" if author else ""),
        m["edition"],
        m["copyright_text"] or (f"Copyright {core.now()[:4]} {author}. Tutti i diritti riservati." if author else ""),
        ("ISBN " + m["isbn"]) if m["isbn"] else "",
    ]:
        if line:
            doc.add_paragraph(line).paragraph_format.first_line_indent = Mm(0)
    page_break()
    if m["dedication"]:
        centered(m["dedication"], italic=True)
        page_break()
    centered("Indice", 16, bold=True)
    toc = doc.add_paragraph()
    run = toc.add_run()
    for tag, text in (
        ("begin", None),
        (None, 'TOC \\o "1-1" \\h \\z \\u'),
        ("separate", None),
        (None, "Aggiorna il campo (F9) per l'indice"),
        ("end", None),
    ):
        if tag:
            fc = OxmlElement("w:fldChar")
            fc.set(qn("w:fldCharType"), tag)
            run._r.append(fc)
        elif text.startswith("TOC"):
            it = OxmlElement("w:instrText")
            it.set(qn("xml:space"), "preserve")
            it.text = text
            run._r.append(it)
        else:
            t = OxmlElement("w:t")
            t.text = text
            run._r.append(t)
    for c in written:
        newsec = doc.add_section(WD_SECTION.ODD_PAGE)  # ogni capitolo su pagina dispari
        newsec.page_width, newsec.page_height = Mm(tw), Mm(th)
        h = doc.add_heading(c["title"], 1)
        h.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if c.get("illustration_path") and Path(c["illustration_path"]).exists():
            doc.add_picture(c["illustration_path"], width=Mm(max(40, tw - 50)))
            doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        first_para = True
        for para in _paragraphs(c["text"]):
            if re.fullmatch(r"[*#\s]{1,9}", para):
                centered("*  *  *")
                first_para = True
                continue
            pp = doc.add_paragraph(para)
            if first_para:
                pp.paragraph_format.first_line_indent = Mm(0)
                first_para = False
    doc.save(dest)


def book(pid, cover_asset_id=None, with_print_cover=True):
    from . import book as book_mod
    from . import cover as cover_mod
    from . import typeset

    p = core.project(pid)
    m = book_mod.meta(pid)
    chapters = book_chapters(pid)
    written = [c for c in chapters if c["text"].strip()]
    if not written:
        raise InvalidInput(
            "Nessun capitolo scritto: il libro non puo essere esportato come manoscritto.",
            hint="Avvia la pipeline (fase testo) o usa 'Scrivi capitoli' con Ollama attivo.",
        )
    if cover_asset_id is None:  # illustrazione generata dalla pipeline (fase copertina e audiolibro)
        art = core.one(
            "SELECT id FROM assets WHERE project_id=? AND type='image' AND metadata_json LIKE '%cover_art%' "
            "ORDER BY created_at DESC LIMIT 1",
            (pid,),
        )
        cover_asset_id = art["id"] if art else None
    out = _out(pid)
    base = safe(p["title"])
    words = sum(book_mod.words(c["text"]) for c in written)
    meta = {
        "chapters": len(written),
        "chapters_missing": len(chapters) - len(written),
        "words": words,
        "trim_size": m["trim_size"],
    }

    dx = out / f"{base}.docx"
    _docx(pid, p, m, written, dx)

    pdf = out / f"{base}.pdf"
    ts = typeset.build_pdf(pid, pdf, chapters=written)
    pre = typeset.preflight_pdf(pdf, ts["trim_mm"], len(written))
    pdf_meta = {**meta, "pages": ts["pages"], "margins_mm": ts["margins_mm"], "preflight": pre}

    ebook_cover = cover_mod.ebook_cover(pid, cover_asset_id)
    ep = out / f"{base}.epub"
    epub(p, written, ep, m, core.resolve(ebook_cover["path"]))
    out_list = [
        register(pid, "book_docx", "Manoscritto DOCX (formato editoriale)", dx, meta),
        register(pid, "book_pdf", f"Libro PDF per la stampa {m['trim_size']}", pdf, pdf_meta),
        register(pid, "book_epub", "EPUB 3 con copertina", ep, meta),
        register(
            pid,
            "book_cover_ebook",
            "Copertina ebook",
            core.resolve(ebook_cover["path"]),
            {"warnings": ebook_cover["warnings"]},
        ),
    ]
    if core.one("SELECT id FROM voice_takes WHERE project_id=? AND status!='stale' LIMIT 1", (pid,)):
        from . import voice

        try:  # audiolibro dalle letture dei capitoli (voce narrante)
            out_list.append(voice.export_program(pid, preset=None))
        except Exception:  # noqa: BLE001 - il libro resta valido anche senza audiolibro
            pass
    if with_print_cover:
        pc = cover_mod.print_cover(pid, ts["pages"], cover_asset_id)
        out_list.append(
            register(
                pid,
                "book_cover_print",
                f"Copertina di stampa (dorso {pc['spine_mm']} mm)",
                core.resolve(pc["path"]),
                {k: pc[k] for k in ("spine_mm", "pages", "size_mm", "bleed_mm", "preflight")},
            )
        )
    return out_list


def epub(p, chapters, dest: Path, m=None, cover_path: Path | None = None):
    """EPUB 3 valido scritto direttamente (nessuna dipendenza AGPL), con copertina e pagine iniziali."""
    m = m or {}
    uid = "urn:isbn:" + re.sub(r"[^0-9X]", "", m["isbn"]) if m.get("isbn") else "urn:uuid:" + p["id"]
    lang = settings.get("language") or "it"
    esc = html.escape
    author = m.get("author") or _author()
    items, spine, nav = [], [], []
    files = {}

    def page(name, title, body):
        files[name] = (
            f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
            f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}"><head><title>{esc(title)}</title>'
            f'<link rel="stylesheet" href="style.css"/></head><body>{body}</body></html>'
        )

    if cover_path and Path(cover_path).exists():
        page("cover.xhtml", "Copertina", '<div class="cover"><img src="cover.jpg" alt="Copertina"/></div>')
        items.append('<item id="cover-image" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>')
        items.append('<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>')
        spine.append('<itemref idref="cover" linear="yes"/>')
    title_body = (
        f'<section epub:type="titlepage" class="title"><p class="author">{esc(author)}</p><h1>{esc(p["title"])}</h1>'
        + (f'<p class="subtitle">{esc(m.get("subtitle"))}</p>' if m.get("subtitle") else "")
        + (f'<p class="publisher">{esc(m.get("publisher"))}</p>' if m.get("publisher") else "")
        + "</section>"
    )
    page("titolo.xhtml", p["title"], title_body)
    items.append('<item id="titolo" href="titolo.xhtml" media-type="application/xhtml+xml"/>')
    spine.append('<itemref idref="titolo"/>')
    rights = m.get("copyright_text") or (
        f"Copyright {core.now()[:4]} {author}. Tutti i diritti riservati." if author else ""
    )
    col = "".join(
        f"<p>{esc(x)}</p>" for x in [m.get("edition"), rights, ("ISBN " + m["isbn"]) if m.get("isbn") else ""] if x
    )
    page("colophon.xhtml", "Colophon", f'<section epub:type="copyright-page" class="colophon">{col}</section>')
    items.append('<item id="colophon" href="colophon.xhtml" media-type="application/xhtml+xml"/>')
    spine.append('<itemref idref="colophon"/>')
    if m.get("dedication"):
        page(
            "dedica.xhtml",
            "Dedica",
            f'<section epub:type="dedication" class="dedica"><p>{esc(m["dedication"])}</p></section>',
        )
        items.append('<item id="dedica" href="dedica.xhtml" media-type="application/xhtml+xml"/>')
        spine.append('<itemref idref="dedica"/>')
    for i, c in enumerate(chapters, 1):
        name = f"cap{i:03d}.xhtml"
        body = []
        first = True
        for t in _paragraphs(c["text"]):
            if re.fullmatch(r"[*#\s]{1,9}", t):
                body.append('<p class="scene">*&#160;&#160;*&#160;&#160;*</p>')
                first = True
                continue
            body.append(f'<p{" class=\"first\"" if first else ""}>{esc(t)}</p>')
            first = False
        pic = ""
        if c.get("illustration_path") and Path(c["illustration_path"]).exists():
            import io

            from PIL import Image as PILImage

            with PILImage.open(c["illustration_path"]) as im:
                im = im.convert("RGB")
                im.thumbnail((1600, 1600))
                b = io.BytesIO()
                im.save(b, "JPEG", quality=88)
            files[f"img{i:03d}.jpg"] = b.getvalue()
            items.append(f'<item id="img{i}" href="img{i:03d}.jpg" media-type="image/jpeg"/>')
            pic = f'<div class="ill"><img src="img{i:03d}.jpg" alt="{esc(c["title"])}"/></div>'
        page(
            name,
            c["title"],
            f'<section epub:type="chapter"><h1>{esc(c["title"])}</h1>{pic}{"".join(body)}</section>',
        )
        items.append(f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{i}"/>')
        nav.append(f'<li><a href="{name}">{esc(c["title"])}</a></li>')
    page("nav.xhtml", "Indice", f'<nav epub:type="toc" id="toc"><h1>Indice</h1><ol>{"".join(nav)}</ol></nav>')
    files["style.css"] = (
        "body{font-family:serif;line-height:1.5;margin:5%}h1{text-align:center;margin:2em 0 1em;font-weight:600}"
        "p{text-indent:1.2em;margin:0;text-align:justify}p.first{text-indent:0}p.scene{text-align:center;text-indent:0;margin:1em 0}"
        ".title,.colophon,.dedica{text-align:center}.title h1{font-size:2em;margin-top:30%}.colophon{margin-top:60%;font-size:.8em}"
        ".colophon p,.title p,.dedica p{text-indent:0;text-align:center}.dedica{margin-top:30%;font-style:italic}"
        ".cover{text-align:center;margin:0;padding:0}.cover img{max-width:100%;max-height:100%}"
        ".ill{text-align:center;margin:0 0 1em}.ill img{max-width:100%;max-height:60vh}"
    )
    modified = core.now()[:19] + "Z"
    meta_xml = (
        f'<dc:identifier id="bookid">{esc(uid)}</dc:identifier><dc:title>{esc(p["title"])}</dc:title><dc:language>{lang}</dc:language>'
        + (f"<dc:creator>{esc(author)}</dc:creator>" if author else "")
        + (f"<dc:publisher>{esc(m.get('publisher'))}</dc:publisher>" if m.get("publisher") else "")
        + (
            f"<dc:description>{esc(m.get('synopsis') or m.get('logline'))}</dc:description>"
            if (m.get("synopsis") or m.get("logline"))
            else ""
        )
        + (f"<dc:rights>{esc(rights)}</dc:rights>" if rights else "")
        + f'<meta property="dcterms:modified">{modified}</meta>'
        + ('<meta name="cover" content="cover-image"/>' if cover_path else "")
    )
    opf = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">{meta_xml}</metadata><manifest>'
        f'<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        f'<item id="css" href="style.css" media-type="text/css"/>{"".join(items)}</manifest>'
        f'<spine>{"".join(spine)}</spine></package>'
    )
    container = (
        '<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    with zipfile.ZipFile(dest, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        if cover_path and Path(cover_path).exists():
            z.write(cover_path, "OEBPS/cover.jpg", compress_type=zipfile.ZIP_STORED)
        for name, data in files.items():
            z.writestr("OEBPS/" + name, data, compress_type=zipfile.ZIP_DEFLATED)
    return dest


# --------------------------------------------------------------------------- fumetto
def comic(pid):
    from . import comic_batch, comic_export

    pages = core.rows("SELECT id FROM comic_pages WHERE project_id=?", (pid,))
    if not pages:
        raise InvalidInput("Il fumetto non ha ancora tavole: usa 'Pianifica tavole' e genera le vignette")
    from . import comic_pro

    comic_batch.compose_all(pid)
    try:
        comic_pro.ensure_cover(pid)  # copertina davanti al PDF e al CBZ
    except Exception:  # noqa: BLE001
        pass
    r = comic_export.export_all(pid)
    return [r["pdf"], r["cbz"], r["print_pdf"]]


# --------------------------------------------------------------------------- videogioco (Godot visual novel)
def game(pid):
    import shutil

    from . import assets as assets_mod

    p = core.project(pid)
    nodes = [n for n in core.nodes(pid) if n["status"] not in ("stale", "archived")]
    scenes = []
    for n in nodes:
        c = json.loads(n["content_json"] or "{}")
        if not c.get("text"):
            continue
        scenes.append({"id": n["id"], "title": n["title"], "text": c["text"][:4000], "background": None})
    if not scenes:
        raise InvalidInput(
            "Nessuna scena scritta per il videogioco", hint="Esegui la fase testo della pipeline (Ollama)"
        )
    d = _out(pid) / "godot_project"
    if d.exists():
        shutil.rmtree(d)
    (d / "art").mkdir(parents=True)
    images = [a for a in assets_mod.listing(pid, "image") if a["status"] == "active"]
    for i, s in enumerate(scenes):
        if images:
            a = images[i % len(images)]
            src = core.resolve(a["path"])
            if src.exists() and src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                name = f"bg_{i:03d}{src.suffix.lower()}"
                shutil.copy2(src, d / "art" / name)
                s["background"] = "res://art/" + name
    (d / "story.json").write_text(
        json.dumps({"title": p["title"], "scenes": scenes}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (d / "project.godot").write_text(
        "config_version=5\n\n[application]\n"
        f'config/name="{p["title"].replace(chr(34), "")}"\nrun/main_scene="res://main.tscn"\n'
        'config/features=PackedStringArray("4.3", "GL Compatibility")\n\n[display]\n'
        "window/size/viewport_width=1280\nwindow/size/viewport_height=720\n\n[rendering]\n"
        'renderer/rendering_method="gl_compatibility"\n',
        encoding="utf-8",
    )
    (d / "main.tscn").write_text(
        '[gd_scene load_steps=2 format=3]\n\n[ext_resource type="Script" path="res://main.gd" id="1"]\n\n'
        '[node name="Main" type="Control"]\nlayout_mode=3\nanchors_preset=15\nanchor_right=1.0\n'
        'anchor_bottom=1.0\nscript=ExtResource("1")\n',
        encoding="utf-8",
    )
    (d / "main.gd").write_text(GODOT_VN, encoding="utf-8")
    (d / "qa_runner.gd").write_text(GODOT_QA, encoding="utf-8")
    z = _out(pid) / "godot_project.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as a:
        for f in d.rglob("*"):
            if f.is_file():
                a.write(f, f.relative_to(d))
    from . import game_qa

    qa = game_qa.run(pid, d)
    return [
        register(
            pid,
            "godot_project",
            "Progetto Godot (visual novel)",
            z,
            {
                "scenes": len(scenes),
                "validated": qa["runtime"]["ok"],
                "errors": qa["runtime"].get("errors", []),
                "qa": qa["status"],
            },
        )
    ]


GODOT_VN = """extends Control
# Visual novel generata da Local AI Creative Studio: legge story.json e mostra le scene.
var scenes := []
var index := 0
var bg := TextureRect.new()
var panel := PanelContainer.new()
var title_label := Label.new()
var body := RichTextLabel.new()
var next_btn := Button.new()
var back_btn := Button.new()

func _ready() -> void:
	var f := FileAccess.open("res://story.json", FileAccess.READ)
	if f == null:
		push_error("story.json mancante")
		return
	var data = JSON.parse_string(f.get_as_text())
	scenes = data.get("scenes", [])
	bg.set_anchors_preset(Control.PRESET_FULL_RECT)
	bg.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	bg.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_COVERED
	add_child(bg)
	panel.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	panel.offset_top = -260
	add_child(panel)
	var box := VBoxContainer.new()
	panel.add_child(box)
	title_label.add_theme_font_size_override("font_size", 24)
	box.add_child(title_label)
	body.fit_content = true
	body.custom_minimum_size = Vector2(0, 150)
	box.add_child(body)
	var row := HBoxContainer.new()
	box.add_child(row)
	back_btn.text = "Indietro"
	next_btn.text = "Avanti"
	row.add_child(back_btn)
	row.add_child(next_btn)
	back_btn.pressed.connect(func(): _show(index - 1))
	next_btn.pressed.connect(func(): _show(index + 1))
	var save_btn := Button.new()
	save_btn.text = "Salva"
	save_btn.pressed.connect(save_game)
	row.add_child(save_btn)
	_show(load_game())

const SAVE_PATH := "user://salvataggio.json"

func save_game() -> bool:
	var f := FileAccess.open(SAVE_PATH, FileAccess.WRITE)
	if f == null:
		push_error("Salvataggio non riuscito")
		return false
	f.store_string(JSON.stringify({"scene": index, "version": 1}))
	return true

func load_game() -> int:
	if not FileAccess.file_exists(SAVE_PATH):
		return 0
	var f := FileAccess.open(SAVE_PATH, FileAccess.READ)
	var data = JSON.parse_string(f.get_as_text()) if f else null
	if typeof(data) != TYPE_DICTIONARY:
		push_error("Salvataggio illeggibile")
		return 0
	return int(data.get("scene", 0))

func _show(i: int) -> void:
	if scenes.is_empty():
		return
	index = clampi(i, 0, scenes.size() - 1)
	var s = scenes[index]
	title_label.text = s.get("title", "")
	body.text = s.get("text", "")
	var path = s.get("background")
	bg.texture = load(path) if path else null
	back_btn.disabled = index == 0
	next_btn.text = "Fine" if index == scenes.size() - 1 else "Avanti"
"""


GODOT_QA = """extends SceneTree
# QA automatico (sez. 22): carica la scena principale, percorre tutte le scene, prova salvataggio e caricamento.
func _initialize() -> void:
	var packed = load("res://main.tscn")
	if packed == null:
		push_error("QA: main.tscn non caricabile")
		quit(2)
		return
	var main = packed.instantiate()
	root.add_child(main)
	await process_frame
	var n: int = main.scenes.size()
	if n == 0:
		push_error("QA: nessuna scena")
		quit(3)
		return
	for i in range(n):
		main._show(i)
		if main.index != i:
			push_error("QA: navigazione bloccata alla scena %d" % i)
			quit(4)
			return
	main._show(n - 1)
	if not main.save_game():
		quit(5)
		return
	main._show(0)
	if main.load_game() != n - 1:
		push_error("QA: il salvataggio non ripristina la scena")
		quit(6)
		return
	print("QA_OK scenes=%d" % n)
	quit(0)
"""


# --------------------------------------------------------------------------- altri vertical
def production_manifest(pid):
    """Manifest di produzione: NON e il prodotto finale e viene registrato come tale."""
    p = core.project(pid)
    f = _out(pid) / (p["kind"] + "_production_manifest.json")
    f.write_text(
        json.dumps(
            {
                "project": p,
                "nodes": core.nodes(pid),
                "assets": core.rows("SELECT * FROM assets WHERE project_id=?", (pid,)),
                "final_output": False,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return register(
        pid, "production_manifest", "Manifest di produzione (non e il prodotto finale)", f, {"final_output": False}
    )


def playable(path, deep: bool = False) -> bool:
    """Il video si apre con il Lettore multimediale di Windows (H.264 yuv420p, non High 4:4:4).
    deep=True controlla anche che il file sia integro (un solo indice MP4, fotogrammi chiave leggibili): un master
    scritto da due processi insieme ha formato giusto ma si vede nero."""
    from . import providers

    ff = providers.ffmpeg()
    v = next((x for x in ff.probe(Path(path)).get("streams", []) if x.get("codec_type") == "video"), None)
    ok = bool(v) and v.get("pix_fmt") in ("yuv420p", "yuvj420p") and "4:4:4" not in (v.get("profile") or "")
    return ok and (not deep or not ff.integrity(Path(path)))


def fix_unplayable_clips(pid) -> int:
    """Le clip delle inquadrature fatte dalla 1.37.0/1.37.1 (yuv444p) diventano riproducibili anche nelle anteprime
    del Film Studio: si ricodificano al loro posto (stesso asset, impronta aggiornata)."""
    import hashlib

    from . import providers

    n = 0
    for r in core.rows(
        "SELECT a.id,a.path FROM video_shots s JOIN assets a ON a.id=s.asset_id WHERE s.project_id=?", (pid,)
    ):
        f = core.resolve(r["path"])
        if not f.exists() or f.suffix.lower() != ".mp4" or playable(f):
            continue
        tmp = f.with_name(f.stem + ".fix.mp4")
        providers.ffmpeg().ffmpeg(
            ["-y", "-i", str(f), "-map", "0", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "copy",
             "-movflags", "+faststart", str(tmp)],
            timeout=1800,
        )
        tmp.replace(f)
        data = f.read_bytes()
        core.exec("UPDATE assets SET sha256=?,size=? WHERE id=?", (hashlib.sha256(data).hexdigest(), len(data), r["id"]))
        n += 1
    return n


def redo_broken_clips(pid) -> int:
    """Clip delle inquadrature rovinate (non decodificabili): quelle animate da un fotogramma si rifanno subito con
    FFmpeg, le altre tornano da generare."""
    from . import motion, providers, video_gen

    ff = providers.ffmpeg()
    n = 0
    for s in video_gen.shots(pid):
        if s.get("status") != "generated" or not s.get("asset_id"):
            continue
        a = core.one("SELECT path FROM assets WHERE id=?", (s["asset_id"],))
        f = core.resolve(a["path"]) if a else None
        if f is not None and f.exists() and not ff.integrity(f):
            continue
        if s.get("storyboard_asset_id"):
            dur = float(s.get("duration_s") or 4.0)
            keys = motion.keyframes(pid, s, s["storyboard_asset_id"], generate=False)
            clip = motion.clip_from_still(pid, s, s["storyboard_asset_id"], dur, keys)
            core.exec("UPDATE video_shots SET asset_id=?,updated_at=? WHERE id=?", (clip["id"], core.now(), s["id"]))
        else:
            core.exec(
                "UPDATE video_shots SET status='draft',asset_id=NULL,error='Clip rovinata: da rifare',updated_at=? "
                "WHERE id=?",
                (core.now(), s["id"]),
            )
        n += 1
    return n


def redo_unplayable_masters() -> list[str]:
    """All'avvio del worker: i master video che Windows non apre (yuv444p della 1.37.0-1.37.1) o rovinati (scritti
    da due processi insieme: si vedono neri) si rifanno."""
    out = []
    for d in core.rows(
        "SELECT d.project_id,d.path FROM deliverables d JOIN projects p ON p.id=d.project_id "
        "WHERE d.type='video_master' AND p.kind IN ('film','animation') "
        "AND d.created_at=(SELECT MAX(created_at) FROM deliverables x WHERE x.project_id=d.project_id AND x.type='video_master')"
    ):
        f = core.resolve(d["path"])
        try:
            if not f.exists() or playable(f, deep=True):
                continue
        except Exception:  # noqa: BLE001 - FFmpeg assente: niente da rifare adesso
            continue
        if core.one(
            "SELECT id FROM jobs WHERE project_id=? AND queue='export' AND status IN ('pending','retrying','running')",
            (d["project_id"],),
        ):
            continue
        core.enqueue(d["project_id"], "export", "pipeline_stage", {"reason": "master video non riproducibile o rovinato"})
        out.append(d["project_id"])
    return out


def media_master(pid):
    from . import media

    p = core.project(pid)
    if p["kind"] in ("film", "animation"):
        from . import soundtrack

        if core.one("SELECT id FROM video_shots WHERE project_id=? AND status='generated' LIMIT 1", (pid,)):
            fix_unplayable_clips(pid)
            redo_broken_clips(pid)
            last = core.one(
                "SELECT * FROM deliverables WHERE project_id=? AND type='video_master' ORDER BY created_at DESC LIMIT 1",
                (pid,),
            )
            newest = core.one("SELECT MAX(updated_at) t FROM video_shots WHERE project_id=?", (pid,))["t"]
            if (
                last
                and newest
                and last["created_at"] >= newest
                and core.resolve(last["path"]).exists()
                and playable(core.resolve(last["path"]), deep=True)
            ):
                return [last]  # master appena fatto dalla fase di montaggio: non si rifa
            return [soundtrack.render_final(pid)]
        return [media.render(pid)]
    if p["kind"] == "music":
        from . import music

        out = [music.export_album(pid)]
        mv = core.one("SELECT * FROM assets WHERE project_id=? AND metadata_json LIKE '%\"kind\": \"music_video\"%' "
                      "ORDER BY created_at DESC LIMIT 1", (pid,))
        if mv:
            out.append(mv)  # il video musicale fatto dalla pipeline va consegnato insieme al brano
        return out
    if p["kind"] == "audio":
        from . import voice

        return [voice.export_program(pid)]
    raise NotImplementedYet(f"Export finale non disponibile per {p['kind']}")


def run(pid):
    p = core.require_project(pid)
    q = quality.run(pid)
    if not q["passed"]:
        raise InvalidInput(quality.blocking_message(q), details={"checks": q["checks"]})
    if p["kind"] == "book":
        out = book(pid)
    elif p["kind"] == "comic":
        out = comic(pid)
    elif p["kind"] == "videogame":
        out = game(pid)
    else:
        out = media_master(pid)
    core.exec("UPDATE projects SET status='review',updated_at=? WHERE id=?", (core.now(), pid))
    return out
