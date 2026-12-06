"""P11: release firmate (manifest SHA-256 + RSA) e controllo che installer e strumento usino le stesse regole."""

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_sign as rs  # noqa: E402


@pytest.fixture(scope="module")
def key():
    return rs.keygen(1024)  # chiave corta solo per velocita nei test


def _enc(k):
    return {x: rs._b64(k[x]) for x in ("n", "e", "d", "p", "q")}


def _release(tmp_path):
    r = tmp_path / "rel"
    (r / "backend" / "app").mkdir(parents=True)
    (r / "VERSION").write_text("9.9.9")
    (r / "backend" / "app" / "main.py").write_text("print('ciao')\n")
    (r / "bin").mkdir()
    (r / "bin" / "LACS.exe").write_bytes(b"MZ" + bytes(200))
    (r / "backend" / "app" / "__pycache__").mkdir()
    (r / "backend" / "app" / "__pycache__" / "main.cpython-312.pyc").write_bytes(b"x")
    return r


def test_sign_and_verify(tmp_path, key):
    r = _release(tmp_path)
    info = rs.sign_release(r, _enc(key))
    assert info["files"] == 3 and info["version"] == "9.9.9"
    pub = rs.public_key(key)
    ok = rs.verify_release(r, pub)
    assert ok["ok"] and ok["files"] == 3
    m = json.loads((r / rs.MANIFEST).read_text())
    assert "backend/app/__pycache__/main.cpython-312.pyc" not in m["files"]
    # file alterato
    (r / "backend" / "app" / "main.py").write_text("print('alterato')\n")
    bad = rs.verify_release(r, pub)
    assert not bad["ok"] and "modificato backend/app/main.py" in bad["reason"]
    (r / "backend" / "app" / "main.py").write_text("print('ciao')\n")
    # codice aggiunto
    (r / "backend" / "app" / "extra.py").write_text("import os\n")
    bad = rs.verify_release(r, pub)
    assert not bad["ok"] and "file non previsto backend/app/extra.py" in bad["reason"]
    (r / "backend" / "app" / "extra.py").unlink()
    # file creati da Esplora risorse: ignorati
    (r / "backend" / "Thumbs.db").write_bytes(b"x")
    (r / "desktop.ini").write_text("[.ShellClassInfo]")
    assert rs.verify_release(r, pub)["ok"]
    # manifest modificato (es. hash sostituiti): la firma non torna
    (r / rs.MANIFEST).write_bytes((r / rs.MANIFEST).read_bytes().replace(b"9.9.9", b"9.9.8"))
    assert rs.verify_release(r, pub)["reason"] == "firma non valida"
    # chiave di qualcun altro
    rs.sign_release(r, _enc(key))
    other = rs.public_key(rs.keygen(1024))
    assert rs.verify_release(r, other)["reason"] == "firma non valida"
    (r / rs.SIGNATURE).unlink()
    assert rs.verify_release(r, pub)["reason"] == "release non firmata"


def test_pkcs1_vector_and_fingerprint(key):
    data = b"Local AI Creative Studio"
    sig = rs.sign_bytes(data, _enc(key))
    pub = rs.public_key(key)
    assert rs.verify_bytes(data, sig, pub) and not rs.verify_bytes(data + b"!", sig, pub)
    assert re.fullmatch(r"([0-9A-F]{4}:){7}[0-9A-F]{4}", pub["fingerprint"])


def test_shipped_public_key_and_installer_rules():
    pub = json.loads((ROOT / "installer" / "release_key.json").read_text())
    n = rs._int(pub["modulus"])
    assert n.bit_length() == 3072 and rs._int(pub["exponent"]) == 65537
    assert pub["fingerprint"] == rs.fingerprint(n)
    assert "d" not in pub and "p" not in pub  # solo la parte pubblica
    ps = (ROOT / "installer" / "release_signature.ps1").read_text(encoding="utf-8-sig")
    dirs = set(re.search(r"ReleaseSkipDirs = @\(([^)]*)\)", ps).group(1).replace("'", "").replace(" ", "").split(","))
    assert dirs == rs.SKIP_DIRS
    suf = set(re.search(r"ReleaseSkipSuffix = @\(([^)]*)\)", ps).group(1).replace("'", "").replace(" ", "").split(","))
    assert suf == rs.SKIP_SUFFIX
    names = set(re.search(r"ReleaseSkipNames = @\(([^)]*)\)", ps).group(1).replace("'", "").replace(" ", "").split(","))
    assert names == rs.SKIP_NAMES
    common = (ROOT / "installer" / "common.ps1").read_text(encoding="utf-8-sig")
    assert ". (Join-Path $PSScriptRoot 'release_signature.ps1')" in common
    for f in ("install.ps1", "update.ps1"):
        assert "Assert-ReleaseSignature" in (ROOT / "installer" / f).read_text(encoding="utf-8-sig")
    # la chiave privata non deve mai finire nel pacchetto
    for f in ROOT.rglob("*.json"):
        if ".git" in f.parts or "target" in f.parts:
            continue
        txt = f.read_text(encoding="utf-8", errors="ignore")
        assert '"format": "rsa-private"' not in txt, f


def test_release_tree_is_signed_or_dev(tmp_path):
    """Lo zip ufficiale e firmato; una copia di sviluppo no (AGGIORNA chiede -ConsentiNonFirmata)."""
    pub = json.loads((ROOT / "installer" / "release_key.json").read_text())
    r = rs.verify_release(ROOT, pub)
    if (ROOT / rs.SIGNATURE).exists():
        assert r["ok"], r
    else:
        assert r["reason"] == "release non firmata"
