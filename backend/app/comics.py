import json, math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from . import core


def plan(pid, page_count=8, panels_per_page=4):
    for p in range(1, page_count + 1):
        page = core.uid()
        t = core.now()
        core.exec(
            "INSERT OR IGNORE INTO comic_pages VALUES(?,?,?,?,?,?,?,?)",
            (page, pid, p, "draft", json.dumps({"grid": "2x2", "margin": 30}), None, t, t),
        )
        row = core.one("SELECT * FROM comic_pages WHERE project_id=? AND page_no=?", (pid, p))
        for x in range(1, panels_per_page + 1):
            core.exec(
                "INSERT OR IGNORE INTO comic_panels VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    core.uid(),
                    row["id"],
                    x,
                    f"Pagina {p}, vignetta {x}: coerente con Story Bible e identita visiva.",
                    "",
                    "[]",
                    None,
                    "draft",
                    t,
                    t,
                ),
            )
    return pages(pid)


def pages(pid):
    out = []
    for p in core.rows("SELECT * FROM comic_pages WHERE project_id=? ORDER BY page_no", (pid,)):
        p["panels"] = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (p["id"],))
        out.append(p)
    return out


def compose(pid, page_id):
    page = core.one("SELECT * FROM comic_pages WHERE id=? AND project_id=?", (page_id, pid))
    panels = core.rows("SELECT * FROM comic_panels WHERE page_id=? ORDER BY panel_no", (page_id,))
    W, H = 1600, 2200
    canvas = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(canvas)
    margin = 40
    gap = 25
    cw = (W - 2 * margin - gap) // 2
    ch = (H - 2 * margin - gap) // 2
    for n, p in enumerate(panels[:4]):
        x = margin + (n % 2) * (cw + gap)
        y = margin + (n // 2) * (ch + gap)
        box = (x, y, x + cw, y + ch)
        img = None
        if p["asset_id"]:
            a = core.one("SELECT * FROM assets WHERE id=?", (p["asset_id"],))
            if a:
                try:
                    img = Image.open(core.resolve(a["path"])).convert("RGB")
                    img.thumbnail((cw, ch - 120))
                    canvas.paste(img, (x + (cw - img.width) // 2, y + 10))
                except:
                    img = None
        d.rectangle(box, outline="black", width=6)
        d.text((x + 20, y + ch - 95), (p["caption"] or p["prompt"])[:105], fill="black")
    out = core.EX / pid
    out.mkdir(parents=True, exist_ok=True)
    f = out / f'comic_page_{page["page_no"]:03}.jpg'
    canvas.save(f, quality=92)
    from . import watermarks

    wm = watermarks.active(pid, "preview")
    if wm:
        watermarks.apply(f, wm)
    return f
