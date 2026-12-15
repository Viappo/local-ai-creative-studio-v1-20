"""Editor di sceneggiatura (sez. 18).

Ogni scena ha un'intestazione (INT./EST., luogo, momento) e una sequenza di elementi: azione, personaggio,
indicazione (parentetica), dialogo, transizione, inquadratura. La sceneggiatura nasce dalle scene narrative
(LLM locale), si modifica a mano, si importa/esporta in Fountain e si stampa in PDF nel formato standard
(Courier 12, rientri da sceneggiatura, circa una pagina al minuto).
"""

from __future__ import annotations

import json
import re
import textwrap

from reportlab.lib.units import inch, mm
from reportlab.pdfgen import canvas as rl_canvas

from . import ai, core, dependencies, exporters, settings, typeset
from .errors import InvalidInput, NotFound

TYPES = ("action", "character", "parenthetical", "dialogue", "transition", "shot")
INT_EXT = ("INT.", "EST.", "INT./EST.")
TIMES = ("GIORNO", "NOTTE", "ALBA", "TRAMONTO", "SERA", "MATTINA", "CONTINUA", "PIU TARDI")

# formato pagina A4, Courier 12: 10 caratteri per pollice, 6 righe per pollice
PAGE_W, PAGE_H = 210 * mm, 297 * mm
LEFT, TOP, BOTTOM = 1.5 * inch, 1.0 * inch, 1.0 * inch
LINE = 12.0
LINES_PER_PAGE = 55
LAYOUT = {  # rientro dal margine sinistro della pagina (pollici), larghezza in caratteri
    "heading": (1.5, 57),
    "action": (1.5, 57),
    "shot": (1.5, 57),
    "character": (3.7, 30),
    "parenthetical": (3.1, 22),
    "dialogue": (2.5, 35),
    "transition": (None, 20),  # allineata a destra
}


def _row(s):
    s["elements"] = json.loads(s.pop("elements_json") or "[]")
    s["heading"] = heading(s)
    return s


def heading(s) -> str:
    return f"{s['int_ext']} {s['location'].upper()} - {s['time_of_day'].upper()}".strip()


def scenes(pid) -> list[dict]:
    core.require_project(pid)
    return [_row(s) for s in core.rows("SELECT * FROM screenplay_scenes WHERE project_id=? ORDER BY ordinal", (pid,))]


def get(pid, sid) -> dict:
    s = core.one("SELECT * FROM screenplay_scenes WHERE id=? AND project_id=?", (sid, pid))
    if not s:
        raise NotFound("Scena della sceneggiatura non trovata")
    return _row(s)


def _clean_elements(items) -> list[dict]:
    out = []
    for e in items or []:
        t = e.get("type")
        txt = re.sub(r"\s+\n", "\n", (e.get("text") or "").strip())
        if t not in TYPES:
            raise InvalidInput("Tipo di elemento: " + ", ".join(TYPES))
        if not txt:
            continue
        if t in ("character", "transition", "shot"):
            txt = txt.upper()
        if t == "parenthetical":
            txt = "(" + txt.strip("() ") + ")"
        out.append({"type": t, "text": txt})
    return out


def save(pid, x, sid=None) -> dict:
    """Crea o aggiorna una scena. Campi: int_ext, location, time_of_day, synopsis, elements, node_id."""
    core.require_project(pid)
    ie = (x.get("int_ext") or "INT.").upper()
    if ie not in INT_EXT:
        raise InvalidInput("Intestazione: " + ", ".join(INT_EXT))
    vals = {
        "int_ext": ie,
        "location": (x.get("location") or "").strip(),
        "time_of_day": (x.get("time_of_day") or "GIORNO").strip().upper(),
        "synopsis": (x.get("synopsis") or "").strip(),
        "elements_json": json.dumps(_clean_elements(x.get("elements")), ensure_ascii=False),
    }
    if not vals["location"]:
        raise InvalidInput("Indica il luogo della scena")
    if sid:
        get(pid, sid)
        core.exec(
            f"UPDATE screenplay_scenes SET {','.join(k + '=?' for k in vals)},updated_at=? WHERE id=?",
            (*vals.values(), core.now(), sid),
        )
    else:
        sid = core.uid()
        n = (
            x.get("ordinal")
            or core.one("SELECT COALESCE(MAX(ordinal),0)+1 n FROM screenplay_scenes WHERE project_id=?", (pid,))["n"]
        )
        core.exec(
            "INSERT INTO screenplay_scenes(id,project_id,node_id,ordinal,int_ext,location,time_of_day,synopsis,elements_json,status,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (sid, pid, x.get("node_id"), int(n), *vals.values(), "draft", core.now(), core.now()),
        )
        if x.get("node_id"):
            dependencies.link(pid, "narrative_node", x["node_id"], "screenplay_scene", sid)
    return get(pid, sid)


