import hashlib
import json
import re

from flask import Response, abort, flash, g, redirect, render_template, request, url_for

from .core import (
    Invalid,
    admin,
    date_input,
    field,
    get,
    member,
    num,
    require_admin,
    rows,
    run,
)
from .posters import poster


def names(key):
    return [
        part.strip()
        for part in re.split(r"[,，、\n]+", field(key, "参赛成员", 4000))
        if part.strip()
    ]


def stage_data(mid):
    stages = []
    for row in rows("SELECT * FROM sets WHERE match=? ORDER BY id", (mid,)):
        stage = dict(row)
        stage["games"] = []
        for game in rows(
            "SELECT g.*,m.image,m.name FROM games g JOIN maps m ON g.map=m.id WHERE g.stage=? ORDER BY g.id",
            (row["id"],),
        ):
            record = dict(game)
            record["scores"] = json.loads(record["scores"])
            stage["games"].append(record)
        stages.append(stage)
    return stages


def snapshot(mid):
    m = dict(get("matches", mid))
    for k in ("players", "sides", "pool", "ranking"):
        if m[k]:
            m[k] = json.loads(m[k])
    stages = stage_data(mid)
    width = 2 if m["kind"] == "duel" else len(m["players"])
    overall = [0] * width
    for s in stages:
        s["totals"] = [sum(r["scores"][i] for r in s["games"]) for i in range(width)]
        if m["kind"] == "duel" and s["winner"] is not None:
            overall[s["winner"]] += 1
        elif m["kind"] == "ffa":
            overall = s["totals"]
    return m, stages, overall


def editable(m):
    return admin() or (
        g.user
        and g.user["id"] == m["owner"]
        and g.user["status"] == "approved"
        and g.user["city"]
    )


