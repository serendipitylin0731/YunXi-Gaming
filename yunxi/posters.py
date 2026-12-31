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

# Championship artwork uses champagne for results and blue/coral for the two sides.
NIGHT = "#111320"
PANEL = "#222334"
WHITE = "#fffaf1"
SOFT = "#c6c4cf"
GOLD = "#f4d5a2"
BRASS = "#9f795c"
TEAM = ("#afdaff", "#ffb4a6")
MEDALS = (GOLD, "#d6e4ff", "#f0b79c")
GUTTER = 40
GAP = 12
CARD_W, CARD_H = 300, 492
HEAD_W, HEAD_H = 1804, 330
BOARD_W, BOARD_H = HEAD_W - 2 * GUTTER, 160
ROW_H, RANK_H, FOOT_H = 190, 202, 74
SINGLE_W, SINGLE_HEAD, SINGLE_BOARD = 720, 282, 126
# Poster URLs pin the index, so append new skins without reordering existing entries.
CAR_CATALOG = {
    item["asset"]: (item["model"], item["skin"])
    for item in json.loads((ROOT / "data/car-skins.json").read_text("utf-8"))
}
REPORT_CARS = tuple(CAR_CATALOG)


@lru_cache(maxsize=64)
def font(size, sport=False):
    if sport:
        return ImageFont.truetype(ROOT / "static/fonts/BarlowSemiCondensed-ExtraBoldItalic.ttf", size)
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
    sport = italic and text.isascii()
    italic = italic and not sport
    face = font(size, sport)
    limit = width - (size // 4 if italic else 0)
    length = face.getlength(text)
    if length > limit:
        face = font(max(18, int(size * limit / length)), sport)
        if face.getlength(text) > limit:
            # Team names often differ only at the end. Keep that distinction
            # and the trailing victory marker on narrow, nine-column reports.
            visible = min(len(text) - 1, int(len(text) * limit / face.getlength(text)))
            for keep in range(visible, 1, -1):
                short = text[:keep // 2] + "…" + text[-ceil(keep / 2):]
                if face.getlength(short) <= limit:
                    text = short
                    break
            else:
                text = "…"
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


def fit_lines(image, x, y, text, size, width, line_height, *, italic=False, color=WHITE):
    """Use two balanced lines for long match names and descriptions."""
    if len(text) < 2 or font(round(size * 0.75)).getlength(text) <= width:
        label(image, x, y, text, size, width, color, italic=italic)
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
            color,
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


def finish_line(image, x, y, size, color):
    draw = ImageDraw.Draw(image)
    for row in range(3):
        for col in range(row % 2, 10, 2):
            left = x + col * size - row * (size // 4)
            top = y + row * size
            draw.rectangle((left, top, left + size - 1, top + size - 1), color)


def race_scene(tracks, car=None, track=None):
    # The page pins both choices in the preview and download URLs.
    skin = REPORT_CARS[car] if car is not None and 0 <= car < len(REPORT_CARS) else choice(REPORT_CARS)
    path = tracks[track] if track is not None and 0 <= track < len(tracks) else choice(tracks)
    image = track_image(path, (HEAD_W, HEAD_H)).filter(ImageFilter.GaussianBlur(1.4))
    veil = Image.new("L", (10, 1))
    veil.putdata([240, 242, 229, 216, 211, 170, 94, 75, 95, 148])
    image.paste(NIGHT, (0, 0, *image.size), veil.resize(image.size, Image.Resampling.BILINEAR))

    # The angled bands follow the car, leaving the left half clear for the title.
    draw = ImageDraw.Draw(image, "RGBA")
    for x, width, color in [
        (-90, 400, "#aa394939"), (96, 35, "#cd475532"), (169, 5, "#ffd59b73"),
        (820, 168, "#9f304033"), (1004, 6, "#e1b48977"), (1023, 17, "#efa08055"),
        (1600, 320, "#b9344054"), (1580, 7, "#fcc586ad"),
    ]:
        draw.polygon([(x, 0), (x + width, 0), (x + width - 262, HEAD_H), (x - 262, HEAD_H)], color)
    for i in range(20):
        for j in range(7):
            x, y = 545 + i * 13 - j * 9, j * 13
            draw.ellipse((x, y, x + 3, y + 3), fill=(255, 225, 192, (7 - j) * 6))
    for i, color in enumerate(("#ffc87e55", "#fff3c991", "#ff8f6b51")):
        y = 222 + i * 16
        draw.polygon([(830, y + 33), (HEAD_W, y - 135), (HEAD_W, y - 132 + 2 * i)], color)
    fade_bottom(image, 122, NIGHT)
    with Image.open(ROOT / f"static/report-cars/{skin}.webp") as sprite:
        vehicle = ImageOps.contain(sprite.crop(sprite.getbbox()), (575, 246), Image.Resampling.LANCZOS)
    x, y = 1340 - vehicle.width // 2, 168 - vehicle.height // 2
    shadow = Image.new("L", image.size)
    shadow.paste(vehicle.getchannel("A"), (x, y + 14))
    image.paste(NIGHT, (0, 0, *image.size), shadow.filter(ImageFilter.GaussianBlur(18)))
    image.paste(vehicle, (x, y), vehicle)
    return image


def single_header(match, title, detail, image):
    """On a portrait export, leave room for the match title below the car."""
    width = SINGLE_W + 2 * GUTTER
    top = Image.new("RGB", (width, SINGLE_HEAD), NIGHT)
    top.paste(image.resize((width, round(HEAD_H * width / HEAD_W)), Image.Resampling.LANCZOS))
    with Image.open(ROOT / "static/yunxi-emblem.png") as emblem:
        mark = emblem.resize((86, 57), Image.Resampling.LANCZOS)
        top.paste(mark, (GUTTER, 25), mark)
    label(top, 140, 42, "YUNXI CLUB", 30, 190, GOLD, italic=True)
    label(top, 140, 76, match["start"][:10].replace("-", "."), 23, 160, WHITE, italic=True)
    fit_lines(top, GUTTER, 163, match["name"], 51, SINGLE_W, 43, italic=True)
    slash(top, GUTTER, 222, 153, 43, GOLD)
    label(top, 116, 244, title, 26, 123, NIGHT, "center", italic=True)
    fit_lines(top, 214, 244, detail, 26, 546, 25, color=GOLD)
    return top


def header(match, title, detail, image):
    with Image.open(ROOT / "static/yunxi-emblem.png") as emblem:
        mark = emblem.resize((102, 68), Image.Resampling.LANCZOS)
        image.paste(mark, (45, 16), mark)
    label(image, 165, 51, "YUNXI CLUB", 37, 208, GOLD, italic=True)
    slash(image, 357, 38, 9, 27, BRASS, 7)
    label(image, 392, 51, match["start"][:10].replace("-", "."), 31, 203, WHITE, italic=True)
    fit_lines(image, 47, 162, match["name"], 77, 894, 61, italic=True, color=WHITE)
    slash(image, 49, 245, 190, 56, GOLD, 14)
    label(image, 144, 273, title, 31, 158, NIGHT, "center", italic=True)
    fit_lines(image, 268, 272, detail, 32, 590, 30, color=GOLD)
    return image


def scoreboard(match, totals, winner, compact=False):
    w, h = (SINGLE_W, SINGLE_BOARD) if compact else (BOARD_W, BOARD_H)
    bar = gradient(w, h, ["#222c42", "#191f30", "#151624", "#211b2a", "#39232f"])
    mid = w // 2
    draw = ImageDraw.Draw(bar, "RGBA")
    draw.line((0, h - 2, w, h - 2), BRASS, width=2)
    draw.line((0, 0, w, 0), "#e8bb8838", width=2)
    for i, (side, color) in enumerate(zip(match["sides"], TEAM)):
        direction = 1 if not i else -1
        if compact:
            x = mid - direction * 250
            label(bar, x, 49 if winner == i else 62, side, 32, 194, WHITE, "center", italic=True)
            if winner == i:
                label(bar, x, 88, "WIN", 27, 68, GOLD, "center", italic=True)
            label(bar, mid - direction * 78, 62, totals[i], 66, 94, GOLD, "center", italic=True)
            continue
        for j in range(3):
            x = 16 + j * 20 if not i else w - 82 + j * 20
            slash(bar, x, 51, 30, 56, color, 18)
        name_x = mid - direction * 454
        label(bar, name_x, 79, side, 52, 386, WHITE, "center", italic=True)
        if winner == i:
            x = mid - direction * 712
            slash(bar, x - 51, 58, 102, 42, GOLD, 11)
            label(bar, x, 79, "WIN", 34, 78, NIGHT, "center", italic=True)
        label(bar, mid - direction * 153, 79, totals[i], 109, 172, GOLD, "center", italic=True)
    if compact:
        label(bar, mid, 63, "VS", 31, 50, WHITE, "center", italic=True)
    else:
        label(bar, mid, 80, "VS", 58, 88, WHITE, "center", italic=True)
        draw.line((mid - 46, 101, mid + 46, 58), "#f9d9a5c9", 3)
    return bar


def card_scale(width):
    return min(width / CARD_W, 1.9)


def card_label(card, x, y, text, size, width, color=WHITE, align="center", *, italic=False):
    # Draw at the final pixel density even for one- and two-round vertical reports.
    scale = card_scale(card.width)
    label(card, round(x * card.width / CARD_W), round(y * scale), text, round(size * scale),
          round(width * card.width / CARD_W), color, align, italic=italic)


def track_card(game, number, height, stars_y, width):
    ratio = card_scale(width)
    card = gradient(width, round(height * ratio), ["#141828", "#171927", "#201b2b", "#472332"], True)
    # Crop only the top of the card, independently of the number of result lines.
    art_height = round((stars_y + 30) * ratio)
    scene = track_image(game["image"], (width, art_height))
    alpha = Image.new("L", (1, 9))
    alpha.putdata([22, 90, 190, 227, 245, 225, 153, 49, 0])
    card.paste(scene, (0, 0), alpha.resize(scene.size, Image.Resampling.BILINEAR))
    draw = ImageDraw.Draw(card, "RGBA")
    for side in (-1, 1):
        start = width // 2
        y = round(33 * ratio)
        draw.line((start + side * round(50 * ratio), y, start + side * round(118 * ratio), y),
                  "#ffdaa88c", max(1, round(ratio)))
    y = round((stars_y + 89) * ratio)
    draw.line((round(24 * ratio), y, width - round(24 * ratio), y), "#fbdbaa66", max(1, round(ratio)))
    draw.line((0, card.height - 2, width, card.height - 2), "#bb8265", round(3 * ratio))
    card_label(card, 150, 32, f"R {number:02}", 36, 94, GOLD, italic=True)
    card_label(card, 150, stars_y, "★" * game["stars"], 24, 242, GOLD)
    card_label(card, 150, stars_y + 46, game["name"], 38, 274, italic=True)
    return card


def round_card(game, number, sides, width=CARD_W):
    card = track_card(game, number, CARD_H, 286, width)
    if "round_winner" in game:
        side = game["round_winner"]
        card_label(card, 150, 430, f"{sides[side]} 胜", 46, 272, GOLD, italic=True)
    else:
        for side, color in enumerate(TEAM):
            card_label(card, 76 + side * 148, 430, game["scores"][side], 70, 116, color, italic=True)
        for y in (414, 435):
            ratio = card_scale(width)
            slash(card, width // 2 - round(6 * ratio), round(y * ratio), round(12 * ratio),
                  round(9 * ratio), GOLD, round(3 * ratio))
    return card


def hp_card(game, number, stage, height, width):
    card = track_card(game, number, height, 286, width)
    losses = game["losses"]
    if not losses:
        card_label(card, 150, 430, "—", 34, 270, SOFT)
    for row, (index, loss) in enumerate(losses):
        color = TEAM[0 if index < len(stage["lineup"][0]) else 1]
        y = 430 if len(losses) == 1 else 407 + row * 45
        space = 55 if loss < 10 else 94
        card_label(card, 16, y, stage["drivers"][index], 31, 258 - space, color, "left")
        card_label(card, 284, y, f"-{loss}", 39, space, color, "right", italic=True)
    return card


def individual_card(game, number, drivers, height, width):
    card = track_card(game, number, height, 238, width)
    # Older games only stored points. Preserve the roster order without inventing ranks.
    for i, driver in enumerate(game["places"] or range(len(game["scores"]))):
        y = 364 + i * 48
        color = MEDALS[i] if game["places"] and i < 3 else SOFT
        if game["places"]:
            card_label(card, 31, y, f"{i + 1:02}", 29, 41, color, italic=True)
        points = game["scores"][driver]
        delta = f"{points:+d}" if points else "0"
        space = 94 if len(delta) > 3 else 67
        card_label(card, 60, y, drivers[driver], 29, 216 - space, WHITE, "left")
        card_label(card, 284, y, delta, 36, space, TEAM[1] if points < 0 else color, "right", italic=True)
    return card


def row_sizes(count):
    """Keep short sets on one line and balance long sets without losing the order."""
    rows = 1 if count <= 9 else max(2, ceil(count / 10))
    size, extra = divmod(count, rows)
    return [size + 1] * extra + [size] * (rows - extra)


def grid_layout(stage, individual):
    games = stage["games"]
    sizes = row_sizes(len(games))
    cols = sizes[0]
    width = SINGLE_W if cols == 1 else max(CARD_W, min(600, (BOARD_W + GAP) // cols - GAP))
    height = CARD_H
    if individual:
        most = max(len(game["places"] or game["scores"]) for game in games)
        height = 358 + 48 * max(3, most)
    elif stage["initial_hp"]:
        most = max(len(game["losses"]) for game in games)
        height += 45 * max(0, most - 2)
    size = cols * (width + GAP) - GAP, len(sizes) * (round(height * card_scale(width)) + GAP) - GAP
    return sizes, width, height, size


def stage_grid(stage, drivers=None, *, sides=None):
    sizes, width, height, size = grid_layout(stage, bool(drivers))
    grid = Image.new("RGB", size, NIGHT)
    i = 0
    y = 0
    for count in sizes:
        x = (sizes[0] - count) * (width + GAP) // 2
        for _ in range(count):
            game = stage["games"][i]
            if drivers:
                card = individual_card(game, i + 1, drivers, height, width)
            elif stage["initial_hp"]:
                card = hp_card(game, i + 1, stage, height, width)
            else:
                card = round_card(game, i + 1, sides, width)
            grid.paste(card, (x, y))
            x += width + GAP
            i += 1
        y += card.height + GAP
    return grid


def stage_name(stage, number):
    default = f"第 {number} 大局"
    return stage["mode"] if stage["mode"] != default else stage["category"]


def overview(match, stages):
    body = Image.new("RGB", (BOARD_W, len(stages) * (ROW_H + GAP) - GAP), NIGHT)
    for i, stage in enumerate(stages):
        row = gradient(BOARD_W, ROW_H, ["#1d2336", "#242739", PANEL, "#372331"])
        tracks = stage["games"][:3]
        step = 450 // max(len(tracks), 1)
        for j, game in enumerate(tracks):
            thumb = track_image(game["image"], (step + 47, ROW_H))
            mask = Image.new("L", thumb.size)
            ImageDraw.Draw(mask).polygon([(46, 0), (step + 42, 0), (step, ROW_H), (4, ROW_H)], 236)
            row.paste(thumb, (j * step - 42, 0), mask)
        slash(row, -20, 0, 163, 54, NIGHT, 16)
        slash(row, 130, 0, 21, 54, GOLD, 16)
        label(row, 18, 26, f"SET {i + 1:02}", 34, 107, GOLD, italic=True)
        label(row, 492, 67, stage_name(stage, i + 1), 45, 351, italic=True)
        mode = "滴血 · 累计伤害" if stage["initial_hp"] else "积分制"
        if stage["win_mode"]:
            mode = "胜局制"
        label(row, 492, 132, f"{len(stage['games'])} 小局   /   {mode}", 29, 355, SOFT)
        for side, color in enumerate(TEAM):
            label(row, 954 + side * 230, 95, stage["totals"][side], 80, 164, color, "center", italic=True)
        label(row, 1069, 95, ":", 50, 45, SOFT, "center")
        winner = stage["winner"]
        slash(row, 1274, 32, 26, 126, BRASS, 24)
        label(row, 1505, 55, "WIN", 38, 120, GOLD, "center", italic=True)
        label(row, 1505, 119, match["sides"][winner], 39, 370, WHITE, "center", italic=True)
        body.paste(row, (0, i * (ROW_H + GAP)))
    return body


def standings(match, points):
    order = match["ranking"]
    rows = ceil(len(order) / 6)
    cols = ceil(len(order) / rows)
    slot = (BOARD_W + GAP) // cols
    board = Image.new("RGB", (BOARD_W, rows * (RANK_H + GAP) - GAP), NIGHT)
    for i, driver in enumerate(order):
        row, col = divmod(i, cols)
        color = MEDALS[i] if i < 3 else SOFT
        shade = ("#5d4133", "#384052", "#47313a")[i] if i < 3 else "#252635"
        pane = gradient(slot - GAP, RANK_H, [shade, PANEL], True)
        ImageDraw.Draw(pane).rectangle((0, 0, pane.width, 4), color if i < 3 else "#505062")
        center = pane.width // 2
        for offset in (-1, 1):
            for n in range(3):
                slash(pane, center + offset * (49 + n * 12) - 7, 31, 14, 24, color, 8)
        label(pane, center, 43, f"{i + 1:02}", 47, 80, color, "center", italic=True)
        label(pane, center, 100, match["players"][driver], 36, pane.width - 26, WHITE, "center")
        label(pane, center, 157, f"{points[driver]} 分", 43, pane.width - 26, color, "center", italic=True)
        count = min(cols, len(order) - row * cols)
        board.paste(pane, ((BOARD_W - count * slot + GAP) // 2 + col * slot, row * (RANK_H + GAP)))
    return board


def poster_size(m, stages, stage):
    """Reserve the exact preview space before the PNG is requested or regenerated."""
    if not stage and m["kind"] == "duel":
        return HEAD_W, HEAD_H + BOARD_H + len(stages) * (ROW_H + GAP) + FOOT_H
    individual = m["kind"] == "ffa"
    _, _, _, (width, height) = grid_layout(stage or stages[0], individual)
    board = ceil(len(m["ranking"]) / 6) * (RANK_H + GAP) - GAP if individual else BOARD_H
    total = width + 2 * GUTTER
    top = SINGLE_HEAD if width == SINGLE_W else round(HEAD_H * total / HEAD_W)
    bar = SINGLE_BOARD if width == SINGLE_W and not individual else round(board * width / BOARD_W)
    return total, top + bar + GAP + height + FOOT_H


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
        bar = scoreboard(m, stage["totals"], stage["winner"], compact=body.width == SINGLE_W)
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
    size = poster_size(m, stages, stage)
    width = size[0]
    render_header = single_header if body.width == SINGLE_W else header
    top = render_header(m, title, detail, scene)
    if top.width != width:
        top = top.resize((width, round(HEAD_H * width / HEAD_W)), Image.Resampling.LANCZOS)
    if bar.width != body.width:
        bar = bar.resize(
            (body.width, round(bar.height * body.width / BOARD_W)), Image.Resampling.LANCZOS
        )
    img = Image.new("RGB", size, NIGHT)
    img.paste(top)
    img.paste(bar, (GUTTER, top.height))
    img.paste(body, (GUTTER, top.height + bar.height + GAP))
    body.close()
    y = img.height - FOOT_H // 2
    for i in range(3):
        slash(img, GUTTER + i * 15, y - 12, 17, 24, GOLD, 8)
    label(img, GUTTER + 60, y, "云曦车队", 24, 128, GOLD)
    ImageDraw.Draw(img).line((GUTTER + 180, y, width - GUTTER - 122, y), "#655049", 2)
    finish_line(img, width - GUTTER - 90, y - 14, 9, GOLD)
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=3)
    return out.getvalue()
