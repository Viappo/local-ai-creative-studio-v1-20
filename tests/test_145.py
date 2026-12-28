"""1.45: il corto di Stefano usava immagini ferme e si bloccava al controllo finale (PC AMD, ComfyUI sulla CPU)."""
import json
from backend.app import comfy_runtime, ltx_video, model_manager, parallax, stages, video_qc
from backend.app.media import PRESETS

REAL_ENSURE = model_manager.ensure  # conftest lo sostituisce nei test: qui si prova quello vero


def test_qc_checks_the_real_resolution_not_always_1080():
    # film e animazioni escono a 1280x720: prima il QC li confrontava con 1920x1080 e bloccava la consegna
    a = {"video": {"width": 1280, "height": 720, "fps": 24, "codec": "h264", "pix_fmt": "yuv420p"}}
    preset = next(k for k, v in PRESETS.items() if tuple(v["size"]) == (1280, 720))
    c = video_qc.check(a, preset, {})
    assert not any("Risoluzione" in p for p in c.get("problems", []))
    c = video_qc.check(a, "custom", {})
    assert not any("Risoluzione" in p for p in c.get("problems", []))


def test_ltx_runs_on_cpu_unless_gpu_only(monkeypatch):
    monkeypatch.setattr(ltx_video, "workflow", lambda pid=None: {"nodes": {}})
    monkeypatch.setattr(ltx_video, "_on_cpu", lambda: True)
    monkeypatch.setattr(ltx_video, "_mode", lambda: "on")
    assert ltx_video.limit_s() == ltx_video.SLOW_LIMIT_CPU_S
    monkeypatch.setattr(ltx_video, "_mode", lambda: "gpu")
    assert "CPU" in (ltx_video.unavailable_reason() or "")


def test_establishing_shots_skip_ltx_on_cpu():
    assert stages.establishing({"shot_size": "EWS", "dialogue": ""})
    assert stages.establishing({"shot_size": "WS"})
    assert not stages.establishing({"shot_size": "WS", "dialogue": "Andiamo!"})
    assert not stages.establishing({"shot_size": "MCU", "dialogue": ""})


def test_missing_models_are_downloaded_once(monkeypatch):
    calls = []
    monkeypatch.setattr(model_manager, "ensure", lambda cids, **k: calls.append(list(cids)) or [])
    monkeypatch.setattr(parallax, "available", lambda: False)
    monkeypatch.setattr(parallax, "_tried_download", False)
    assert parallax.ensure_model() is False
    assert parallax.ensure_model() is False
    assert calls == [["depth-anything-v2-small"]]
    monkeypatch.setattr(ltx_video, "workflow", lambda pid=None: None)
    monkeypatch.setattr(ltx_video, "_mode", lambda: "on")
    assert ltx_video.ensure_installed() == []
    assert calls[-1] == ltx_video.COMPONENTS
    monkeypatch.setattr(ltx_video, "_mode", lambda: "off")
    n = len(calls)
    ltx_video.ensure_installed()
    assert len(calls) == n


def test_ensure_offline_downloads_nothing(monkeypatch):
    monkeypatch.setattr(model_manager.settings, "load", lambda: {"offline": True})
    monkeypatch.setattr(model_manager, "install", lambda *a, **k: (_ for _ in ()).throw(AssertionError("download")))
    err = REAL_ENSURE(["ltxv-2b-distilled"])
    assert err and "offline" in err[0]


def test_back_to_gpu_never_keeps_cpu_flag(tmp_path, monkeypatch):
    lock = {"components": {"comfyui": {"backend": "rocm", "launch_args": comfy_runtime.BASE + ["--cpu"]}}}
    monkeypatch.setattr(comfy_runtime, "_read", lambda: lock)
    monkeypatch.setattr(comfy_runtime, "_write", lambda l: None)
    comfy_runtime.set_level(1, "prova")
    e = comfy_runtime.set_level(0, "torna")
    assert "--cpu" not in e["launch_args"]


def test_installer_replaces_cpu_torch_and_decodes_on_cpu_for_rx6000():
    ps = open("installer/common.ps1", encoding="utf-8-sig").read()
    assert "'--reinstall-package', 'torch'" in ps
    assert "'--cpu-vae'" in ps


def test_book_bible_gives_voices_secrets_places_and_clues(fake_llm, project):
    from backend.app import book

    pid = project(kind="book", title="Il faro", concept="Una lettera", style="thriller")["id"]
    book.save_meta(pid, {"target_words": 9000})
    book.architect(pid, chapters_count=4, parts_count=1)
    ch = book.chapters(pid)[0]
    assert ch["location"] == "Faro di Capo Nero" and ch["clue"]
    n = len(fake_llm.calls)
    book.write_chapter(pid, ch["id"])
    p = "\n".join(json.dumps(c.get("messages"), ensure_ascii=False) for c in fake_llm.calls[n:])
    assert "Come parla: frasi corte" in p and "Segreto" in p
    assert "DOVE: Faro di Capo Nero" in p and "INDIZIO DA SEMINARE" in p
    assert "LUOGO Faro di Capo Nero" in p
    assert "SOTTOTRAME DA FAR AVANZARE" in p


