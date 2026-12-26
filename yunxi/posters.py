"""PNG race reports drawn from the same viewer-filtered snapshot as the match page."""

import io
import os
from functools import lru_cache
from math import ceil
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

from .core import ROOT, get

NIGHT = "#081223"
PANEL = "#13223a"
WHITE = "#f5f9ff"
SOFT = "#a7bcd5"
GOLD = "#ffdb85"
BLUE = "#78cbff"
TEAM = (BLUE, "#ff998a")
MEDALS = (GOLD, "#dae8fc", "#efac88")
GUTTER = 40
GAP = 22
CARD_W = 560
HEAD_W = CARD_W * 3 + GAP * 2 + GUTTER * 2


@lru_cache(maxsize=64)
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


def label(image, x, y, text, size, width, color=WHITE, align="left", *, italic=False):
    """Center ink vertically; fit long nicknames without moving adjacent columns."""
    text = " ".join(str(text).splitlines()).strip()
    if not text:
        return
    face = font(size)
    limit = width - (size // 4 if italic else 0)
    length = face.getlength(text)
    if length > limit:
        face = font(max(19, int(size * limit / length)))
        if face.getlength(text) > limit:
            while text and face.getlength(text + "…") > limit:
                text = text[:-1]
            text += "…"
    left, top, right, bottom = face.getbbox(text)
    w, h = right - left, bottom - top
    offset = round(h * 0.21) if italic else 0
    if align == "right":
        x -= w + offset
    if align == "center":
        x -= (w + offset) // 2
    y -= h // 2
    if not italic:
        ImageDraw.Draw(image).text((x - left, y - top), text, color, face)
        return
    mask = Image.new("L", (w + offset + 4, h + 4))
    ImageDraw.Draw(mask).text((2 - left, 2 - top), text, 255, face)
    mask = mask.transform(
        mask.size, Image.Transform.AFFINE, (1, 0.21, -offset, 0, 1, 0), Image.Resampling.BICUBIC
    )
    image.paste(color, (x - 2, y - 2, x + w + offset + 2, y + h + 2), mask)


def fit_lines(image, x, y, text, size, width, line_height, *, italic=False):
    """Use two balanced lines when scaling a title or nickname would make it too small."""
    if len(text) < 2 or font(round(size * 0.75)).getlength(text) <= width:
        label(image, x, y, text, size, width, italic=italic)
        return
    face = font(size)
    middle = face.getlength(text) / 2
    split = min(range(1, len(text)), key=lambda i: abs(face.getlength(text[:i]) - middle))
    for line, offset in ((text[:split], -1), (text[split:], 1)):
        label(
            image,
            x,
            y + offset * line_height // 2,
            line,
            min(size, line_height - 3),
            width,
            italic=italic,
        )


def slash(image, x, y, w, h, fill, tilt=10):
    ImageDraw.Draw(image).polygon([(x + tilt, y), (x + w, y), (x + w - tilt, y + h), (x, y + h)], fill)


def gradient(width, height, colors, vertical=False):
    strip = Image.new("RGB", (len(colors), 1))
    strip.putdata([ImageColor.getrgb(c) for c in colors])
    if vertical:
        strip = strip.transpose(Image.Transpose.ROTATE_270)
    return strip.resize((width, height), Image.Resampling.BILINEAR)


def fade_bottom(image, height, color):
    shade = Image.linear_gradient("L").resize((image.width, height))
    image.paste(color, (0, image.height - height, image.width, image.height), shade)


def track_image(path, size):
    if path.startswith("/media/"):
        src = io.BytesIO(get("media", int(path.split("/")[-1]))["content"])
    else:
        src = ROOT / path.lstrip("/")
    with Image.open(src) as img:
        return ImageOps.fit(img.convert("RGB"), size, method=Image.Resampling.LANCZOS)


def header(match, title, detail):
    with Image.open(ROOT / "static/report-banner.webp") as banner:
        image = ImageOps.fit(banner.convert("RGB"), (HEAD_W, 448))
    fade_bottom(image, 117, NIGHT)
    with Image.open(ROOT / "static/yunxi-emblem.png") as emblem:
        mark = emblem.resize((134, 89), Image.Resampling.LANCZOS)
        image.paste(mark, (39, 26), mark)
    label(image, 180, 71, "YUNXI CLUB", 35, 240, WHITE, italic=True)
    slash(image, 429, 56, 11, 30, BLUE)
    label(image, 466, 73, match["start"][:10].replace("-", "."), 29, 260, SOFT)
    fit_lines(image, 48, 196, match["name"], 78, 810, 65, italic=True)
    slash(image, 51, 280, 205, 62, BLUE, 16)
    label(image, 153, 311, title, 33, 174, NIGHT, "center", italic=True)
    fit_lines(image, 280, 312, detail, 31, 485, 31)
    return image


def scoreboard(match, totals, winner):
    w, h = HEAD_W - 2 * GUTTER, 142
    bar = gradient(w, h, ["#123d69", "#19375a", "#0e1c34", "#0b172c", "#0e1c34", "#452938", "#562d3c"])
    mid = w // 2
    for i, (side, color) in enumerate(zip(match["sides"], TEAM)):
        x = 0 if not i else w - 12
        ImageDraw.Draw(bar).rectangle((x, 0, x + 12, h), color)
        pos = 54 if not i else w - 136
        slash(bar, pos, 38, 82, 66, color, 17)
        label(bar, pos + 41, 71, "AB"[i], 45, 64, NIGHT, "center", italic=True)
        pos = 165 if not i else w - 165
        align = "left" if not i else "right"
        label(bar, pos, 70, side, 51, 393, WHITE, align, italic=True)
        if i == winner:
            left = 577 if not i else w - 677
            slash(bar, left, 48, 100, 46, GOLD, 14)
            label(bar, left + 50, 71, "WIN", 26, 78, NIGHT, "center", italic=True)
        label(bar, mid + (90 if i else -90), 70, totals[i], 90, 144, color, "center", italic=True)
    for top in (48, 81):
        slash(bar, mid - 9, top, 18, 14, SOFT, 4)
    return bar


def map_banner(game, number, height):
    image = track_image(game["image"], (CARD_W, height))
    fade_bottom(image, 115, "#071224")
    slash(image, -20, 0, 144, 52, "#0d1b33", 17)
    slash(image, 114, 0, 24, 52, BLUE, 17)
    label(image, 16, 26, f"R {number:02}", 29, 84, italic=True)
    label(image, 22, height - 40, game["name"], 39, 416, italic=True)
    label(image, CARD_W - 22, height - 38, f"★ {game['stars']}", 27, 85, GOLD, "right")
    return image


def round_card(stage, game, number, height, cover_h, row_h):
    hp = bool(stage["initial_hp"])
    card = Image.new("RGB", (CARD_W, height), PANEL)
    card.paste(map_banner(game, number, cover_h))
    strip = gradient(CARD_W, 70, ["#204c78", "#193458", "#102039", "#3e2a40", "#623342"])
    values = game["team_hp"] if hp else game["scores"]
    for side, color in enumerate(TEAM):
        label(strip, 34 if not side else 526, 35, "AB"[side], 26, 37, color, "center", italic=True)
        label(strip, 124 if not side else 436, 35, values[side], 43, 119, WHITE, "center", italic=True)
    label(strip, 280, 35, "剩余血量" if hp else "小局积分", 24, 119, "#d1e0f4", "center")
    card.paste(strip, (0, cover_h))
    clock = 348 if hp else 397
    for x, name in [(22, "排名"), (110, "车手"), (clock, "成绩"), (539, "差距 (s)")]:
        label(card, x, cover_h + 101, name, 22, 106, SOFT, "right" if x > 200 else "left")
    if hp:
        label(card, 396, cover_h + 101, "血量", 22, 60, SOFT, "center")
    for place, idx in enumerate(game["places"], 1):
        y = cover_h + 126 + row_h // 2 + (place - 1) * row_h
        side = int(idx >= len(stage["lineup"][0]))
        color = TEAM[side]
        ink = GOLD if place == 1 and game["times"][idx] != "未完成" else WHITE
        if place % 2:
            ImageDraw.Draw(card).rectangle((0, y - row_h // 2, CARD_W, y + row_h // 2), "#192c47")
        label(card, 39, y, place, 29, 44, ink if place == 1 else SOFT, "center", italic=True)
        slash(card, 71, y - 15, 32, 30, color, 6)
        label(card, 87, y, "AB"[side], 19, 25, NIGHT, "center", italic=True)
        fit_lines(card, 115, y, stage["drivers"][idx], 27, clock - 248, 25)
        label(card, clock, y, game["times"][idx], 29, 124, ink, "right")
        if hp:
            label(card, 396, y, game["remaining_hp"][idx], 26, 66, color, "center")
        gap = game["gaps"].get(idx, "—").removesuffix(" 秒")
        label(card, 539, y, gap, 25, 107, SOFT, "right")
    if not game["places"]:
        label(card, 280, cover_h + 126 + row_h // 2, "未录入个人成绩", 25, 390, SOFT, "center")
    ImageDraw.Draw(card).rectangle((0, 0, CARD_W - 1, height - 1), outline="#354965", width=2)
    return card


def stage_grid(stage):
    games = stage["games"]
    # Balance two rows (4 → 2+2, 7 → 4+3). Cap the width for longer sets.
    rows = 1 if len(games) <= 3 else max(2, ceil(len(games) / 6))
    cols = ceil(len(games) / rows) or 1
    # Share a layout across the set. For short lineups, use more room for the map.
    places = max(1, max((len(g["places"]) for g in games), default=0))
    cover_h = 230 + max(0, 4 - places) * 40
    row_h = 59 + max(0, 4 - places) * 10
    card_h = cover_h + 138 + row_h * places
    w = cols * CARD_W + (cols - 1) * GAP
    h = rows * card_h + (rows - 1) * GAP
    grid = Image.new("RGB", (w, h), NIGHT)
    i = 0
    for row in range(rows):
        count = ceil((len(games) - i) / (rows - row))
        x = (cols - count) * (CARD_W + GAP) // 2
        for _ in range(count):
            card = round_card(stage, games[i], i + 1, card_h, cover_h, row_h)
            grid.paste(card, (x, row * (card_h + GAP)))
            x += CARD_W + GAP
            i += 1
    return grid


def stage_name(stage, number):
    default = f"第 {number} 大局"
    return stage["mode"] if stage["mode"] != default else stage["category"]


def overview(match, stages):
    w = HEAD_W - 2 * GUTTER
    body = Image.new("RGB", (w, len(stages) * 210 - 20), NIGHT)
    for i, stage in enumerate(stages):
        row = gradient(w, 190, ["#192f4f", PANEL, PANEL, "#182943"])
        # A strip of the opening tracks makes each set recognizable.
        tracks = stage["games"][:3]
        step = 462 // max(len(tracks), 1)
        for j, game in enumerate(tracks):
            thumb = track_image(game["image"], (step + 47, 190))
            mask = Image.new("L", thumb.size)
            ImageDraw.Draw(mask).polygon([(42, 0), (step + 42, 0), (step, 190), (0, 190)], 255)
            row.paste(thumb, (j * step - 42, 0), mask)
        slash(row, -20, 0, 176, 60, NIGHT, 16)
        label(row, 18, 29, f"SET {i + 1:02}", 29, 121, italic=True)
        label(row, 500, 67, stage_name(stage, i + 1), 45, 355, italic=True)
        mode = "滴血 · 剩余血量" if stage["initial_hp"] else "积分"
        label(row, 500, 132, f"{len(stage['games'])} 小局   /   {mode}", 29, 376, SOFT)
        for side, color in enumerate(TEAM):
            label(
                row, 960 + side * 230, 95, stage["totals"][side], 62, 162, color, "center", italic=True
            )
        label(row, 1075, 95, ":", 48, 45, SOFT, "center")
        winner = stage["winner"]
        label(row, 1490, 57, "WIN", 30, 120, GOLD, "center", italic=True)
        label(row, 1490, 123, match["sides"][winner], 37, 376, TEAM[winner], "center")
        body.paste(row, (0, i * 210))
    return body


def podium(match, points):
    names = match["players"]
    order = match["ranking"]
    w = HEAD_W - 2 * GUTTER
    top = min(len(order), 3)
    slot = (w + GAP) // top
    body = Image.new("RGB", (w, 352 + max(0, len(order) - 3) * 111), NIGHT)
    for i, driver in enumerate(order):
        if i < top:
            color = MEDALS[i]
            pane = gradient(slot - GAP, 346, [("#493e30", "#30425c", "#442d31")[i], PANEL], True)
            stripe = ImageDraw.Draw(pane)
            stripe.rectangle((0, 0, pane.width, 6), color)
            center = pane.width // 2
            for offset in (-1, 1):
                for n in range(3):
                    slash(pane, center + offset * (81 + n * 17) - 10, 66, 20, 40, color, 12)
            label(pane, center, 86, f"{i + 1:02}", 77, 135, color, "center", italic=True)
            label(pane, center, 192, names[driver], 55, pane.width - 44, WHITE, "center")
            label(pane, center, 285, f"{points[driver]} 分", 44, pane.width - 40, color, "center")
            body.paste(pane, (i * slot, 0))
        else:
            y = 414 + 111 * (i - 3)
            ImageDraw.Draw(body).rectangle((0, y - 50, w, y + 50), PANEL)
            label(body, 88, y, f"{i + 1:02}", 45, 133, SOFT, "center", italic=True)
            label(body, 200, y, names[driver], 42, 1030)
            label(body, w - 58, y, f"{points[driver]} 分", 41, 370, WHITE, "right")
    return body


def poster(m, stages, scores, stage):
    if stage:
        number = stages.index(stage) + 1
        title = f"第 {number} 大局"
        mode = "滴血模式" if stage["initial_hp"] else "积分模式"
        detail = f"{stage_name(stage, number)}   /   {mode}"
        body = stage_grid(stage)
        bar = scoreboard(m, stage["totals"], stage["winner"])
    elif m["kind"] == "duel":
        title, detail = "总战报", f"双方对战   /   {len(stages)} 大局"
        body = overview(m, stages)
        bar = scoreboard(m, scores, scores.index(max(scores)))
    else:
        title, detail = "最终排名", f"{stages[0]['mode']}   /   {len(m['ranking'])} 人参赛"
        body = podium(m, scores)
        bar = None

    top = header(m, title, detail)
    width = body.width + 2 * GUTTER
    if width != HEAD_W:
        top = top.resize((width, round(top.height * width / HEAD_W)), Image.Resampling.LANCZOS)
        bar = bar.resize(
            (body.width, round(bar.height * body.width / (HEAD_W - 2 * GUTTER))),
            Image.Resampling.LANCZOS,
        )
    start = top.height + (bar.height + GAP if bar else 0)
    img = Image.new("RGB", (width, start + body.height + 91), NIGHT)
    img.paste(top)
    if bar:
        img.paste(bar, (GUTTER, top.height))
    img.paste(body, (GUTTER, start))
    body.close()
    y = img.height - 45
    for i in range(3):
        slash(img, GUTTER + i * 17, y - 13, 19, 26, BLUE, 9)
    label(img, GUTTER + 68, y, "云曦车队", 24, 122, SOFT)
    draw = ImageDraw.Draw(img)
    draw.line((GUTTER + 192, y, width - GUTTER - 133, y), "#334663", 2)
    for col in range(10):
        for row in range(3):
            if (col + row) % 2 == 0:
                x = width - GUTTER - 100 + col * 10 - row * 2
                draw.rectangle((x, y - 15 + row * 10, x + 9, y - 6 + row * 10), SOFT)
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=3)
    return out.getvalue()
