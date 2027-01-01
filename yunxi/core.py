import io
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import abort, g, request, session
from PIL import Image, ImageOps, UnidentifiedImageError

ROOT = Path(__file__).resolve().parent.parent
TAGS = ("怀旧", "水图", "联赛", "巅峰赛", "道具")
ADMIN_ROLES = {
    "": "无",
    "system": "系统管理员",
    "admin": "管理员",
}
ROLES = {
    "captain": "队长",
    "examiner": "副队长",
    "member": "成员",
}
TEAMS = ("未分队", "一队·竞速组", "二队·娱乐组", "三队·休闲组", "管理员")
TEAM_IDS = (1, 2, 3)
ADMIN_GROUP = 4
STATES = {
    "draft": "待抽图",
    "vote": "匿名投票中",
    "open": "提交中",
    "closed": "已截止",
    "pending": "待审核",
    "live": "进行中",
    "finished": "已结束",
    "rejected": "已驳回",
    "approved": "已通过",
    "cancelled": "已取消",
}
TZ = ZoneInfo("Asia/Shanghai")
TIME_EXAMPLE = "2.11.52"


class Invalid(ValueError):
    pass


def now():
    return datetime.now(TZ).replace(tzinfo=None).isoformat(timespec="seconds")


def date_input(key):
    try:
        return datetime.strptime(request.form.get(key, ""), "%Y-%m-%dT%H:%M").isoformat(
            timespec="seconds"
        )
    except ValueError:
        raise Invalid("请填写有效的日期和时间。") from None


def field(key, label, limit=80, optional=False):
    value = request.form.get(key, "").strip()
    if (not value and not optional) or len(value) > limit:
        raise Invalid(f"请检查{label}，最多 {limit} 个字符。")
    return value


def num(value, label, low=1, high=2147483647):
    try:
        value = int(value)
        if low <= value <= high:
            return value
    except (ValueError, TypeError):
        pass
    raise Invalid(f"请检查{label}，需填写 {low} 至 {high} 的整数。")


def valid_time(value):
    return bool(
        value
        and value != "0.00.00"
        and re.fullmatch(r"[0-9]\.[0-5][0-9]\.[0-9]{2}", value)
    )


def timing(key):
    value = request.form.get(key, "").strip()
    if not valid_time(value):
        raise Invalid(f"成绩请按 分.秒.百分秒 填写，例如 {TIME_EXAMPLE}。")
    return value, centiseconds(value)


def centiseconds(value):
    minutes, seconds, cents = map(int, value.split("."))
    return (minutes * 60 + seconds) * 100 + cents


def format_time(ticks):
    minutes, remainder = divmod(ticks, 6000)
    seconds, cents = divmod(remainder, 100)
    return f"{minutes}.{seconds:02}.{cents:02}"


def connect(path):
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def expand_week_teams(db, schema):
    # Rebuild the parent table without changing IDs on SQLite versions before
    # DROP COLUMN. Keep references in draws, votes, submissions and prizes.
    sql = db.execute(
        "SELECT sql FROM sqlite_master WHERE name='weeks' AND type='table'"
    ).fetchone()[0]
    if "check(teamin(1,2))" not in "".join(sql.lower().split()):
        return
    start = schema.index("CREATE TABLE IF NOT EXISTS weeks(")
    create = schema[start : schema.index(";", start)]
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(create.replace("IF NOT EXISTS weeks(", "new_weeks("))
            columns = "id,title,deadline,state,map,vote_deadline,team"
            db.execute(f"INSERT INTO new_weeks({columns}) SELECT {columns} FROM weeks")
            db.execute("DROP TABLE weeks")
            db.execute("ALTER TABLE new_weeks RENAME TO weeks")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("车队作业迁移后存在无效引用")
    finally:
        db.execute("PRAGMA foreign_keys=ON")