def routes(app):
    @app.route("/matches", methods=["GET", "POST"])
    def matches_page():
        if request.method == "POST":
            me = member()
            kind = request.form.get("kind")
            if kind not in ("duel", "ffa"):
                abort(400)
            title, start = field("name", "比赛名称"), date_input("start")
            mode = field("mode", "模式名称")
            sides = []
            if kind == "duel":
                sides = [
                    field("side0", "队名", 30, True) or "A 队",
                    field("side1", "队名", 30, True) or "B 队",
                ]
                players = [names("roster0"), names("roster1")]
                all_names = players[0] + players[1]
                target = num(request.form.get("target"), "大分目标", 1, 99)
            else:
                players = names("players")
                all_names = players
                target = 1
            if (
                len(all_names) < 2
                or any(not p or len(p) > 30 for p in all_names)
                or len(set(all_names)) != len(all_names)
                or (kind == "duel" and not all(players))
            ):
                raise Invalid(
                    "请填写不重复的参赛昵称，每人最多 30 字；双方对战每边至少一人。"
                )
            catalog = {m["id"] for m in rows("SELECT id FROM maps")}
            pool = (
                catalog
                if request.form.get("pool_mode") == "all"
                else {num(k, "地图") for k in request.form.getlist("pool")}
            )
            if not pool or not pool <= catalog:
                raise Invalid("请至少选择一张图池内的赛道。")
            mid = run(
                "INSERT INTO matches(owner,name,start,kind,target,sides,players,pool,mode) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    me["id"],
                    title,
                    start,
                    kind,
                    target,
                    json.dumps(sides),
                    json.dumps(players),
                    json.dumps(sorted(pool)),
                    mode,
                ),
            ).lastrowid
            run("INSERT INTO sets(match,mode) VALUES(?,?)", (mid, mode))
            flash("比赛申请已提交。")
            return redirect(url_for("match_page", key=mid))
        uid = g.user["id"] if g.user else 0
        races = rows(
            """SELECT m.*,u.nick FROM matches m JOIN users u ON u.id=m.owner WHERE state IN ('live','finished') OR owner=? OR ? ORDER BY m.start DESC,m.id DESC""",
            (uid, admin()),
        )
        return render_template(
            "matches.html",
            races=races,
            maps=rows("SELECT * FROM maps ORDER BY name"),
            nicks=rows("SELECT nick FROM users WHERE status='approved' ORDER BY nick"),
        )

    @app.route("/matches/<int:key>", methods=["GET", "POST"])
    def match_page(key):
        m, stages, overall = snapshot(key)
        version = hashlib.sha256(json.dumps([m, stages]).encode()).hexdigest()
        can = editable(m)
        if m["state"] in ("pending", "rejected") and not can:
            abort(403)
        if request.method == "POST":
            member()
            if not can:
                abort(403)
            action = request.form.get("action")
            if action in ("approve", "reject"):
                require_admin()
                if m["state"] != "pending":
                    raise Invalid("比赛申请已处理。")
                run(
                    "UPDATE matches SET state=? WHERE id=?",
                    ("live" if action == "approve" else "rejected", key),
                )
            elif m["state"] not in ("live", "finished"):
                raise Invalid("审核通过后即可记分。")
            elif request.form.get("version") != version:
                raise Invalid("赛况已更新，请核对最新记录后再提交。")
            elif action == "finish":
                if m["kind"] == "duel":
                    if (
                        not stages
                        or any(s["winner"] is None or not s["games"] for s in stages)
                        or max(overall) != m["target"]
                        or min(overall) >= m["target"]
                    ):
                        raise Invalid(
                            "请完成每一大局的记分与判胜，直至一方先达到目标大分。"
                        )
                    winner = overall.index(max(overall))
                    if stages[-1]["winner"] != winner:
                        raise Invalid(
                            "达到目标大分的大局须为最后一局，请检查各局判胜。"
                        )
                else:
                    if not stages[0]["games"]:
                        raise Invalid("请先记录至少一局比赛。")
                    places = [
                        num(request.form.get(f"pos{i}"), "排名", 1, len(overall))
                        for i in range(len(overall))
                    ]
                    if len(set(places)) != len(places):
                        raise Invalid("排名不能重复。")
                    run(
                        "UPDATE matches SET ranking=? WHERE id=?",
                        (
                            json.dumps(
                                sorted(range(len(places)), key=places.__getitem__)
                            ),
                            key,
                        ),
                    )
                run("UPDATE matches SET state='finished' WHERE id=?", (key,))
                flash("比赛已结束，战报海报已生成。")
            else:
                if action == "add_set":
                    if (
                        m["kind"] != "duel"
                        or any(s["winner"] is None for s in stages)
                        or max(overall) >= m["target"]
                    ):
                        raise Invalid("请先判定已记录大局的胜方，并检查目标大分。")
                    run(
                        "INSERT INTO sets(match,mode) VALUES(?,?)",
                        (key, field("mode", "模式名称")),
                    )
                else:
                    sid = num(request.form.get("stage"), "大局")
                    stage = next((s for s in stages if s["id"] == sid), None)
                    if stage is None:
                        abort(404)
                    if action in ("add_game", "edit_game", "remove_game"):
                        if action != "add_game":
                            gid = num(request.form.get("game"), "小局")
                            if not any(r["id"] == gid for r in stage["games"]):
                                abort(404)
                        if action == "remove_game":
                            run("DELETE FROM games WHERE id=?", (gid,))
                        else:
                            map_id = num(request.form.get("map"), "赛道")
                            if map_id not in m["pool"]:
                                raise Invalid("该赛道不在本场图池内。")
                            scores = json.dumps(
                                [
                                    num(request.form.get(f"score{i}"), "得分", 0, 9999)
                                    for i in range(len(overall))
                                ]
                            )
                            if action == "add_game":
                                run(
                                    "INSERT INTO games(stage,map,scores) VALUES(?,?,?)",
                                    (sid, map_id, scores),
                                )
                            else:
                                run(
                                    "UPDATE games SET map=?,scores=? WHERE id=?",
                                    (map_id, scores, gid),
                                )
                        if action == "remove_game" and len(stage["games"]) == 1:
                            run("UPDATE sets SET winner=NULL WHERE id=?", (sid,))
                    elif action == "set_winner" and m["kind"] == "duel":
                        if not stage["games"]:
                            raise Invalid("请先记录本大局的小局成绩。")
                        run(
                            "UPDATE sets SET winner=? WHERE id=?",
                            (num(request.form.get("winner"), "胜方", 0, 1), sid),
                        )
                    elif action == "rename_set":
                        run(
                            "UPDATE sets SET mode=? WHERE id=?",
                            (field("mode", "模式名称"), sid),
                        )
                    elif (
                        action == "remove_set"
                        and len(stages) > 1
                        and m["kind"] == "duel"
                    ):
                        run("DELETE FROM games WHERE stage=?", (sid,))
                        run("DELETE FROM sets WHERE id=?", (sid,))
                    else:
                        abort(400)
                if m["state"] == "finished":
                    run(
                        "UPDATE matches SET state='live',ranking=NULL WHERE id=?",
                        (key,),
                    )
                    flash("更正已保存，请重新确认完赛以更新海报。")
            return redirect(url_for("match_page", key=key))
        pool = [
            p
            for p in rows("SELECT id,name FROM maps ORDER BY name")
            if p["id"] in m["pool"]
        ]
        labels = m["sides"] if m["kind"] == "duel" else m["players"]
        order = m["ranking"] or sorted(range(len(overall)), key=lambda i: -overall[i])
        return render_template(
            "match.html",
            m=m,
            stages=stages,
            overall=overall,
            can=can,
            version=version,
            pool=pool,
            labels=labels,
            order=order,
        )

    @app.get("/matches/<int:key>/posters/<part>.png")
    def race_poster(key, part):
        m, stages, overall = snapshot(key)
        if m["state"] != "finished":
            abort(404)
        stage = None
        if part == "summary" and m["kind"] == "duel" and len(stages) < 2:
            abort(404)
        if part != "summary":
            stage = next((s for s in stages if str(s["id"]) == part), None)
            if not stage or m["kind"] != "duel":
                abort(404)
        response = Response(poster(m, stages, overall, stage), mimetype="image/png")
        response.headers["Cache-Control"] = "no-cache"
        return response
