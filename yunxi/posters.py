"""PNG race reports drawn from the same viewer-filtered snapshot as the match page."""

import io
import json
import os
from functools import lru_cache
from math import ceil
from pathlib import Path
from random import choice

from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps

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
# Poster URLs pin the index, so append new skins without reordering existing entries.
REPORT_CARS = tuple(
    item["asset"] for item in json.loads((ROOT / "data/car-skins.json").read_text("utf-8"))
)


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


def poster_tracks(stages, stage=None):
    """Give each distinct track in this report the same chance to appear."""
    parts = [stage] if stage else stages
    return list(dict.fromkeys(game["image"] for part in parts for game in part["games"]))


def race_scene(tracks, car=None, track=None):
    # The page pins both choices in the preview and download URLs.
    skin = REPORT_CARS[car] if car is not None and 0 <= car < len(REPORT_CARS) else choice(REPORT_CARS)
    path = tracks[track] if track is not None and 0 <= track < len(tracks) else choice(tracks)
    image = track_image(path, (HEAD_W, 448)).filter(ImageFilter.GaussianBlur(1.5))
    veil = Image.new("L", (8, 1))
    veil.putdata([232, 225, 213, 193, 111, 55, 45, 65])
    image.paste(NIGHT, (0, 0, *image.size), veil.resize(image.size, Image.Resampling.BILINEAR))
    fade_bottom(image, 158, NIGHT)
    with Image.open(ROOT / f"static/report-cars/{skin}.webp") as sprite:
        car = ImageOps.contain(sprite.crop(sprite.getbbox()), (652, 291), Image.Resampling.LANCZOS)
    x, y = 1320 - car.width // 2, 240 - car.height // 2
    shadow = Image.new("L", image.size)
    shadow.paste(car.getchannel("A"), (x, y + 18))
    image.paste(NIGHT, (0, 0, *image.size), shadow.filter(ImageFilter.GaussianBlur(21)))
    image.paste(car, (x, y), car)
    return image


def header(match, title, detail, image):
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
        pos = 56 if not i else w - 56
        align = "left" if not i else "right"
        label(bar, pos, 70, side, 51, 500, WHITE, align, italic=True)
        if i == winner:
            left = 577 if not i else w - 677
            slash(bar, left, 48, 100, 46, GOLD, 14)
            label(bar, left + 50, 71, "WIN", 26, 78, NIGHT, "center", italic=True)
        label(bar, mid + (90 if i else -90), 70, totals[i], 90, 144, color, "center", italic=True)
    for top in (48, 81):
        slash(bar, mid - 9, top, 18, 14, SOFT, 4)
    return bar


def track_card(game, number, height, stars_y):
    card = track_image(game["image"], (CARD_W, height))
    # Leave the middle of the track clear, fading to solid navy behind the scores.
    stops = [155, 0, 0, 42, 130, 200, 240, 255]
    if height != CARD_H:
        stops = [155, 0, 0, 72, 165, 218, 233, 240, 248, 255]
    mask = Image.new("L", (1, len(stops)))
    mask.putdata(stops)
    card.paste(NIGHT, (0, 0, CARD_W, height), mask.resize(card.size, Image.Resampling.BILINEAR))
    slash(card, -20, 0, 120, 54, "#0d1b33", 17)
    slash(card, 88, 0, 24, 54, BLUE, 17)
    label(card, 14, 27, f"R {number:02}", 27, 69, italic=True)
    label(card, 150, stars_y, "★" * game["stars"], 25, 242, GOLD, "center")
    label(card, 150, stars_y + 53, game["name"], 39, 274, WHITE, "center", italic=True)
    ImageDraw.Draw(card).rectangle((0, 0, CARD_W - 1, height - 1), outline="#354965", width=2)
    return card


def round_card(game, number, sides):
    card = track_card(game, number, CARD_H, 288)
    if "round_winner" in game:
        side = game["round_winner"]
        label(card, 150, 422, f"{sides[side]} 胜", 52, 274, TEAM[side], "center", italic=True)
    else:
        scores = game["scores"]
        for side, color in enumerate(TEAM):
            label(card, 76 + side * 148, 422, scores[side], 58, 114, color, "center", italic=True)
        for y in (408, 428):
            slash(card, 144, y, 12, 9, SOFT, 3)
    return card


def hp_card(game, number, stage, height):
    card = track_card(game, number, height, 288)
    losses = game["losses"]
    if not losses:
        label(card, 150, 422, "—", 33, 270, SOFT, "center")
    for row, (index, loss) in enumerate(losses):
        color = TEAM[0 if index < len(stage["lineup"][0]) else 1]
        y = 422 if len(losses) == 1 else 399 + row * 45
        width = 52 if loss < 10 else 94
        label(card, 15, y, stage["drivers"][index], 31, 258 - width, color)
        label(card, 285, y, f"-{loss}", 34, width, color, "right", italic=True)
    return card


