import re

from flask import abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .core import (
    ROLES,
    TEAMS,
    Invalid,
    admin,
    field,
    get,
    member,
    num,
    one,
    ordered_maps,
    require_admin,
    rows,
    run,
    timing,
)
from .racing import review_match


def validate_account(uid, nick, password):
    if not re.fullmatch(r"[0-9]{1,20}", uid):
        raise Invalid("UID 需为 1 至 20 位数字。")
    if not 1 <= len(nick.strip()) <= 30 or not 8 <= len(password) <= 128:
        raise Invalid("昵称限 1 至 30 个字符，密码限 8 至 128 个字符。")


def controls(team, review=False, invite=False):
    if admin():
        return True
    if team not in (1, 2):
        return False
    user = g.user
    if not user or not user["city"] or user["status"] != "approved":
        return False
    if user["role"] == "captain":
        return team == user["team"]
    if user["role"] == "examiner" and not invite:
        return team == user["team"] or (review and user["team"] == 1 and team == 2)
    return False


def move(uid, team):
    run(
        """UPDATE users SET team=?, role=CASE WHEN role IN ('captain','examiner') THEN 'member' ELSE role END WHERE id=?""",
        (team, uid),
    )
    run(
        "UPDATE requests SET state='cancelled' WHERE user=? AND state='pending'", (uid,)
    )


def review_account(action):
    require_admin()
    target = get("users", num(request.form.get("user"), "用户"))
    if target["status"] != "pending":
        raise Invalid("该账号已审核。")
    run(
        "UPDATE users SET status=? WHERE id=?",
        ("approved" if action == "approve_user" else "rejected", target["id"]),
    )


def review_team_request(action, actor):
    item = get("requests", num(request.form.get("item"), "申请"))
    if item["state"] != "pending":
        raise Invalid("该请求已经处理。")
    if item["kind"] == "apply" and not controls(item["team"], review=True):
        abort(403)
    if item["kind"] == "invite" and item["user"] != actor["id"]:
        abort(403)
    run(
        "UPDATE requests SET state=? WHERE id=?",
        ("approved" if action == "accept" else "rejected", item["id"]),
    )
    if action == "accept":
        move(item["user"], item["team"])


