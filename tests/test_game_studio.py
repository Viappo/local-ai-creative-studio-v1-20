"""P7 Videogioco: GDD, NPC/oggetti/nemici/quest/dialoghi/livelli con validazione, generatori procedurali (puzzle
risolvibile per costruzione), contenuti e dialoghi dall'LLM, ritratti nel Dependency Engine, build dei template Godot
e QA (collisioni, navigazione, dialoghi, missioni, comandi, salvataggio). Con LACS_TEST_GODOT = percorso di Godot 4
i progetti vengono anche eseguiti davvero (QA a runtime headless)."""

import json
import os
import zipfile

import pytest

from backend.app import core, dependencies, game_builder, game_design as gd, game_qa, providers, story
from backend.app.errors import InvalidInput

GODOT = os.environ.get("LACS_TEST_GODOT")


def _setup(pid, template, combat=True):
    gd.save_gdd(pid, {"template": template, "title": "Il faro"})
    story.upsert_character(pid, {"name": "Ada", "description": "guardiana"})
    gd.npcs_from_characters(pid)
    npc = gd.entities(pid, "npc")[0]
    key = gd.save(pid, "item", {"name": "Chiave", "type": "key"})
    pot = gd.save(pid, "item", {"name": "Pozione", "type": "consumable", "effect": {"hp": 2}})
    if combat:
        gd.save(pid, "enemy", {"name": "Granchio", "hp": 2, "loot": [{"item": pot["id"]}]})
    dlg = gd.save(
        pid,
        "dialogue",
        {
            "name": "Saluto",
            "start": "a",
            "nodes": {
                "a": {
                    "speaker": "Ada",
                    "text": "Ciao",
                    "choices": [{"text": "Aiuto", "target": "b"}, {"text": "No", "target": "c"}],
                },
                "b": {"speaker": "Ada", "text": "Grazie", "actions": [{"type": "set_flag", "flag": "aiuto"}]},
                "c": {"speaker": "Ada", "text": "Peccato"},
            },
        },
    )
    gd.save(pid, "npc", {**npc, "dialogue": dlg["id"]}, npc["id"])
    gd.save(
        pid,
        "quest",
        {
            "name": "La chiave",
            "giver": npc["id"],
            "objectives": [{"type": "collect", "target": key["id"]}],
            "rewards": [{"item": pot["id"]}],
        },
    )
    return npc, key, pot


def test_gdd_entities_validation(project, fake_llm):
    p = project(kind="videogame")
    pid = p["id"]
    assert gd.gdd(pid)["template"] == "visual_novel"
    g = gd.gdd_from_story(pid, "adventure")
    assert g["template"] == "adventure" and g["core_loop"] and len(g["pillars"]) == 3 and g["version"] >= 2
    g = gd.save_gdd(pid, {"pillars": "uno\ndue"})
    assert g["pillars"] == ["uno", "due"] and g["title"] == "La luce del faro"
    with pytest.raises(InvalidInput):
        gd.save_gdd(pid, {"template": "mmorpg"})
    with pytest.raises(InvalidInput):
        gd.save(pid, "item", {"name": "X", "type": "spada laser"})
    with pytest.raises(InvalidInput):
        gd.save(pid, "enemy", {"name": "X", "hp": 0})
    with pytest.raises(InvalidInput):
        gd.save(pid, "quest", {"name": "Vuota", "objectives": []})
    with pytest.raises(InvalidInput):
        gd.save(pid, "dialogue", {"name": "D", "start": "zz", "nodes": {"a": {"text": "x"}}})
    with pytest.raises(InvalidInput):
        gd.save(pid, "level", {"name": "L", "template": "puzzle", "width": 5, "height": 4, "tiles": ["#####", "#@X #"]})
    lv = gd.save(
        pid,
        "level",
        {
            "name": "L",
            "template": "topdown_rpg",
            "width": 6,
            "height": 4,
            "tiles": ["######"],
            "entities": [{"type": "player", "x": 1, "y": 1}],
        },
    )
    assert len(lv["tiles"]) == 4 and lv["tiles"][1] == "......" and lv["tile_size"] == 32
    with pytest.raises(InvalidInput):
        gd.save(pid, "level", {**lv, "entities": [{"type": "player", "x": 99, "y": 1}]}, lv["id"])
    it = gd.save(pid, "item", {"name": "Mela", "type": "consumable", "effect": {"hp": 1}})
    assert it["stackable"] and it["effect"] == {"hp": 1}
    assert gd.delete(pid, it["id"]) and len(gd.entities(pid, "item")) == 0