def setup(path):
    from .records import migrate

    with closing(connect(path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        schema = (ROOT / "yunxi/schema.sql").read_text()
        db.executescript(schema)
        expand_week_teams(db, schema)
        db.execute("BEGIN IMMEDIATE")
        if not any(r["name"] == "kind" for r in db.execute("PRAGMA table_info(news)")):
            db.execute("""ALTER TABLE news ADD COLUMN kind TEXT NOT NULL
                          DEFAULT 'general' CHECK(kind IN ('general','assessment'))""")
        # Move the former single public notice exactly once in this transaction.
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='assessment_notice'").fetchone():
            db.execute("""INSERT INTO news(title,body,photo,created,kind)
                          SELECT title,body,photo,updated,'assessment' FROM assessment_notice""")
            db.execute("DROP TABLE assessment_notice")
        if not any(r["name"] == "prize_name" for r in db.execute("PRAGMA table_info(prizes)")):
            db.execute("ALTER TABLE prizes ADD COLUMN prize_name TEXT NOT NULL DEFAULT ''")
        entry_columns = {r["name"] for r in db.execute("PRAGMA table_info(entries)")}
        if "passcode" not in entry_columns:
            # Older entries required a photo. Preserve those images and their timestamps.
            db.execute("ALTER TABLE entries RENAME TO old_entries")
            start = schema.index("CREATE TABLE IF NOT EXISTS entries(")
            db.execute(schema[start : schema.index(";", start)])
            db.execute("""INSERT INTO entries(week,user,time,ticks,photo,updated)
                          SELECT week,user,time,ticks,photo,updated FROM old_entries""")
            db.execute("DROP TABLE old_entries")
        user_columns = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
        if "system_only" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN system_only INTEGER NOT NULL DEFAULT 0"
            )
        if "avatar" not in user_columns:
            db.execute("ALTER TABLE users ADD COLUMN avatar INTEGER REFERENCES media")
        if "session_version" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"
            )
        if "admin_role" not in user_columns:
            db.execute(
                "ALTER TABLE users ADD COLUMN admin_role TEXT NOT NULL DEFAULT ''"
            )
            db.execute("""UPDATE users SET admin_role=role, role='member'
                          WHERE role IN ('system','admin')""")
            db.execute("UPDATE users SET team=0 WHERE team=3")
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='requests'"
            ).fetchone():
                db.execute(
                    "UPDATE requests SET state='cancelled' WHERE state='pending'"
                )
        for table, column in (
            ("sets", "lineup"), ("games", "times"),
            ("sets", "initial_hp"), ("games", "damage"),
        ):
            if column not in {
                r["name"] for r in db.execute(f"PRAGMA table_info({table})")
            }:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
        if "win_mode" not in {
            r["name"] for r in db.execute("PRAGMA table_info(sets)")
        }:
            db.execute(
                "ALTER TABLE sets ADD COLUMN win_mode INTEGER NOT NULL DEFAULT 0 CHECK(win_mode IN (0,1))"
            )
        columns = {row["name"] for row in db.execute("PRAGMA table_info(maps)")}
        if "catalog_order" not in columns:
            db.execute("ALTER TABLE maps ADD COLUMN catalog_order INTEGER")
        if "release_date" not in columns:
            db.execute("ALTER TABLE maps ADD COLUMN release_date TEXT")
        week_columns = {row["name"] for row in db.execute("PRAGMA table_info(weeks)")}
        # Existing weeks keep their original proof options, including unpublished drafts.
        if "passcode_only" not in week_columns:
            db.execute(
                "ALTER TABLE weeks ADD COLUMN passcode_only INTEGER NOT NULL DEFAULT 0 CHECK(passcode_only IN (0,1))"
            )
        if "vote_deadline" not in week_columns:
            db.execute("ALTER TABLE weeks ADD COLUMN vote_deadline TEXT")
        if "team" not in week_columns:
            db.execute(
                "ALTER TABLE weeks ADD COLUMN team INTEGER NOT NULL DEFAULT 1 CHECK(team IN (1,2,3))"
            )
        if "unified" not in week_columns:
            db.execute(
                "ALTER TABLE weeks ADD COLUMN unified INTEGER NOT NULL DEFAULT 0 CHECK(unified IN (0,1))"
            )
        if "merged_into" not in week_columns:
            db.execute("ALTER TABLE weeks ADD COLUMN merged_into INTEGER REFERENCES weeks(id)")
        if "team" not in entry_columns:
            if "passcode" in entry_columns:  # Otherwise the table was rebuilt above.
                db.execute(
                    "ALTER TABLE entries ADD COLUMN team INTEGER NOT NULL DEFAULT 1 CHECK(team IN (1,2,3))"
                )
            # Historical standings belong to the original assignment, even after transfers.
            db.execute("UPDATE entries SET team=(SELECT team FROM weeks WHERE id=entries.week)")
        empty = db.execute("SELECT 1 FROM maps LIMIT 1").fetchone() is None
        if empty or not {"catalog_order", "release_date"} <= columns:
            catalog = json.loads((ROOT / "data/maps.json").read_text())
            if empty:
                db.executemany(
                    "INSERT INTO maps(name,stars,image,tag) VALUES(:name,:stars,:image,:tag)",
                    catalog,
                )
            # The official catalogue lists newest first. Use its order to resolve ties.
            db.executemany(
                "UPDATE maps SET catalog_order=?, release_date=coalesce(release_date,?) WHERE name=?",
                (
                    (position, track.get("release_date"), track["name"])
                    for position, track in enumerate(reversed(catalog), 1)
                ),
            )

        # Apply historical corrections once so later admin edits survive restarts.
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute("UPDATE maps SET stars=3 WHERE name='夜游潇湘' AND stars=4")
            db.execute("UPDATE maps SET stars=4 WHERE name='桃源剑阁' AND stars=3")
            db.execute("PRAGMA user_version=1")
        migrate(db)


