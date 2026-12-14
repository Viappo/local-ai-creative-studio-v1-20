"""P1 Libro: Story Architect, scrittura per beat, gestione capitoli, versioni, revisione, impaginazione, copertina, export."""

import io
import json
import zipfile

import pytest
from PIL import Image

from backend.app import (
    assets,
    book,
    core,
    cover,
    editing,
    exporters,
    memory,
    pipelines,
    quality,
    story,
    typeset,
    worker,
    writer,
)
from backend.app.errors import Conflict, InvalidInput


@pytest.fixture
def novel(project, fake_llm):
    p = project(target_length="")
    book.save_meta(
        p["id"],
        {
            "target_words": 12000,
            "pov_mode": "multiple",
            "author": "Autrice Prova",
            "dedication": "A chi resta",
            "publisher": "Edizioni Prova",
            "isbn": "978-0-306-40615-7",
            "synopsis": "Ada custodisce il faro.",
        },
    )
    book.architect(p["id"], chapters_count=6, parts_count=2)
    return p


def test_export_refuses_empty_manuscript(project):
    p = project()
    with pytest.raises(InvalidInput):
        exporters.book(p["id"])


def test_default_structure_is_italian(project):
    p = project()
    assert book.chapters(p["id"])[0]["title"] == "Capitolo 1"


def test_architect_builds_outline_arcs_subplots(novel, fake_llm):
    pid = novel["id"]
    chs = book.chapters(pid)
    assert len(chs) == 6 and [c["number"] for c in chs] == list(range(1, 7))
    assert {c["part_title"] for c in chs} == {"Parte prima", "Parte seconda"}
    assert chs[0]["pov"] == "Ada" and len(chs[0]["beats"]) == 3 and chs[0]["target_words"] == 2000
    assert {a["character_name"] for a in book.arcs(pid)} == {"Ada", "Bruno"}
    subs = {s["name"]: s for s in book.subplots(pid)}
    assert (
        subs["La lettera"]["resolution_node_id"] == chs[2]["id"]
        and len(json.loads(subs["La lettera"]["chapters_json"])) == 3
    )
    assert subs["Il debito"]["resolution_node_id"] is None, "capitolo di risoluzione inesistente: resta aperta"
    assert story.advanced(pid)["timeline"], "collocazione temporale dei capitoli nella timeline"
    prompt = fake_llm.calls[0]["messages"][-1]["content"]
    assert "esattamente 6 capitoli" in prompt and "punti di vista multipli" in prompt
    assert book.meta(pid)["logline"].startswith("Una guardiana")


def test_architect_protects_written_chapters(novel):
    pid = novel["id"]
    book.write_chapter(pid, book.chapters(pid)[0]["id"])
    with pytest.raises(Conflict):
        book.architect(pid, chapters_count=4)
    book.architect(pid, chapters_count=4, force=True)
    assert len(book.chapters(pid)) == 4
    assert any("pre_architect" in f.name for f in core.BK.glob("*.zip")), "backup prima di sostituire"


def test_write_chapter_uses_beats_pov_and_continuity(novel, fake_llm):
    pid = novel["id"]
    c1, c2 = book.chapters(pid)[:2]
    r = book.write_chapter(pid, c1["id"])
    assert r["words"] > 300 and r["version"] == 1 and r["facts"] == 1
    gen = [c for c in fake_llm.calls if c["capability"] == "text.generate"][-1]["messages"][-1]["content"]
    assert (
        "beat 0.1" in gen
        and "POV del capitolo: Ada" in gen
        and "TEMPO VERBALE: passato" in gen
        and "Ada: cresce 0" in gen
    )
    assert story.get(pid)["facts"][0]["fact_value"] == "sull'isola di Capo Nero"
    book.write_chapter(pid, c2["id"])
    gen2 = [c for c in fake_llm.calls if c["capability"] == "text.generate"][-1]["messages"][-1]["content"]
    assert "Riassunto del capitolo" in gen2 and "Capo Nero" in gen2, "contesto: riassunti precedenti e fatti canonici"
    assert memory.search(pid, "faro")


