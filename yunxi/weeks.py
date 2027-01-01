import hashlib
import re
import secrets
from datetime import datetime

from flask import abort, flash, g, redirect, render_template, request, url_for

from .core import (
    MAP_ORDER,
    TEAM_IDS,
    TEAMS,
    WEEKLY_MAP_FILTER,
    Invalid,
    admin,
    centiseconds,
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
    ordered_maps,
    require_admin,
    rows,
    run,
    timing,
    upload,
)
from .posters import REPORT_CARS
from .tracks import announcement_body, announcement_version, discard_announcement_photo

# Shared with the browser preview. The game pads minutes to two digits while
# the club stores times as m.ss.cc, including runs under one minute.
REPLAY_FORMAT = (
    r"【飞车录像分享】【([^【】\r\n]+)0([0-9]):([0-5][0-9]):([0-9]{2})】"
    r"【口令码[A-Z0-9]{8}】"
)


def replay_time(code, track):
    match = re.fullmatch(REPLAY_FORMAT, code)
    if not match:
        raise Invalid("请粘贴完整的飞车录像分享口令，包含赛道、用时和 8 位口令码。")
    if match[1] != track:
        raise Invalid(f"口令中的赛道与本期作业不符，请提交「{track}」的录像。")
    value = ".".join(match.group(2, 3, 4))
    ticks = centiseconds(value)
    if not ticks:
        raise Invalid("录像用时不能为零，请重新复制口令。")
    return value, ticks


def week_notice():
    # The newest legacy notice becomes the shared one. Older notices could be title-only.
    return one(
        """SELECT CASE WHEN body='' AND photo IS NULL THEN title ELSE body END AS body,
                  photo, updated FROM week_notices ORDER BY updated DESC,team LIMIT 1"""
    )


def default_team():
    if g.user and g.user["team"] in TEAM_IDS:
        return g.user["team"]
    return 1 if admin() else 0


def team_id(value):
    if str(value) not in map(str, TEAM_IDS):
        abort(400)
    return int(value)


def board_team(week):
    team = default_team()
    if request.form.get("action") == "raffle" and admin():
        selected = team_id(request.form.get("team", None if week["unified"] else week["team"]))
        if not week["unified"] and selected != week["team"]:
            raise Invalid("本期作业不能为其他队伍抽奖。")
        return selected
    if not week["unified"]:
        if not admin() and week["team"] != team:
            abort(403)
        return week["team"]
    if not team:
        abort(403)
    return team


def raffle_candidates(board):
    return {
        place: row["user"]
        for place, row in enumerate(board, 1)
        if row["status"] == "approved" and row["prize_round"] is None
    }


def weekly_map(value):
    track = get("maps", num(value, "地图"))
    if "道具" in track["tag"].split(","):
        raise Invalid("道具赛道不能作为车队作业地图。")
    return track


def publish(week, map_id):
    if week["deadline"] <= now():
        raise Invalid("请先将截止时间设在将来。")
    run("UPDATE weeks SET state='open',map=? WHERE id=?", (map_id, week["id"]))


def publish_all(week, map_id):
    require_admin()
    if one(
        "SELECT 1 FROM weeks WHERE state='open' AND title=? AND deadline=? AND map=?",
        (week["title"], week["deadline"], map_id),
    ):
        raise Invalid("已有相同作业，请勿重复发布。")
    publish(week, map_id)
    run("UPDATE weeks SET unified=1 WHERE id=?", (week["id"],))
    flash("已向一队、二队和三队发布作业，各队独立排名。")


