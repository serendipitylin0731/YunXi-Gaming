import os
from contextlib import closing
from pathlib import Path
from random import choice

import click
from flask import (
    Flask,
    Response,
    abort,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import generate_password_hash

from . import core as c
from . import racing, records, teams, tracks, weeks
from .posters import CAR_CATALOG, REPORT_CARS

_MAIN_NAV = {
    "home": ("home", "首页"),
    "weeks_page": ("flag", "车队作业"),
    "matches_page": ("trophy", "赛事中心"),
    "maps_page": ("map", "赛道图鉴"),
    "team": ("people", "车队成员"),
    "announcements": ("news", "公告栏"),
}

# The sidebar and Back links share this hierarchy regardless of visit history.
# Section landing pages have no parent.
_PAGE_PARENTS = {
    "login": "home",
    "register": "home",
    "login_city": "login",
    "new_week": "weeks_page",
    "manage_week_notice": "weeks_page",
    "week_page": "weeks_page",
    "edit_week": "week_page",
    "submit_for_member": "week_page",
    "new_match": "matches_page",
    "match_page": "matches_page",
    "match_posters": "match_page",
    "race_poster": "match_page",
    "map_records": "maps_page",
    "driver_page": "team",
    "external_drivers": "team",
    "review_index": "team",
    "reviews": "team",
    "edit_announcement": "announcements",
    "preview_announcement": "announcements",
    "assessment": "announcements",
    "edit_assessment": "assessment",
}


def _page_navigation():
    page = request.endpoint
    section = page
    while section in _PAGE_PARENTS:
        section = _PAGE_PARENTS[section]
    if g.get("page_error"):
        # The requested record may be gone, or the viewer may lack access.
        if not g.user or (section not in _MAIN_NAV and section != "account"):
            section = "home"
        return section, url_for(section)
    parent = _PAGE_PARENTS.get(page)
    if not parent:
        return section, None
    if parent in ("week_page", "match_page"):
        return section, url_for(parent, key=request.view_args["key"])
    if page == "manage_week_notice":
        return section, url_for(parent, _anchor="week-notice")
    return section, url_for(parent)


def _next_asset(pool, previous):
    return choice([item for item in pool if item != previous] or pool)


def _next_car(previous, history):
    """Draw each skin once per browser cycle, preferring a different model."""
    # One bit per catalog entry keeps the cookie small even with hundreds of skins.
    try:
        seen = int(history or "0", 16)
    except ValueError:
        seen = 0
    if previous in REPORT_CARS:  # Older cookies only contained the last car and track.
        seen |= 1 << REPORT_CARS.index(previous)
    if not 0 <= seen < (1 << len(REPORT_CARS)) - 1:
        seen = 0
    available = [i for i in range(len(REPORT_CARS)) if not seen & (1 << i)]
    model = previous.partition("_")[0]
    different = [i for i in available if REPORT_CARS[i].partition("_")[0] != model]
    index = choice(different or available)
    return REPORT_CARS[index], format(seen | (1 << index), "x")


def create_app(data_dir=None):
    app = Flask(
        __name__,
        template_folder=str(c.ROOT / "templates"),
        static_folder=str(c.ROOT / "static"),
    )
    storage = Path(
        data_dir or os.environ.get("YUNXI_DATA_DIR", c.ROOT / "instance")
    ).resolve()
    storage.mkdir(parents=True, exist_ok=True)
    database = storage / "yunxi.sqlite3"
    app.config.update(
        SECRET_KEY=c.secret(storage / "session.key"),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("YUNXI_HTTPS") == "1",
    )
    c.setup(database)
    # Public banners only use the bundled track artwork, never member uploads.
    hero_tracks = tuple(
        path.name
        for path in (c.ROOT / "static/tracks").glob("*.webp")
        if path.stem.isdecimal() and path.is_file()
    )

    @app.before_request
    def load():
        g.user = None
        endpoint = request.endpoint
        if endpoint == "static":
            return
        requires_login = endpoint not in (
            None,
            "home",
            "login",
            "login_city",
            "register",
            "media",
        )
        login_status = 303 if request.method == "POST" else 302
        user_id = session.get("user")
        if requires_login and user_id is None:
            return redirect(url_for("login"), code=login_status)
        if request.method == "POST":
            if not session.get("csrf") or not c.secrets.compare_digest(
                request.form.get("_csrf", "").encode(), session["csrf"].encode()
            ):
                abort(400, "表单已过期，请刷新页面。")
        g.db = c.connect(database)
        if endpoint in ("home", "weeks_page", "week_page", "edit_week"):
            weeks.settle_votes()
        g.db.execute("BEGIN IMMEDIATE" if request.method == "POST" else "BEGIN")
        g.user = c.one(
            "SELECT * FROM users WHERE id=? AND status!='deleted'", (user_id,)
        )
        if user_id is not None and (
            not g.user
            or g.user["status"] != "approved"
            or not g.user["avatar"]
            or not c.valid_time(g.user["city"])
            or session.get("session_version", 0) != g.user["session_version"]
        ):
            session.clear()
            g.user = None
        if requires_login and not g.user:
            return redirect(url_for("login"), code=login_status)

        # One connection per request. Authentication always uses the full table.
        directory = "CREATE TEMP VIEW visible_users AS SELECT * FROM users"
        if not (c.admin() and g.user["admin_role"] == "system"):
            directory += " WHERE system_only=0"
        if not c.admin():
            # A driver can still access their own profile before joining a team.
            viewer = int(g.user["id"]) if g.user else -1
            directory += (
                " AND status NOT IN ('pending','rejected')"
                f" AND (team!=0 OR admin_role!='' OR status='deleted' OR id={viewer})"
            )
        g.db.execute(directory)

    @app.after_request
    def finish(response):
        if hasattr(g, "db") and g.db.in_transaction:
            if response.status_code < 400:
                g.db.commit()
            else:
                g.db.rollback()
        # Rotating artwork must never reissue or extend a login session.
        if g.get("scene_cookie") and response.status_code == 200:
            response.set_cookie(
                "yunxi.scene", g.scene_cookie,
                secure=app.config["SESSION_COOKIE_SECURE"], httponly=True, samesite="Lax",
            )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if response.mimetype == "text/html" or request.endpoint in (
            "media",
            "race_poster",
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.teardown_request
    def close(error):
        if hasattr(g, "db"):
            g.db.close()

    @app.errorhandler(c.Invalid)
    def invalid(error):
        g.db.rollback()
        flash(str(error), "error")
        if request.endpoint in ("new_week", "new_match") and "GET" not in request.url_rule.methods:
            return redirect(url_for(request.endpoint), code=303)
        return redirect(request.full_path if request.query_string else request.path, code=303)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(405)
    @app.errorhandler(413)
    def error_page(error):
        g.page_error = True
        messages = {
            400: "请求无效，请刷新后再试。",
            403: "当前账号没有此操作权限。",
            404: "找不到这个页面或记录。",
            405: "请从对应页面提交操作。",
            413: "单次上传最大为 10 MB。",
        }
        desc = (
            error.description
            if error.description and any(ord(ch) > 127 for ch in error.description)
            else messages[error.code]
        )
        response = error.get_response()
        response.set_data(render_template("error.html", code=error.code, message=desc))
        return response

    @app.context_processor
    def shared():
        section, back_to = _page_navigation()
        notes = {}
        if c.admin() and g.user["admin_role"] == "system":
            notes = dict(c.rows("SELECT target,note FROM member_notes WHERE owner=?", (g.user["id"],)))

        def display_name(uid, nick):
            return f"{notes[uid]}({nick})" if uid in notes else nick

        return dict(
            main_nav=_MAIN_NAV,
            section_endpoint=section,
            back_to=back_to,
            display_name=display_name,
            csrf=c.csrf,
            is_admin=c.admin(),
            teams=c.TEAMS,
            team_ids=c.TEAM_IDS,
            admin_group=c.ADMIN_GROUP,
            roles=c.ROLES,
            admin_roles=c.ADMIN_ROLES,
            states=c.STATES,
            tags=c.TAGS,
            time_example=c.TIME_EXAMPLE,
            effective=c.effective,
            today=c.datetime.now(c.TZ).strftime("%Y.%m.%d"),
        )

    @app.template_global()
    def decorative_track():
        # Avoid duplicate scenery within a page. Actual race and assignment maps stay fixed.
        if not g.get("unused_tracks"):
            g.unused_tracks = list(hero_tracks)
        track = choice(g.unused_tracks)
        g.unused_tracks.remove(track)
        return url_for("static", filename=f"tracks/{track}")

    @app.template_global()
    def banner_scene(*, car_only=False):
        last_car, _, scene = request.cookies.get("yunxi.scene", "").partition(":")
        last_track, _, history = scene.partition(":")
        car, history = _next_car(last_car, history)
        track = last_track if last_track in hero_tracks else ""
        if not car_only:
            track = _next_asset(hero_tracks, track)
            g.unused_tracks = [name for name in hero_tracks if name != track]
        g.scene_cookie = f"{car}:{track}:{history}"
        return {
            "car": url_for("static", filename=f"report-cars/{car}.webp", v=2),
            "details": CAR_CATALOG.get(car),
            "track": url_for("static", filename=f"tracks/{track}") if not car_only else None,
        }

    @app.get("/announcements/assessment")
    def assessment():
        return render_template("assessment.html", item=tracks.assessment_notice())

    @app.get("/")
    def home():
        if not g.user:
            return assessment()
        now = c.now()
        g.week_team = weeks.default_team()
        week = (
            c.one(
                """SELECT w.*, m.name, m.image, m.stars
               FROM weeks w LEFT JOIN maps m ON m.id=w.map
               WHERE (w.team=? OR w.unified=1) AND w.state IN ('open','vote') AND w.deadline>?
               ORDER BY (w.state='open') DESC,w.id DESC LIMIT 1""",
                (g.week_team, now),
            )
            if g.week_team
            else None
        )
        leaders = c.leaderboard(week["id"], g.week_team) if week and week["state"] == "open" else []
        return render_template(
            "home.html",
            week=week,
            leaders=leaders[:15],
            leader_count=len(leaders),
            news=c.rows("SELECT * FROM news ORDER BY id DESC LIMIT 1"),
            nmember=c.one(
                "SELECT count(*) n FROM visible_users WHERE status='approved'"
            )["n"],
            nmap=c.one("SELECT count(*) n FROM maps")["n"],
            races=c.rows(
                """SELECT * FROM matches WHERE state IN ('live','finished')
                   ORDER BY abs(julianday(start)-julianday(?)),id DESC LIMIT 3""",
                (now,),
            ),
        )

    @app.get("/media/<int:key>")
    def media(key):
        if not g.user and not c.one("SELECT 1 FROM assessment_notice WHERE photo=?", (key,)):
            return redirect(url_for("login"))
        if g.user and c.one(
            """SELECT 1 FROM users u LEFT JOIN entries e ON e.user=u.id
               WHERE u.id!=? AND (u.avatar=? OR e.photo=?)
               AND u.id NOT IN (SELECT id FROM visible_users)""",
            (g.user["id"], key, key),
        ):
            abort(404)
        if (
            g.user
            and not c.admin()
            and c.one(
                """SELECT 1 FROM entries e WHERE e.photo=?1 AND e.team!=?2
                   UNION ALL SELECT 1 FROM week_notices WHERE photo=?1 AND ?2=0""",
                (key, weeks.default_team()),
            )
        ):
            abort(404)
        img = c.get("media", key)
        return Response(img["content"], mimetype="image/webp")

    @app.cli.command("create-admin")
    @click.option("--uid", prompt="游戏 UID")
    @click.option("--nick", prompt="昵称")
    @click.password_option(prompt="设置密码")
    def create_admin(uid, nick, password):
        """Create a system administrator from the server console."""
        try:
            teams.validate_account(uid, nick, password)
        except c.Invalid as err:
            raise click.ClickException(str(err)) from None
        with closing(c.connect(database)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT id FROM users WHERE uid=?", (uid,)).fetchone():
                raise click.ClickException("该 UID 已存在。")
            db.execute(
                "INSERT INTO users(uid,nick,password,admin_role,status) VALUES(?,?,?,'system','approved')",
                (uid, nick, generate_password_hash(password)),
            )
        click.echo("系统管理员已创建。首次登录时须选择头像并补录 11 城成绩。")

    for module in (teams, weeks, racing, tracks, records):
        module.routes(app)
    return app
