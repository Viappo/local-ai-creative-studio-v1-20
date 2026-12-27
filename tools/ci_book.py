"""Prova vera del libro con il modello locale (Ollama, qwen3:8b): scaletta di un thriller breve e primo capitolo
scritto scena per scena. Stampa scaletta, capitolo, misure dello stile e tempi.

Uso: OLLAMA_URL=http://127.0.0.1:11434 python tools/ci_book.py [file_di_uscita.md]"""

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app import book, book_style, core, settings  # noqa: E402

core.migrate()
settings.save({"models": {"llm": "qwen3:8b"}})
p = core.create_project(
    {
        "kind": "book",
        "title": "L'ultima mappa di Venezia",
        "concept": (
            "Una restauratrice veneziana trova, sotto l'intonaco di un palazzo che sta restaurando, una mappa del "
            "Cinquecento che indica un deposito segreto della Serenissima. Il giorno dopo il proprietario del palazzo "
            "viene trovato morto e lei diventa la prima sospettata. Con un ex carabiniere del nucleo tutela patrimonio "
            "deve decifrare la mappa prima di chi l'ha gia uccisa una volta."
        ),
        "style": "thriller storico contemporaneo",
    }
)
pid = p["id"]
book.save_meta(pid, {"target_words": 7500, "genre": "thriller", "audience": "adulti"})
print("modello della trama:", book.plan_model(), "- modello della prosa:", settings.get("models", "llm"))
t0 = time.time()
arch = book.architect(pid, chapters_count=3, parts_count=1)
t_arch = time.time() - t0
fb = core.one("SELECT details_json FROM audit_events WHERE project_id=? AND event='book.architect_fallback'", (pid,))
print(f"SCALETTA in {t_arch:.0f} s" + (" (ripiego sul modello normale)" if fb else ""))
print("logline:", arch["logline"])
print("premessa:", book.meta(pid)["premise"])
for c in book.chapters(pid):
    print(f"- Cap. {c['number']} {c['title']} (POV {c['pov']}, {c['target_words']} parole)")
    for b in c["beats"]:
        print("    beat:", b)
    print("    rivelazione:", c["reveal"])
    print("    gancio:", c["hook"])
c1 = book.chapters(pid)[0]
t0 = time.time()
r = book.write_chapter(pid, c1["id"])
t_ch = time.time() - t0
text = book.chapter(pid, c1["id"])["text"]
print(f"\nCAPITOLO 1 in {t_ch:.0f} s: {r['words']} parole su {r['target_words']}, {r['scenes']} scene")
print("stile:", json.dumps(book_style.check(text), ensure_ascii=False))
print("\n" + text + "\n")
if len(sys.argv) > 1:
    out = Path(sys.argv[1])
    out.write_text(
        f"# {p['title']}\n\nScaletta in {t_arch:.0f} s, capitolo 1 in {t_ch:.0f} s ({r['words']} parole, "
        f"{r['scenes']} scene)\n\nStile: {json.dumps(book_style.check(text), ensure_ascii=False)}\n\n"
        + "\n".join(f"- Cap. {c['number']} {c['title']}: {c['hook']}" for c in book.chapters(pid))
        + f"\n\n## Capitolo 1 - {c1['title']}\n\n{text}\n",
        encoding="utf-8",
    )
assert r["words"] >= 0.6 * r["target_words"], "capitolo troppo corto"
