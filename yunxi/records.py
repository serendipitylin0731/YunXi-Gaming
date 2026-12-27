import json

from flask import abort, render_template

from .core import centiseconds, get, one, ordered_maps, rows, valid_time

CATEGORIES = ("计时", "个人竞速", "组队竞速", "其他")


def sync_times(db, game_id, drivers, times):
    db.execute("DELETE FROM race_times WHERE game_id=?", (game_id,))
    db.executemany(
        """INSERT INTO race_times(game_id,nick,time)
           SELECT g.id,d.nick,? FROM games g JOIN sets s ON s.id=g.stage
           JOIN match_drivers d ON d.match_id=s.match
           WHERE g.id=? AND d.nick=? AND d.user_id IS NOT NULL""",
        [
            (time, game_id, nick)
            for nick, time in zip(drivers, times)
            if time and time != "未完成"
        ],
    )


def migrate(db):
    if "category" in {r["name"] for r in db.execute("PRAGMA table_info(sets)")}:
        # Old versions indexed external drivers too. Keep their original game data.
        db.execute("""DELETE FROM race_times WHERE EXISTS (
            SELECT 1 FROM games g JOIN sets s ON s.id=g.stage
            JOIN match_drivers d ON d.match_id=s.match AND d.nick=race_times.nick
            WHERE g.id=race_times.game_id AND d.user_id IS NULL)""")
        return
    db.execute("ALTER TABLE sets ADD COLUMN category TEXT NOT NULL DEFAULT '其他'")
    db.execute(
        "UPDATE sets SET category=mode WHERE mode IN ('计时','个人竞速','组队竞速')"
    )
    columns = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
    if "city" in columns:
        db.execute("""INSERT OR IGNORE INTO personal_times
            SELECT u.id,m.id,u.city FROM users u JOIN maps m ON m.name='11城' WHERE u.city IS NOT NULL""")
    # Preserve previously registered track times when upgrading older databases.
    if {"ace1", "ace2", "t1", "t2"} <= columns:
        db.execute("""INSERT OR IGNORE INTO personal_times
            SELECT id,ace1,t1 FROM users WHERE ace1 IS NOT NULL AND t1 IS NOT NULL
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
    SELECT d.user_id AS uid,u.nick,g.map,t.time,s.category,m.start AS stamp,m.id AS event_id,g.id AS game_id
    FROM race_times t JOIN games g ON g.id=t.game_id JOIN sets s ON s.id=g.stage
    JOIN matches m ON m.id=s.match JOIN match_drivers d ON d.match_id=m.id AND d.nick=t.nick
    JOIN users u ON u.id=d.user_id
    WHERE m.state IN ('live','finished') AND s.category!='其他' AND d.user_id IS NOT NULL
    UNION ALL
    SELECT e.user,u.nick,w.map,e.time,'计时',e.updated,w.id,0
    FROM entries e JOIN weeks w ON w.id=e.week JOIN users u ON u.id=e.user
    WHERE w.state='open' AND w.map IS NOT NULL AND u.status='approved'
    UNION ALL
    SELECT p.user_id,u.nick,p.map,p.time,'自报','',0,0
    FROM personal_times p JOIN users u ON u.id=p.user_id
"""


TEAM_ALLOWANCE = 50  # hundredths of a second


def city_results(uid):
    return one(
        f"""SELECT min(time) AS best,
            min(CASE WHEN category='自报' THEN time END) AS personal,
            min(CASE WHEN category='个人竞速' THEN time END) AS solo,
            min(CASE WHEN category='组队竞速' THEN time END) AS team
            FROM ({RESULTS}) WHERE uid=? AND map=(SELECT id FROM maps WHERE name='11城')""",
        (uid,),
    )


def city_limit(city):
    limits = []
    for key, label, allowance in (
        ("personal", "上次申报", 0),
        ("solo", "个人竞速最佳", 0),
        ("team", f"组队竞速最佳加 {TEAM_ALLOWANCE / 100:.2f} 秒", TEAM_ALLOWANCE),
    ):
        if valid_time(city[key]):
            limits.append((centiseconds(city[key]) + allowance, label))
    return min(limits, default=(None, None))


def routes(app):
    app.jinja_env.globals.update(categories=CATEGORIES)

    @app.get("/members/<int:key>")
    def driver_page(key):
        person = get("visible_users", key)
        if person["status"] != "approved":
            abort(404)
        history = {}
        for result in rows(
            f"""SELECT * FROM ({RESULTS}) WHERE uid=?
            ORDER BY time, stamp DESC, game_id DESC, event_id DESC""",
            (key,),
        ):
            history.setdefault(result["map"], []).append(result)
        tracks = ordered_maps()
        return render_template(
            "driver.html",
            person=person,
            nick=person["nick"],
            history=history,
            tracks=[m for m in tracks if m["id"] in history],
        )

    @app.get("/maps/<int:key>")
    def map_records(key):
        track = get("maps", key)
        results = rows(
            f"""SELECT * FROM ({RESULTS}) WHERE map=? AND uid IN (SELECT id FROM visible_users)
            ORDER BY time, stamp DESC, nick, game_id DESC, event_id DESC""",
            (key,),
        )
        ranked = {}
        for result in results:
            best = ranked.setdefault(result["uid"], [])
            if len(best) < 3:
                best.append(result)
        return render_template(
            "map_records.html", track=track, ranked=ranked.values(), results=results
        )
