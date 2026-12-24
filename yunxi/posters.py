import io
import os
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .core import ROOT, get

INK = "#1d304a"
MUTED = "#536785"
ACCENT = "#b5c9e1"
PAPER = "#f0f3f7"
W = 1200


@lru_cache(maxsize=100)
def font(size):
    choices = [
        os.environ.get("YUNXI_FONT"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "C:/Windows/Fonts/msyhbd.ttc",
    ]
    for path in choices:
        if path and Path(path).is_file():
            return ImageFont.truetype(
                path, size, index=2 if path.endswith("NotoSansCJK-Bold.ttc") else 0
            )
    raise RuntimeError("请安装 Noto Sans CJK，或通过 YUNXI_FONT 指定中文字体路径。")


def label(draw, xy, text, size, fill, width, anchor="lm"):
    text = str(text)
    face = font(size)
    while face.getlength(text) > width and size > 16:
        size -= 2
        face = font(size)
    if face.getlength(text) > width:
        while text and face.getlength(text + "…") > width:
            text = text[:-1]
        text += "…"
    draw.text(xy, text, font=face, fill=fill, anchor=anchor)


def track_image(path):
    if path.startswith("/media/"):
        src = io.BytesIO(get("media", int(path.split("/")[-1]))["content"])
    else:
        src = ROOT / path.lstrip("/")
    with Image.open(src) as img:
        return ImageOps.fit(img.convert("RGB"), (354, 150))


def poster(m, stages, scores, stage):
    duel = m["kind"] == "duel"
    items = stage["games"] if stage else (stages if duel else m["ranking"])
    height = 375 + (((len(items) + 2) // 3) * 230 if stage else len(items) * 76) + 85
    img = Image.new("RGB", (W, height), PAPER)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, W, 300), fill=INK)
    for x in range(780, 1330, 45):
        draw.line((x + 160, 0, x - 100, 300), fill="#2b4262", width=2)
    draw.rectangle((0, 0, 18, 300), fill=ACCENT)
    label(draw, (56, 49), "YUNXI  /  RACE REPORT", 22, ACCENT, 650)
    label(draw, (1144, 49), m["start"][:10], 22, "#d1ddec", 250, "rm")
    label(draw, (55, 121), m["name"], 54, "white", 1070)
    if duel:
        values = stage["totals"] if stage else scores
        label(draw, (56, 229), m["sides"][0], 34, "white", 380)
        label(draw, (600, 222), f"{values[0]}  :  {values[1]}", 64, ACCENT, 320, "mm")
        label(draw, (1144, 229), m["sides"][1], 34, "white", 380, "rm")
    else:
        label(draw, (56, 220), stages[0]["mode"], 36, "white", 850)
    def stage_label(item):
        scoring = "滴血 · 剩余血量" if item["initial_hp"] else "积分"
        return f"{item['mode']} · {scoring}"

    title = (
        f"{stage_label(stage)}  ·  {m['sides'][stage['winner']]} 胜"
        if stage
        else ("大分总览" if duel else "最终排名")
    )
    label(draw, (56, 341), title, 29, INK, 1090)
    for i, item in enumerate(items):
        if stage:
            x = 56 + (i % 3) * 367
            y = 380 + (i // 3) * 230
            art = track_image(item["image"]).convert("RGBA")
            overlay = Image.new("RGBA", art.size)
            shade = ImageDraw.Draw(overlay)
            for row in range(150):
                shade.line(
                    (0, row, 354, row), fill=(6, 22, 25, int(180 * (row / 149) ** 1.5))
                )
            img.paste(Image.alpha_composite(art, overlay).convert("RGB"), (x, y))
            label(draw, (x + 14, y + 119), item["name"], 29, "white", 320)
            draw.rectangle((x, y + 150, x + 353, y + 202), fill="white")
            a, b = item["team_hp"] if stage["initial_hp"] else item["scores"]
            label(draw, (x + 14, y + 177), f"小局 {i + 1:02}", 20, MUTED, 120)
            label(draw, (x + 340, y + 177), f"{a}  :  {b}", 28, INK, 195, "rm")
        else:
            y = 380 + i * 76
            draw.rectangle((56, y, 1144, y + 65), fill="white")
            label(draw, (75, y + 32), f"{i + 1:02}", 23, MUTED, 65)
            if duel:
                label(draw, (166, y + 32), stage_label(item), 26, INK, 535)
                label(
                    draw,
                    (760, y + 32),
                    m["sides"][item["winner"]] + " 胜",
                    22,
                    MUTED,
                    246,
                    "mm",
                )
                label(
                    draw,
                    (1120, y + 32),
                    "  :  ".join(map(str, item["totals"])),
                    28,
                    INK,
                    220,
                    "rm",
                )
            else:
                label(draw, (166, y + 32), m["players"][item], 29, INK, 700)
                label(draw, (1120, y + 32), f"{scores[item]} 分", 26, INK, 185, "rm")
    draw.line((56, height - 57, 1144, height - 57), fill="#bbc9db", width=2)
    label(draw, (56, height - 30), "云曦车队  /  YUNXI RACING CLUB", 17, MUTED, 640)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()