def settle_votes():
    cutoff = now()
    due = "w.state='vote' AND w.vote_deadline<=?"
    if one(f"SELECT 1 FROM weeks w WHERE {due} LIMIT 1", (cutoff,)):
        # Break a tie by the first draw of each tied candidate.
        run(
            f"""WITH winners AS (
                    SELECT w.id, (SELECT m.id FROM options o JOIN maps m ON m.id=o.map
                                  LEFT JOIN draws d ON d.week=o.week AND d.map=o.map
                                  WHERE o.week=w.id AND {WEEKLY_MAP_FILTER}
                                  ORDER BY o.votes DESC, d.id IS NULL, d.id, o.map
                                  LIMIT 1) AS map_id
                    FROM weeks w WHERE {due}
                )
                UPDATE weeks
                SET (map, state, vote_deadline) = (
                    SELECT map_id,
                           CASE WHEN map_id IS NULL THEN 'draft' ELSE 'open' END,
                           CASE WHEN map_id IS NOT NULL THEN weeks.vote_deadline END
                    FROM winners WHERE winners.id=weeks.id
                )
                WHERE id IN (SELECT id FROM winners)""",
            (cutoff,),
        )


def validate_vote_deadline(submit_deadline):
    deadline = date_input("vote_deadline")
    if not now() < deadline < submit_deadline:
        raise Invalid("投票截止时间须晚于当前时间，并早于作业提交截止时间。")
    return deadline


def week_draws(key):
    return rows(
        """SELECT d.id,m.id map,m.name,m.image,m.stars FROM draws d JOIN maps m ON m.id=d.map
           WHERE d.week=? ORDER BY d.id""",
        (key,),
    )


def reel_tracks(pool):
    return [{key: track[key] for key in ("name", "image", "stars")} for track in pool]


def delete_week(key):
    photos = rows("SELECT DISTINCT photo FROM entries WHERE week=?", (key,))
    for table in ("draws", "options", "voters", "entries", "prizes"):
        run(f"DELETE FROM {table} WHERE week=?", (key,))
    g.db.executemany(
        """DELETE FROM media WHERE id=?
           AND NOT EXISTS (SELECT 1 FROM entries WHERE photo=media.id)
           AND NOT EXISTS (SELECT 1 FROM news WHERE photo=media.id)
           AND NOT EXISTS (SELECT 1 FROM maps WHERE image LIKE '%/media/' || media.id)""",
        [(row["photo"],) for row in photos],
    )
    # Reserve the old URL so a saved form can never target a future assignment.
    run(
        """UPDATE weeks SET state='deleted',title='',deadline='',map=NULL,vote_deadline=NULL
           WHERE id=?""",
        (key,),
    )


def draft_settings():
    title = field("title", "作业名称")
    deadline = date_input("deadline")
    if deadline <= now():
        raise Invalid("截止时间需晚于当前时间。")
    return title, deadline


def render_draft(week=None):
    pool = eligible()
    draws = week_draws(week["id"]) if week else []
    drawn = {d["map"] for d in draws}
    return render_template(
        "week.html",
        state="draft",
        w=week,
        draws=draws,
        pool=pool,
        reel_tracks=reel_tracks(pool),
        direct_maps=ordered_maps(weekly=True),
        choices=[m for m in pool if m["id"] in drawn],
    )


def save_entry(week, driver):
    uid = driver["id"]
    team = driver["team"] if week["unified"] else week["team"]
    if team not in TEAM_IDS:
        abort(403, "分队后才能提交车队作业。")
    key = week["id"]
    if "submitted_map" in request.form and request.form[
        "submitted_map"
    ] != str(week["map"]):
        raise Invalid("作业赛道已变更，请核对新赛道后重新提交。")
    code = field("passcode", "口令码", 512, optional=True)
    method = request.form.get("proof_type", "code" if week["passcode_only"] or code else "qr")
    if method == "code":
        if request.files or len(request.form.getlist("passcode")) > 1:
            raise Invalid("请仅提交一条完整的飞车录像分享口令。")
        # The same validation applies to member submissions and admin entries.
        value, ticks = replay_time(code, get("maps", week["map"])["name"])
        photo = None
    elif method == "qr" and not week["passcode_only"] and not code:
        value, ticks = timing("time")
        photo = upload()
    else:
        raise Invalid("请检查本期作业的提交凭证。")
    if week["deadline"] <= now():
        raise Invalid("本期提交已经截止。")
    previous = one(
        "SELECT photo FROM entries WHERE week=? AND user=?", (key, uid)
    )
    run(
        """INSERT INTO entries(week,user,time,ticks,photo,updated,passcode,team) VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(week,user) DO UPDATE SET time=excluded.time,ticks=excluded.ticks,
               photo=excluded.photo,updated=excluded.updated,passcode=excluded.passcode,team=excluded.team""",
        (key, uid, value, ticks, photo, now(), code or None, team),
    )
    if previous and previous["photo"]:
        run("DELETE FROM media WHERE id=?", (previous["photo"],))