def delete(pid, sid):
    get(pid, sid)
    core.exec("DELETE FROM screenplay_scenes WHERE id=?", (sid,))
    return True


def reorder(pid, ids: list[str]):
    for i, sid in enumerate(ids, 1):
        core.exec("UPDATE screenplay_scenes SET ordinal=? WHERE id=? AND project_id=?", (i, sid, pid))
    return scenes(pid)


SCHEMA = {
    "type": "object",
    "properties": {
        "int_ext": {"type": "string", "enum": list(INT_EXT)},
        "location": {"type": "string"},
        "time_of_day": {"type": "string"},
        "synopsis": {"type": "string"},
        "elements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"type": {"type": "string", "enum": list(TYPES)}, "text": {"type": "string"}},
                "required": ["type", "text"],
            },
        },
    },
    "required": ["int_ext", "location", "time_of_day", "synopsis", "elements"],
}


def from_narrative(pid, node_ids=None, replace=False) -> list[dict]:
    """Adatta in sceneggiatura le scene narrative scritte (una scena di sceneggiatura per scena narrativa)."""
    p = core.require_project(pid)
    nodes = [
        n
        for n in core.nodes(pid)
        if n["type"] == "scene" and n["status"] not in ("stale", "archived") and (not node_ids or n["id"] in node_ids)
    ]
    nodes = [(n, json.loads(n["content_json"] or "{}").get("text")) for n in nodes]
    nodes = [(n, t) for n, t in nodes if t]
    if not nodes:
        raise InvalidInput("Nessuna scena scritta da adattare", hint="Scrivi prima le scene dalla pipeline testo")
    chars = ", ".join(c["name"] for c in core.rows("SELECT name FROM story_characters WHERE project_id=?", (pid,)))
    out = []
    for k, (n, text) in enumerate(nodes):
        core.step(k, len(nodes), f"sceneggiatura scena {k + 1} di {len(nodes)}")
        ex = core.one("SELECT id FROM screenplay_scenes WHERE project_id=? AND node_id=?", (pid, n["id"]))
        if ex and not replace:
            continue
        r = ai.structured(
            "Sei uno sceneggiatore professionista. Adatti prosa narrativa in sceneggiatura cinematografica italiana. "
            "Rispondi solo in JSON.",
            f"Progetto: {p['title']} ({p['style']}). Personaggi: {chars or 'da dedurre'}.\nScena: {n['title']}\n\n{text[:6000]}\n\n"
            "Scrivi la scena in formato sceneggiatura: azione al presente, visiva e concisa (niente pensieri non filmabili); "
            "nomi dei personaggi in maiuscolo negli elementi 'character', seguiti da eventuale 'parenthetical' breve e dal "
            "'dialogue'; 'transition' solo se serve (es. STACCO SU:). int_ext tra INT., EST., INT./EST.; time_of_day tra "
            + ", ".join(TIMES)
            + ".",
            SCHEMA,
            project_id=pid,
            temperature=0.5,
        )
        data = {**r, "node_id": n["id"], "ordinal": n["ordinal"]}
        if data.get("int_ext") not in INT_EXT:
            data["int_ext"] = "INT."
        out.append(save(pid, data, ex["id"] if ex else None))
    return out


