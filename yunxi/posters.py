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
CARD_W = 300
CARD_H = 480
HEAD_W = 1804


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
    """Use two balanced lines for long match names and descriptions."""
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


def round_card(game, number, scores):
    card = track_image(game["image"], (CARD_W, CARD_H))
    # Leave the middle of the track clear, fading to solid navy behind the scores.
    mask = Image.new("L", (1, 8))
    mask.putdata([155, 0, 0, 42, 130, 200, 240, 255])
    card.paste(NIGHT, (0, 0, CARD_W, CARD_H), mask.resize(card.size, Image.Resampling.BILINEAR))
    slash(card, -20, 0, 120, 54, "#0d1b33", 17)
    slash(card, 88, 0, 24, 54, BLUE, 17)
    label(card, 14, 27, f"R {number:02}", 27, 69, italic=True)
    if "round_winner" in game:
        side = game["round_winner"]
        slash(card, CARD_W - 104, 0, 124, 54, TEAM[side], 17)
        label(card, CARD_W - 46, 27, f"{'AB'[side]} 胜", 27, 78, NIGHT, "center", italic=True)
    label(card, 150, 288, "★" * game["stars"], 25, 242, GOLD, "center")
    label(card, 150, 341, game["name"], 39, 274, WHITE, "center", italic=True)

    # Match the sides and colors of the overall scoreboard, including negative scores.
    for side, color in enumerate(TEAM):
        label(card, 76 + side * 148, 422, scores[side], 58, 114, color, "center", italic=True)
    for y in (408, 428):
        slash(card, 144, y, 12, 9, SOFT, 3)
    ImageDraw.Draw(card).rectangle((0, 0, CARD_W - 1, CARD_H - 1), outline="#354965", width=2)
    return card


def row_sizes(count):
    """Keep short sets on one line and balance long sets without losing the order."""
    rows = 1 if count <= 6 else max(2, ceil(count / 10))
    size, extra = divmod(count, rows)
    return [size + 1] * extra + [size] * (rows - extra)


def stage_grid(stage, score_key):
    games = stage["games"]
    sizes = row_sizes(len(games))
    cols = sizes[0] or 1
    w = cols * (CARD_W + GAP) - GAP
    h = len(sizes) * (CARD_H + GAP) - GAP
    grid = Image.new("RGB", (w, h), NIGHT)
    i = 0
    for row, count in enumerate(sizes):
        x = (cols - count) * (CARD_W + GAP) // 2
        for _ in range(count):
            game = games[i]
            card = round_card(game, i + 1, game[score_key])
            grid.paste(card, (x, row * (CARD_H + GAP)))
            x += CARD_W + GAP
            i += 1
    if w < HEAD_W - 2 * GUTTER:
        width = min(HEAD_W - 2 * GUTTER, cols * 560 + (cols - 1) * GAP)
        return grid.resize((width, round(h * width / w)), Image.Resampling.LANCZOS)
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
        if stage["win_mode"]:
            mode = "胜局制"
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
        if stage["win_mode"]:
            mode, score_key = "胜局制 · 累计胜场", "cumulative"
        elif stage["initial_hp"]:
            mode, score_key = "滴血 · 剩余血量", "team_hp"
        else:
            mode, score_key = "小局积分", "scores"
        detail = f"{stage_name(stage, number)}  /  {mode}  /  {len(stage['games'])} 局"
        body = stage_grid(stage, score_key)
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
