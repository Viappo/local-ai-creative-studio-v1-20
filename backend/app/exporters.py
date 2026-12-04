"""Deliverable finali. Nessun output dimostrativo: se manca il contenuto reale lo si dichiara."""

from __future__ import annotations

import html
import json
import re
import zipfile
from pathlib import Path

from . import core, quality, settings, story
from .errors import InvalidInput, NotImplementedYet


def register(pid, typ, title, path, meta=None):
    i = core.uid()
    t = core.now()
    core.exec(
        "INSERT INTO deliverables VALUES(?,?,?,?,?,?,?,?,?,?)",
        (i, pid, typ, title, "ready", core.relpath(Path(path)), 1, json.dumps(meta or {}, ensure_ascii=False), t, t),
    )
    return core.one("SELECT * FROM deliverables WHERE id=?", (i,))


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
    """Capitoli in ordine di lettura con il testo scritto (content_json.text)."""
    nodes = core.nodes(pid)
    parts = {n["id"]: n for n in nodes if n["type"] == "part"}
    chapters = [n for n in nodes if n["type"] == "chapter" and n["status"] != "stale"]
    chapters.sort(key=lambda n: (parts.get(n["parent_id"], {}).get("ordinal", 0), n["ordinal"]))
    out = []
    for n in chapters:
        c = json.loads(n["content_json"] or "{}")
        out.append(
            {
                "id": n["id"],
                "title": c.get("title") or n["title"],
                "text": c.get("text") or "",
                "brief": c.get("brief", ""),
            }
        )
    return out


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def book(pid):
    from docx import Document
    from docx.shared import Pt
    from reportlab.lib.enums import TA_JUSTIFY
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    p = core.project(pid)
    chapters = book_chapters(pid)
    written = [c for c in chapters if c["text"]]
    if not written:
        raise InvalidInput(
            "Nessun capitolo scritto: il libro non puo essere esportato come manoscritto.",
            hint="Avvia la pipeline (fase testo) o usa 'Scrivi capitoli' con Ollama attivo.",
        )
    out = _out(pid)
    base = safe(p["title"])
    words = sum(len(c["text"].split()) for c in written)
    meta = {"chapters": len(written), "chapters_missing": len(chapters) - len(written), "words": words}

    # DOCX
    doc = Document()
    doc.core_properties.author = _author()
    doc.core_properties.title = p["title"]
    st = doc.styles["Normal"]
    st.font.name = "Georgia"
    st.font.size = Pt(11)
    doc.add_heading(p["title"], 0)
    if _author():
        doc.add_paragraph(_author())
    for c in written:
        doc.add_page_break()
        doc.add_heading(c["title"], 1)
        for para in _paragraphs(c["text"]):
            doc.add_paragraph(para)
    dx = out / f"{base}.docx"
    doc.save(dx)

    # PDF (formato A5 editoriale, testo giustificato, a capo automatico)
    pdf = out / f"{base}.pdf"
    ss = getSampleStyleSheet()
    body = ParagraphStyle(
        "body",
        parent=ss["Normal"],
        fontName="Times-Roman",
        fontSize=10.5,
        leading=14,
        alignment=TA_JUSTIFY,
        firstLineIndent=12,
    )
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontName="Times-Bold", fontSize=16, spaceAfter=12)
    story_ = [
        Spacer(1, 60 * mm),
        Paragraph(html.escape(p["title"]), ParagraphStyle("t", parent=h1, fontSize=22, alignment=1)),
    ]
    if _author():
        story_.append(
            Paragraph(html.escape(_author()), ParagraphStyle("a", parent=body, alignment=1, firstLineIndent=0))
        )
    for c in written:
        story_ += [PageBreak(), Paragraph(html.escape(c["title"]), h1)]
        story_ += [Paragraph(html.escape(t).replace("\n", "<br/>"), body) for t in _paragraphs(c["text"])]
    SimpleDocTemplate(
        str(pdf),
        pagesize=A5,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=p["title"],
        author=_author(),
    ).build(story_)

    ep = out / f"{base}.epub"
    epub(p, written, ep)
    return [
        register(pid, "book_docx", "Manoscritto DOCX", dx, meta),
        register(pid, "book_pdf", "Libro PDF (A5)", pdf, meta),
        register(pid, "book_epub", "EPUB 3", ep, meta),
    ]