# --------------------------------------------------------------------------- Fountain
def to_fountain(pid) -> str:
    p = core.require_project(pid)
    lines = [f"Title: {p['title']}", f"Author: {settings.get('author') or ''}", "", ""]
    for s in scenes(pid):
        lines += [s["heading"], ""]
        for e in s["elements"]:
            t, txt = e["type"], e["text"]
            if t == "action":
                lines += [txt, ""]
            elif t == "shot":
                lines += ["!" + txt, ""]
            elif t == "character":
                if lines and lines[-1] != "":
                    lines.append("")
                lines.append(
                    txt if re.search(r"[A-ZÀ-Ý]", txt) and txt == txt.upper() and not txt.startswith("!") else "@" + txt
                )
            elif t == "parenthetical":
                lines.append(txt)
            elif t == "dialogue":
                lines += [txt, ""]
            elif t == "transition":
                lines += [txt if txt.endswith("TO:") or txt.endswith("SU:") else "> " + txt, ""]
    return "\n".join(lines).rstrip() + "\n"


HEAD_RE = re.compile(r"^(\.(?!\.)|(INT\./EST\.|INT\./EXT\.|I/E|INT\.|EST\.|EXT\.|INT |EST |EXT )\s*)(.*)$", re.I)


def parse_fountain(text: str) -> list[dict]:
    """Fountain -> [scene]. Supporta intestazioni INT./EST./EXT., personaggi, parentetiche, dialoghi, transizioni."""
    body = re.split(r"\n\s*\n", text.replace("\r\n", "\n"), maxsplit=1)
    if body and re.match(r"^\s*Title:", body[0], re.I) and len(body) > 1:
        text = body[1]
    blocks = re.split(r"\n\s*\n", text.strip())
    out, cur = [], None
    for b in blocks:
        ls = [ln.rstrip() for ln in b.split("\n") if ln.strip()]
        if not ls:
            continue
        m = HEAD_RE.match(ls[0])
        if m and len(ls) == 1:
            rest = m.group(3) if m.group(1) == "." else ls[0][len(m.group(2) or "") :].strip()
            ie = (m.group(2) or "INT.").strip().upper().replace("EXT", "EST").replace("I/E", "INT./EST.")
            ie = ie if ie.endswith(".") else ie + "."
            loc, _, tod = (rest if m.group(1) != "." else m.group(3)).partition(" - ")
            cur = {
                "int_ext": ie if ie in INT_EXT else "INT.",
                "location": loc.strip() or "LUOGO",
                "time_of_day": tod.strip() or "GIORNO",
                "synopsis": "",
                "elements": [],
            }
            out.append(cur)
            continue
        if cur is None:
            cur = {"int_ext": "INT.", "location": "LUOGO", "time_of_day": "GIORNO", "synopsis": "", "elements": []}
            out.append(cur)
        first = ls[0].strip()
        if first.startswith(">") and not first.endswith("<"):
            cur["elements"].append({"type": "transition", "text": first[1:].strip()})
        elif len(ls) == 1 and first.isupper() and (first.endswith("TO:") or first.endswith("SU:")):
            cur["elements"].append({"type": "transition", "text": first})
        elif first.startswith("!"):
            cur["elements"].append(
                {"type": "shot" if first[1:].isupper() else "action", "text": "\n".join([first[1:], *ls[1:]])}
            )
        elif len(ls) > 1 and (first.startswith("@") or (first.upper() == first and re.search(r"[A-ZÀ-Ý]", first))):
            cur["elements"].append({"type": "character", "text": first.lstrip("@")})
            dl = []
            for ln in ls[1:]:
                if ln.strip().startswith("(") and ln.strip().endswith(")"):
                    if dl:
                        cur["elements"].append({"type": "dialogue", "text": " ".join(dl)})
                        dl = []
                    cur["elements"].append({"type": "parenthetical", "text": ln.strip()})
                else:
                    dl.append(ln.strip())
            if dl:
                cur["elements"].append({"type": "dialogue", "text": " ".join(dl)})
        else:
            cur["elements"].append({"type": "action", "text": "\n".join(ls)})
    return out


def import_fountain(pid, text: str, replace=False) -> list[dict]:
    parsed = parse_fountain(text)
    if not parsed:
        raise InvalidInput("Nessuna scena riconosciuta nel testo Fountain")
    if replace:
        core.exec("DELETE FROM screenplay_scenes WHERE project_id=?", (pid,))
    return [save(pid, s) for s in parsed]


def export_fountain(pid):
    p = core.require_project(pid)
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"{exporters.safe(p['title'])}.fountain"
    f.write_text(to_fountain(pid), encoding="utf-8")
    return exporters.register(pid, "screenplay_fountain", "Sceneggiatura Fountain", f, {"scenes": len(scenes(pid))})