def test_content_and_dialogue_from_story(project, fake_llm):
    p = project(kind="videogame")
    pid = p["id"]
    story.upsert_character(pid, {"name": "Ada", "description": "guardiana"})
    gd.save_gdd(pid, {"template": "topdown_rpg"})
    made = gd.content_from_story(pid)
    assert made == {"items": 2, "enemies": 1, "quests": 1}
    q = gd.entities(pid, "quest")[0]
    ada = gd.find_by_name(pid, "npc", "Ada")
    olio = gd.find_by_name(pid, "item", "Olio")
    # gli obiettivi puntano agli id; l'NPC inesistente proposto dall'LLM viene scartato
    assert [(o["type"], o["target"]) for o in q["objectives"]] == [("talk", ada["id"]), ("collect", olio["id"])]
    assert q["giver"] == ada["id"] and q["rewards"][0]["item"] == gd.find_by_name(pid, "item", "Chiave del faro")["id"]
    assert gd.content_from_story(pid) == {"items": 0, "enemies": 0, "quests": 0}  # niente doppioni
    d = gd.dialogue_from_text(pid, ada["id"], "Ada chiede aiuto per la lanterna")
    assert [c["target"] for c in d["nodes"]["n1"]["choices"]] == ["n2", "n3"]  # il collegamento rotto e tolto
    assert d["nodes"]["n4"]["next"] == "" and gd.get(pid, ada["id"])["dialogue"] == d["id"]


@pytest.mark.parametrize("template", ["topdown_rpg", "platformer", "puzzle", "point_click", "adventure"])
def test_procedural_levels_pass_static_qa(project, template):
    p = project(kind="videogame")
    pid = p["id"]
    _setup(pid, template, combat=template in ("topdown_rpg", "platformer"))
    lv = gd.generate_level(pid, template, seed=7)
    fam = gd.family(template)
    assert lv["template"] == template and len(lv["tiles"]) == lv["height"]
    if fam == "puzzle":
        sol = game_qa.solve_sokoban(lv["tiles"])
        assert sol["solvable"] and sol["moves"] == lv["par_moves"] >= 6
    if fam == "topdown":
        types = {e["type"] for e in lv["entities"]}
        assert {"player", "exit", "npc", "item"} <= types and ("enemy" in types) == (template == "topdown_rpg")
    data = game_builder.game_data(pid, template, core.EX / pid / "tmp_game")
    checks = {c[0]: c for c in game_qa.check_game_data(data)}
    assert checks["game_collision"][1] == "passed", checks["game_collision"]
    assert checks["game_level_navigation"][1] in ("passed", "warning"), checks["game_level_navigation"]
    assert checks["game_dialogues"][1] == "passed" and checks["game_input"][1] == "passed"


