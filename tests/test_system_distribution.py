"""Hardware, manifest componenti, installer, licenze, videogioco, launcher, sicurezza UI."""

import json
import re
import zipfile

import pytest

from backend.app import components, core, exporters, hardware, workflow_library, writer

ROOT = core.ROOT


def test_hardware_detection_and_profiles():
    h = hardware.detect()
    assert h["ram"]["total_gb"] > 0 and "cpu" in h["backends"] and h["profile_tested"] is False
    assert hardware.profile_for(64, 8, ["cuda", "cpu"]) == "balanced"  # portatile MSI: RTX 5070 Laptop 8 GB
    assert hardware.profile_for(64, 8, ["directml", "cpu"]) == "balanced"  # desktop Ryzen: RX 6600 8 GB
    assert hardware.profile_for(16, 0, ["cpu"]) == "basic"
    assert hardware.profile_for(64, 16, ["cuda", "cpu"]) == "quality"


def test_manifest_profiles_and_licenses():
    m = components.manifest()
    for name in m["profiles"]:
        ids = components.expand_profile(name, m)
        assert ids, name
        for cid in ids:
            assert cid in m["components"], cid
            assert m["components"][cid].get("license"), f"licenza mancante: {cid}"
    complete = set(components.expand_profile("COMPLETE", m))
    assert set(m["components"]) == complete, "COMPLETE copre tutti i componenti"


def test_workflow_models_are_installable():
    """Ogni file di modello richiesto da un workflow e scaricato da qualche componente del manifest."""
    m = components.manifest()
    provided = {c["dest"] for c in m["components"].values() if c["type"] == "hf" and "dest" in c}
    for d in workflow_library.library_files():
        for rel in d["models"]:
            assert rel in provided, f"{d['name']}: {rel} non fornito dall'installer"


def test_versions_are_pinned():
    m = components.manifest()
    for cid, c in m["components"].items():
        if c["type"] == "github":
            assert c["tag"] and c["tag"] != "latest", cid
        if c["type"] == "git-archive":
            assert c["ref"] and c["ref"] not in ("main", "master"), cid
    for lock in ("requirements.lock", "requirements-audio.lock"):
        text = (ROOT / lock).read_text(encoding="utf-8")
        pkgs = re.findall(r"^([a-z0-9_.\-\[\]]+)==", text, re.M | re.I)
        assert pkgs and text.count("--hash=sha256:") >= len(pkgs), lock


def test_license_table_generated():
    md = components.licenses_markdown()
    assert "Apache-2.0" in md and "GPL-3.0" in md


def test_installer_files_present_and_ascii():
    for f in (
        "INSTALLA.bat",
        "AGGIORNA.bat",
        "DISINSTALLA.bat",
        "AVVIA.bat",
        "installer/install.ps1",
        "installer/update.ps1",
        "installer/uninstall.ps1",
        "installer/common.ps1",
        "bin/StudioLauncher.exe",
    ):
        assert (ROOT / f).exists(), f
    for f in (ROOT / "installer").glob("*.ps1"):
        raw = f.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), f"{f.name}: BOM richiesto da Windows PowerShell 5.1"
        raw[3:].decode("ascii")
    for f in ROOT.glob("*.bat"):
        assert b"\r\n" in f.read_bytes(), f"{f.name}: fine riga CRLF"


def test_powershell_scripts_reference_existing_functions():
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    defined = set(re.findall(r"^function ([\w-]+)", common, re.M))
    for f in ("install.ps1", "update.ps1", "uninstall.ps1"):
        text = (ROOT / "installer" / f).read_text(encoding="utf-8-sig")
        used = set(
            re.findall(
                r"\b((?:Get|Set|Install|Invoke|Write|Read|Save|Expand|Test|New|Register|Stop|Start)-(?:Lacs|Settings|DataPath|SettingsPatch|Manifest|Profiles|Lock\w*|GpuSummary|HardwareProfile|Uv|AppPython|VenvPython|Components|ProfilesSizeGb|Shortcuts|Uninstall|InstallInfo|Studio|Prerequisites|Info|Ok|Warn2|Step))\b",
                text,
            )
        )
        missing = used - defined
        assert not missing, f"{f}: {missing}"


def test_game_export_visual_novel(project, fake_llm):
    p = project(kind="videogame")
    writer.write_units(p["id"], limit=3)
    d = exporters.game(p["id"])[0]
    with zipfile.ZipFile(core.resolve(d["path"])) as z:
        names = set(z.namelist())
        story = json.loads(z.read("story.json"))
    assert {"project.godot", "main.tscn", "main.gd", "story.json"} <= names
    assert len(story["scenes"]) == 3
    meta = json.loads(d["metadata_json"])
    assert meta["scenes"] == 3 and "validated" in meta


def test_launcher_is_windows_executable():
    exe = (ROOT / "bin" / "StudioLauncher.exe").read_bytes()
    assert exe[:2] == b"MZ" and b"PE\x00\x00" in exe[:1024]


def test_no_hardcoded_owner_or_paths():
    for f in (ROOT / "backend").rglob("*.*"):
        if f.suffix in (".py", ".js", ".html"):
            t = f.read_text(encoding="utf-8")
            assert "Stefano Viappiani" not in t, f
            assert "C:\\Users\\" not in t and "OneDrive" not in t, f
    hosts = 0
    for f in (ROOT / "backend" / "app").rglob("*.py"):
        hosts += len(re.findall(r"127\.0\.0\.1:(11434|8188)", f.read_text(encoding="utf-8")))
    assert hosts == 2, "gli indirizzi dei motori esistono solo come default in settings.py"


def test_frontend_escapes_untrusted_text():
    js = ROOT / "backend" / "static"
    for f in js.glob("*.js"):
        if f.name == "common.js":
            continue
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"\$\{(x|p|n|a|t|s|v|c|i|b)\.(title|name|note|caption|prompt|content|text)\}", text):
            pytest.fail(f"{f.name}: interpolazione non protetta {m.group(0)}")
