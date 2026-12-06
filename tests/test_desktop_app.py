"""P10: pacchetto dell'app desktop (eseguibili, versioni, sicurezza della finestra, installer)."""

import json
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "bin"


def _pe(path: Path) -> dict:
    b = path.read_bytes()
    assert b[:2] == b"MZ", path
    off = struct.unpack_from("<I", b, 0x3C)[0]
    assert b[off : off + 4] == b"PE\x00\x00", path
    machine = struct.unpack_from("<H", b, off + 4)[0]
    opt = off + 24
    magic = struct.unpack_from("<H", b, opt)[0]
    subsystem = struct.unpack_from("<H", b, opt + 68)[0]
    return {"machine": machine, "pe32plus": magic == 0x20B, "subsystem": subsystem, "data": b}


def test_windows_binaries():
    app = _pe(BIN / "LACS.exe")
    assert app["machine"] == 0x8664 and app["pe32plus"]
    assert app["subsystem"] == 2, "l'app desktop non deve aprire una console"
    assert b"WebView2Loader.dll" in app["data"]
    loader = _pe(BIN / "WebView2Loader.dll")
    assert loader["machine"] == 0x8664
    sup = _pe(BIN / "StudioLauncher.exe")
    assert sup["machine"] == 0x8664 and sup["subsystem"] == 3  # console: modo diagnostica
    assert b"desktop" in sup["data"] and b"/v1/status" in sup["data"]


def test_versions_are_aligned():
    version = (ROOT / "VERSION").read_text().strip()
    conf = json.loads((ROOT / "desktop" / "app" / "tauri.conf.json").read_text())
    assert conf["version"] == version
    cargo = (ROOT / "desktop" / "Cargo.toml").read_text()
    assert re.search(rf'^version = "{re.escape(version)}"', cargo, re.M)
    assert json.loads((ROOT / "installer" / "components.json").read_text())["release"] == version
    assert version.encode() in (BIN / "LACS.exe").read_bytes()


def test_window_security():
    conf = json.loads((ROOT / "desktop" / "app" / "tauri.conf.json").read_text())
    csp = conf["app"]["security"]["csp"]
    assert "default-src 'self'" in csp and "script-src" not in csp.replace("default-src", "")
    cap = json.loads((ROOT / "desktop" / "app" / "capabilities" / "default.json").read_text())
    assert "remote" not in cap, "le pagine servite dal backend non devono poter chiamare i comandi dell'app"
    assert cap["windows"] == ["main"]
    main = (ROOT / "desktop" / "app" / "src" / "main.rs").read_text()
    assert "on_navigation" in main and "on_new_window" in main and "NewWindowResponse::Deny" in main
    assert 'windows_subsystem = "windows"' in main
    core = (ROOT / "desktop" / "core" / "src" / "lib.rs").read_text()
    assert "X-LACS-Token" in core and "-parent-pid" in core
    js = (ROOT / "desktop" / "app" / "ui" / "app.js").read_text()
    # i testi che arrivano dai servizi (errori, log) passano sempre da esc() o textContent
    assert "innerHTML = html" in js and "esc(d.error)" in js and "esc(detail)" in js
    assert "textContent = (r.lines" in js


def test_installer_and_shortcuts():
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    assert "function Install-WebView2" in common and "Get-AuthenticodeSignature" in common
    assert "bin\\LACS.exe" in common and "modo diagnostica" in common
    assert "& $launcher -stop" in common and "Get-Process LACS, StudioLauncher" in common
    for f in ("install.ps1", "update.ps1"):
        assert "Install-WebView2 | Out-Null" in (ROOT / "installer" / f).read_text(encoding="utf-8-sig")
    avvia = (ROOT / "AVVIA.bat").read_bytes()
    assert b"\r\n" in avvia and b"bin\\LACS.exe" in avvia
    assert "it.sv.localaicreativestudio" in (ROOT / "installer" / "uninstall.ps1").read_text(encoding="utf-8-sig")


def test_licenses_listed():
    lic = (ROOT / "LICENZE_COMPONENTI.md").read_text()
    assert "LICENZE_RUST.md" in lic and "WebView2Loader.dll" in lic
    rust = (ROOT / "desktop" / "LICENZE_RUST.md").read_text()
    assert "| tauri |" in rust
    rows = [r for r in rust.splitlines() if r.startswith("| ") and not r.startswith("| Libreria") and "---" not in r]
    allowed = re.compile(r"MIT|Apache|BSD|Zlib|Unicode|Unlicense|MPL-2.0|CC0|0BSD|ISC|BSL-1.0")
    bad = [r for r in rows if not allowed.search(r.split("|")[3])]
    assert not bad, bad


def test_powershell_variable_references():
    """ "$nome:" dentro una stringa con doppi apici e un errore di sintassi in PowerShell (va scritto "${nome}:")."""
    bad = []
    for f in (ROOT / "installer").glob("*.ps1"):
        for n, line in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
            for m in re.finditer(r'"[^"]*"', line):
                for v in re.finditer(r"\$([A-Za-z_][A-Za-z0-9_]*):", m.group(0)):
                    if v.group(1).lower() not in ("env", "script", "global", "local", "private", "using"):
                        bad.append(f"{f.name}:{n}: {m.group(0)}")
    assert not bad, bad
