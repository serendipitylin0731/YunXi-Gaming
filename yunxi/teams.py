import re

from flask import abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .core import (
    ADMIN_ROLES,
    ROLES,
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
from .records import RESULTS, best_times


def validate_account(uid, nick, password):
    if not re.fullmatch(r"[0-9]{1,20}", uid):
        raise Invalid("UID 需为 1 至 20 位数字。")
    if not 1 <= len(nick.strip()) <= 30 or not 8 <= len(password) <= 128:
        raise Invalid("昵称限 1 至 30 个字符，密码限 8 至 128 个字符。")


def controls(team, adding=False):
    user = g.user
    if (
        team not in (1, 2)
        or not user
        or not user["city"]
        or user["status"] != "approved"
    ):
        return False
    return (
        admin()
        or (user["role"] in ("captain", "examiner") and user["team"] == team)
        or (adding and user["role"] == "examiner" and user["team"] == 1 and team == 2)
    )


def can_add(target, team):
    if (
        not controls(team, adding=True)
        or target["status"] != "approved"
        or target["team"] == team
    ):
        return False
    if admin():
        return target["admin_role"] != "system" or g.user["admin_role"] == "system"
    if target["admin_role"] or target["role"] != "member":
        return False
    return target["team"] == 0 or (
        g.user["role"] == "captain" and team == 1 and target["team"] == 2
    )


def can_remove(target):
    if not controls(target["team"]):
        return False
    if admin():
        return target["admin_role"] != "system" or g.user["admin_role"] == "system"
    return not target["admin_role"] and (
        target["role"] == "member"
        or (g.user["role"] == "captain" and target["role"] == "examiner")
    )


def manage_member(action, me):
    target = get("users", num(request.form.get("user"), "成员"))
    if target["status"] != "approved":
        abort(403)
    uid = target["id"]
    role = request.form.get("role")
    if action == "reset_password":
        if me["admin_role"] != "system":
            abort(403)
        password = request.form.get("new_password", "")
        if not 8 <= len(password) <= 128 or not password.strip():
            raise Invalid("新密码须为 8 至 128 个字符，不能全为空格。")
        if password != request.form.get("confirm_password"):
            raise Invalid("两次输入的密码不一致。")
        if check_password_hash(target["password"], password):
            raise Invalid("新密码不能与原密码相同。")
        run(
            "UPDATE users SET password=?,session_version=session_version+1 WHERE id=?",
            (generate_password_hash(password), uid),
        )
        if uid == me["id"]:
            session.clear()
    elif action == "set_admin":
        require_admin()
        if me["admin_role"] != "system":
            abort(403)
        level = request.form.get("admin_role")
        if level not in ADMIN_ROLES:
            abort(400)
        if (
            target["admin_role"] == "system"
            and level != "system"
            and not one(
                "SELECT 1 FROM users WHERE admin_role='system' AND status='approved' AND id<>?",
                (uid,),
            )
        ):
            raise Invalid("需保留一名系统管理员。")
        run("UPDATE users SET admin_role=? WHERE id=?", (level, uid))
    elif action == "assign":
        require_admin()
        if me["admin_role"] != "system" and target["admin_role"]:
            abort(403)
        dest = num(request.form.get("team"), "队伍", 0, 2)
        if role not in ROLES or (role != "member" and not dest):
            raise Invalid("队长和考官须归属一队或二队。")
        run("UPDATE users SET team=?, role=? WHERE id=?", (dest, role, uid))
    elif action == "set_examiner":
        if not (
            me["role"] == "captain"
            and me["team"] in (1, 2)
            and target["team"] == me["team"]
            and not target["admin_role"]
            and target["role"] in ("examiner", "member")
        ):
            abort(403)
        if role not in ("examiner", "member"):
            abort(400)
        run("UPDATE users SET role=? WHERE id=?", (role, uid))
    elif action in ("add", "remove"):
        dest = num(request.form.get("team"), "队伍", 1, 2) if action == "add" else 0
        if not (can_add(target, dest) if dest else can_remove(target)):
            abort(403)
        run("UPDATE users SET team=?, role='member' WHERE id=?", (dest, uid))
    else:
        abort(400)


def review_account(action):
    require_admin()
    target = get("users", num(request.form.get("user"), "用户"))
    if target["status"] != "pending":
        raise Invalid("该账号已审核。")
    run(
        "UPDATE users SET status=? WHERE id=?",
        ("approved" if action == "approve_user" else "rejected", target["id"]),
    )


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
            session["session_version"] = user["session_version"]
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
        best = best_times(g.user["id"])
        city_map = one("SELECT id FROM maps WHERE name='11城'")["id"]
        if request.method == "POST":
            if g.user["status"] != "approved":
                abort(403)
            a, b = [num(request.form.get(k), "王图") for k in ("ace1", "ace2")]
            if a == b or any(get("maps", i)["name"] == "11城" for i in (a, b)):
                raise Invalid("请选择 11 城以外两张不同的王图。")
            for name, track in (("city", city_map), ("t1", a), ("t2", b)):
                if track not in best:
                    best[track] = timing(name)[0]
                    run(
                        "INSERT INTO personal_times(user_id,map,time) VALUES(?,?,?)",
                        (g.user["id"], track, best[track]),
                    )
            run(
                "UPDATE users SET city=?,ace1=?,t1=?,ace2=?,t2=? WHERE id=?",
                (best[city_map], a, best[a], b, best[b], g.user["id"]),
            )
            flash("个人成绩已保存。")
            return redirect(url_for("team"))
        return render_template(
            "account.html",
            best=best,
            city_map=city_map,
            maps=[m for m in ordered_maps() if m["name"] != "11城"],
        )

    @app.get("/reviews")
    def review_index():
        require_admin()
        return redirect(url_for("reviews", section="registration"))

    @app.route("/reviews/<section>", methods=["GET", "POST"])
    def reviews(section):
        if section not in ("registration", "matches"):
            abort(404)
        require_admin()
        if request.method == "POST":
            action = request.form.get("action")
            if section == "registration" and action in ("approve_user", "reject_user"):
                review_account(action)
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
        return render_template("reviews.html", section=section, items=items)

    @app.route("/team", methods=["GET", "POST"])
    def team():
        if request.method == "POST":
            me = member()
            action = request.form.get("action")
            if action in ("approve_user", "reject_user"):
                review_account(action)
            else:
                manage_member(action, me)
            if action == "reset_password":
                if "user" not in session:
                    flash("密码已重置，请使用新密码重新登录。")
                    return redirect(url_for("login"), code=303)
                flash("密码已重置，该成员需重新登录。")
            else:
                flash("车队记录已更新。")
            return redirect(url_for("team"))
        people = rows(
            """SELECT u.*,a.name a1,b.name a2 FROM users u LEFT JOIN maps a ON a.id=u.ace1 LEFT JOIN maps b ON b.id=u.ace2 WHERE u.status='approved' ORDER BY u.team,u.nick"""
        )
        best = {
            (r["uid"], r["map"]): r["time"]
            for r in rows(
                f"SELECT uid,map,min(time) time FROM ({RESULTS}) WHERE uid IS NOT NULL GROUP BY uid,map"
            )
        }
        city_map = one("SELECT id FROM maps WHERE name='11城'")["id"]
        people = [
            dict(
                p,
                city=best.get((p["id"], city_map)),
                t1=best.get((p["id"], p["ace1"])),
                t2=best.get((p["id"], p["ace2"])),
            )
            for p in people
        ]
        groups = {
            1: [p for p in people if p["team"] == 1],
            2: [p for p in people if p["team"] == 2],
            3: [p for p in people if p["admin_role"]],
            0: [p for p in people if not p["team"] and not p["admin_role"]],
        }
        return render_template(
            "team.html",
            groups=groups,
            people=people,
            controls=controls,
            can_add=can_add,
            can_remove=can_remove,
        )
