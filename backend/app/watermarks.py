from PIL import Image, ImageDraw, ImageFont
import json
from . import core


def save(pid, x):
    t = core.now()
    i = x.get("id") or core.uid()
    core.exec(
        """INSERT INTO watermark_profiles VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(project_id,name) DO UPDATE SET enabled=excluded.enabled,text_value=excluded.text_value,image_asset_id=excluded.image_asset_id,position=excluded.position,opacity=excluded.opacity,scale=excluded.scale,margin=excluded.margin,font_size=excluded.font_size,color=excluded.color,apply_preview=excluded.apply_preview,apply_pdf=excluded.apply_pdf,apply_cbz=excluded.apply_cbz,updated_at=excluded.updated_at""",
        (
            i,
            pid,
            x["name"],
            int(x.get("enabled", True)),
            x.get("text_value", ""),
            x.get("image_asset_id"),
            x.get("position", "bottom-right"),
            float(x.get("opacity", 0.35)),
            float(x.get("scale", 0.16)),
            int(x.get("margin", 30)),
            int(x.get("font_size", 34)),
            x.get("color", "#FFFFFF"),
            int(x.get("apply_preview", True)),
            int(x.get("apply_pdf", False)),
            int(x.get("apply_cbz", False)),
            t,
            t,
        ),
    )
    return core.one("SELECT * FROM watermark_profiles WHERE project_id=? AND name=?", (pid, x["name"]))


def list_(pid):
    return core.rows("SELECT * FROM watermark_profiles WHERE project_id=? ORDER BY name", (pid,))


def active(pid, target):
    return core.one(
        f"SELECT * FROM watermark_profiles WHERE project_id=? AND enabled=1 AND apply_{target}=1 ORDER BY created_at DESC LIMIT 1",
        (pid,),
    )


def xy(pos, W, H, w, h, m):
    xs = {"left": m, "center": (W - w) // 2, "right": W - w - m}
    ys = {"top": m, "center": (H - h) // 2, "bottom": H - h - m}
    a, b = (pos.split("-", 1) + ["center"])[:2] if "-" in pos else ("center", pos)
    return xs.get(a, (W - w) // 2), ys.get(b, (H - h) // 2)


def apply(path, profile, out=None):
    base = Image.open(path).convert("RGBA")
    W, H = base.size
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    op = max(0, min(255, int(float(profile["opacity"]) * 255)))
    m = int(profile["margin"])
    if profile.get("image_asset_id"):
        a = core.one("SELECT * FROM assets WHERE id=?", (profile["image_asset_id"],))
        if a:
            mark = Image.open(core.resolve(a["path"])).convert("RGBA")
            target = max(1, int(W * float(profile["scale"])))
            mark.thumbnail((target, target))
            alpha = mark.getchannel("A").point(lambda v: v * op // 255)
            mark.putalpha(alpha)
            x, y = xy(profile["position"], W, H, *mark.size, m)
            layer.alpha_composite(mark, (x, y))
    if profile.get("text_value"):
        d = ImageDraw.Draw(layer)
        font = (
            ImageFont.load_default(size=max(8, int(profile["font_size"])))
            if hasattr(ImageFont, "load_default")
            else None
        )
        box = d.textbbox((0, 0), profile["text_value"], font=font)
        tw, th = box[2] - box[0], box[3] - box[1]
        x, y = xy(profile["position"], W, H, tw, th, m)
        c = profile["color"].lstrip("#")
        rgb = tuple(int(c[i : i + 2], 16) for i in (0, 2, 4))
        d.text(
            (x, y),
            profile["text_value"],
            font=font,
            fill=(*rgb, op),
            stroke_width=1,
            stroke_fill=(0, 0, 0, op),
        )
    result = Image.alpha_composite(base, layer).convert("RGB")
    dest = out or path
    result.save(dest, quality=92)
    return dest
