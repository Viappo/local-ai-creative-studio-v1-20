"""CI: video musicale con testo karaoke su Windows (FFmpeg vero, percorsi con lettera di unita nel filtro).
Stampa un fotogramma (ANTEPRIMA-videoclip) per controllare a occhio titolo e karaoke."""

import base64
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import assets, core, music, music_video, providers  # noqa: E402

core.migrate()
p = core.create_project({"kind": "music", "title": "Corri con me", "concept": "synthwave notturno", "style": "synthwave",
                         "target_length": "1 minuto"})
ff = providers.ffmpeg().exe()
with tempfile.TemporaryDirectory() as tmp:
    wav = Path(tmp) / "brano.flac"
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:duration=16", "-ac", "2", str(wav)],
                   check=True)
    a = assets.ingest(p["id"], "brano.flac", wav.read_bytes(), "audio/flac", "generated-local", {"kind": "music"})
t = music._insert(p["id"], title="Corri con me", mode="custom", prompt="", style="synthwave",
                  lyrics="[verse]\nLuci sulla strada bagnata\n[chorus]\nCorri con me fino all'alba", instrumental=0,
                  duration=16, seed=1, params_json="{}", asset_id=a["id"], operation="create", status="ready")
music.save_sections(p["id"], t["id"], [
    {"start_s": 0, "end_s": 8, "kind": "verse", "label": "Strofa", "lyrics": "Luci sulla strada bagnata"},
    {"start_s": 8, "end_s": 16, "kind": "chorus", "label": "Ritornello", "lyrics": "Corri con me fino all'alba"}])
r = music_video.make(p["id"], t["id"], images=False)
print("video musicale:", r)
assert "karaoke" not in (r.get("note") or ""), r
path = core.resolve(r["asset"]["path"])
for name, ss in (("videoclip-titolo", "1.5"), ("videoclip", "10.5")):
    jpg = subprocess.run([ff, "-v", "error", "-ss", ss, "-i", str(path), "-frames:v", "1", "-vf", "scale=640:-2",
                          "-f", "image2", "-c:v", "mjpeg", "-"], capture_output=True, check=True).stdout
    print(f"ANTEPRIMA-{name} {base64.b64encode(jpg).decode()}")