def test_static_qa_catches_broken_games(project):
    p = project(kind="videogame")
    pid = p["id"]
    npc, key, pot = _setup(pid, "topdown_rpg")
    data = {
        "family": "topdown",
        "input": game_builder.INPUT["topdown"],
        "npcs": {npc["id"]: {"name": "Ada", "dialogue": "manca"}},
        "items": {key["id"]: {"name": "Chiave"}},
        "enemies": {},
        "levels": [
            {
                "id": "L1",
                "name": "Uno",
                "tiles": ["#####", "#.#.#", "#####"],
                "entities": [
                    {"type": "player", "x": 1, "y": 1},
                    {"type": "exit", "x": 3, "y": 1, "props": {}},
                    {"type": "item", "ref": key["id"], "x": 2, "y": 1},
                    {"type": "door", "x": 1, "y": 1, "props": {"to_level": "L9"}},
                ],
            }
        ],
        "dialogues": {
            "d1": {
                "name": "Loop",
                "start": "a",
                "nodes": {"a": {"next": "b"}, "b": {"next": "a"}, "c": {"choices": [{"target": "zz"}]}},
            }
        },
        "quests": {
            "q": {
                "name": "Q",
                "objectives": [{"type": "defeat", "target": "orco"}, {"type": "collect", "target": pot["id"]}],
            }
        },
    }
    c = {x[0]: x for x in game_qa.check_game_data(data)}
    assert c["game_collision"][1] == "failed" and "dentro un muro" in c["game_collision"][2]["problemi"][0]
    nav = c["game_level_navigation"][2]["problemi"]
    assert any("irraggiungibile" in x for x in nav) and any("inesistente" in x for x in nav)
    dl = c["game_dialogues"][2]["problemi"]
    assert any("ciclo" in x for x in dl) and any("zz" in x for x in dl) and any("dialogo inesistente" in x for x in dl)
    assert c["game_quests"][1] == "failed" and len(c["game_quests"][2]["problemi"]) == 2
    del data["input"]["save"]
    data["input"]["attack"] = ["E"]
    c = {x[0]: x for x in game_qa.check_game_data(data)}
    assert (
        c["game_input"][1] == "failed"
        and c["game_input"][2]["mancanti"] == ["save"]
        and c["game_input"][2]["conflitti"]
    )
    # puzzle impossibile: la cassa e in un angolo
    data2 = {
        "family": "puzzle",
        "input": game_builder.INPUT["puzzle"],
        "levels": [{"id": "P", "name": "P", "tiles": ["#####", "#$ .#", "#@  #", "#####"], "entities": []}],
    }
    assert game_qa.solve_sokoban(data2["levels"][0]["tiles"])["solvable"] is False
    assert {x[0]: x for x in game_qa.check_game_data(data2)}["game_level_navigation"][1] == "failed"
    assert game_qa.solve_sokoban(["#####", "#@$.#", "#####"]) == {"solvable": True, "moves": 1, "states": 2}


def test_build_templates_and_portrait_dependency(project, fake_comfy, monkeypatch):
    p = project(kind="videogame")
    pid = p["id"]
    npc, key, pot = _setup(pid, "topdown_rpg")
    ada = core.one("SELECT id FROM story_characters WHERE project_id=? AND name='Ada'", (pid,))["id"]
    por = gd.generate_portrait(pid, ada, "happy")
    assert (
        por["status"] == "generated" and "video game dialogue portrait" in fake_comfy.graphs[-1]["6"]["inputs"]["text"]
    )
    g = providers.godot()
    monkeypatch.setattr(g, "exe", lambda: None)
    r = game_builder.build(pid, "topdown_rpg")
    root = core.EX / pid / "godot_project"
    data = json.loads((root / "data.json").read_text())
    assert data["family"] == "topdown" and data["combat"] and len(data["levels"]) == 2 and data["start_level"]
    names = set(zipfile.ZipFile(core.resolve(r["path"])).namelist())
    assert {"project.godot", "main.tscn", "data.json", "game_state.gd", "world_level.gd", "qa_runner.gd"} <= names
    qa = {c[0]: c[1] for c in r["qa"]["checks"]}
    assert (
        qa["game_collision"] == "passed"
        and qa["game_save_load"] == "passed"
        and qa["game_missing_resources"] == "passed"
    )
    assert qa["game_runtime"] == "warning"  # Godot non installato in questo test
    # il ritratto dipende dall'aspetto di Ada: cambiarlo lo rende da rifare, e con lui il progetto esportato
    inv = dependencies.invalidate(pid, "character", [ada], ["visual"], "nuovo look")
    assert {(i["type"], i["id"]) for i in inv} >= {("game_portrait", por["id"]), ("deliverable", r["id"])}
    st = {i["type"] for i in dependencies.stale_items(pid)}
    assert {"game_portrait", "deliverable"} <= st
    out = dependencies.regenerate(pid, types=["game_portrait"])
    assert (
        len(out["regenerated"]) == 1
        and core.one("SELECT status FROM game_portraits WHERE id=?", (por["id"],))["status"] == "generated"
    )
    # visual novel: resta il generatore dedicato dalle scene
    nid = core.uid()
    core.exec(
        "INSERT INTO narrative_nodes(id,project_id,parent_id,type,title,ordinal,status,content_json,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (nid, pid, None, "scene", "S", 1, "draft", json.dumps({"text": "Ciao"}), core.now(), core.now()),
    )
    vn = game_builder.build(pid, "visual_novel")
    assert vn["template"] == "visual_novel" and (root / "story.json").exists()


