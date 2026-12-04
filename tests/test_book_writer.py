"""P1 Libro: scrittura con LLM locale, export DOCX/PDF/EPUB reali."""

import zipfile

import pytest

from backend.app import core, exporters, memory, story, writer
from backend.app.errors import InvalidInput


def test_export_refuses_empty_manuscript(project):
    p = project()
    with pytest.raises(InvalidInput):
        exporters.book(p["id"])


def test_write_and_export_book(project, fake_llm):
    p = project(target_length="24 pagine")
    story.save_bible(p["id"], {"canon_summary": "Ada custodisce il faro", "themes": ["memoria"], "tone": "noir"})
    story.upsert_character(p["id"], {"name": "Ada", "role": "Protagonista", "description": "Guardiana del faro"})
    r = writer.write_units(p["id"])
    assert r["written"] == 12 and r["total_units"] == 12
    first_prompt = fake_llm.calls[0]["messages"][-1]["content"]
    assert "Ada custodisce il faro" in first_prompt and "PERSONAGGIO Ada" in first_prompt
    later = fake_llm.calls[-1]["messages"][-1]["content"]
    assert "Riassunto" in later, "il contesto include i capitoli precedenti"
    assert memory.search(p["id"], "faro")
    out = exporters.book(p["id"])
    files = {d["type"]: core.resolve(d["path"]) for d in out}
    from docx import Document

    doc = Document(files["book_docx"])
    assert sum(1 for x in doc.paragraphs if x.style.name.startswith("Heading 1")) == 12
    from pypdf import PdfReader

    pdf = PdfReader(str(files["book_pdf"]))
    assert len(pdf.pages) >= 12 and "Ada" in pdf.pages[1].extract_text()
    with zipfile.ZipFile(files["book_epub"]) as z:
        names = z.namelist()
        assert names[0] == "mimetype" and z.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        assert z.read("mimetype") == b"application/epub+zip"
        assert "OEBPS/nav.xhtml" in names and sum(n.startswith("OEBPS/cap") for n in names) == 12


def test_write_only_missing_and_limit(project, fake_llm):
    p = project()
    assert writer.write_units(p["id"], limit=2)["written"] == 2
    assert writer.write_units(p["id"], limit=3)["written"] == 3
    written = [n for n in core.nodes(p["id"]) if n["status"] == "written"]
    assert len(written) == 5


def test_target_words_parsing():
    assert writer.target_words({"target_length": "20 pagine"}, 10) == 560
    assert writer.target_words({"target_length": "60000 parole"}, 30) == 2000
    assert writer.target_words({"target_length": "da definire"}, 10) == 1500


def test_scene_writing_for_film(project, fake_llm):
    p = project(kind="film")
    r = writer.write_units(p["id"], limit=2)
    assert r["written"] == 2
    assert "sceneggiatura" in fake_llm.calls[0]["messages"][-1]["content"]
