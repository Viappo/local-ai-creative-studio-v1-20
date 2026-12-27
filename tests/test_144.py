"""1.44: romanzi scorrevoli (scena per scena, gancio finale, controllo dello stile) e numero di personaggi nelle vignette."""

import json

from backend.app import book, book_style, comic_staging, core

from test_comic_142 import GRAPH


def test_style_check_finds_cliches_telling_and_walls_of_text():
    bad = (
        "Un brivido lungo la schiena la colse mentre si sentiva triste e provava una profonda paura. "
        + "La stanza era buia e la stanza era fredda e la stanza era vuota e lei guardava la stanza senza capire "
        "perche la stanza fosse cosi diversa da come la ricordava quando era bambina e correva nella stanza. " * 6
    )
    r = book_style.check(bad)
    assert r["cliches"] and len(r["telling"]) >= 2 and r["long_paragraphs"] == 1 and "stanza" in r["repeated_words"]
    assert book_style.needs_revision(r) and r["score"] < 60
    good = (
        "«Chi ha spostato la tela?» chiese Marta.\n\nIl custode alzo le spalle. «Nessuno. Era cosi stamattina.»\n\n"
        "Lei passo il dito sul bordo della cornice. Polvere fresca. Qualcuno l'aveva toccata da meno di un'ora."
    )
    g = book_style.check(good)
    assert not g["problems"] and g["score"] >= 90 and g["dialogue_ratio"] > 0.5


def test_clean_removes_model_chatter_and_duplicates():
    raw = "Ecco la scena richiesta:\n\n**Scena 2**\n\nLa porta si apri.\n\nLa porta si apri.\n\n*Lui* entro.\n\nFine del capitolo."
    assert book_style.clean(raw) == "La porta si apri.\n\nLui entro."


def test_scenes_keep_beat_order_and_minimum_length():
    s = book_style.scenes(["a", "b", "c", "d", "e", "f"], 1200)
    assert [x[0] for x in s] == ["a; b", "c; d", "e; f"] and all(w >= 350 for _, w in s)
    assert book_style.scenes(["a", "b", "c"], 2400) == [("a", 800), ("b", 800), ("c", 800)]


def _novel(project):
    p = project(kind="book", title="Il faro", concept="Ada scopre un segreto", style="thriller")
    book.save_meta(p["id"], {"target_words": 6000})
    book.architect(p["id"], chapters_count=3, parts_count=1)
    return p["id"]


def test_chapter_written_scene_by_scene_with_hook(project, fake_llm, monkeypatch):
    pid = _novel(project)
    c1 = book.chapters(pid)[0]
    book.update_chapter(pid, c1["id"], {"hook": "il faro si spegne da solo", "reveal": "la lettera e falsa"})
    before = len(fake_llm.calls)
    r = book.write_chapter(pid, c1["id"])
    gens = [c for c in fake_llm.calls[before:] if c["capability"] == "text.generate"]
    scenes = [g["messages"][-1]["content"] for g in gens if "ORA SCRIVI LA SCENA" in g["messages"][-1]["content"]]
    assert r["scenes"] == 3 and len(scenes) == 3
    assert "Apri il capitolo nel vivo" in scenes[0] and "Non concludere il capitolo" in scenes[0]
    assert "gancio" in scenes[-1] and "GANCIO FINALE: il faro si spegne da solo" in scenes[-1]
    assert "RIVELAZIONE DEL CAPITOLO: la lettera e falsa" in scenes[1]
    assert "TESTO GIA SCRITTO DEL CAPITOLO" in scenes[1] and "REGOLE DI STILE" in scenes[0]
    text = book.chapter(pid, c1["id"])["text"]
    assert r["words"] == book.words(text) and r["words"] > 900 and "style" in r
    # il testo finto ripete le stesse parole e non ha dialoghi: ogni scena viene ripassata con l'elenco dei problemi
    assert sum("CORREGGI SOLO QUESTI PROBLEMI" in g["messages"][-1]["content"] for g in gens) == 3
    # scena con difetti: un ripasso mirato con l'elenco dei problemi, tenuto solo se non peggiora
    monkeypatch.setattr(book_style, "needs_revision", lambda rep: True)
    before = len(fake_llm.calls)
    book.write_chapter(pid, book.chapters(pid)[1]["id"])
    rev = [c["messages"][-1]["content"] for c in fake_llm.calls[before:] if "CORREGGI SOLO QUESTI" in c["messages"][-1]["content"]]
    assert len(rev) == 3 and "TESTO DA REVISIONARE:" in rev[0]
    assert "vibrava" in book.chapter(pid, book.chapters(pid)[1]["id"])["text"]


def test_architect_asks_for_commercial_plot(project, fake_llm):
    pid = _novel(project)
    prompt = next(c for c in fake_llm.calls if "Progetta il romanzo" in c["messages"][-1]["content"])
    assert "gancio finale" in prompt["messages"][-1]["content"] and "colpo di scena" in prompt["messages"][-1]["content"]
    assert "central_question" in prompt["schema"]["required"]
    assert "hook" in book.chapters(pid)[0] and book.meta(pid)["logline"]


def test_default_book_has_shorter_page_turner_chapters(project, fake_llm):
    p = project(kind="book", title="Lungo", concept="x", style="thriller")
    book.save_meta(p["id"], {"target_words": 60000})
    book.architect(p["id"])
    assert len(book.chapters(p["id"])) == 24


