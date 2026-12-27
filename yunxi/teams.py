import re
import time

from flask import abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .core import (
    ADMIN_GROUP,
    ADMIN_ROLES,
    ROLES,
    TEAM_IDS,
    Invalid,
    admin,
    centiseconds,
    field,
    format_time,
    get,
    member,
    num,
    one,
    require_admin,
    rows,
    run,
    timing,
    upload,
    valid_time,
)
from .racing import snapshot
from .records import RESULTS


def validate_uid(uid):
    if not re.fullmatch(r"[0-9]{8}", uid):
        raise Invalid("游戏 UID 必须为 8 位数字（0–9）。")
    return uid


def validate_account(uid, nick, password):
    validate_uid(uid)
    if not 1 <= len(nick.strip()) <= 30 or not 8 <= len(password) <= 128:
        raise Invalid("昵称限 1 至 30 个字符，密码限 8 至 128 个字符。")


def controls(team, adding=False):
    user = g.user
    if (
        team not in TEAM_IDS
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


def city_limit(city):
    limits = []
    for key, label, allowance in (
        ("personal", "上次申报", 0),
        ("solo", "个人竞速最佳", 0),
        ("team", "组队竞速最佳加 1.50 秒", 150),
    ):
        if valid_time(city[key]):
            limits.append((centiseconds(city[key]) + allowance, label))
    return min(limits, default=(None, None))


def replace_password(target):
    password = request.form.get("new_password", "")
    if not 8 <= len(password) <= 128 or not password.strip():
        raise Invalid("新密码须为 8 至 128 个字符，不能全为空格。")
    if password != request.form.get("confirm_password"):
        raise Invalid("两次输入的密码不一致。")
    if check_password_hash(target["password"], password):
        raise Invalid("新密码不能与原密码相同。")
    run(
        "UPDATE users SET password=?,session_version=session_version+1 WHERE id=?",
        (generate_password_hash(password), target["id"]),
    )


def protect_last_system(target):
    if target["admin_role"] == "system" and not one(
        "SELECT 1 FROM users WHERE admin_role='system' AND status='approved' AND id<>?",
        (target["id"],),
    ):
        raise Invalid("需保留一名系统管理员。")


def delete_account(*, registration=False):
    require_admin()
    if g.user["admin_role"] != "system":
        abort(403)
    uid = num(request.form.get("user"), "账号")
    target = get("users", uid)
    allowed = ("pending", "rejected") if registration else ("approved",)
    if target["status"] not in allowed:
        raise Invalid("账号状态已变化，请刷新后重试。")
    protect_last_system(target)
    photos = rows(
        "SELECT photo FROM entries WHERE user=? AND photo IS NOT NULL", (uid,)
    )
    run("DELETE FROM member_notes WHERE owner=? OR target=?", (uid, uid))
    run("DELETE FROM match_recorders WHERE user_id=?", (uid,))
    run("DELETE FROM personal_times WHERE user_id=?", (uid,))
    run(
        """DELETE FROM race_times WHERE EXISTS (
        SELECT 1 FROM games g JOIN sets s ON s.id=g.stage
        JOIN match_drivers d ON d.match_id=s.match AND d.nick=race_times.nick
        WHERE g.id=race_times.game_id AND d.user_id=?)""",
        (uid,),
    )
    run("DELETE FROM match_drivers WHERE user_id=?", (uid,))
    # Keep original places and aggregate votes, but erase the submission proof.
    run("UPDATE entries SET photo=NULL,passcode='' WHERE user=?", (uid,))
    # Reserve the internal ID for historical references and stale login cookies.
    # Reset obsolete profile columns too, on older installations.
    legacy = {r["name"] for r in rows("PRAGMA table_info(users)")}
    clear = "".join(f",{k}=NULL" for k in ("ace1", "ace2", "t1", "t2") if k in legacy)
    run(
        f"""UPDATE users SET uid='deleted:'||id,nick='已删除账号',password='',
        session_version=session_version+1,status='deleted',role='member',admin_role='',
        team=0,city=NULL,avatar=NULL{clear} WHERE id=?""",
        (uid,),
    )
    for key in [target["avatar"], *(p["photo"] for p in photos)]:
        if key is not None:
            run(
                """DELETE FROM media WHERE id=?
                AND NOT EXISTS (SELECT 1 FROM entries WHERE photo=media.id)
                AND NOT EXISTS (SELECT 1 FROM news WHERE photo=media.id)
                AND NOT EXISTS (SELECT 1 FROM users WHERE avatar=media.id)
                AND NOT EXISTS (SELECT 1 FROM maps WHERE image LIKE '%/media/' || media.id)""",
                (key,),
            )
    if uid == g.user["id"]:
        session.clear()
        flash("账号已删除。")
        return redirect(url_for("login"), code=303)
    flash("账号已删除，原 UID 可重新注册。")
    return redirect(request.path, code=303)


def set_team(target, team, role):
    if target["team"] in TEAM_IDS and team == 0:
        # Retain the original race identity, never a link to the private profile.
        run(
            """INSERT OR IGNORE INTO former_drivers(match_id,nick)
               SELECT d.match_id,d.nick FROM match_drivers d
               JOIN sets s ON s.match=d.match_id JOIN games g ON g.stage=s.id
               JOIN race_times t ON t.game_id=g.id AND t.nick=d.nick
               WHERE d.user_id=?""",
            (target["id"],),
        )
    run("UPDATE users SET team=?, role=? WHERE id=?", (team, role, target["id"]))


def manage_member(action, me):
    if action == "add" and not admin() and "member_uid" in request.form:
        dest = num(request.form.get("team"), "队伍", 1, max(TEAM_IDS))
        if not controls(dest, adding=True):
            abort(403)
        target = one(
            "SELECT * FROM users WHERE uid=? AND system_only=0",
            (validate_uid(request.form.get("member_uid", "")),),
        )
        if not target or not can_add(target, dest):
            raise Invalid("无法添加该成员，请核对 UID 和入队权限。")
    else:
        target = get("visible_users", num(request.form.get("user"), "成员"))
    if target["status"] != "approved":
        abort(403)
    uid = target["id"]
    role = request.form.get("role")
    if action == "save_note":
        if not admin() or me["admin_role"] != "system":
            abort(403)
        note = field("note", "成员备注", 60, optional=True)
        if note:
            run(
                """INSERT INTO member_notes(owner,target,note) VALUES(?,?,?)
                   ON CONFLICT(owner,target) DO UPDATE SET note=excluded.note""",
                (me["id"], uid, note),
            )
        else:
            run("DELETE FROM member_notes WHERE owner=? AND target=?", (me["id"], uid))
    elif action == "reset_password":
        if me["admin_role"] != "system":
            abort(403)
        replace_password(target)
        if uid == me["id"]:
            session.clear()
    elif action == "set_admin":
        require_admin()
        if me["admin_role"] != "system":
            abort(403)
        level = request.form.get("admin_role")
        if level not in ADMIN_ROLES:
            abort(400)
        if level != "system":
            protect_last_system(target)
        run("UPDATE users SET admin_role=? WHERE id=?", (level, uid))
    elif action == "assign":
        require_admin()
        if me["admin_role"] != "system" and target["admin_role"]:
            abort(403)
        dest = num(request.form.get("team"), "队伍", 0, max(TEAM_IDS))
        if role not in ROLES or (role != "member" and not dest):
            raise Invalid("队长和副队长须先分配到队伍。")
        set_team(target, dest, role)
    elif action == "set_examiner":
        if not (
            me["role"] == "captain"
            and me["team"] in TEAM_IDS
            and target["team"] == me["team"]
            and not target["admin_role"]
            and target["role"] in ("examiner", "member")
        ):
            abort(403)
        if role not in ("examiner", "member"):
            abort(400)
        run("UPDATE users SET role=? WHERE id=?", (role, uid))
    elif action in ("add", "remove"):
        dest = (
            num(request.form.get("team"), "队伍", 1, max(TEAM_IDS))
            if action == "add"
            else 0
        )
        if not (can_add(target, dest) if dest else can_remove(target)):
            abort(403)
        set_team(target, dest, "member")
    else:
        abort(400)


def city_results(uid):
    return one(
        f"""SELECT min(time) AS best,
            min(CASE WHEN category='自报' THEN time END) AS personal,
            min(CASE WHEN category='个人竞速' THEN time END) AS solo,
            min(CASE WHEN category='组队竞速' THEN time END) AS team
            FROM ({RESULTS}) WHERE uid=? AND map=(SELECT id FROM maps WHERE name='11城')""",
        (uid,),
    )


def save_city(uid):
    value, ticks = timing("city")
    limit, reason = city_limit(city_results(uid))
    if limit is not None and ticks > limit:
        raise Invalid(f"自报成绩不能慢于 {format_time(limit)}（{reason}）。")
    run(
        """INSERT INTO personal_times(user_id,map,time)
           VALUES(?,(SELECT id FROM maps WHERE name='11城'),?)
           ON CONFLICT(user_id,map) DO UPDATE SET time=excluded.time""",
        (uid, value),
    )
    run("UPDATE users SET city=? WHERE id=?", (value, uid))


def start_session(user):
    session.clear()
    session["user"] = user["id"]
    session["session_version"] = user["session_version"]
    return redirect(url_for("home"), code=303)


def review_account(action):
    require_admin()
    target = get("visible_users", num(request.form.get("user"), "用户"))
    if target["status"] != "pending":
        raise Invalid("该账号已审核。")
    if action == "approve_user" and valid_time(target["city"]):
        run(
            """INSERT OR IGNORE INTO personal_times(user_id,map,time)
               VALUES(?,(SELECT id FROM maps WHERE name='11城'),?)""",
            (target["id"], target["city"]),
        )
    run(
        "UPDATE users SET status=? WHERE id=?",
        ("approved" if action == "approve_user" else "rejected", target["id"]),
    )


def routes(app):
    @app.route("/team/external", methods=["GET", "POST"])
    def external_drivers():
        require_admin()
        if g.user["admin_role"] != "system":
            abort(403)
        if request.method == "POST":
            mid = num(request.form.get("match"), "比赛")
            nick = request.form.get("driver", "")
            target = get("visible_users", num(request.form.get("user"), "成员"))
            if target["status"] != "approved" or target["team"] not in TEAM_IDS:
                raise Invalid("请选择已入队的成员。")
            if one("SELECT 1 FROM match_drivers WHERE match_id=? AND user_id=?", (mid, target["id"])):
                raise Invalid("该成员已经参加本场比赛，不能重复绑定。")
            changed = run(
                """UPDATE match_drivers SET user_id=? WHERE match_id=? AND nick=? AND user_id IS NULL
                   AND match_id IN (SELECT id FROM matches WHERE state IN ('live','finished'))""",
                (target["id"], mid, nick),
            )
            if not changed.rowcount:
                raise Invalid("这名外部车手已迁移或比赛已删除。")
            # Preserve the original roster key and index only this driver's recorded runs.
            match, stages, _ = snapshot(mid)
            for stage in stages:
                if nick not in stage["drivers"]:
                    continue
                index = stage["drivers"].index(nick)
                for game in stage["games"]:
                    if game["times"] and game["times"][index] not in ("", "未完成", None):
                        run("INSERT INTO race_times(game_id,nick,time) VALUES(?,?,?)",
                            (game["id"], nick, game["times"][index]))
            flash(f"《{match['name']}》中的 {nick} 已迁移至 {target['nick']}（UID {target['uid']}）。")
            return redirect(url_for("external_drivers", expanded=mid), code=303)

        groups = {}
        for row in rows(
            """SELECT m.id,m.name,m.start,d.nick,d.user_id FROM matches m
               JOIN match_drivers d ON d.match_id=m.id WHERE m.state IN ('live','finished')
               ORDER BY m.start DESC,m.id DESC,d.nick"""
        ):
            group = groups.setdefault(row["id"], {"match": row, "guests": [], "joined": []})
            if row["user_id"] is None:
                group["guests"].append(row["nick"])
            else:
                group["joined"].append(row["user_id"])
        return render_template(
            "external.html", groups=[group for group in groups.values() if group["guests"]],
            expanded=request.args.get("expanded", type=int),
            people=rows("""SELECT id,uid,nick,team FROM visible_users
                           WHERE status='approved' AND team IN (1,2,3) ORDER BY team,nick,id"""),
        )

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            uid, nick, password = (
                request.form.get("uid", ""),
                field("nick", "昵称", 30),
                request.form.get("password", ""),
            )
            validate_account(uid, nick, password)
            if one("SELECT id FROM users WHERE uid=?", (uid,)):
                raise Invalid("该 UID 已注册。")
            team = request.form.get("team")
            if team not in map(str, TEAM_IDS):
                raise Invalid("请选择所属队伍。")
            city, _ = timing("city")
            run(
                "INSERT INTO users(uid,nick,password,city,team) VALUES(?,?,?,?,?)",
                (uid, nick, generate_password_hash(password), city, int(team)),
            )
            flash("注册已提交，等待管理员审核。")
            return redirect(url_for("login"))
        return render_template("auth.html", signup=True)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            user = one(
                "SELECT * FROM users WHERE uid=? AND status!='deleted'",
                (validate_uid(request.form.get("uid", "")),),
            )
            if not user or not check_password_hash(
                user["password"], request.form.get("password", "")
            ):
                raise Invalid("UID 或密码错误。")
            session.clear()
            if user["status"] != "approved":
                raise Invalid(
                    "账号正在等待管理员审核。"
                    if user["status"] == "pending"
                    else "注册申请已驳回，请联系车队管理员。"
                )
            if not user["avatar"] or not valid_time(user["city"]):
                # Password verified, but this session can only complete enrollment.
                session["city_setup"] = (
                    user["id"],
                    user["session_version"],
                    time.time() + 300,
                )
                return redirect(url_for("login_city"), code=303)
            return start_session(user)
        if g.user:
            return redirect(url_for("home"))
        return render_template("auth.html", signup=False)

    @app.route("/login/city", methods=["GET", "POST"])
    def login_city():
        pending = session.get("city_setup")
        if not pending:
            return redirect(url_for("login"), code=303)
        uid, version, expires = pending
        user = one(
            "SELECT * FROM users WHERE id=? AND status='approved' AND session_version=?",
            (uid, version),
        )
        if (
            not user
            or time.time() >= expires
            or (user["avatar"] and valid_time(user["city"]))
        ):
            session.clear()
            flash("请重新登录。", "error")
            return redirect(url_for("login"), code=303)
        needs_city = not valid_time(user["city"])
        needs_avatar = not user["avatar"]
        if request.method == "POST":
            if needs_city:
                save_city(uid)
            if needs_avatar:
                if not request.files.get("avatar"):
                    raise Invalid("请先选择头像。")
                avatar = upload("avatar", avatar=True)
                run("UPDATE users SET avatar=? WHERE id=?", (avatar, uid))
            return start_session(user)
        limit, reason = city_limit(city_results(uid)) if needs_city else (None, None)
        return render_template(
            "login_city.html",
            nick=user["nick"],
            needs_avatar=needs_avatar,
            needs_city=needs_city,
            bound=format_time(limit) if limit is not None else None,
            reason=reason,
        )

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect("/")

    @app.route("/account", methods=["GET", "POST"])
    def account():
        if not g.user:
            return redirect(url_for("login"))
        uid = g.user["id"]
        action = request.form.get("action", "city")
        if request.method == "POST":
            if g.user["status"] != "approved":
                abort(403)
            if action == "password":
                if not check_password_hash(
                    g.user["password"], request.form.get("current_password", "")
                ):
                    raise Invalid("当前密码不正确。")
                replace_password(g.user)
                session.clear()
                flash("密码已更新，请使用新密码登录。")
                return redirect(url_for("login"), code=303)
            if action == "avatar":
                avatar = upload("avatar", avatar=True)
                run("UPDATE users SET avatar=? WHERE id=?", (avatar, uid))
                if g.user["avatar"]:
                    run("DELETE FROM media WHERE id=?", (g.user["avatar"],))
                flash("头像已更新。")
                return redirect(url_for("account"), code=303)
            if action != "city":
                abort(400)
            save_city(uid)
            flash("11 城成绩已保存。")
            return redirect(url_for("account"), code=303)
        city = city_results(uid)
        limit, reason = city_limit(city)
        bound = format_time(limit) if limit is not None else None
        return render_template("account.html", city=city, bound=bound, reason=reason)

    @app.get("/reviews")
    def review_index():
        require_admin()
        return redirect(url_for("reviews"))

    @app.route("/reviews/registration", methods=["GET", "POST"])
    def reviews():
        require_admin()
        if request.method == "POST":
            action = request.form.get("action")
            if action == "delete_account":
                return delete_account(registration=True)
            if action == "restore_review":
                if g.user["admin_role"] != "system":
                    abort(403)
                uid = num(request.form.get("user"), "账号")
                if not run(
                    "UPDATE users SET status='pending' WHERE id=? AND status='rejected'",
                    (uid,),
                ).rowcount:
                    raise Invalid("只能恢复已驳回的账号，请刷新后重试。")
                flash("账号已恢复为待审核，请重新审核。")
                return redirect(url_for("reviews"), code=303)
            if action not in ("approve_user", "reject_user"):
                abort(400)
            review_account(action)
            flash("审核结果已保存。")
            return redirect(url_for("reviews"), code=303)

        items = rows(
            """SELECT id,uid,nick,status,city,team FROM visible_users
               WHERE status='pending' OR (status='rejected' AND ?)
               ORDER BY status,id""",
            (g.user["admin_role"] == "system",),
        )
        return render_template("reviews.html", items=items)

    @app.route("/team", methods=["GET", "POST"])
    def team():
        system = admin() and g.user["admin_role"] == "system"
        if "q" in request.args and not system:
            abort(403)
        query = request.args.get("q", "").strip()[:80]
        default_team = g.user["team"] or 1
        number = request.args.get("team", default_team)
        if str(number) not in map(str, (*TEAM_IDS, ADMIN_GROUP, 0)):
            abort(400)
        number = int(number)
        if number not in TEAM_IDS:
            require_admin()
        if request.method == "POST":
            me = member()
            action = request.form.get("action")
            if action == "delete_account":
                return delete_account()
            if action in ("approve_user", "reject_user"):
                review_account(action)
            elif action == "save_settings":
                manage_member("assign", me)
                if "admin_role" in request.form:
                    manage_member("set_admin", me)
            else:
                manage_member(action, me)
            if action == "reset_password":
                if "user" not in session:
                    flash("密码已重置，请使用新密码重新登录。")
                    return redirect(url_for("login"), code=303)
                flash("密码已重置，该成员需重新登录。")
            elif action == "save_note":
                flash("个人备注已更新。")
            else:
                flash("车队记录已更新。")
            return redirect(url_for("team", team=number, q=query or None))
        people = rows(
            f"""SELECT u.id,u.uid,u.nick,u.avatar,u.team,u.role,u.admin_role,u.status,b.time AS city,
                       coalesce(n.note, '') AS note
                FROM visible_users u LEFT JOIN (
                    SELECT uid,min(time) AS time FROM ({RESULTS})
                    WHERE map=(SELECT id FROM maps WHERE name='11城') GROUP BY uid
                ) b ON b.uid=u.id
                LEFT JOIN member_notes n ON n.target=u.id AND n.owner=?
                WHERE u.status='approved' ORDER BY u.team,u.nick""",
            (g.user["id"] if system else None,),
        )
        if query:
            term = query.casefold()
            members = [
                p for p in people
                if any(term in p[k].casefold() for k in ("nick", "uid", "note"))
            ]
        elif number == ADMIN_GROUP:
            members = [p for p in people if p["admin_role"]]
        else:
            members = [
                p
                for p in people
                if p["team"] == number and (number or not p["admin_role"])
            ]

        def roster_order(person):
            staff = {"system": 0, "admin": 1}.get(person["admin_role"], 2)
            role = {"captain": 0, "examiner": 1}.get(person["role"], 2)
            priority = (staff, role) if number == ADMIN_GROUP else (role, staff)
            return priority, person["nick"], person["id"]

        members.sort(key=roster_order)
        return render_template(
            "team.html",
            number=number,
            members=members,
            query=query,
            system=system,
            people=people,
            controls=controls,
            can_add=can_add,
            can_remove=can_remove,
        )