def test_architect_keeps_only_the_chapters_asked():
    from backend.app import book

    data = {"parts": [{"title": "A", "chapters": [{"t": 1}, {"t": 2}]}, {"title": "B", "chapters": [{"t": 3}, {"t": 4}]}]}
    out = book._trim_chapters(data, 3)
    assert [len(p["chapters"]) for p in out["parts"]] == [2, 1]
    assert len(book._trim_chapters(out, 1)["parts"]) == 1


def test_paused_batch_stays_paused_and_nothing_restarts_during_repair(monkeypatch):
    from backend.app import comfy_doctor, comic_batch

    assert "paused" in comic_batch._KEEP_PAUSE
    monkeypatch.setitem(comfy_doctor._repair_state, "running", True)
    assert comfy_runtime.repairing()
    monkeypatch.setattr(comfy_runtime, "can_restart", lambda: True)
    monkeypatch.setattr(comfy_runtime, "restart", lambda *a, **k: (_ for _ in ()).throw(AssertionError("riavvio")))
    assert comfy_runtime.ensure_running() is False
    assert comfy_runtime.watchdog(now=10**9) is None


def test_installer_keeps_comfyui_on_torch_215():
    ps = open("installer/common.ps1", encoding="utf-8-sig").read()
    assert "torch = '<2.16'" in ps and 'torch[device-$gfx]$($script:TorchMax.torch)' in ps


def test_comic_style_is_drawn_not_photographic():
    from backend.app import comic_pro

    pos, neg = comic_pro.style_lock({"kind": "comic", "style": "fantasy realistico, cinematografico, fotorealistico"})
    assert "comic book illustration:1.3" in pos and "realistic" not in pos.lower() and "cinemat" not in pos.lower()
    assert "photorealistic" in neg and "photograph" in neg
    film_pos, _ = comic_pro.style_lock({"kind": "film", "style": "realistico"})
    assert "photographic" in film_pos  # il film resta fotografico


def test_repeated_sentences_inside_a_scene_are_removed():
    from backend.app import book_style

    t = ("Un'altra voce. Non aveva tempo per parlare. Solo per muoversi.\n\nLara apri la porta del deposito.\n\n"
         "Un'altra voce. Non aveva tempo per parlare. Solo per muoversi verso il buio.")
    out = book_style.clean(t)
    assert out.count("Non aveva tempo per parlare") == 1 and "Lara apri la porta" in out
    assert "«Sì.»" in book_style.clean("«Sì.»\n\nPoi usci.\n\n«Sì.» disse ancora.")


def test_style_check_flags_staccato_fragments_and_not_but_tic():
    from backend.app import book_style

    t = (
        "Era una mappa. Un documento. Un segreto. Una verita. Un'eco. Un passo. Lara si fermo davanti alla porta. "
        "Non era un'eco, ma un'interferenza. Non era il proprietario, ma un altro. Non era una mappa, ma una verita. "
        "Non era paura, ma rabbia.")
    r = book_style.check(t)
    assert any("una-tre parole" in p for p in r["problems"]) and any("non era" in p for p in r["problems"])
    assert book_style.needs_revision(r)


def test_choppy_prose_is_flagged_and_repeated_short_chains_removed():
    from backend.app import book_style

    choppy = "Si alzo. Era piu vicina. Era sempre li. Un passo. Due. Tre. Si volto. Niente. " * 12
    r = book_style.check(choppy)
    assert any("frasi troppo corte" in p for p in r["problems"]) and r["score"] < 60
    t = "Si alzo. Era sempre li. Un passo.\n\nLara corse via dal palazzo verso il canale.\n\nSi alzo. Era sempre li. Un passo."
    out = book_style.clean(t)
    assert out.count("Era sempre li") == 1
    flowing = ("Lara attraverso il cortile bagnato mentre le campane di San Marco battevano le undici, e si chiese chi "
               "avesse lasciato la porta del deposito socchiusa. ") * 3
    assert not any("frasi troppo corte" in p for p in book_style.check(flowing)["problems"])


def test_cast_prompts_respect_sex_and_race_of_the_idea(fake_llm, project):
    from backend.app import comic_pro

    pid = project(kind="comic", title="Volume Zero", concept="Enialys, nato da una sacerdotessa elfa, e mezzo drow")["id"]
    n = len(fake_llm.calls)
    comic_pro.ensure_cast(pid)
    sent = json.dumps([c.get("messages") for c in fake_llm.calls[n:]], ensure_ascii=False)
    assert "RISPETTA ALLA LETTERA" in sent and "maschio" in sent


def test_panel_prompt_keeps_the_sex_of_the_characters(project):
    from backend.app import story, visual_comics

    pid = project(kind="comic", title="Volume Zero", concept="Enialys")["id"]
    story.upsert_character(pid, {"name": "Enialys", "role": "protagonista", "description": "mezzo drow",
                                 "visual_identity": {"prompt": "young man, half drow half high elf, ash-grey skin"}})
    pos, neg, _ = visual_comics.build_prompt(pid, {"prompt": "Enialys hides in the forest", "caption": "",
                                                   "dialogue_json": "[]"})
    assert "male character" in pos and "feminine face" in neg