def test_chapter_management_and_versions(novel):
    pid = novel["id"]
    chs = book.chapters(pid)
    a = chs[0]["id"]
    book.save_text(pid, a, "Primo.\n\nSecondo.\n\nTerzo.\n\nQuarto.", source="manual")
    book.update_chapter(pid, a, {"text": "Primo.\n\nSecondo modificato.\n\nTerzo.\n\nQuarto.", "pov": "Bruno"})
    vs = book.versions(pid, a)
    assert [v["version"] for v in vs] == [2, 1] and book.chapter(pid, a)["pov"] == "Bruno"
    d = book.diff_versions(pid, a, 1, 2)
    assert d["changes"] == 1 and "modificato." in d["chunks"][0]["after"]
    book.restore_version(pid, a, 1)
    assert book.chapter(pid, a)["text"].startswith("Primo.\n\nSecondo.")
    sp = book.split_chapter(pid, a, 2, "Seconda meta")
    assert book.chapter(pid, sp["second"]["id"])["text"] == "Terzo.\n\nQuarto."
    assert len(book.chapters(pid)) == 7
    merged = book.merge_with_next(pid, a)
    assert "* * *" in book.chapter(pid, merged["id"])["text"] and len(book.chapters(pid)) == 6
    new = book.add_chapter(pid, after_id=a, title="Interludio")
    order = [c["id"] for c in book.chapters(pid)]
    assert order.index(new["id"]) == order.index(a) + 1
    layout = [
        {"part_id": pt["id"], "chapters": [c["id"] for c in book.chapters(pid) if c["part_id"] == pt["id"]]}
        for pt in book.parts(pid)
    ]
    layout[0]["chapters"].reverse()
    book.reorder(pid, layout)
    assert book.chapters(pid)[0]["id"] == layout[0]["chapters"][0]
    with pytest.raises(InvalidInput):
        book.reorder(pid, [{"part_id": layout[0]["part_id"], "chapters": layout[0]["chapters"][:1]}])
    book.archive_chapter(pid, new["id"])
    assert new["id"] not in [c["id"] for c in book.chapters(pid)]


def test_revision_passes_with_diff_and_decision(novel):
    pid = novel["id"]
    cid = book.chapters(pid)[0]["id"]
    book.save_text(pid, cid, "La luce tremava sul mare.\n\nUn pò di vento.", source="manual")
    r = editing.rewrite_pass(pid, cid, "proofread")
    assert r["diff"]["changes"] >= 1 and any(c["after"].startswith("po'") for c in r["diff"]["chunks"])
    assert editing.decide(pid, r["pass_id"], True)["version"] == 2
    assert "po'" in book.chapter(pid, cid)["text"]
    with pytest.raises(Conflict):
        editing.decide(pid, r["pass_id"], True)
    r2 = editing.rewrite_pass(pid, cid, "style")
    book.save_text(pid, cid, "Modifica concorrente.", source="manual")
    with pytest.raises(Conflict):
        editing.decide(pid, r2["pass_id"], True)  # il capitolo e cambiato dopo la proposta
    r3 = editing.rewrite_pass(pid, cid, "copy")
    assert editing.decide(pid, r3["pass_id"], False) == {"accepted": False}
    assert [p["status"] for p in editing.passes(pid, cid)][:1] == ["rejected"]


def test_continuity_and_developmental_create_notes(novel):
    pid = novel["id"]
    cid = book.chapters(pid)[0]["id"]
    book.write_chapter(pid, cid)
    r = editing.continuity_check(pid, cid)
    assert r["issues"][0]["severity"] == "alta"
    notes = core.rows("SELECT * FROM review_notes WHERE project_id=? AND category='continuita'", (pid,))
    assert notes and notes[0]["subject_id"] == cid and notes[0]["priority"] == 10
    dev = editing.developmental_review(pid)
    assert dev["issues"][0]["chapter"] == 2
    q = quality.run(pid)
    names = {c["type"]: c for c in q["checks"]}
    assert names["continuity_high_issues"]["status"] == "warning"
    assert names["unresolved_subplots"]["details"]["subplots"] == ["Il debito"]


def test_mechanical_proofreading_checks():
    issues = editing.mechanical_checks("Un pò  di vento ,disse.\n\nla la luce.")
    kinds = {i["issue"] for i in issues}
    assert {"spazi doppi", "spazio prima della punteggiatura", "parola ripetuta"} <= kinds
    assert any("po'" in k for k in kinds)


def test_isbn_validation(novel):
    assert book.valid_isbn("978-0-306-40615-7") and book.valid_isbn("0-306-40615-2")
    assert not book.valid_isbn("978-0-306-40615-8")
    with pytest.raises(InvalidInput):
        book.save_meta(novel["id"], {"isbn": "978-0-306-40615-8"})


def test_typeset_professional_pdf(novel):
    pid = novel["id"]
    book.write_missing(pid)
    out = core.EX / pid / "t.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    r = typeset.build_pdf(pid, out)
    assert all(pg % 2 == 1 for pg in r["chapter_starts"].values()), "ogni capitolo inizia su pagina dispari"
    assert r["pages"] % 4 == 0
    pre = typeset.preflight_pdf(out, r["trim_mm"], 6)
    assert pre["ok"], pre
    assert all("EBGaramond" in f for f in pre["fonts"])
    from pypdf import PdfReader

    pdf = PdfReader(str(out))
    assert abs(float(pdf.pages[0].mediabox.width) / 72 * 25.4 - 150) < 0.5
    front = " ".join(pdf.pages[i].extract_text() for i in range(8))
    assert "Indice" in front and "ISBN 978-0-306-40615-7" in front and "A chi resta" in front
    ch1 = r["chapter_starts"][1]
    assert pdf.pages[ch1 - 1].extract_text().strip().startswith("Capitolo 1")


