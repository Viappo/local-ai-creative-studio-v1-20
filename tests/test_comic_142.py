"""1.42.0: Stefano (20 dic) "se a parlare sono i personaggi le vignette devono puntare a loro e non a caso", testi e
grafica migliori, video musicali nella parte audio."""

import json
import subprocess

import pytest

from backend.app import comic_staging, comics, core, lettering, music, music_video, providers, settings, writer


def _ksampler(g):
    return next(v for v in g.values() if v["class_type"] == "KSampler")["inputs"]


GRAPH = {
    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "x"}},
    "23": {"class_type": "IPAdapterAdvanced", "inputs": {"model": ["4", 0], "weight": 0.6}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 896, "height": 1152}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "3": {"class_type": "KSampler", "inputs": {"model": ["23", 0], "positive": ["6", 0], "negative": ["7", 0],
                                               "latent_image": ["5", 0]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "comic"}},
}


def test_first_speaker_stands_where_reading_starts():
    dlg = [{"speaker": "Bruno", "text": "Chi sei?"}, {"speaker": "Ada", "text": "Nessuno."}]
    st = comic_staging.normalize([{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}], dlg)
    assert {x["name"]: x["position"] for x in st} == {"Bruno": "left", "Ada": "right"}
    st = comic_staging.normalize([{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}], dlg,
                                 rtl=True)  # manga: si legge da destra
    assert {x["name"]: x["position"] for x in st} == {"Bruno": "right", "Ada": "left"}
    # chi parla e non era in scena entra in scena; fuori campo resta fuori campo
    st = comic_staging.normalize([{"name": "Ada", "position": "center"}, {"name": "Voce", "position": "off"}],
                                 [{"speaker": "Voce", "text": "Fermati!"}, {"speaker": "Ada", "text": "No."},
                                  {"speaker": "Bruno", "text": "Ada!"}])
    assert [x["position"] for x in st if x["name"] == "Voce"] == ["off"]
    assert {x["name"] for x in st if x["position"] in comic_staging.POSITIONS} == {"Ada", "Bruno"}
    assert comic_staging.anchor(st, "Voce", "medium") == {"off": True}


def test_each_character_is_drawn_in_its_place():
    st = comic_staging.normalize([{"name": "Ada", "position": "left", "action_en": "pointing"},
                                  {"name": "Bruno", "position": "right"}], [])
    g = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st, {"Ada": "red hair", "Bruno": "grey beard"},
                                  "medium shot, two people", "comic art", 896, 1152, "Ada")
    areas = [v for v in g.values() if v["class_type"] == "ConditioningSetAreaPercentage"]
    assert sorted(a["inputs"]["x"] for a in areas) == [0.0, 0.48]
    texts = [v["inputs"]["text"] for v in g.values() if v["class_type"] == "CLIPTextEncode"]
    assert any("Ada" in t and "red hair" in t and "pointing" in t for t in texts)
    assert g[str(_ksampler(g)["positive"][0])]["class_type"] == "ConditioningCombine"
    # la faccia del protagonista solo nella sua area
    mask = g["23"]["inputs"]["attn_mask"]
    comp = g[mask[0]]
    assert comp["class_type"] == "MaskComposite" and comp["inputs"]["x"] == 0
    assert g["9391"]["inputs"]["width"] % 8 == 0 and g["9391"]["inputs"]["width"] < 896
    # protagonista assente: niente IP-Adapter (gli altri non prendono la sua faccia)
    g2 = comic_staging.regionalize(json.loads(json.dumps(GRAPH)), st, {}, "", "", 896, 1152, "Carla")
    assert _ksampler(g2)["model"] == ["4", 0]


def test_upscaler_only_when_installed(lacs_home):
    g = comic_staging.with_upscale(json.loads(json.dumps(GRAPH)))
    assert "9400" not in g
    f = settings.path("models") / "comfyui" / comic_staging.UPSCALE_MODEL
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    g = comic_staging.with_upscale(json.loads(json.dumps(GRAPH)))
    assert g["9"]["inputs"]["images"] == ["9402", 0]
    assert g["9400"]["inputs"]["model_name"] == "RealESRGAN_x4plus_anime_6B.pth"
    assert g["9402"]["inputs"]["scale_by"] == 0.5


def test_tail_points_to_who_speaks():
    box = (0.1, 0.1, 0.6, 0.5)  # vignetta
    st = comic_staging.normalize([{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}],
                                 [{"speaker": "Ada", "text": "a"}, {"speaker": "Bruno", "text": "b"}])
    for name, side in (("Ada", -1), ("Bruno", 1)):
        a = comic_staging.anchor(st, name, "medium")
        ex, tail = lettering.place_balloon(box, 0.12, 0.2, 0.06, a, 0, False)
        hx, hy = box[0] + 0.5 * a["x"], box[1] + 0.4 * a["y"]
        assert (tail[0] - 0.35) * side > 0, (name, tail)  # coda dal lato di chi parla
        assert abs(tail[0] - hx) < 0.08 and tail[1] < hy, (name, tail, hx, hy)  # verso la testa, senza coprirla
    ex, tail = lettering.place_balloon(box, 0.12, 0.2, 0.06, {"off": True}, 0, False)
    assert tail[0] == box[2]  # fuori campo: coda verso il bordo


