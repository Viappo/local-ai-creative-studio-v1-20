"""Firma delle release (sez. 42): manifest SHA-256 di ogni file + firma RSA-3072 (PKCS#1 v1.5, SHA-256).

Python puro (nessuna libreria esterna) per generare la chiave, firmare e verificare; AGGIORNA e INSTALLA
verificano con .NET (installer/release_signature.ps1). La chiave privata NON va nel pacchetto ne nel repository.

  python tools/release_sign.py keygen  CHIAVE_PRIVATA.json installer/release_key.json
  python tools/release_sign.py sign    CARTELLA_RELEASE CHIAVE_PRIVATA.json
  python tools/release_sign.py verify  CARTELLA_RELEASE [installer/release_key.json]
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import secrets
import sys
from pathlib import Path

MANIFEST = "RELEASE_MANIFEST.json"
SIGNATURE = "RELEASE_MANIFEST.sig"
KEY_FILE = Path("installer") / "release_key.json"
# cartelle e file che non fanno parte della release
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "target", "gen", "node_modules", ".github"}
SKIP_SUFFIX = {".pyc", ".pyo"}
# file creati da Windows Esplora risorse (o macOS) nelle cartelle sfogliate: non fanno parte della release
SKIP_NAMES = {"thumbs.db", "ehthumbs.db", "desktop.ini", ".ds_store"}
DIGEST_INFO_SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")


# ------------------------------------------------------------------------------------------------- RSA
def _is_probable_prime(n: int, rounds: int = 48) -> bool:
    if n < 2:
        return False
    for p in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37):
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int) -> int:
    while True:
        c = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if _is_probable_prime(c):
            return c


def keygen(bits: int = 3072) -> dict:
    e = 65537
    while True:
        p, q = _prime(bits // 2), _prime(bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e and (p * q).bit_length() == bits:
            break
    n = p * q
    d = pow(e, -1, phi)
    return {"n": n, "e": e, "d": d, "p": p, "q": q}


def _b64(i: int) -> str:
    return base64.b64encode(i.to_bytes((i.bit_length() + 7) // 8, "big")).decode()


def _int(s: str) -> int:
    return int.from_bytes(base64.b64decode(s), "big")


def public_key(k: dict) -> dict:
    n = k["n"] if isinstance(k["n"], int) else _int(k["n"])
    e = k["e"] if isinstance(k["e"], int) else _int(k["e"])
    return {"format": "rsa-pkcs1v15-sha256", "modulus": _b64(n), "exponent": _b64(e), "fingerprint": fingerprint(n)}


def fingerprint(n: int) -> str:
    h = hashlib.sha256(n.to_bytes((n.bit_length() + 7) // 8, "big")).hexdigest()[:32]
    return ":".join(h[i : i + 4] for i in range(0, 32, 4)).upper()


def _em(data: bytes, k: int) -> int:
    t = DIGEST_INFO_SHA256 + hashlib.sha256(data).digest()
    if k < len(t) + 11:
        raise ValueError("chiave troppo corta")
    return int.from_bytes(b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t, "big")


def sign_bytes(data: bytes, key: dict) -> bytes:
    n, d = _int(key["n"]), _int(key["d"])
    k = (n.bit_length() + 7) // 8
    p, q = _int(key["p"]), _int(key["q"])
    m = _em(data, k)
    # CRT: piu veloce e verificato prima di restituire la firma
    dp, dq, qinv = d % (p - 1), d % (q - 1), pow(q, -1, p)
    m1, m2 = pow(m, dp, p), pow(m, dq, q)
    s = m2 + q * ((qinv * (m1 - m2)) % p)
    if pow(s, _int(key["e"]), n) != m:
        raise ValueError("firma non valida (controllo interno)")
    return s.to_bytes(k, "big")


def verify_bytes(data: bytes, sig: bytes, pub: dict) -> bool:
    n, e = _int(pub["modulus"]), _int(pub["exponent"])
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    return pow(int.from_bytes(sig, "big"), e, n) == _em(data, k)


# ------------------------------------------------------------------------------------------------- manifest
def release_files(root: Path) -> list[Path]:
    out = []
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]) or f.is_dir():
            continue
        if f.suffix in SKIP_SUFFIX or f.name.lower() in SKIP_NAMES or rel.as_posix() in (MANIFEST, SIGNATURE):
            continue
        out.append(f)
    return out


def _sha(f: Path) -> str:
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(root: Path) -> dict:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    return {
        "format": 1,
        "product": "LocalAICreativeStudio",
        "version": version,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "files": {f.relative_to(root).as_posix(): _sha(f) for f in release_files(root)},
    }


def sign_release(root: Path, key: dict) -> dict:
    m = build_manifest(root)
    data = json.dumps(m, indent=1, sort_keys=True).encode("utf-8")
    (root / MANIFEST).write_bytes(data)
    (root / SIGNATURE).write_text(base64.b64encode(sign_bytes(data, key)).decode() + "\n", encoding="ascii")
    return {"version": m["version"], "files": len(m["files"]), "fingerprint": fingerprint(_int(key["n"]))}


def verify_release(root: Path, pub: dict) -> dict:
    mf, sf = root / MANIFEST, root / SIGNATURE
    if not mf.exists() or not sf.exists():
        return {"ok": False, "reason": "release non firmata"}
    data = mf.read_bytes()
    if not verify_bytes(data, base64.b64decode(sf.read_text().strip()), pub):
        return {"ok": False, "reason": "firma non valida"}
    m = json.loads(data)
    problems = []
    for rel, h in m["files"].items():
        f = root / rel
        if not f.is_file():
            problems.append(f"manca {rel}")
        elif _sha(f) != h:
            problems.append(f"modificato {rel}")
    extra = [
        f.relative_to(root).as_posix() for f in release_files(root) if f.relative_to(root).as_posix() not in m["files"]
    ]
    problems += [f"file non previsto {x}" for x in extra]
    return {
        "ok": not problems,
        "reason": "; ".join(problems[:5]) or None,
        "version": m["version"],
        "files": len(m["files"]),
        "problems": problems,
    }


def main(argv):
    if len(argv) < 2:
        sys.exit(__doc__)
    cmd = argv[1]
    if cmd == "keygen":
        priv, pub = Path(argv[2]), Path(argv[3])
        k = keygen()
        enc = {x: _b64(k[x]) for x in ("n", "e", "d", "p", "q")}
        priv.write_text(json.dumps({"format": "rsa-private", **enc}, indent=1), encoding="utf-8")
        pub.write_text(json.dumps(public_key(k), indent=1) + "\n", encoding="utf-8")
        print("Impronta della chiave:", fingerprint(k["n"]))
    elif cmd == "sign":
        r = sign_release(Path(argv[2]), json.loads(Path(argv[3]).read_text()))
        print(json.dumps(r))
    elif cmd == "verify":
        root = Path(argv[2])
        pub = json.loads(Path(argv[3] if len(argv) > 3 else root / KEY_FILE).read_text())
        r = verify_release(root, pub)
        print(json.dumps({k: v for k, v in r.items() if k != "problems"}, ensure_ascii=False))
        sys.exit(0 if r["ok"] else 1)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