def secret(path):
    override = os.environ.get("YUNXI_SECRET")
    if override:
        return override
    try:
        with path.open("rb") as stream:
            return stream.read()
    except FileNotFoundError:
        import tempfile

        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            handle.write(secrets.token_bytes(32))
            temp = Path(handle.name)
        try:
            os.link(temp, path)
        except FileExistsError:
            pass
        finally:
            temp.unlink()
        return path.read_bytes()


def run(sql, args=()):
    return g.db.execute(sql, args)


def one(sql, args=()):
    return run(sql, args).fetchone()


def rows(sql, args=()):
    return run(sql, args).fetchall()


def get(table, key):
    obj = one(f"SELECT * FROM {table} WHERE id=?", (key,))
    if obj is None:
        abort(404)
    return obj


def admin():
    return bool(
        g.user
        and g.user["status"] == "approved"
        and g.user["city"]
        and g.user["admin_role"] in ("system", "admin")
    )


def member():
    if not g.user or g.user["status"] != "approved" or not g.user["city"]:
        abort(403, "请先登录已审核账号并完成首次成绩登记。")
    return g.user


def require_admin():
    member()
    if not admin():
        abort(403)


def upload(key="photo", optional=False, *, avatar=False, portrait=False):
    file = request.files.get(key)
    if not file or not file.filename:
        if optional:
            return None
        raise Invalid("请上传一张图片。")
    if avatar:
        if file.stream.seek(0, io.SEEK_END) > 2 * 1024 * 1024:
            raise Invalid("头像文件不能超过 2 MB。")
        file.stream.seek(0)
    try:
        with Image.open(file) as image:
            if avatar:
                if image.format not in ("JPEG", "PNG", "WEBP") or getattr(
                    image, "is_animated", False
                ):
                    raise Invalid("头像仅支持静态 JPG、PNG 或 WebP 图片。")
                if max(image.size) > 4096:
                    raise Invalid("头像宽、高均不能超过 4096 像素。")
            elif (
                image.format not in ("JPEG", "PNG", "WEBP")
                or image.width * image.height > 24_000_000
            ):
                raise Invalid("图片须为 JPG、PNG 或 WebP，最多 2400 万像素。")
            if portrait and getattr(image, "is_animated", False):
                raise Invalid("考核海报仅支持静态图片。")
            image = ImageOps.exif_transpose(image).convert("RGB")
            if portrait and image.width >= image.height:
                raise Invalid("请上传竖版考核海报，图片高度应大于宽度。")
            if avatar:
                image = ImageOps.fit(image, (256, 256), method=Image.Resampling.LANCZOS)
            else:
                image.thumbnail((1920, 3840 if portrait else 1920))
            buf = io.BytesIO()
            image.save(buf, "WEBP", quality=92 if portrait else 88)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise Invalid("图片无法读取，请重新上传。") from None
    return run("INSERT INTO media(content) VALUES(?)", (buf.getvalue(),)).lastrowid


MAP_ORDER = "m.stars, m.release_date IS NULL, m.release_date, m.catalog_order IS NULL, m.catalog_order, m.name COLLATE NOCASE, m.id"
WEEKLY_MAP_FILTER = "instr(',' || m.tag || ',', ',道具,')=0"


def ordered_maps(*, weekly=False):
    where = f" WHERE {WEEKLY_MAP_FILTER}" if weekly else ""
    return rows(f"SELECT m.* FROM maps m{where} ORDER BY {MAP_ORDER}")


def eligible():
    return rows(
        f"""SELECT m.* FROM maps m
             WHERE {WEEKLY_MAP_FILTER} AND stars>=3
               AND instr(',' || m.tag || ',', ',怀旧,')=0
               AND instr(',' || m.tag || ',', ',水图,')=0
             ORDER BY {MAP_ORDER}"""
    )


def csrf():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def effective(week):
    if week["state"] == "open" and week["deadline"] <= now():
        return "closed"
    return week["state"]


def leaderboard(week, team):
    return rows(
        """SELECT e.*,u.nick,u.status,p.prize_name,p.round AS prize_round,p.lo,p.hi
           FROM entries e JOIN visible_users u ON u.id=e.user
           LEFT JOIN prizes p ON p.week=e.week AND p.user=e.user
           WHERE e.week=? AND e.team=? ORDER BY e.ticks,e.updated,e.user""",
        (week, team),
    )