def routes(app):
    app.add_template_filter(announcement_version)

    @app.post("/weeks")
    @app.route("/weeks/new", methods=["GET", "POST"])
    def new_week():
        require_admin()
        g.week_team = team_id(request.form.get("target_team", request.values.get("team", default_team())))
        if request.method == "GET":
            return render_draft()
        action = request.form.get("action")
        if action not in (None, "save", "select", "select_all", "draw"):
            abort(400)
        try:
            title, deadline = draft_settings()
        except Invalid as error:
            if action == "draw" and request.accept_mimetypes.best == "application/json":
                return {"error": str(error)}, 400
            raise
        selected = request.form.get("map")
        publish_now = action == "select" or (action is None and selected)
        map_id = (
            weekly_map(selected)["id"]
            if publish_now or (action == "save" and selected)
            else None
        )
        key = run(
            "INSERT INTO weeks(title,deadline,state,map,team,passcode_only) VALUES(?,?,?,?,?,1)",
            (title, deadline, "open" if publish_now else "draft", map_id, g.week_team),
        ).lastrowid
        if action == "draw":
            return week_page(key)
        if action == "select_all":
            publish_all(get("weeks", key), weekly_map(selected)["id"])
        return redirect(url_for("week_page", key=key))

    @app.get("/weeks")
    def weeks_page():
        g.week_team = default_team()
        weeks = rows(
            """SELECT w.*,m.name,m.image,
                      (SELECT count(*) FROM entries e JOIN visible_users u ON u.id=e.user
                       WHERE e.week=w.id) total
               FROM weeks w LEFT JOIN maps m ON m.id=w.map
               WHERE w.state NOT IN ('deleted','merged')
                 AND (? OR (w.state!='draft' AND (w.unified=1 OR w.team=?)))
               ORDER BY w.id DESC""",
            (admin(), g.week_team),
        ) if g.week_team else []
        return render_template("weeks.html", weeks=weeks, notice=week_notice() if g.week_team else None)

    @app.route("/weeks/notice/<int:team>", methods=["GET", "POST"])
    @app.route("/weeks/notice", methods=["GET", "POST"])
    def manage_week_notice(team=None):
        require_admin()
        if team is not None and team not in TEAM_IDS:
            abort(404)
        target = url_for("weeks_page", _anchor="week-notice")
        current = week_notice()
        version = announcement_version(current) if current else ""
        if request.method == "GET":
            return render_template(
                "edit_week_notice.html", item=current,
                version=version,
            )
        if request.form.get("version", "") != version:
            raise Invalid("作业公告已更新，请核对最新内容后再操作。")
        old_photos = rows("SELECT DISTINCT photo FROM week_notices WHERE photo IS NOT NULL")
        # Retire the old per-team slots together so deleting cannot reveal a stale notice.
        run("DELETE FROM week_notices")
        if request.form.get("action") == "delete":
            flash("作业公告已删除。")
        else:
            body = announcement_body()
            photo = upload(optional=True)
            if photo is None and current and not request.form.get("remove_photo"):
                photo = current["photo"]
            if not body and photo is None:
                raise Invalid("请填写作业公告正文或上传配图。")
            run(
                "INSERT INTO week_notices(team,title,body,photo,updated) VALUES(1,'',?,?,?)",
                (body, photo, now()),
            )
            flash("作业公告已更新。" if current else "作业公告已发布。")
        for row in old_photos:
            discard_announcement_photo(row["photo"])
        return redirect(target, code=303)

    @app.route("/weeks/<int:key>/edit", methods=["GET", "POST"])
    def edit_week(key):
        require_admin()
        week = get("weeks", key)
        if week["state"] not in ("open", "vote"):
            abort(404)
        g.week_team = board_team(week)
        version = hashlib.sha256(repr(tuple(week)).encode()).hexdigest()
        awarded = bool(one("SELECT 1 FROM prizes WHERE week=?", (key,)))
        submitted = bool(one("SELECT 1 FROM entries WHERE week=?", (key,)))
        voting = week["state"] == "vote"
        if request.method == "POST":
            if request.form.get("version") != version:
                raise Invalid("作业已更新，请核对最新设置后再保存。")
            title = field("title", "作业名称")
            deadline = week["deadline"]
            if "deadline" in request.form and request.form["deadline"] != deadline[:16]:
                if awarded:
                    raise Invalid("本期已抽奖，不能修改提交截止时间。")
                deadline = date_input("deadline")
                if deadline <= now():
                    raise Invalid("新的截止时间需晚于当前时间。")
            vote_end = week["vote_deadline"]
            if voting:
                if vote_end and vote_end <= now():
                    raise Invalid("本期投票已截止，请刷新页面。")
                vote_end = validate_vote_deadline(deadline)
            track = week["map"]
            if "map" in request.form and request.form["map"] != str(track):
                if voting or submitted or awarded:
                    raise Invalid("当前无法更换赛道，请刷新页面查看作业状态。")
                track = weekly_map(request.form["map"])["id"]
            run(
                """UPDATE weeks SET title=?,deadline=?,vote_deadline=?,map=?
                   WHERE id=?""",
                (title, deadline, vote_end, track, key),
            )
            flash("车队作业已更新。")
            return redirect(url_for("week_page", key=key), code=303)

        maps = [] if voting or submitted or awarded else ordered_maps(weekly=True)
        track = get("maps", week["map"]) if week["map"] else None
        if maps and track and all(m["id"] != track["id"] for m in maps):
            maps.append(track)
        return render_template(
            "edit_week.html",
            w=week,
            version=version,
            awarded=awarded,
            submitted=submitted,
            direct_maps=maps,
            track=track,
        )

    @app.post("/weeks/<int:key>/submit-for")
    def submit_for_member(key):
        require_admin()
        week = get("weeks", key)
        if week["state"] == "deleted":
            abort(404)
        try:
            if effective(week) != "open":
                raise Invalid("本期作业未开放提交。")
            uid = num(request.form.get("submit_for"), "作业成员")
            target = one(
                """SELECT id,nick,team FROM visible_users WHERE id=? AND status='approved'
                   AND team IN (1,2,3) AND (? OR team=?) AND id!=?""",
                (uid, week["unified"], week["team"], g.user["id"]),
            )
            if not target:
                abort(403, "只能为本期作业所属队伍的其他已审核成员代录成绩。")
            save_entry(week, target)
            flash(f"已为「{target['nick']}」代录成绩，计入{TEAMS[target['team']]}。")
        except Invalid as error:
            g.db.rollback()
            flash(str(error), "error")
        return redirect(url_for("week_page", key=key), code=303)

    @app.route("/weeks/<int:key>", methods=["GET", "POST"])
    def week_page(key):
        week = get("weeks", key)
        if week["merged_into"]:
            # Preserve open submission forms, but never widen a stale single-team admin action.
            key = week["merged_into"]
            if request.method != "POST" or request.form.get("action") != "submit":
                if request.method == "POST":
                    flash("这期作业已合并，请在统一作业中重新操作。", "error")
                return redirect(url_for("week_page", key=key), code=303)
            week = get("weeks", key)
        if week["state"] == "deleted":
            abort(404)
        g.week_team = board_team(week)
        state = effective(week)
        if state == "draft" and not admin():
            abort(403)
        if request.method == "POST":
            action = request.form.get("action")
            draw_json = (
                action == "draw" and request.accept_mimetypes.best == "application/json"
            )
            if action == "delete":
                require_admin()
                delete_week(key)
                flash("车队作业已删除。")
                return redirect(url_for("weeks_page"), code=303)
            if action in (
                "draw",
                "select",
                "select_all",
                "poll",
                "vote_deadline",
                "raffle",
                "deadline",
            ):
                require_admin()
            if draw_json and state != "draft":
                return {"error": "这期作业已进入下一阶段，请刷新页面。"}, 409
            if (
                state == "vote"
                and week["vote_deadline"]
                and week["vote_deadline"] <= now()
            ):
                raise Invalid("本期投票已经截止。")
            if state == "draft" and action in ("save", "draw", "select", "select_all", "poll"):
                title, deadline = week["title"], week["deadline"]
                try:
                    if action == "save" or "title" in request.form or "deadline" in request.form:
                        title, deadline = draft_settings()
                except Invalid as error:
                    if draw_json:
                        return {"error": str(error)}, 400
                    raise
                team = team_id(request.form.get("target_team", week["team"]))
                if (title, deadline, team) != (week["title"], week["deadline"], week["team"]):
                    run(
                        "UPDATE weeks SET title=?,deadline=?,team=? WHERE id=?",
                        (title, deadline, team, key),
                    )
                    week = get("weeks", key)
                if action == "save":
                    selected = request.form.get("map")
                    map_id = weekly_map(selected)["id"] if selected else None
                    run("UPDATE weeks SET map=? WHERE id=?", (map_id, key))
                    flash("草稿已保存。")
                    return redirect(url_for("week_page", key=key))
            if action == "deadline" and state in ("draft", "vote"):
                deadline = date_input("deadline")
                if deadline <= now():
                    raise Invalid("截止时间需晚于当前时间。")
                if week["vote_deadline"] and deadline <= week["vote_deadline"]:
                    raise Invalid("作业提交截止时间须晚于投票截止时间。")
                run("UPDATE weeks SET deadline=? WHERE id=?", (deadline, key))
            elif action == "vote_deadline" and state == "vote":
                run(
                    "UPDATE weeks SET vote_deadline=? WHERE id=?",
                    (validate_vote_deadline(week["deadline"]), key),
                )
            elif action == "draw":
                if state != "draft":
                    raise Invalid("当前阶段无法抽图。")
                pool = eligible()
                if not pool:
                    if draw_json:
                        return {"error": "当前没有符合条件的赛道。"}, 409
                    raise Invalid("当前没有符合条件的赛道。")
                chosen = secrets.choice(pool)
                run("UPDATE weeks SET map=? WHERE id=?", (chosen["id"], key))
                draw_id = run(
                    "INSERT INTO draws(week,map) VALUES(?,?)", (key, chosen["id"])
                ).lastrowid
                if draw_json:
                    draws = week_draws(key)
                    eligible_ids = {track["id"] for track in pool}
                    return {
                        "week_url": url_for("week_page", key=key),
                        "winner": chosen["name"],
                        "map": chosen["id"],
                        "pool": [track["name"] for track in pool],
                        "tracks": reel_tracks(pool),
                        "draws": [dict(draw) for draw in draws],
                        "candidate_ids": sorted(
                            eligible_ids & {draw["map"] for draw in draws}
                        ),
                    }
                flash(f"抽中「{chosen['name']}」。")
                return redirect(
                    url_for(
                        "week_page", key=key, draw=draw_id, _anchor="weekly-roulette"
                    ),
                    code=303,
                )
            elif action == "select_all" and state == "draft":
                publish_all(week, weekly_map(request.form.get("map"))["id"])
            elif action == "select" and state in ("draft", "vote"):
                selected = weekly_map(request.form.get("map"))
                publish(week, selected["id"])
                flash(f"已指定「{selected['name']}」，成绩提交已开放。")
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
                deadline = validate_vote_deadline(week["deadline"])
                run("DELETE FROM options WHERE week=?", (key,))
                run("DELETE FROM voters WHERE week=?", (key,))
                run(
                    "UPDATE weeks SET state='vote',map=NULL,vote_deadline=? WHERE id=?",
                    (deadline, key),
                )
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
                    f"""UPDATE options SET votes=votes+1 WHERE week=? AND map=?
                        AND map IN (SELECT m.id FROM maps m WHERE {WEEKLY_MAP_FILTER})""",
                    (key, k),
                ).rowcount:
                    raise Invalid("请选择本次投票的候选赛道。")
                run("INSERT INTO voters VALUES(?,?)", (key, user["id"]))
                flash("匿名投票已计入。")
            elif action == "submit" and state == "open":
                if "submit_for" in request.form:
                    abort(403)
                save_entry(week, member())
                flash(f"成绩和凭证已保存，计入{TEAMS[g.week_team]}。")
            elif action == "raffle" and state == "closed":
                prize_name = field("prize_name", "奖项名称", 30)
                board = leaderboard(key, g.week_team)
                if not board:
                    raise Invalid("本期暂无可抽取的成绩。")
                lo = num(request.form.get("lo"), "起始名次", 1, len(board))
                hi = num(request.form.get("hi"), "结束名次", lo, len(board))
                pool = [
                    (place, uid)
                    for place, uid in raffle_candidates(board).items()
                    if lo <= place <= hi
                ]
                if not pool:
                    raise Invalid("这个区间内没有可参与抽奖的成员。")
                count = num(request.form.get("count"), "中奖人数", 1, len(pool))
                rnd = one(
                    """SELECT coalesce(max(p.round),0)+1 n FROM prizes p
                       JOIN entries e ON e.week=p.week AND e.user=p.user
                       WHERE p.week=? AND e.team=?""", (key, g.week_team)
                )["n"]
                for place, uid in secrets.SystemRandom().sample(pool, count):
                    run(
                        """INSERT INTO prizes(week,round,user,place,lo,hi,prize_name)
                           VALUES(?,?,?,?,?,?,?)""",
                        (key, rnd, uid, place, lo, hi, prize_name),
                    )
                flash(f"{TEAMS[g.week_team]}已抽出「{prize_name}」共 {count} 人。")
                return redirect(url_for("week_page", key=key, _anchor=f"team-board-{g.week_team}"), code=303)
            else:
                raise Invalid("当前阶段无法执行这个操作。")
            return redirect(url_for("week_page", key=key))
        if state == "draft":
            return render_draft(week)
        teams = TEAM_IDS if week["unified"] else (week["team"],)
        boards = {team: leaderboard(key, team) for team in teams}
        candidates = {}
        if state == "closed" and admin():
            candidates = {team: list(raffle_candidates(board)) for team, board in boards.items()}
        draws = week_draws(key) if admin() else []
        allowed = f" AND {WEEKLY_MAP_FILTER}" if state == "vote" else ""
        options = rows(
            f"""SELECT m.*,o.votes FROM options o JOIN maps m ON m.id=o.map
                WHERE week=?{allowed} ORDER BY {MAP_ORDER}""",
            (key,),
        )
        vote_deadline = week["vote_deadline"]
        vote_reload_ms = None
        if state == "vote" and vote_deadline:
            remaining = datetime.fromisoformat(vote_deadline) - datetime.fromisoformat(
                now()
            )
            vote_reload_ms = max(0, int(remaining.total_seconds() * 1000))
        return render_template(
            "week.html",
            w=week,
            state=state,
            map=get("maps", week["map"]) if week["map"] else None,
            week_car=REPORT_CARS[key % len(REPORT_CARS)],
            boards=boards,
            replay_format=REPLAY_FORMAT,
            candidates=candidates,
            submit_members=rows(
                """SELECT u.id,u.uid,u.nick,u.team,e.time FROM visible_users u
                   LEFT JOIN entries e ON e.user=u.id AND e.week=?
                   WHERE u.team IN (1,2,3) AND (? OR u.team=?) AND u.status='approved' AND u.id!=?
                   ORDER BY u.team,u.nick,u.uid""",
                (key, week["unified"], week["team"], g.user["id"]),
            ) if admin() and state == "open" else [],
            draws=draws,
            direct_maps=ordered_maps(weekly=True)
            if admin() and state == "vote"
            else [],
            options=options,
            vote_reload_ms=vote_reload_ms,
            voted=g.user
            and one(
                "SELECT 1 FROM voters WHERE week=? AND user=?", (key, g.user["id"])
            ),
        )