@pytest.mark.skipif(not GODOT, reason="LACS_TEST_GODOT non impostato: QA a runtime con Godot reale saltato")
@pytest.mark.parametrize("template", ["topdown_rpg", "platformer", "puzzle", "point_click", "adventure"])
def test_real_godot_runtime_qa(project, monkeypatch, template):
    p = project(kind="videogame")
    pid = p["id"]
    _setup(pid, template, combat=template in ("topdown_rpg", "platformer"))
    gd.generate_level(pid, template, seed=3)
    gd.generate_level(pid, template, seed=4)
    g = providers.godot()
    monkeypatch.setattr(g, "exe", lambda: GODOT)
    r = game_builder.build(pid, template)
    qa = {c[0]: (c[1], c[2]) for c in r["qa"]["checks"]}
    assert qa["game_runtime"][0] == "passed", qa["game_runtime"]
    assert qa["game_runtime_input"][0] == "passed" and qa["game_runtime_input"][1]["value"].startswith("QA_OK")


def test_game_api(project, client, fake_llm):
    p = project(kind="videogame")
    pid = p["id"]
    cat = client.get("/api/game/catalog").json()
    assert set(cat["templates"]) == {"visual_novel", "point_click", "topdown_rpg", "platformer", "puzzle", "adventure"}
    assert (
        client.put(f"/api/projects/{pid}/game/design", json={"template": "platformer", "pitch": "salta"}).json()[
            "template"
        ]
        == "platformer"
    )
    assert client.put(f"/api/projects/{pid}/game/design", json={"template": "mmo"}).status_code == 422
    it = client.post(f"/api/projects/{pid}/game/item", json={"name": "Moneta", "type": "collectible"}).json()
    assert it["kind"] == "item"
    assert (
        client.put(
            f"/api/projects/{pid}/game/item/{it['id']}", json={"name": "Moneta d'oro", "type": "collectible"}
        ).json()["name"]
        == "Moneta d'oro"
    )
    assert client.put(f"/api/projects/{pid}/game/enemy/{it['id']}", json={"name": "x"}).status_code == 404
    assert client.post(f"/api/projects/{pid}/game/item", json={"name": "X", "type": "boh"}).status_code == 422
    lv = client.post(f"/api/projects/{pid}/game/levels/generate", json={"template": "puzzle", "seed": 5}).json()
    assert lv["kind"] == "level" and lv["par_moves"] >= 6
    assert len(client.get(f"/api/projects/{pid}/game/level").json()) == 1
    ov = client.get(f"/api/projects/{pid}/game").json()
    assert ov["template"] == "platformer" and ov["item"] == 1 and ov["level"] == 1
    assert client.delete(f"/api/projects/{pid}/game/item/{it['id']}").json()["ok"]
    assert client.get("/static/game.html").status_code == 200 and client.get("/static/game.js").status_code == 200