# --------------------------------------------------------------------------- PDF in formato standard
def _layout(sc) -> list[tuple]:
    """Righe impaginate di una scena: (tipo, testo, x_pollici, gruppo) - il gruppo tiene insieme personaggio e battuta."""
    rows = [("heading", sc["heading"], 1.5, None), ("blank", "", 0, None)]
    grp = 0
    for e in sc["elements"]:
        t = e["type"]
        x, width = LAYOUT[t]
        if t == "character":
            grp += 1
        g = grp if t in ("character", "parenthetical", "dialogue") else None
        for para in e["text"].split("\n"):
            for ln in textwrap.wrap(para, width) or [""]:
                rows.append((t, ln, x, g))
        if t in ("action", "dialogue", "transition", "shot"):
            rows.append(("blank", "", 0, None))
    return rows


def page_estimate(pid) -> dict:
    lines = sum(len(_layout(s)) for s in scenes(pid))
    pages = lines / LINES_PER_PAGE
    return {"lines": lines, "pages": round(pages, 2), "minutes": round(pages, 1)}


def export_pdf(pid):
    p = core.require_project(pid)
    sc = scenes(pid)
    if not sc:
        raise InvalidInput("La sceneggiatura e vuota")
    typeset.register_fonts()
    out = settings.path("exports") / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"{exporters.safe(p['title'])}_sceneggiatura.pdf"
    c = rl_canvas.Canvas(str(f), pagesize=(PAGE_W, PAGE_H), initialFontName="CourierPrime")
    c.setTitle(p["title"])
    c.setAuthor(settings.get("author") or "")
    c.setCreator("Local AI Creative Studio")
    # frontespizio
    c.setFont("CourierPrime", 12)
    c.drawCentredString(PAGE_W / 2, PAGE_H * 0.62, p["title"].upper())
    c.drawCentredString(PAGE_W / 2, PAGE_H * 0.62 - 3 * LINE, "di")
    c.drawCentredString(PAGE_W / 2, PAGE_H * 0.62 - 5 * LINE, settings.get("author") or "")
    c.drawString(LEFT, BOTTOM, f"Bozza del {core.now()[:10]}")
    c.showPage()
    page, y = 1, PAGE_H - TOP

    def new_page():
        nonlocal page, y
        c.showPage()
        page += 1
        y = PAGE_H - TOP
        c.setFont("CourierPrime", 12)
        c.drawRightString(PAGE_W - 1 * inch, PAGE_H - 0.5 * inch, f"{page}.")

    c.setFont("CourierPrime", 12)
    for num, s in enumerate(sc, 1):
        rows = _layout(s)
        i = 0
        while i < len(rows):
            kind, txt, x, g = rows[i]
            # tieni insieme un blocco personaggio + battuta (fino a 12 righe); intestazione mai in fondo alla pagina
            block = 1
            if g is not None and kind == "character":
                block = sum(1 for r in rows[i:] if r[3] == g)
            if kind == "heading":
                block = 4
            remaining = int((y - BOTTOM) / LINE)
            if block <= 12 and block > remaining:
                new_page()
            elif remaining <= 0:
                cont = g is not None and kind in ("dialogue", "parenthetical")
                if cont:
                    c.drawString(3.7 * inch, y, "(CONTINUA)")
                new_page()
                if cont:
                    name = next(r[1] for r in reversed(rows[:i]) if r[0] == "character")
                    c.drawString(3.7 * inch, y, f"{name} (CONT.)")
                    y -= LINE
            if kind == "heading":
                c.setFont("CourierPrime-Bold", 12)
                c.drawString(LEFT, y, txt)
                c.drawString(LEFT - 0.75 * inch, y, str(num))
                c.drawRightString(PAGE_W - 0.6 * inch, y, str(num))
                c.setFont("CourierPrime", 12)
            elif kind == "transition":
                c.drawRightString(PAGE_W - 1 * inch, y, txt)
            elif kind != "blank":
                c.drawString(x * inch, y, txt)
            y -= LINE
            i += 1
        y -= LINE
    c.save()
    est = page_estimate(pid)
    return exporters.register(
        pid, "screenplay_pdf", "Sceneggiatura PDF", f, {"scenes": len(sc), **est, "pdf_pages": page}
    )
