import json

from flask import abort, render_template, request, url_for

from .core import get, one, ordered_maps, rows

CATEGORIES = ("计时", "个人竞速", "组队竞速", "其他")


def sync_times(db, game_id, drivers, times):
    db.execute("DELETE FROM race_times WHERE game_id=?", (game_id,))
    db.executemany(
        "INSERT INTO race_times(game_id,nick,time) VALUES(?,?,?)",
        [
            (game_id, nick, time)
            for nick, time in zip(drivers, times)
            if time and time != "未完成"
        ],
    )


def migrate(db):
    if "category" in {r["name"] for r in db.execute("PRAGMA table_info(sets)")}:
        return
    db.execute("ALTER TABLE sets ADD COLUMN category TEXT NOT NULL DEFAULT '其他'")
    db.execute(
        "UPDATE sets SET category=mode WHERE mode IN ('计时','个人竞速','组队竞速')"
    )
    if "city" in {r["name"] for r in db.execute("PRAGMA table_info(users)")}:
        db.execute("""INSERT OR IGNORE INTO personal_times
            SELECT u.id,m.id,u.city FROM users u JOIN maps m ON m.name='11城' WHERE u.city IS NOT NULL
            UNION ALL SELECT id,ace1,t1 FROM users WHERE ace1 IS NOT NULL AND t1 IS NOT NULL
            UNION ALL SELECT id,ace2,t2 FROM users WHERE ace2 IS NOT NULL AND t2 IS NOT NULL""")
    # Legacy rosters only stored nicknames. Never guess between duplicate accounts.
    for match in db.execute(
        "SELECT id,players,kind FROM matches WHERE state!='deleted'"
    ):
        players = json.loads(match["players"])
        duel = match["kind"] == "duel"
        roster = [p for team in players for p in team] if duel else players
        db.executemany(
            """INSERT INTO match_drivers(match_id,nick,user_id)
            VALUES(?,?,(SELECT CASE WHEN count(*)=1 THEN min(id) END FROM users WHERE nick=? AND status='approved'))""",
            [(match["id"], nick, nick) for nick in roster],
        )
        for game in db.execute(
            """SELECT g.id,g.times,s.lineup FROM games g JOIN sets s ON s.id=g.stage
                                  WHERE s.match=? AND g.times IS NOT NULL""",
            (match["id"],),
        ):
            drivers = roster
            if duel and game["lineup"]:
                drivers = [p for side in json.loads(game["lineup"]) for p in side]
            sync_times(db, game["id"], drivers, json.loads(game["times"]))


# Keep the underlying history so a corrected or deleted result promotes the next best time.
RESULTS = """
    SELECT d.user_id AS uid,d.nick,g.map,t.time,s.category,'比赛' AS source,
           m.name AS title,m.start AS stamp,m.id AS event_id,g.id AS game_id
    FROM race_times t JOIN games g ON g.id=t.game_id JOIN sets s ON s.id=g.stage
    JOIN matches m ON m.id=s.match JOIN match_drivers d ON d.match_id=m.id AND d.nick=t.nick
    WHERE m.state IN ('live','finished') AND s.category!='其他'
    UNION ALL
    SELECT e.user,u.nick,w.map,e.time,'计时','周作业',w.title,e.updated,w.id,0
    FROM entries e JOIN weeks w ON w.id=e.week JOIN users u ON u.id=e.user
    WHERE w.state='open' AND w.map IS NOT NULL
    UNION ALL
    SELECT p.user_id,u.nick,p.map,p.time,'自报','个人登记','个人登记','',0,0
    FROM personal_times p JOIN users u ON u.id=p.user_id
"""


def best_times(uid):
    return {
        r["map"]: r["time"]
        for r in rows(
            f"SELECT map,min(time) time FROM ({RESULTS}) WHERE uid=? GROUP BY map",
            (uid,),
        )
    }


def profile_url(uid, nick):
    return (
        url_for("driver_page", key=uid)
        if uid
        else url_for("driver_page", key=None, nick=nick)
    )


def routes(app):
    app.jinja_env.globals.update(profile_url=profile_url, categories=CATEGORIES)

    @app.get("/members/<int:key>")
    @app.get("/drivers/external", defaults={"key": None})
    def driver_page(key):
        if key is None:
            nick = request.args.get("nick", "")
            if not one(
                """SELECT 1 FROM match_drivers d JOIN matches m ON m.id=d.match_id
                WHERE d.nick=? AND d.user_id IS NULL AND m.state IN ('live','finished')""",
                (nick,),
            ):
                abort(404)
            person = None
        else:
            person = get("users", key)
            if person["status"] != "approved":
                abort(404)
            nick = person["nick"]
        history = {}
        for result in rows(
            f"""SELECT * FROM ({RESULTS}) WHERE uid IS ? AND (uid IS NOT NULL OR nick=?)
            ORDER BY time, stamp DESC, game_id DESC, event_id DESC""",
            (key, nick),
        ):
            history.setdefault(result["map"], []).append(result)
        tracks = ordered_maps()
        return render_template(
            "driver.html",
            person=person,
            nick=nick,
            history=history,
            tracks=[m for m in tracks if m["id"] in history],
        )

    @app.get("/maps/<int:key>")
    def map_records(key):
        track = get("maps", key)
        results = rows(
            f"""SELECT * FROM ({RESULTS}) WHERE map=?
            ORDER BY time, stamp DESC, nick, game_id DESC, event_id DESC""",
            (key,),
        )
        ranked = {}
        for result in results:
            identity = result["uid"] or result["nick"]
            best = ranked.setdefault(identity, [])
            if len(best) < 3:
                best.append(result)
        return render_template(
            "map_records.html", track=track, ranked=ranked.values(), results=results
        )
