"""Memoria ibrida con degrado controllato, agenti, asset, Story Bible."""

import pytest

from backend.app import advanced_memory, agent_orchestrator, assets, core, memory, story
from backend.app.errors import NotFound


def test_assets_dedup_and_story(project):
    p = project()
    a = assets.ingest(p["id"], "hero.txt", b"ref", "text/plain")
    d = assets.ingest(p["id"], "hero.txt", b"ref", "text/plain")
    assert d["deduplicated"] and d["id"] == a["id"]
    assert core.resolve(a["path"]).read_bytes() == b"ref"
    b = story.save_bible(p["id"], {"canon_summary": "Canon"})
    assert b["version"] == 1 and story.save_bible(p["id"], {"canon_summary": "Canon 2"})["version"] == 2
    c = story.upsert_character(p["id"], {"name": "Ada"})
    assert story.upsert_character(p["id"], {"name": "Ada", "description": "x"})["version"] == c["version"] + 1


def test_hybrid_search_degrades_without_ollama(project):
    p = project()
    story.save_bible(p["id"], {"canon_summary": "La chiave apre l'archivio"})
    memory.rebuild(p["id"])
    core.exec(
        "INSERT INTO memory_embeddings SELECT id,'nomic-embed-text',2,'[1,0]',created_at FROM memory_chunks WHERE project_id=?",
        (p["id"],),
    )
    res = advanced_memory.hybrid(p["id"], "chiave archivio")
    assert res and res[0]["semantic_score"] == 0 and res[0]["lexical_score"] > 0


def test_hybrid_search_semantic(project, fake_llm):
    p = project()
    story.save_bible(p["id"], {"canon_summary": "La chiave apre l'archivio"})
    memory.rebuild(p["id"])
    assert advanced_memory.vectorize(p["id"])["embedded"] > 0
    assert advanced_memory.hybrid(p["id"], "chiave")[0]["semantic_score"] > 0


def test_fts_or_query_and_special_chars(project):
    p = project()
    story.upsert_location(p["id"], {"name": "Archivio", "description": "Biblioteca sotterranea"})
    memory.rebuild(p["id"])
    assert memory.search(p["id"], "biblioteca inesistenteXYZ")
    assert memory.search(p["id"], 'AND OR "(') == []


def test_agent_chat_and_action(project, fake_llm):
    p = project()
    s = agent_orchestrator.session(p["id"])
    r = agent_orchestrator.chat(p["id"], s["id"], "controlla la continuità")
    assert r["agent"] == "Continuity Supervisor" and r["actions"]
    agent_orchestrator.execute(r["actions"][0]["id"])
    assert core.one("SELECT COUNT(*) n FROM review_notes WHERE project_id=?", (p["id"],))["n"] == 1
    with pytest.raises(Exception):
        agent_orchestrator.execute(r["actions"][0]["id"])  # gia eseguita
    with pytest.raises(NotFound):
        agent_orchestrator.chat(p["id"], "sessione-altrui", "ciao")


def test_quality_checks_measurable(project, fake_llm):
    from backend.app import quality

    p = project()
    q = quality.run(p["id"])
    tc = next(c for c in q["checks"] if c["type"] == "text_completeness")
    assert tc["status"] == "warning" and tc["details"]["written"] == 0
    a = assets.ingest(p["id"], "x.png", b"abc", "image/png")
    core.resolve(a["path"]).write_bytes(b"tampered")
    q = quality.run(p["id"])
    assert not q["passed"] and next(c for c in q["checks"] if c["type"] == "asset_integrity")["details"]["corrupted"]