def test_panel_tells_the_model_how_many_people():
    st = [{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}]
    g = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st, {}, "medium shot on a cliff", "comic", 896, 1152,
                                  "Ada")
    assert g["6"]["inputs"]["text"].startswith("exactly two people") and "extra person" in g["7"]["inputs"]["text"]
    crowd = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st, {}, "wide shot of a market crowd", "comic",
                                      896, 1152, "Ada")
    assert "exactly two" not in crowd["6"]["inputs"]["text"] and "extra person" not in crowd["7"]["inputs"]["text"]
    assert core  # import usato dai fixture


def test_animation_motion_uses_feature_animation_principles():
    from backend.app import motion_prompt

    shot = {"prompt": "a fox runs to the river", "description": "the fox stops and looks back", "movement": "pan"}
    a = motion_prompt.template(shot, "3D animated feature film still, fantasy")
    f = motion_prompt.template(shot, "cinematic film still")
    assert "anticipation" in a and "Realistic motion" not in a and "Realistic motion" in f


def test_long_book_is_planned_in_pieces(project, fake_llm):
    p = project(kind="book", title="Lungo", concept="x", style="thriller")
    book.save_meta(p["id"], {"target_words": 40000})
    book.architect(p["id"], parts_count=2)
    calls = [c for c in fake_llm.calls if c["capability"] == "text.structured"]
    plans = [c for c in calls if list(c["schema"]["properties"]) == ["chapters"]]
    assert len(book.chapters(p["id"])) == 16 and len(plans) == 3
    assert "dal capitolo 7 al 12 di 16" in plans[1]["messages"][-1]["content"]
    assert "CAPITOLI GIA PROGETTATI:\n1. La notte 1" in plans[1]["messages"][-1]["content"]
    chs = book.chapters(p["id"])
    assert chs[6]["beats"][0] == "beat 6.1" and len({c["part_id"] for c in chs}) == 2
    assert "Domanda centrale: Chi ha scritto la lettera?" in book.meta(p["id"])["premise"]


def test_plot_planned_by_gpt_oss_when_installed_with_fallback(project, fake_llm, monkeypatch):
    from backend.app import providers

    monkeypatch.setattr(type(providers.ollama()), "installed_models", lambda self: ["qwen3:8b", "gpt-oss:20b"])
    assert book.plan_model() == "gpt-oss:20b"
    p = project(kind="book", title="Il faro", concept="x", style="thriller")
    book.architect(p["id"], chapters_count=3, parts_count=1)
    arch = [c for c in fake_llm.calls if "Progetta il romanzo" in c["messages"][-1]["content"]]
    assert arch[-1]["model"] == "gpt-oss:20b"
    # se il modello grande non ce la fa (memoria, tempo) la trama la progetta il modello normale
    real = fake_llm.execute

    def boom(job):
        if job.get("model") == "gpt-oss:20b":
            raise RuntimeError("out of memory")
        return real(job)

    monkeypatch.setattr(providers.ollama(), "execute", boom)
    p2 = project(kind="book", title="Il faro 2", concept="x", style="thriller")
    book.architect(p2["id"], chapters_count=3, parts_count=1)
    assert len(book.chapters(p2["id"])) == 3
    assert core.one("SELECT id FROM audit_events WHERE project_id=? AND event='book.architect_fallback'", (p2["id"],))
    monkeypatch.setattr(type(providers.ollama()), "installed_models", lambda self: ["qwen3:8b"])
    assert book.plan_model() == "qwen3:8b"


def test_missing_chapters_are_planned_and_planner_unloaded(project, fake_llm, monkeypatch):
    from backend.app import providers

    monkeypatch.setattr(type(providers.ollama()), "installed_models", lambda self: ["qwen3:8b", "gpt-oss:20b"])
    real = fake_llm.execute

    def one_chapter(job):  # come gpt-oss:20b in CI: un solo capitolo invece di tre
        out = real(job)
        if "parts" in job.get("schema", {}).get("properties", {}):
            out["data"]["parts"] = [{"title": "Parte", "chapters": out["data"]["parts"][0]["chapters"][:1]}]
        return out

    monkeypatch.setattr(providers.ollama(), "execute", one_chapter)
    p = project(kind="book", title="Il faro", concept="x", style="thriller")
    book.architect(p["id"], chapters_count=3, parts_count=1)
    chs = book.chapters(p["id"])
    assert len(chs) == 3 and chs[1]["beats"][0] == "beat 1.1" and chs[2]["target_words"] > 0
    plans = [c for c in fake_llm.calls if c.get("model") == "gpt-oss:20b"]
    assert plans and all(c.get("keep_alive") == 0 for c in plans)
    assert any("dal capitolo 2 al 3 di 3" in c["messages"][-1]["content"] for c in plans), [c["messages"][-1]["content"][-300:] for c in plans]


def test_sentences_copied_from_earlier_scenes_are_removed():
    prev = "Il cuore le batteva forte, ma non per la paura. Poi usci."
    new = "Si inginocchio. Il cuore le batteva forte, ma non per la paura. Trovo la chiave sotto il cestino di lino."
    assert book_style.clean(new, previous=prev) == "Si inginocchio. Trovo la chiave sotto il cestino di lino."
    r = book_style.check(("Si inginocchio davanti alla porta e ascolto. " * 5) + "Parole " * 420)
    assert "inginocchio" in r["repeated_words"] and any("dialogo" in x for x in r["problems"])