def individual_card(game, number, drivers, height):
    card = track_card(game, number, height, 238)
    # Older games only stored points. Preserve the roster order without inventing ranks.
    for i, driver in enumerate(game["places"] or range(len(game["scores"]))):
        y = 358 + i * 48
        color = MEDALS[i] if game["places"] and i < 3 else SOFT
        if game["places"]:
            label(card, 31, y, f"{i + 1:02}", 25, 41, color, "center", italic=True)
        points = game["scores"][driver]
        delta = f"{points:+d}" if points else "0"
        size = 94 if len(delta) > 3 else 67
        label(card, 60, y, drivers[driver], 29, 216 - size, WHITE)
        label(card, 284, y, delta, 32, size, TEAM[1] if points < 0 else color, "right", italic=True)
    return card


def row_sizes(count):
    """Keep short sets on one line and balance long sets without losing the order."""
    rows = 1 if count <= 9 else max(2, ceil(count / 10))
    size, extra = divmod(count, rows)
    return [size + 1] * extra + [size] * (rows - extra)


def stage_grid(stage, drivers=None, *, sides=None):
    games = stage["games"]
    sizes = row_sizes(len(games))
    cols = max(sizes[0], 2 if drivers else 1)
    card_height = CARD_H
    if drivers:
        most = max(len(game["places"] or game["scores"]) for game in games)
        card_height = 350 + 48 * max(3, most)
    elif stage["initial_hp"]:
        most = max(len(game["losses"]) for game in games)
        card_height += 45 * max(0, most - 2)
    w = cols * (CARD_W + GAP) - GAP
    h = len(sizes) * (card_height + GAP) - GAP
    grid = Image.new("RGB", (w, h), NIGHT)
    i = 0
    for row, count in enumerate(sizes):
        x = (cols - count) * (CARD_W + GAP) // 2
        for _ in range(count):
            game = games[i]
            if drivers:
                card = individual_card(game, i + 1, drivers, card_height)
            elif stage["initial_hp"]:
                card = hp_card(game, i + 1, stage, card_height)
            else:
                card = round_card(game, i + 1, sides)
            grid.paste(card, (x, row * (card_height + GAP)))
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
        mode = "滴血 · 累计伤害" if stage["initial_hp"] else "积分"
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


def standings(match, points):
    order = match["ranking"]
    w = HEAD_W - 2 * GUTTER
    rows = ceil(len(order) / 6)
    cols = ceil(len(order) / rows)
    slot = (w + GAP) // cols
    height = 222
    board = Image.new("RGB", (w, rows * (height + GAP) - GAP), NIGHT)
    for i, driver in enumerate(order):
        row, col = divmod(i, cols)
        color = MEDALS[i] if i < 3 else SOFT
        shade = ("#493e30", "#30425c", "#442d31")[i] if i < 3 else "#1c314f"
        pane = gradient(slot - GAP, height, [shade, PANEL], True)
        ImageDraw.Draw(pane).rectangle((0, 0, pane.width, 5), color if i < 3 else "#415c80")
        center = pane.width // 2
        for offset in (-1, 1):
            for n in range(3):
                slash(pane, center + offset * (52 + n * 12) - 7, 34, 14, 27, color, 8)
        label(pane, center, 47, f"{i + 1:02}", 44, 80, color, "center", italic=True)
        label(pane, center, 109, match["players"][driver], 38, pane.width - 24, WHITE, "center")
        label(pane, center, 174, f"{points[driver]} 分", 47, pane.width - 24, color, "center")
        board.paste(pane, (col * slot, row * (height + GAP)))
    return board


def poster(m, stages, scores, stage, *, car=None, track=None):
    if stage:
        number = stages.index(stage) + 1
        title = f"第 {number} 大局"
        if stage["win_mode"]:
            mode = "胜局制"
        elif stage["initial_hp"]:
            mode = "滴血 · 累计伤害"
        else:
            mode = "小局积分"
        detail = f"{stage_name(stage, number)}  /  {mode}  /  {len(stage['games'])} 局"
        body = stage_grid(stage, sides=m["sides"])
        bar = scoreboard(m, stage["totals"], stage["winner"])
    elif m["kind"] == "duel":
        title, detail = "总战报", f"双方对战   /   {len(stages)} 大局"
        body = overview(m, stages)
        tied = scores[0] == scores[1]
        if tied:
            detail += "   /   平局"
        bar = scoreboard(m, scores, None if tied else scores.index(max(scores)))
    else:
        stage = stages[0]
        title = "个人总分"
        detail = f"{stage['mode']}   /   {len(m['ranking'])} 人参赛   /   {len(stage['games'])} 小局"
        bar = standings(m, scores)
        body = stage_grid(stage, m["players"])

    scene = race_scene(poster_tracks(stages, stage), car, track)
    top = header(m, title, detail, scene)
    width = body.width + 2 * GUTTER
    if width != HEAD_W:
        top = top.resize((width, round(top.height * width / HEAD_W)), Image.Resampling.LANCZOS)
        bar = bar.resize(
            (body.width, round(bar.height * body.width / (HEAD_W - 2 * GUTTER))),
            Image.Resampling.LANCZOS,
        )
    start = top.height + bar.height + GAP
    img = Image.new("RGB", (width, start + body.height + 91), NIGHT)
    img.paste(top)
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