def epub(p, chapters, dest: Path):
    """EPUB 3 valido scritto direttamente (nessuna dipendenza AGPL)."""
    uid = "urn:uuid:" + p["id"]
    lang = settings.get("language") or "it"
    esc = html.escape
    items, spine, nav = [], [], []
    files = {}
    for i, c in enumerate(chapters, 1):
        name = f"cap{i:03d}.xhtml"
        body = "".join(f"<p>{esc(t)}</p>" for t in _paragraphs(c["text"]))
        files[name] = (
            f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
            f'xml:lang="{lang}"><head><title>{esc(c["title"])}</title><link rel="stylesheet" href="style.css"/></head>'
            f'<body><h1>{esc(c["title"])}</h1>{body}</body></html>'
        )
        items.append(f'<item id="c{i}" href="{name}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="c{i}"/>')
        nav.append(f'<li><a href="{name}">{esc(c["title"])}</a></li>')
    files["nav.xhtml"] = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
        f'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}"><head><title>Indice</title></head><body>'
        f'<nav epub:type="toc"><h1>Indice</h1><ol>{"".join(nav)}</ol></nav></body></html>'
    )
    files["style.css"] = (
        "body{font-family:serif;line-height:1.5;margin:5%}h1{text-align:center;margin:2em 0 1em}p{text-indent:1.2em;margin:0;text-align:justify}"
    )
    modified = core.now()[:19] + "Z"
    opf = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">'
        f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="bookid">{uid}</dc:identifier>'
        f'<dc:title>{esc(p["title"])}</dc:title><dc:language>{lang}</dc:language>'
        f'{"<dc:creator>" + esc(_author()) + "</dc:creator>" if _author() else ""}'
        f'<meta property="dcterms:modified">{modified}</meta></metadata><manifest>'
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
        for name, data in files.items():
            z.writestr("OEBPS/" + name, data, compress_type=zipfile.ZIP_DEFLATED)
    return dest


# --------------------------------------------------------------------------- fumetto
def comic(pid):
    from . import comic_batch, comic_export

    pages = core.rows("SELECT id FROM comic_pages WHERE project_id=?", (pid,))
    if not pages:
        raise InvalidInput("Il fumetto non ha ancora tavole: usa 'Pianifica tavole' e genera le vignette")
    comic_batch.compose_all(pid)
    r = comic_export.export_all(pid)
    return [r["pdf"], r["cbz"]]


# --------------------------------------------------------------------------- videogioco (Godot visual novel)
def game(pid):
    import shutil

    from . import assets as assets_mod

    p = core.project(pid)
    nodes = [n for n in core.nodes(pid) if n["status"] != "stale"]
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
    z = _out(pid) / "godot_project.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as a:
        for f in d.rglob("*"):
            if f.is_file():
                a.write(f, f.relative_to(d))
    from . import providers

    check = {"ok": None, "note": "Godot non installato: progetto non validato"}
    if providers.godot().exe():
        check = providers.godot().run({"capability": "game.validate", "project_dir": str(d)}, project_id=pid)
    return [
        register(
            pid,
            "godot_project",
            "Progetto Godot (visual novel)",
            z,
            {"scenes": len(scenes), "validated": check.get("ok"), "errors": check.get("errors", [])},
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
	_show(0)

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


def media_master(pid):
    from . import media

    p = core.project(pid)
    if p["kind"] in ("film", "animation"):
        return [media.render(pid)]
    if p["kind"] == "music":
        from . import music

        return [music.export_album(pid)]
    if p["kind"] == "audio":
        from . import voice

        return [voice.export_program(pid)]
    raise NotImplementedYet(f"Export finale non disponibile per {p['kind']}")


def run(pid):
    p = core.require_project(pid)
    q = quality.run(pid)
    if not q["passed"]:
        raise InvalidInput("Quality gate bloccante non superato", details={"checks": q["checks"]})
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