def routes(app):
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            uid, nick, password = (
                field("uid", "UID", 20),
                field("nick", "昵称", 30),
                request.form.get("password", ""),
            )
            validate_account(uid, nick, password)
            if one("SELECT id FROM users WHERE uid=?", (uid,)):
                raise Invalid("该 UID 已注册。")
            run(
                "INSERT INTO users(uid,nick,password) VALUES(?,?,?)",
                (uid, nick, generate_password_hash(password)),
            )
            flash("注册已提交，等待管理员审核。")
            return redirect(url_for("login"))
        return render_template("auth.html", signup=True)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = one(
                "SELECT * FROM users WHERE uid=?",
                (request.form.get("uid", "").strip(),),
            )
            if not user or not check_password_hash(
                user["password"], request.form.get("password", "")
            ):
                raise Invalid("UID 或密码错误。")
            session.clear()
            session["user"] = user["id"]
            return redirect(
                url_for(
                    "account"
                    if not user["city"] or user["status"] != "approved"
                    else "home"
                )
            )
        return render_template("auth.html", signup=False)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/")

    @app.route("/account", methods=["GET", "POST"])
    def account():
        if not g.user:
            return redirect(url_for("login"))
        if request.method == "POST":
            if g.user["status"] != "approved":
                abort(403)
            a, b = [num(request.form.get(k), "王图") for k in ("ace1", "ace2")]
            if a == b or any(get("maps", i)["name"] == "11城" for i in (a, b)):
                raise Invalid("请选择 11 城以外两张不同的王图。")
            city, t1, t2 = [timing(k)[0] for k in ("city", "t1", "t2")]
            run(
                "UPDATE users SET city=?,ace1=?,t1=?,ace2=?,t2=? WHERE id=?",
                (city, a, t1, b, t2, g.user["id"]),
            )
            flash("个人成绩已保存。")
            return redirect(url_for("team"))
        return render_template(
            "account.html",
            maps=[m for m in ordered_maps() if m["name"] != "11城"],
        )

    @app.get("/reviews")
    def review_index():
        member()
        return redirect(
            url_for("reviews", section="registration" if admin() else "team")
        )

    @app.route("/reviews/<section>", methods=["GET", "POST"])
    def reviews(section):
        me = member()
        if section not in ("registration", "team", "matches"):
            abort(404)
        if section != "team":
            require_admin()
        if request.method == "POST":
            action = request.form.get("action")
            if section == "registration" and action in ("approve_user", "reject_user"):
                review_account(action)
            elif section == "team" and action in ("accept", "reject"):
                review_team_request(action, me)
            elif section == "matches" and action in ("approve", "reject"):
                review_match(
                    get("matches", num(request.form.get("match"), "比赛")), action
                )
            else:
                abort(400)
            flash("审核结果已保存。")
            return redirect(url_for("reviews", section=section), code=303)

        if section == "registration":
            items = rows(
                "SELECT id,uid,nick FROM users WHERE status='pending' ORDER BY id"
            )
        elif section == "matches":
            items = rows(
                """SELECT m.id,m.name,m.start,m.kind,u.nick
                   FROM matches m JOIN users u ON u.id=m.owner
                   WHERE m.state='pending' ORDER BY m.start,m.id"""
            )
        else:
            pending = rows(
                """SELECT r.*,u.nick FROM requests r JOIN users u ON u.id=r.user
                   WHERE r.state='pending' ORDER BY r.id"""
            )
            items = [
                row
                for row in pending
                if row["user"] == me["id"]
                or (row["kind"] == "apply" and controls(row["team"], review=True))
            ]
        return render_template(
            "reviews.html", section=section, items=items, controls=controls
        )

    @app.route("/team", methods=["GET", "POST"])
    def team():
        if request.method == "POST":
            me = member()
            action = request.form.get("action")
            if action in ("approve_user", "reject_user"):
                review_account(action)
            elif action == "assign":
                require_admin()
                target = get("users", num(request.form.get("user"), "用户"))
                role = request.form.get("role")
                dest = num(request.form.get("team"), "队伍", 0, len(TEAMS) - 1)
                if (
                    target["status"] != "approved"
                    or role not in ROLES
                    or (role in ("captain", "examiner") and dest not in (1, 2))
                ):
                    raise Invalid(
                        "请选择有效职务，账号须已审核，队长和考官须归属一队或二队。"
                    )
                if me["role"] != "system" and (
                    role in ("system", "admin") or target["role"] in ("system", "admin")
                ):
                    abort(403)
                if (
                    target["role"] == "system"
                    and role != "system"
                    and one(
                        "SELECT count(*) n FROM users WHERE role='system' AND status='approved'"
                    )["n"]
                    <= 1
                ):
                    raise Invalid("需保留一名系统管理员。")
                if target["team"] != dest:
                    move(target["id"], dest)
                run("UPDATE users SET role=? WHERE id=?", (role, target["id"]))
            elif action in ("apply", "invite"):
                team_no = num(request.form.get("team"), "队伍", 1, len(TEAMS) - 1)
                target = (
                    get("users", num(request.form.get("user"), "成员"))
                    if action == "invite"
                    else me
                )
                if action == "invite" and not controls(team_no, invite=True):
                    abort(403)
                if (
                    target["team"] == team_no
                    or target["status"] != "approved"
                    or (
                        action == "invite"
                        and target["team"]
                        and (target["team"], team_no) != (2, 1)
                        and not admin()
                    )
                ):
                    raise Invalid("该成员当前无法加入此队。")
                if one(
                    "SELECT id FROM requests WHERE user=? AND team=? AND kind=? AND state='pending'",
                    (target["id"], team_no, action),
                ):
                    raise Invalid("该请求已经在待处理列表中。")
                run(
                    "INSERT INTO requests(user,team,kind) VALUES(?,?,?)",
                    (target["id"], team_no, action),
                )
            elif action in ("accept", "reject"):
                review_team_request(action, me)
            elif action == "set_examiner":
                target = get("users", num(request.form.get("user"), "成员"))
                if not (
                    me["role"] == "captain"
                    and me["team"] in (1, 2)
                    and target["team"] == me["team"]
                    and target["status"] == "approved"
                    and target["role"] in ("examiner", "member")
                ):
                    abort(403)
                role = request.form.get("role")
                if role not in ("examiner", "member"):
                    abort(400)
                run("UPDATE users SET role=? WHERE id=?", (role, target["id"]))
            elif action == "remove":
                target = get("users", num(request.form.get("user"), "成员"))
                if (
                    not target["team"]
                    or not controls(target["team"])
                    or (
                        not admin()
                        and target["role"] != "member"
                        and not (
                            me["role"] == "captain" and target["role"] == "examiner"
                        )
                    )
                    or (target["role"] == "system" and me["role"] != "system")
                ):
                    abort(403)
                move(target["id"], 0)
            else:
                abort(400)
            flash("车队记录已更新。")
            return redirect(url_for("team"))
        people = rows(
            """SELECT u.*,a.name a1,b.name a2 FROM users u LEFT JOIN maps a ON a.id=u.ace1 LEFT JOIN maps b ON b.id=u.ace2 WHERE u.status='approved' ORDER BY u.team,u.nick"""
        )
        return render_template("team.html", people=people, controls=controls)
