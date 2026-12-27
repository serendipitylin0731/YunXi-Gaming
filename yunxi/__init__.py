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
from .posters import REPORT_CARS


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
        return redirect(request.path, code=303)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error_page(error):
        messages = {
            400: "请求无效，请刷新后再试。",
            403: "当前账号没有此操作权限。",
            404: "找不到这个页面或记录。",
            413: "单次上传最大为 10 MB。",
        }
        desc = (
            error.description
            if error.description and any(ord(ch) > 127 for ch in error.description)
            else messages[error.code]
        )
        return render_template("error.html", code=error.code, message=desc), error.code

    @app.context_processor
    def shared():
        notes = {}
        if c.admin() and g.user["admin_role"] == "system":
            notes = dict(c.rows("SELECT target,note FROM member_notes WHERE owner=?", (g.user["id"],)))

        def display_name(uid, nick):
            return f"{notes[uid]}({nick})" if uid in notes else nick

        return dict(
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

    @app.get("/")
    def home():
        # Rotating artwork must never reissue or extend a login session.
        last_car, _, scene = request.cookies.get("yunxi.scene", "").partition(":")
        last_track, _, history = scene.partition(":")
        car, history = _next_car(last_car, history)
        track = _next_asset(hero_tracks, last_track)
        now = c.now()
        g.week_team = weeks.selected_team()
        week = (
            c.one(
                """SELECT w.*, m.name, m.image, m.stars
               FROM weeks w LEFT JOIN maps m ON m.id=w.map
               WHERE w.team=? AND w.state IN ('open','vote') AND w.deadline>?
               ORDER BY (w.state='open') DESC,w.id DESC LIMIT 1""",
                (g.week_team, now),
            )
            if g.user
            else None
        )
        leaders = c.leaderboard(week["id"]) if week and week["state"] == "open" else []
        page = render_template(
            "home.html",
            hero_car=car,
            hero_track=url_for("static", filename=f"tracks/{track}"),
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
            )
            if g.user
            else [],
        )

        response = app.make_response(page)
        response.set_cookie(
            "yunxi.scene", f"{car}:{track}:{history}",
            secure=app.config["SESSION_COOKIE_SECURE"], httponly=True, samesite="Lax",
        )
        return response

    @app.get("/media/<int:key>")
    def media(key):
        if not g.user:
            latest = c.one("SELECT photo FROM news ORDER BY id DESC LIMIT 1")
            if latest is None or latest["photo"] != key:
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
                """SELECT 1 FROM entries e JOIN weeks w ON w.id=e.week
                   WHERE e.photo=?1 AND w.team!=?2
                   UNION ALL SELECT 1 FROM week_notices WHERE photo=?1 AND team!=?2""",
                (key, weeks.selected_team()),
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
