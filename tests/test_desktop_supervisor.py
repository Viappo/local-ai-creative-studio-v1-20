"""P10: il Process Supervisor Go in modo desktop con il backend vero.

Compila il launcher per il sistema corrente (serve Go; altrimenti il test viene saltato), lo avvia come farebbe
l'app desktop, usa l'API di controllo (stato, log, riavvio, arresto) e verifica il recovery dopo un crash.
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = [
    pytest.mark.skipif(not shutil.which("go"), reason="Go non installato"),
    # su Windows la stessa prova gira in Rust (desktop/core/tests), con Job Object e taskkill veri
    pytest.mark.skipif(sys.platform == "win32", reason="segnali POSIX"),
]


def _port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture(scope="module")
def launcher(tmp_path_factory):
    out = tmp_path_factory.mktemp("bin") / "StudioLauncher"
    r = subprocess.run(["go", "build", "-o", str(out), "."], cwd=ROOT / "launcher", capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out


def _home(tmp_path):
    home = tmp_path / "home"
    (home / "tools").mkdir(parents=True)
    port = _port()
    (home / "settings.json").write_text(json.dumps({"services": {"app_host": "127.0.0.1", "app_port": port}}))
    (home / "tools" / "components.lock.json").write_text(
        json.dumps({"release": "test", "profiles": ["CORE"], "components": {"app-venv": {"python": sys.executable}}})
    )
    return home, port


def _start(launcher, home, token, parent=None):
    env = {**os.environ, "LACS_HOME": str(home), "LACS_APP_ROOT": str(ROOT), "LACS_CONTROL_TOKEN": token}
    args = [str(launcher), "-desktop"]
    if parent:
        args += ["-parent-pid", str(parent)]
    p = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    line = json.loads(p.stdout.readline())
    assert line["event"] == "control", line
    return p, line["url"]


def _api(url, path, token, method="GET"):
    req = urllib.request.Request(url + path, method=method, headers={"X-LACS-Token": token})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def _wait(fn, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.3)
    return None


def _status_when(url, token, cond, timeout=60):
    return _wait(lambda: (lambda s: s if cond(s) else None)(_api(url, "/v1/status", token)), timeout)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0] != "Z"
    except (OSError, IndexError):
        return True


def test_desktop_mode_lifecycle(launcher, tmp_path):
    home, port = _home(tmp_path)
    token = "t" * 32
    p, url = _start(launcher, home, token)
    try:
        with pytest.raises(urllib.error.HTTPError) as e:
            _api(url, "/v1/status", "sbagliato")
        assert e.value.code == 401
        st = _status_when(url, token, lambda s: s["state"] in ("ready", "failed"))
        assert st["state"] == "ready", st
        names = {s["name"]: s for s in st["services"]}
        assert names["backend"]["state"] == "ready" and names["worker"]["state"] == "ready"
        assert st["app_url"] == f"http://127.0.0.1:{port}" and not st["recovery"]["unclean_previous"]
        h = json.loads(urllib.request.urlopen(st["app_url"] + "/api/system/health", timeout=5).read())
        assert h["ok"]
        info = json.loads((home / "logs" / "supervisor.json").read_text())
        assert info["control_url"] == url and info["token"] == token

        # riavvio del backend dall'app
        old = names["backend"]["pid"]
        _api(url, "/v1/services/backend/restart", token, "POST")
        st = _status_when(
            url,
            token,
            lambda s: [x for x in s["services"] if x["name"] == "backend"][0].get("pid") not in (None, old)
            and s["state"] == "ready",
            90,
        )
        assert st, "riavvio del backend non riuscito"
        lg = _api(url, "/v1/logs/launcher?tail=50", token)
        assert any("riavvio richiesto" in x for x in lg["lines"])

        # arresto ordinato: il backend chiude la sessione, nessun processo resta
        pids = [s["pid"] for s in st["services"] if s.get("pid")]
        _api(url, "/v1/shutdown", token, "POST")
        assert p.wait(30) == 0
        assert _wait(lambda: not any(_alive(x) for x in pids), 15)
        assert not (home / "logs" / "launcher.pids").exists()
        assert not (home / "logs" / "backend.session").exists()
    finally:
        if p.poll() is None:
            p.kill()


def test_crash_recovery_and_parent_watch(launcher, tmp_path):
    home, port = _home(tmp_path)
    token = "r" * 32
    p, url = _start(launcher, home, token)
    try:
        st = _status_when(url, token, lambda s: s["state"] == "ready")
        assert st
        orphans = [s["pid"] for s in st["services"] if s.get("pid")]
        p.send_signal(signal.SIGKILL)  # crash del launcher: i processi figli restano orfani
        p.wait(10)
        assert all(_alive(x) for x in orphans)
    finally:
        if p.poll() is None:
            p.kill()

    # nuovo avvio, legato a un "app desktop" finta: il recovery arresta gli orfani della sessione precedente
    parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    p2, url2 = _start(launcher, home, token, parent=parent.pid)
    try:
        try:
            st = _status_when(url2, token, lambda s: s["state"] in ("ready", "failed"), 90)
        except urllib.error.URLError:
            p2.kill()
            pytest.fail("launcher terminato: " + p2.stdout.read() + (home / "logs" / "launcher.log").read_text())
        assert st["state"] == "ready", st
        assert st["recovery"]["unclean_previous"] and st["recovery"]["orphans_stopped"] >= 2
        assert _wait(lambda: not any(_alive(x) for x in orphans), 15)
        assert any("orfano" in e["msg"] for e in st["events"])
        rec = json.loads(urllib.request.urlopen(st["app_url"] + "/api/system/recovery", timeout=10).read())
        assert "unclean_previous" in rec and rec["db_ok"]
        pids = [s["pid"] for s in st["services"] if s.get("pid")]
        # l'app desktop si chiude (anche in modo brusco): il supervisore arresta tutto e termina
        parent.kill()
        assert p2.wait(30) == 0
        assert _wait(lambda: not any(_alive(x) for x in pids), 15)
    finally:
        for x in (p2, parent):
            if x.poll() is None:
                x.kill()
