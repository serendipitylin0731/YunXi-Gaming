import secrets

from flask import abort, flash, g, redirect, render_template, request, url_for

from .core import (
    MAP_ORDER,
    Invalid,
    admin,
    date_input,
    effective,
    eligible,
    field,
    get,
    leaderboard,
    member,
    now,
    num,
    one,
    require_admin,
    rows,
    run,
    timing,
    upload,
)


def publish(week, map_id):
    if week["deadline"] <= now():
        raise Invalid("请先将截止时间设在将来。")
    run("UPDATE weeks SET state='open',map=? WHERE id=?", (map_id, week["id"]))


def routes(app):
    @app.route("/weeks", methods=["GET", "POST"])
    def weeks_page():
        if request.method == "POST":
            require_admin()
            deadline = date_input("deadline")
            if deadline <= now():
                raise Invalid("截止时间需晚于当前时间。")
            key = run(
                "INSERT INTO weeks(title,deadline) VALUES(?,?)",
                (field("title", "作业名称"), deadline),
            ).lastrowid
            return redirect(url_for("week_page", key=key))
        weeks = rows(
            """SELECT w.*,m.name,m.image,(SELECT count(*) FROM entries WHERE week=w.id) total
                      FROM weeks w LEFT JOIN maps m ON m.id=w.map WHERE w.state!='draft' OR ? ORDER BY w.id DESC""",
            (admin(),),
        )
        return render_template("weeks.html", weeks=weeks)

    @app.route("/weeks/<int:key>", methods=["GET", "POST"])
    def week_page(key):
        week = get("weeks", key)
        state = effective(week)
        if state == "draft" and not admin():
            abort(403)
        if request.method == "POST":
            action = request.form.get("action")
            if action in ("draw", "select", "poll", "finalize", "raffle", "deadline"):
                require_admin()
            if action == "deadline" and state in ("draft", "vote"):
                deadline = date_input("deadline")
                if deadline <= now():
                    raise Invalid("截止时间需晚于当前时间。")
                run("UPDATE weeks SET deadline=? WHERE id=?", (deadline, key))
            elif action == "draw" and state == "draft":
                pool = eligible()
                if not pool:
                    raise Invalid("当前没有符合条件的赛道。")
                chosen = secrets.choice(pool)
                draw_id = run(
                    "INSERT INTO draws(week,map) VALUES(?,?)", (key, chosen["id"])
                ).lastrowid
                flash(f"抽中「{chosen['name']}」。")
                return redirect(url_for("week_page", key=key, draw=draw_id))
            elif action == "select" and state == "draft":
                map_id = num(request.form.get("map"), "地图")
                if map_id not in {m["id"] for m in eligible()}:
                    raise Invalid("所选地图需要三星及以上，且不能有水图或怀旧标签。")
                publish(week, map_id)
            elif action == "poll" and state == "draft":
                choices = {num(k, "候选地图") for k in request.form.getlist("choice")}
                drawn = {
                    r["map"] for r in rows("SELECT map FROM draws WHERE week=?", (key,))
                }
                if (
                    len(choices) < 2
                    or not choices <= drawn
                    or not choices <= {r["id"] for r in eligible()}
                ):
                    raise Invalid("请从符合条件的历史抽取结果中选择至少两张不同赛道。")
                run("UPDATE weeks SET state='vote' WHERE id=?", (key,))
                g.db.executemany(
                    "INSERT INTO options(week,map) VALUES(?,?)",
                    [(key, k) for k in sorted(choices)],
                )
            elif action == "vote" and state == "vote":
                user = member()
                k = num(request.form.get("choice"), "候选地图")
                if one(
                    "SELECT 1 FROM voters WHERE week=? AND user=?", (key, user["id"])
                ):
                    raise Invalid("你已经投过票。")
                if not run(
                    "UPDATE options SET votes=votes+1 WHERE week=? AND map=?", (key, k)
                ).rowcount:
                    raise Invalid("请选择本次投票的候选赛道。")
                run("INSERT INTO voters VALUES(?,?)", (key, user["id"]))
                flash("匿名投票已计入。")
            elif action == "finalize" and state == "vote":
                k = num(request.form.get("map"), "胜出地图")
                options = rows(
                    "SELECT * FROM options WHERE week=? ORDER BY votes DESC", (key,)
                )
                if k not in {
                    o["map"] for o in options if o["votes"] == options[0]["votes"]
                }:
                    raise Invalid("请选择得票最高的赛道，并列时可任选其一。")
                publish(week, k)
            elif action == "submit" and state == "open":
                uid = member()["id"]
                value, ticks = timing("time")
                previous = one(
                    "SELECT photo FROM entries WHERE week=? AND user=?", (key, uid)
                )
                photo = upload()
                if week["deadline"] <= now():
                    raise Invalid("本期提交已经截止。")
                run(
                    """INSERT INTO entries VALUES(?,?,?,?,?,?) ON CONFLICT(week,user) DO UPDATE SET
                       time=excluded.time,ticks=excluded.ticks,photo=excluded.photo,updated=excluded.updated""",
                    (key, uid, value, ticks, photo, now()),
                )
                if previous:
                    run("DELETE FROM media WHERE id=?", (previous["photo"],))
                flash("成绩和截图已保存。")
            elif action == "raffle" and state == "closed":
                board = leaderboard(key)
                if not board:
                    raise Invalid("本期暂无可抽取的成绩。")
                lo = num(request.form.get("lo"), "起始名次", 1, len(board))
                hi = num(request.form.get("hi"), "结束名次", lo, len(board))
                taken = {
                    p["user"]
                    for p in rows("SELECT user FROM prizes WHERE week=?", (key,))
                }
                pool = [
                    (place, row["user"])
                    for place, row in enumerate(board, 1)
                    if lo <= place <= hi and row["user"] not in taken
                ]
                if not pool:
                    raise Invalid("这个区间内的成员已全部中奖。")
                count = num(request.form.get("count"), "中奖人数", 1, len(pool))
                rnd = one(
                    "SELECT coalesce(max(round),0)+1 n FROM prizes WHERE week=?", (key,)
                )["n"]
                for place, uid in secrets.SystemRandom().sample(pool, count):
                    run(
                        "INSERT INTO prizes(week,round,user,place,lo,hi) VALUES(?,?,?,?,?,?)",
                        (key, rnd, uid, place, lo, hi),
                    )
                flash(f"第 {rnd} 轮抽奖已完成。")
            else:
                raise Invalid("当前阶段无法执行这个操作。")
            return redirect(url_for("week_page", key=key))
        draws = (
            rows(
                "SELECT d.id,m.id map,m.name FROM draws d JOIN maps m ON m.id=d.map WHERE week=? ORDER BY d.id",
                (key,),
            )
            if admin()
            else []
        )
        options = rows(
            f"SELECT m.*,o.votes FROM options o JOIN maps m ON m.id=o.map WHERE week=? ORDER BY {MAP_ORDER}",
            (key,),
        )
        pool = eligible() if state == "draft" else []
        drawn_ids = {d["map"] for d in draws}
        return render_template(
            "week.html",
            w=week,
            state=state,
            map=get("maps", week["map"]) if week["map"] else None,
            board=leaderboard(key),
            draws=draws,
            pool=pool,
            choices=[m for m in pool if m["id"] in drawn_ids],
            options=options,
            highest_votes=max((o["votes"] for o in options), default=0),
            voted=g.user
            and one(
                "SELECT 1 FROM voters WHERE week=? AND user=?", (key, g.user["id"])
            ),
            prizes=rows(
                "SELECT p.*,u.nick FROM prizes p JOIN users u ON u.id=p.user WHERE week=? ORDER BY round,id",
                (key,),
            ),
        )