def test_covers_ebook_and_print(novel):
    pid = novel["id"]
    b = io.BytesIO()
    Image.new("RGB", (1200, 1800), "#335577").save(b, "PNG")
    art = assets.ingest(pid, "arte.png", b.getvalue(), "image/png")
    e = cover.ebook_cover(pid, art["id"])
    assert Image.open(core.resolve(e["path"])).size == (1600, 2560) and e["warnings"]
    pc = cover.print_cover(pid, 240, art["id"])
    assert pc["spine_mm"] == pytest.approx(15.24) and pc["size_mm"] == [pytest.approx(2 * 150 + 15.24 + 6), 216]
    assert pc["preflight"]["ok"] and any("dpi" in w for w in pc["preflight"]["warnings"])
    thin = cover.print_cover(pid, 40)
    assert any("Dorso" in w for w in thin["preflight"]["warnings"])


def test_full_export_package(novel):
    pid = novel["id"]
    book.write_missing(pid)
    out = exporters.book(pid)
    types = {d["type"]: d for d in out}
    assert set(types) == {"book_docx", "book_pdf", "book_epub", "book_cover_ebook", "book_cover_print"}
    pdf_meta = json.loads(types["book_pdf"]["metadata_json"])
    assert pdf_meta["preflight"]["ok"] and pdf_meta["chapters"] == 6
    with zipfile.ZipFile(core.resolve(types["book_epub"]["path"])) as z:
        names = z.namelist()
        opf = z.read("OEBPS/content.opf").decode()
        assert names[0] == "mimetype" and "OEBPS/cover.jpg" in names and 'properties="cover-image"' in opf
        assert "urn:isbn:9780306406157" in opf and "<dc:creator>Autrice Prova</dc:creator>" in opf
        assert "OEBPS/dedica.xhtml" in names and sum(n.startswith("OEBPS/cap") for n in names) == 6
    from docx import Document

    doc = Document(core.resolve(types["book_docx"]["path"]))
    assert sum(1 for x in doc.paragraphs if x.style.name == "Heading 1") == 6
    assert abs(doc.sections[0].page_width.mm - 150) < 0.5 and len(doc.sections) == 7
    cp = json.loads(types["book_cover_print"]["metadata_json"])
    assert cp["pages"] == pdf_meta["pages"], "dorso calcolato sulle pagine reali dell'impaginato"


def test_book_pipeline_end_to_end(novel):
    pid = novel["id"]
    pipelines.start(pid)
    while worker.once():
        pass
    rows = core.rows("SELECT queue,status,error FROM jobs WHERE project_id=?", (pid,))
    assert {r["status"] for r in rows} == {"completed"}, rows
    assert book.stats(pid)["written"] == 6
    types = {d["type"] for d in core.rows("SELECT type FROM deliverables WHERE project_id=?", (pid,))}
    assert {"book_pdf", "book_epub", "book_docx", "book_cover_print"} <= types


def test_book_api_flow(client, fake_llm):
    p = client.post("/api/projects", json={"kind": "book", "title": "Faro", "concept": "Una lettera"}).json()
    pid = p["id"]
    assert client.put(f"/api/projects/{pid}/book/meta", json={"target_words": 6000, "isbn": "123"}).status_code == 422
    assert client.put(f"/api/projects/{pid}/book/meta", json={"target_words": 6000}).json()["target_words"] == 6000
    r = client.post(f"/api/projects/{pid}/book/architect", json={"chapters": 4, "parts": 2})
    assert r.status_code == 200 and len(r.json()["chapters"]) == 4
    cid = r.json()["chapters"][0]["id"]
    assert client.post(f"/api/projects/{pid}/book/chapters/{cid}/write").json()["words"] > 100
    ov = client.get(f"/api/projects/{pid}/book").json()
    assert ov["stats"]["written"] == 1 and ov["stats"]["chapters"] == 4
    pr = client.post(f"/api/projects/{pid}/book/chapters/{cid}/edit/copy").json()
    assert client.post(f"/api/projects/{pid}/book/passes/{pr['pass_id']}/accept").json()["accepted"]
    assert client.get(f"/api/projects/{pid}/book/chapters/{cid}/diff?v1=1&v2=2").json()["changes"] >= 1
    client.post(f"/api/projects/{pid}/book/write-missing", json={})
    exp = client.post(f"/api/projects/{pid}/book/export", json={})
    assert exp.status_code == 200, exp.text
    d = next(x for x in exp.json()["deliverables"] if x["type"] == "book_cover_ebook")
    assert client.get(f"/api/files?path={d['path']}").status_code == 200
    assert client.get("/api/files?path=../../etc/passwd").status_code == 422
    assert client.get("/static/book.html").status_code == 200


def test_scene_writing_for_film(project, fake_llm):
    p = project(kind="film")
    r = writer.write_units(p["id"], limit=2)
    assert r["written"] == 2
    assert "personaggi principali" in fake_llm.calls[0]["messages"][-1]["content"]  # prima il cast
    assert "sceneggiatura" in fake_llm.calls[1]["messages"][-1]["content"]