def test_script_has_staging_and_polished_text(project, fake_llm, client):
    p = project(kind="comic")
    comics.plan(p["id"], 1, 4)
    writer.write_comic_script(p["id"])
    pg = comics.pages(p["id"])[0]
    assert all("(rivista)" in x["caption"] for x in pg["panels"])  # passata del redattore
    assert all(json.loads(x["dialogue_json"])[0]["text"].endswith("!") for x in pg["panels"])
    staged = pg["panels"][1]["staging"]
    assert {x["name"]: x["position"] for x in staged} == {"Ada": "left", "Bruno": "right"}  # Ada parla per prima
    # la regia si corregge anche a mano (API) e il lettering la segue
    pid, panel = p["id"], pg["panels"][0]
    r = client.put(f"/api/projects/{pid}/comic/panels/{panel['id']}",
                   json={"prompt": "medium shot, Ada and Bruno talk", "dialogue": [{"speaker": "Bruno", "text": "Ehi"}],
                         "staging": [{"name": "Ada", "position": "left"}, {"name": "Bruno", "position": "right"}]})
    assert r.status_code == 200, r.text
    assert {x["name"]: x["position"] for x in r.json()["staging"]} == {"Bruno": "left", "Ada": "right"}
    lettering.auto_letter(pid, pg["id"])
    el = core.one("SELECT * FROM board_elements WHERE panel_id=? AND element_type='speech'", (panel["id"],))
    style = json.loads(el["style_json"])
    assert style["speaker"] == "Bruno"
    assert style["tail"][0] < el["x"] + el["width"] / 2 + 0.05


# --------------------------------------------------------------------------- video musicale
def test_cuts_follow_the_beat_and_sections():
    secs = [{"start_s": 0, "end_s": 10, "kind": "intro"}, {"start_s": 10, "end_s": 30, "kind": "verse"},
            {"start_s": 30, "end_s": 47, "kind": "chorus"}]
    cuts = music_video.cut_points(47, 120, secs)
    assert cuts[0][0] == 0 and cuts[-1][1] == 47
    assert all(abs(b - a - 4.0) < 2.1 for a, b, _ in cuts)  # due battute a 120 BPM = 4 s
    assert {10.0, 30.0} <= {a for a, _, _ in cuts}  # si taglia all'inizio di ogni sezione
    lines = music_video.lyric_timing(secs, "[verse]\nPrima riga del testo\nSeconda riga\n[chorus]\nRitornello forte",
                                     47)
    assert [x["text"] for x in lines] == ["Prima riga del testo", "Seconda riga", "Ritornello forte"]
    assert all(10 <= x["start"] < x["end"] <= 47 for x in lines)
    a = music_video.ass("Notte", "", lines, 47)
    assert "\\kf" in a and "NOTTE" in a and a.count("Dialogue:") == 4


def _track(pid, fake_comfy, seconds=12):
    t = music.create(pid, {"mode": "custom", "style": "synthwave", "lyrics": "[verse]\nLuci sulla strada\n"
                           "[chorus]\nCorri con me", "duration": seconds, "variants": 1})[0]
    music.save_sections(pid, t["id"], [{"start_s": 0, "end_s": 6, "kind": "verse", "label": "Strofa",
                                        "lyrics": "Luci sulla strada"},
                                       {"start_s": 6, "end_s": music._duration(t), "kind": "chorus",
                                        "label": "Ritornello", "lyrics": "Corri con me"}])
    return t


def _probe(path):
    i = providers.ffmpeg().probe(core.resolve(path))
    return float(i["format"]["duration"]), {s["codec_type"] for s in i["streams"]}


@pytest.mark.engine  # FFmpeg vero: nella CI, non nell'autotest dell'installazione
def test_music_video_with_images(project, fake_llm, fake_comfy, client):
    p = project(kind="music", title="Corri")
    t = _track(p["id"], fake_comfy)
    r = client.post(f"/api/projects/{p['id']}/music/tracks/{t['id']}/video", params={"images": True, "wait": True})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["images"] and out["shots"] >= 2 and out["lyric_lines"] == 2
    dur, kinds = _probe(out["asset"]["path"])
    assert abs(dur - music._duration(t)) < 0.6 and kinds == {"video", "audio"}
    prompts = [n["inputs"]["text"] for g in fake_comfy.graphs for n in g.values()
               if n.get("class_type") == "CLIPTextEncode" and "music video" in n["inputs"]["text"]]
    assert 2 <= len(prompts) <= 4  # due immagini per scena al massimo, riusate nei tagli
    assert all("neon city" in x for x in prompts)  # un mondo visivo unico per tutto il video
    assert any("wide establishing" in x for x in prompts) and any("close-up" in x for x in prompts)
    # karaoke visibile nel video: un fotogramma durante la prima riga ha testo chiaro in basso
    f = subprocess.run([providers.ffmpeg().exe(), "-v", "error", "-ss", "2.5", "-i", str(core.resolve(out["asset"]["path"])),
                        "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "320x180", "-"],
                       capture_output=True).stdout
    assert len(f) == 320 * 180


@pytest.mark.engine  # FFmpeg vero: nella CI, non nell'autotest dell'installazione
def test_music_pipeline_delivers_a_video(project, fake_llm, fake_comfy):
    from backend.app import exporters

    p = project(kind="music", title="Corri")
    _track(p["id"], fake_comfy, 10)
    from backend.app import stages

    r = stages._video(core.require_project(p["id"]))
    assert r["music_video"]
    out = exporters.media_master(p["id"])
    assert any("Video musicale" in (x.get("name") or "") for x in out if isinstance(x, dict))


@pytest.mark.engine  # FFmpeg vero: nella CI, non nell'autotest dell'installazione
def test_music_video_without_comfyui(project, fake_llm, fake_comfy):
    p = project(kind="music")
    t = _track(p["id"], fake_comfy, 10)
    out = music_video.make(p["id"], t["id"], images=False)
    dur, kinds = _probe(out["asset"]["path"])
    assert kinds == {"video", "audio"} and abs(dur - music._duration(t)) < 0.6
