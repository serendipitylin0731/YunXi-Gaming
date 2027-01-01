import hashlib
import json
import re
import unicodedata
from random import Random, choice, shuffle

from flask import (
    Response,
    abort,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from .core import (
    Invalid,
    admin,
    centiseconds,
    date_input,
    field,
    format_time,
    get,
    member,
    num,
    one,
    ordered_maps,
    require_admin,
    rows,
    run,
    timing,
    valid_time,
)
from .posters import REPORT_CARS, poster, poster_size, poster_tracks
from .records import CATEGORIES, TEAM_ALLOWANCE, city_limit, city_results, sync_times

DEFAULT_SIDES = ("蓝队", "红队")


def category(mode):
    value = request.form.get("category", mode if mode in CATEGORIES else "其他")
    if value not in CATEGORIES:
        raise Invalid("请选择成绩类型。")
    return value


def names(key, registered_ids):
    registered = {
        u["id"]: u["nick"]
        for u in rows("SELECT id,nick FROM visible_users WHERE status='approved'")
    }
    selected = [num(value, "注册车手") for value in request.form.getlist(key + "_ids")]
    if not all(uid in registered for uid in selected):
        raise Invalid("请选择已通过审核的注册车手。")
    registered_ids.update({registered[uid]: uid for uid in selected})
    external = field(key, "外部车手", 4000, optional=True)
    return [registered[uid] for uid in selected] + [
        part.strip() for part in re.split(r"[,，、\n]+", external) if part.strip()
    ]


def roster_choices():
    return rows("SELECT id,uid,nick,team FROM visible_users WHERE status='approved' ORDER BY nick,id")


def validate_rosters(players, duel, *, allow_empty=False):
    all_names = players[0] + players[1] if duel else players
    if (
        (not allow_empty and len(all_names) < 2)
        or any(not p or len(p) > 30 for p in all_names)
        or len({unicodedata.normalize("NFKC", name).lower() for name in all_names}) != len(all_names)
        or (duel and not allow_empty and not all(players))
    ):
        raise Invalid("请填写不重复的参赛昵称，每人最多 30 字；双方对战每边至少一人。")
    return all_names


def lineup_choices(match, stage=None):
    if not stage or not stage["lineup"]:
        return match["players"]
    # Keep past appearances on their original side, even after a transfer.
    return [
        [name for name in roster if name not in stage["lineup"][1 - side]]
        + [name for name in stage["lineup"][side] if name not in roster]
        for side, roster in enumerate(match["players"])
    ]


def edit_rosters(match, stages):
    mid = match["id"]
    old = dict(rows("SELECT nick,user_id FROM match_drivers WHERE match_id=?", (mid,)))
    aliases = {uid: name for name, uid in old.items() if uid is not None}
    visible = {p["id"] for p in roster_choices()}
    registered = {}
    requested = [names(f"roster{i}", registered) for i in range(2)]
    validate_rosters(requested, True, allow_empty=True)
    players = []
    bindings = {}
    historical = {n for stage in stages for n in stage["drivers"]}
    missing = (historical | {n for side in match["players"] for n in side}) - old.keys()
    for i, roster in enumerate(requested):
        side = []
        for name in roster:
            uid = registered.get(name)
            # A migrated guest can have a different race name from their account.
            alias = aliases.get(uid, name)
            if alias in missing or (alias in old and old[alias] != uid):
                raise Invalid("该昵称已关联其他参赛身份，请核对名单或使用外部车手迁移。")
            side.append(alias)
            bindings[alias] = uid
        # Do not expose or remove a participant hidden from this editor.
        for name in match["players"][i]:
            if name not in old or (old[name] is not None and old[name] not in visible):
                side.append(name)
        # Retain order for existing drivers so a metadata edit never reshuffles them.
        players.append([n for n in match["players"][i] if n in side]
                       + [n for n in side if n not in match["players"][i]])
    validate_rosters(players, True)
    if players == match["players"]:
        return
    for stage in stages:
        if stage["games"]:
            run("UPDATE sets SET lineup=? WHERE id=? AND lineup IS NULL",
                (json.dumps(stage["lineup"]), stage["id"]))
    for name in old.keys() - bindings.keys() - historical:
        if old[name] is None or old[name] in visible:
            run("DELETE FROM match_drivers WHERE match_id=? AND nick=?", (mid, name))
    g.db.executemany(
        "INSERT INTO match_drivers(match_id,nick,user_id) VALUES(?,?,?)",
        [(mid, name, uid) for name, uid in bindings.items() if name not in old],
    )
    run("UPDATE matches SET players=? WHERE id=?", (json.dumps(players), mid))


def read_lineup(match, stage=None):
    default = scoring_mode(stage) if stage else "points"
    scoring = request.form.get("scoring", default)
    if scoring not in ("points", "hp", "wins"):
        raise Invalid("请选择积分、滴血或胜局制。")
    hp = []
    lineup = []
    for side, roster in enumerate(lineup_choices(match, stage)):
        indices = [
            num(value, "上场选手", 0, len(roster) - 1)
            for value in request.form.getlist(f"lineup{side}")
        ]
        if not indices or len(indices) != len(set(indices)):
            raise Invalid("请为双方各选至少一名上场选手，不能重复。")
        lineup.append([roster[i] for i in indices])
        if scoring == "hp":
            hp.extend(
                num(request.form.get(f"hp{side}_{i}"), "初始血量", 1, 9999)
                for i in indices
            )
    return json.dumps(lineup), json.dumps(hp) if hp else None, scoring == "wins"


def scoring_mode(stage):
    return "hp" if stage["initial_hp"] else "wins" if stage["win_mode"] else "points"


def revise_stage(match, stage):
    lineup, hp, wins = read_lineup(match, stage)
    drivers = [nick for side in json.loads(lineup) for nick in side]
    old = scoring_mode(stage)
    new = "hp" if hp else "wins" if wins else "points"
    for game in stage["games"]:
        gid = game["id"]
        previous = stage["drivers"]
        times = dict(zip(previous, game["times"]))
        if any(time and name not in drivers for name, time in times.items()):
            raise Invalid("移出有成绩的车手前，请先更正对应小局的记录。")
        losses = dict(zip(previous, game["damage"] or []))
        scores = game["scores"]
        if old != new:
            backup = losses if old == "hp" else scores
            run(
                "INSERT OR REPLACE INTO saved_round_scores(game_id,mode,data) VALUES(?,?,?)",
                (gid, old, json.dumps(backup)),
            )
            if new == "wins":
                side = num(request.form.get(f"win_{gid}"), "小局胜方", 0, 1)
                scores = [1 - side, side]
            elif new == "points":
                scores = [
                    num(request.form.get(f"points_{gid}_{i}"), "小局积分", -9999, 9999)
                    for i in range(2)
                ]
            else:
                scores = [0, 0]
                losses = {
                    name: num(request.form.get(f"loss_{gid}_{i}"), "扣血量", 0, 9999)
                    for i, name in enumerate(previous) if times.get(name)
                }
        damage = [losses.get(name, 0) for name in drivers] if hp else None
        run(
            "UPDATE games SET times=?,scores=?,damage=? WHERE id=?",
            (json.dumps([times.get(name, "") for name in drivers]) if times else None,
             json.dumps(scores), json.dumps(damage) if hp else None, gid),
        )
    run("UPDATE sets SET lineup=?,initial_hp=?,win_mode=? WHERE id=?",
        (lineup, hp, wins, stage["id"]))


def read_scores(stage, duel, results):
    if stage["win_mode"]:
        winners = request.form.getlist("round_winner")
        if len(winners) != 1 or winners[0] not in ("0", "1"):
            raise Invalid("请选择本小局的胜方。")
        return [1, 0] if winners[0] == "0" else [0, 1]
    if stage["initial_hp"]:
        return [0, 0]
    return [
        num(request.form.get(f"score{i}") or 0, "积分变化", -9999, 9999)
        if duel or results[i]
        else 0
        for i in range(2 if duel else len(results))
    ]


def read_damage(results):
    losses = []
    for i, result in enumerate(results):
        loss = num(request.form.get(f"damage{i}") or 0, "扣血量", 0, 9999)
        if loss and not result:
            raise Invalid("未上场的车手不能扣血，请先填写成绩或未完成。")
        losses.append(loss)
    return json.dumps(losses)


def apply_health(stage):
    # Replaying the rounds also handles corrections and deleted games.
    hp = stage["initial_hp"].copy()
    split = len(stage["lineup"][0])
    stage["totals"] = [0, 0]
    for game in stage["games"]:
        game["damage"] = json.loads(game["damage"])
        # Credit the opposing side only for HP actually lost, even after a knockout.
        losses = [min(left, loss) for left, loss in zip(hp, game["damage"])]
        hp = [left - loss for left, loss in zip(hp, losses)]
        game["losses"] = [(i, loss) for i, loss in enumerate(losses) if loss]
        stage["totals"][0] += sum(losses[split:])
        stage["totals"][1] += sum(losses[:split])
    stage["remaining_hp"] = hp


def city_warnings(mid, map_id, stage, results):
    """Compare with the pre-edit limit, including the round being corrected."""
    category = stage["category"]
    if category not in ("个人竞速", "组队竞速") or not one(
        "SELECT 1 FROM maps WHERE id=? AND name='11城'", (map_id,)
    ):
        return []
    drivers = dict(rows(
        """SELECT d.nick,u.id FROM match_drivers d JOIN visible_users u ON u.id=d.user_id
           WHERE d.match_id=? AND u.status='approved'""", (mid,)
    ))
    alerts = []
    allowance = TEAM_ALLOWANCE if category == "组队竞速" else 0
    for nick, time in zip(stage["drivers"], results):
        if nick not in drivers or not valid_time(time):
            continue
        uid = drivers[nick]
        city = city_results(uid)
        if not valid_time(city["personal"]):
            continue
        limit, _ = city_limit(city)
        actual = centiseconds(time)
        if actual + allowance < limit:
            alerts.append((uid, city["personal"], time, category,
                           format_time(actual + allowance)))
    return alerts


def read_times(drivers):
    if not drivers:
        raise Invalid("请先确定本大局的上场选手。")
    results = []
    for i, driver in enumerate(drivers):
        value = field(f"time{i}", driver + "的成绩", 7, optional=True)
        results.append(value if value in ("", "未完成") else timing(f"time{i}")[0])
    if not 1 <= sum(bool(value) for value in results) <= 6:
        raise Invalid("每小局请录入 1 至 6 名上场选手的成绩。")
    return results


def ranked_drivers(times):
    # The stored M.SS.CC times have fixed width. Keep the roster order for ties.
    return sorted(
        (i for i, value in enumerate(times) if value),
        key=lambda i: (times[i] == "未完成", times[i]),
    )


def gaps(times, places):
    result = {}
    best = None
    for i in places:
        if times[i] == "未完成":
            continue
        minutes, seconds, cents = map(int, times[i].split("."))
        ticks = (60 * minutes + seconds) * 100 + cents
        if best is None:
            best = ticks
        else:
            result[i] = f"+{(ticks - best) / 100:.2f} 秒"
    return result


def stage_data(mid):
    stages = []
    for row in rows("SELECT * FROM sets WHERE match=? ORDER BY id", (mid,)):
        stage = dict(row)
        stage["games"] = []
        for game in rows(
            "SELECT g.*,m.image,m.name,m.stars FROM games g JOIN maps m ON g.map=m.id WHERE g.stage=? ORDER BY g.id",
            (row["id"],),
        ):
            record = dict(game)
            record["scores"] = json.loads(record["scores"])
            record["times"] = json.loads(record["times"]) if record["times"] else []
            record["places"] = ranked_drivers(record["times"])
            record["gaps"] = gaps(record["times"], record["places"])
            stage["games"].append(record)
        stages.append(stage)
    return stages


def snapshot(mid):
    m = dict(get("matches", mid))
    if m["state"] == "deleted":
        abort(404)
    for k in ("players", "sides", "pool", "ranking"):
        if m[k]:
            m[k] = json.loads(m[k])
    if m["kind"] == "duel":
        for i, old in enumerate(("A 队", "B 队")):
            if m["sides"][i] == old:
                m["sides"][i] = DEFAULT_SIDES[i]
    stages = stage_data(mid)
    width = 2 if m["kind"] == "duel" else len(m["players"])
    overall = [0] * width
    for s in stages:
        if m["kind"] == "duel":
            # Historical games were recorded before per-set lineups existed.
            s["lineup"] = (
                json.loads(s["lineup"])
                if s["lineup"]
                else (m["players"] if s["games"] else [])
            )
            s["drivers"] = [name for side in s["lineup"] for name in side]
        else:
            s["drivers"] = m["players"]
        if s["initial_hp"]:
            s["initial_hp"] = json.loads(s["initial_hp"])
            apply_health(s)
        elif s["win_mode"]:
            # Rebuild running wins so editing/deleting a round updates later cards.
            s["totals"] = [0, 0]
            for game in s["games"]:
                game["round_winner"] = game["scores"].index(1)
                s["totals"][game["round_winner"]] += 1
                game["cumulative"] = s["totals"].copy()
        else:
            s["totals"] = [sum(r["scores"][i] for r in s["games"]) for i in range(width)]
        if m["kind"] == "duel" and s["winner"] is not None:
            overall[s["winner"]] += 1
        elif m["kind"] == "ffa":
            overall = s["totals"]
    return m, stages, overall


def mask_hidden_drivers(m, stages):
    # Keep the real lineup for score updates and version checks.
    hidden = rows(
        """SELECT d.nick FROM match_drivers d JOIN users u ON u.id=d.user_id
           LEFT JOIN former_drivers f ON f.match_id=d.match_id AND f.nick=d.nick
           WHERE d.match_id=? AND d.user_id NOT IN (SELECT id FROM visible_users)
             AND (f.match_id IS NULL OR u.system_only=1 OR u.status!='approved')
           ORDER BY d.nick""",
        (m["id"],),
    )
    if not hidden:
        return
    aliases = {r["nick"]: f"匿名车手 {i}" for i, r in enumerate(hidden, 1)}

    def masked(names):
        return [aliases.get(name, name) for name in names]

    if m["kind"] == "duel":
        m["players"] = [masked(side) for side in m["players"]]
        for stage in stages:
            stage["lineup"] = [masked(side) for side in stage["lineup"]]
    else:
        m["players"] = masked(m["players"])
    for stage in stages:
        stage["drivers"] = masked(stage["drivers"])


def read_pool(use_all=False):
    catalog = {m["id"] for m in rows("SELECT id FROM maps")}
    pool = catalog if use_all else {num(k, "地图") for k in request.form.getlist("pool")}
    if not pool or not pool <= catalog:
        raise Invalid("图池至少需要一张有效赛道，请重新选择。")
    return json.dumps(sorted(pool))


def editable(m):
    if not g.user or g.user["status"] != "approved" or not g.user["city"]:
        return False
    if admin() or g.user["id"] == m["owner"]:
        return True
    return (
        m["state"] in ("live", "finished")
        and one(
            "SELECT 1 FROM match_recorders WHERE match_id=? AND user_id=?",
            (m["id"], g.user["id"]),
        )
        is not None
    )


def update_recorder(match, action):
    require_admin()
    if match["state"] not in ("live", "finished"):
        raise Invalid("当前比赛无法调整记分权限。")
    uid = num(request.form.get("user"), "记分员")
    params = (match["id"], uid)
    if action == "grant_recorder":
        target = get("visible_users", uid)
        if uid == match["owner"] or target["admin_role"]:
            raise Invalid("管理员和发起人已有记分权限。")
        if target["status"] != "approved" or not target["city"]:
            raise Invalid("请选择已审核且完成成绩登记的成员。")
        run(
            "INSERT OR IGNORE INTO match_recorders(match_id,user_id) VALUES(?,?)",
            params,
        )
        flash("已授予本场记分权限。")
    else:
        run("DELETE FROM match_recorders WHERE match_id=? AND user_id=?", params)
        flash("已撤销本场记分授权。")


def report_parts(m, stages):
    """Use stable initial artwork for finished matches, including older results."""
    parts = {}
    if m["kind"] == "ffa" or len(stages) > 1:
        parts["summary"] = ("总战报", None)
    if m["kind"] == "duel":
        for number, stage in enumerate(stages, 1):
            parts[str(stage["id"])] = (f"第 {number} 大局海报", stage)
    rng = Random(f"{m['id']}-{m['start']}")
    cars = list(range(len(REPORT_CARS)))
    rng.shuffle(cars)
    overrides = {
        row["part"]: row for row in rows(
            "SELECT part,car,track FROM poster_artwork WHERE match_id=?", (m["id"],)
        )
    }
    reports = {}
    for i, (part, (name, stage)) in enumerate(parts.items()):
        count = len(poster_tracks(stages, stage))
        car, track = cars[i % len(cars)], rng.randrange(count)
        if part in overrides:
            car = overrides[part]["car"] % len(cars)
            track = overrides[part]["track"] % count
        reports[part] = {"name": name, "stage": stage, "car": car, "track": track, "count": count}
    return reports


def refresh_artwork(key, part, reports):
    current = reports[part]
    used = {report["car"] for report in reports.values()}
    cars = [i for i in range(len(REPORT_CARS)) if i not in used]
    if not cars:
        cars = [i for i in range(len(REPORT_CARS)) if i != current["car"]]
    tracks = [i for i in range(current["count"]) if i != current["track"]]
    car = choice(cars) if cars else current["car"]
    track = choice(tracks) if tracks else 0
    run(
        "INSERT OR REPLACE INTO poster_artwork(match_id,part,car,track) VALUES(?,?,?,?)",
        (key, part, car, track),
    )
    return car, track


def edit_match(m, stages):
    title = field("name", "比赛名称") if "name" in request.form else m["name"]
    start = date_input("start") if "start" in request.form else m["start"]
    sides = list(m["sides"])
    mode = m["mode"]
    if m["kind"] == "duel":
        if any(key in request.form for key in ("roster0", "roster1", "roster0_ids", "roster1_ids")):
            edit_rosters(m, stages)
        for i in range(2):
            if f"side{i}" in request.form:
                sides[i] = field(f"side{i}", "队名", 30)
    elif "mode" in request.form:
        mode = field("mode", "模式名称")
        run("UPDATE sets SET mode=? WHERE match=?", (mode, m["id"]))

    # The initial artwork is seeded by the original start time.
    if start != m["start"] and m["state"] == "finished":
        g.db.executemany(
            "INSERT OR IGNORE INTO poster_artwork(match_id,part,car,track) VALUES(?,?,?,?)",
            [(m["id"], part, art["car"], art["track"])
             for part, art in report_parts(m, stages).items()],
        )
    run(
        "UPDATE matches SET name=?,start=?,sides=?,mode=? WHERE id=?",
        (title, start, json.dumps(sides), mode, m["id"]),
    )


def match_covers(races, previous):
    """Prefer tracks actually raced, and reserve distinct images across the directory."""
    catalog = dict(rows("SELECT id,image FROM maps"))
    recent = {image for key, image in catalog.items() if str(key) in previous}
    candidates = {}
    for race in races:
        images = list(dict.fromkeys(catalog[k] for k in json.loads(race["played"])))
        shuffle(images)
        images.sort(key=lambda image: image in recent)
        candidates[race["id"]] = images

    # When two matches need the same image, try moving its owner to another
    # track it played before falling back to a decorative cover.
    owners = {}

    def assign(key, seen):
        for image in candidates[key]:
            if image in seen:
                continue
            seen.add(image)
            if image not in owners or assign(owners[image], seen):
                owners[image] = key
                return True
        return False

    for key in sorted(candidates, key=lambda k: len(candidates[k])):
        assign(key, set())
    covers = {key: image for image, key in owners.items()}
    unused = set(catalog.values()) - owners.keys()
    for race in races:
        key = race["id"]
        if key in covers:
            continue
        if not unused:
            unused = set(catalog.values())
        pool = {catalog[k] for k in json.loads(race["pool"]) if k in catalog}
        options = unused & pool or unused
        covers[key] = choice(tuple(options - recent or options))
        unused.remove(covers[key])

    image_ids = {image: str(key) for key, image in catalog.items()}
    for race in races:
        race["cover"] = covers[race["id"]]
    # Only IDs from the catalog enter the cookie. Bound it for very large directories.
    return ".".join(image_ids[image] for image in set(covers.values()))[:2000]


def routes(app):
    @app.get("/matches")
    def matches_page():
        uid = g.user["id"] if g.user else 0
        races = rows(
            """SELECT m.*,coalesce(u.nick,'匿名车手') nick,
                      (SELECT json_group_array(DISTINCT g.map) FROM sets s JOIN games g ON g.stage=s.id
                       WHERE s.match=m.id) played
               FROM matches m LEFT JOIN visible_users u ON u.id=m.owner
               WHERE m.state!='deleted' AND (m.state IN ('live','finished') OR m.owner=? OR ?)
               ORDER BY m.start DESC,m.id DESC""",
            (uid, admin()),
        )
        if not races:
            return render_template("matches.html", races=[])
        races = [dict(r) for r in races]
        previous = set(request.cookies.get("yunxi.covers", "").split("."))
        covers = match_covers(races, previous)
        response = current_app.make_response(render_template("matches.html", races=races))
        response.set_cookie(
            "yunxi.covers", covers, path="/matches",
            secure=current_app.config["SESSION_COOKIE_SECURE"], httponly=True, samesite="Lax",
        )
        return response

    @app.post("/matches")
    @app.route("/matches/new", methods=["GET", "POST"])
    def new_match():
        require_admin()
        if request.method == "POST":
            kind = request.form.get("kind")
            if kind not in ("duel", "ffa"):
                abort(400)
            title, start = field("name", "比赛名称"), date_input("start")
            mode = field("mode", "模式名称") if kind == "ffa" else ""
            registered_ids = {}
            sides = []
            if kind == "duel":
                sides = [
                    field("side0", "队名", 30, True) or DEFAULT_SIDES[0],
                    field("side1", "队名", 30, True) or DEFAULT_SIDES[1],
                ]
                players = [
                    names("roster0", registered_ids),
                    names("roster1", registered_ids),
                ]
            else:
                players = names("players", registered_ids)
            all_names = validate_rosters(players, kind == "duel")
            pool = read_pool(request.form.get("pool_mode") == "all")
            mid = run(
                "INSERT INTO matches(owner,name,start,kind,target,sides,players,pool,mode,state) VALUES(?,?,?,?,?,?,?,?,?,'live')",
                (
                    g.user["id"],
                    title,
                    start,
                    kind,
                    0,  # Legacy NOT NULL column. Matches have no score limit.
                    json.dumps(sides),
                    json.dumps(players),
                    pool,
                    mode,
                ),
            ).lastrowid
            g.db.executemany(
                "INSERT INTO match_drivers VALUES(?,?,?)",
                [(mid, name, registered_ids.get(name)) for name in all_names],
            )
            if kind == "ffa":
                run(
                    "INSERT INTO sets(match,mode,category) VALUES(?,?,?)",
                    (mid, mode, category(mode)),
                )
                flash("比赛已发起，可以开始记分。")
            else:
                flash("比赛已发起。请点击「新增大局」设置第一大局。")
            return redirect(url_for("match_page", key=mid))
        return render_template(
            "new_match.html",
            default_sides=DEFAULT_SIDES,
            maps=ordered_maps(),
            nicks=roster_choices(),
        )

    @app.route("/matches/<int:key>", methods=["GET", "POST"])
    def match_page(key):
        m, stages, overall = snapshot(key)
        bindings = dict(rows(
            "SELECT nick,user_id FROM match_drivers WHERE match_id=? ORDER BY nick", (key,)
        ))
        version = hashlib.sha256(json.dumps([m, stages, bindings]).encode()).hexdigest()
        can = editable(m)
        can_edit_match = m["state"] in ("live", "finished") and (
            admin() or m["owner"] == g.user["id"]
        )
        ready = m["kind"] == "duel" and m["state"] in ("live", "finished") and all(
            s["winner"] is not None and s["games"] for s in stages
        )
        if m["state"] in ("pending", "rejected") and not can:
            abort(403)
        if request.method == "POST":
            member()
            if not can:
                abort(403)
            action = request.form.get("action")
            if action == "edit_match" and not can_edit_match:
                abort(403)
            if action in ("grant_recorder", "revoke_recorder"):
                update_recorder(m, action)
                return redirect(
                    url_for("match_page", key=key, recorders=1, _anchor="recorders"),
                    code=303,
                )
            if action == "delete":
                require_admin()
                if request.form.get("version") != version:
                    raise Invalid("赛况已更新，请核对后再删除。")
                run(
                    "DELETE FROM games WHERE stage IN (SELECT id FROM sets WHERE match=?)",
                    (key,),
                )
                run("DELETE FROM sets WHERE match=?", (key,))
                run("DELETE FROM poster_artwork WHERE match_id=?", (key,))
                run("DELETE FROM match_drivers WHERE match_id=?", (key,))
                run("DELETE FROM match_recorders WHERE match_id=?", (key,))
                # Keep the ID reserved so old links cannot point at a new match.
                run(
                    """UPDATE matches SET state='deleted',name='',start='',mode='',
                       sides='[]',players='[]',pool='[]',ranking=NULL WHERE id=?""",
                    (key,),
                )
                flash("比赛已删除。")
                return redirect(url_for("matches_page"), code=303)
            if action in ("approve", "reject"):
                abort(403)
            if m["state"] not in ("live", "finished"):
                raise Invalid("当前比赛无法记分。")
            elif request.form.get("version") != version:
                raise Invalid("赛况已更新，请核对最新记录后再提交。")
            elif action == "edit_match":
                edit_match(m, stages)
                flash("比赛信息已更新。")
            elif action == "update_pool":
                run("UPDATE matches SET pool=? WHERE id=?", (read_pool(), key))
                flash("比赛图池已更新，已记录的小局保持不变。")
            elif action == "finish":
                if m["kind"] == "duel":
                    if not stages or not ready:
                        raise Invalid("请先完成所有大局的记分和判胜。")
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
                    if not ready:
                        raise Invalid("请先记录已有大局的成绩并判胜。")
                    lineup, hp, win_mode = read_lineup(m)
                    mode = field("mode", "大局名称", optional=True) or f"第 {len(stages) + 1} 大局"
                    run(
                        "INSERT INTO sets(match,mode,lineup,category,initial_hp,win_mode) VALUES(?,?,?,?,?,?)",
                        (key, mode, lineup, category(mode), hp, win_mode),
                    )
                else:
                    sid = num(request.form.get("stage"), "大局")
                    stage = next((s for s in stages if s["id"] == sid), None)
                    if stage is None:
                        abort(404)
                    if action == "lineup" and m["kind"] == "duel":
                        if stage["games"]:
                            raise Invalid("已有小局记录，不能更改上场选手或计分模式。")
                        lineup, hp, win_mode = read_lineup(m, stage)
                        run(
                            "UPDATE sets SET lineup=?,initial_hp=?,win_mode=? WHERE id=?",
                            (lineup, hp, win_mode, sid),
                        )
                    elif action in ("add_game", "edit_game", "remove_game"):
                        if action != "add_game":
                            gid = num(request.form.get("game"), "小局")
                            original = next((r for r in stage["games"] if r["id"] == gid), None)
                            if original is None:
                                abort(404)
                        if action == "remove_game":
                            run("DELETE FROM games WHERE id=?", (gid,))
                        else:
                            map_id = num(request.form.get("map"), "赛道")
                            if map_id not in m["pool"] and not (
                                action == "edit_game" and map_id == original["map"]
                            ):
                                raise Invalid("该赛道不在本场图池内。")
                            results = read_times(stage["drivers"])
                            alerts = city_warnings(key, map_id, stage, results)
                            times = json.dumps(results)
                            damage = read_damage(results) if stage["initial_hp"] else None
                            scores = json.dumps(read_scores(stage, m["kind"] == "duel", results))
                            if action == "add_game":
                                gid = run(
                                    "INSERT INTO games(stage,map,scores,times,damage) VALUES(?,?,?,?,?)",
                                    (sid, map_id, scores, times, damage),
                                ).lastrowid
                            else:
                                run(
                                    "UPDATE games SET map=?,scores=?,times=?,damage=? WHERE id=?",
                                    (map_id, scores, times, damage, gid),
                                )
                            sync_times(g.db, gid, stage["drivers"], results)
                            if alerts:
                                session["city_warning"] = (g.user["id"], key, alerts)
                        if action == "remove_game" and len(stage["games"]) == 1:
                            run(
                                "UPDATE sets SET winner=NULL,lineup=coalesce(lineup,?) WHERE id=?",
                                (
                                    json.dumps(stage["lineup"])
                                    if m["kind"] == "duel"
                                    else None,
                                    sid,
                                ),
                            )
                    elif action == "set_winner" and m["kind"] == "duel":
                        if not stage["games"]:
                            raise Invalid("请先记录本大局的小局成绩。")
                        winner = num(request.form.get("winner"), "胜方", 0, 1)
                        run("UPDATE sets SET winner=? WHERE id=?", (winner, sid))
                        flash(f"已记录大局胜方：{m['sides'][winner]}。")
                    elif action == "rename_set":
                        if m["kind"] == "duel" and "scoring" in request.form:
                            revise_stage(m, stage)
                        run(
                            "UPDATE sets SET mode=?,category=? WHERE id=?",
                            (
                                field("mode", "模式名称"),
                                category(stage["category"]),
                                sid,
                            ),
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
                    # Only an incomplete stage invalidates a manually confirmed result.
                    if action == "add_set" or (action == "remove_game" and len(stage["games"]) == 1):
                        run("UPDATE matches SET state='live',ranking=NULL WHERE id=?", (key,))
                        flash("当前大局尚未完成，比赛已恢复进行中。请补录后重新完赛。")
                    elif action in ("add_game", "edit_game", "remove_game", "rename_set"):
                        decision = "大局胜方" if m["kind"] == "duel" else "最终排名"
                        flash(f"战况已更新，已保留原{decision}，请核对。")
            anchor = f"game-{gid}" if action in ("add_game", "edit_game") else None
            if action == "remove_game":
                anchor = f"stage-{sid}"
            return redirect(url_for("match_page", key=key, _anchor=anchor))
        warnings = []
        notice = session.pop("city_warning", None)
        if notice and can and notice[:2] == (g.user["id"], key):
            for uid, reported, actual, kind, bound in notice[2]:
                driver = one("SELECT nick FROM visible_users WHERE id=?", (uid,))
                if driver:
                    diff = (centiseconds(reported) - centiseconds(actual)) / 100
                    warnings.append((uid, driver["nick"], reported, actual, kind, bound, f"{diff:.2f}"))
        saved = {}
        if can and m["kind"] == "duel":
            for row in rows(
                """SELECT b.* FROM saved_round_scores b JOIN games g ON g.id=b.game_id
                   JOIN sets s ON s.id=g.stage WHERE s.match=?""", (key,)
            ):
                saved.setdefault(row["game_id"], {})[row["mode"]] = json.loads(row["data"])
        rosters = []
        choices = []
        if can_edit_match and m["kind"] == "duel":
            choices = roster_choices()
            by_id = {p["id"]: p for p in choices}
            for side in m["players"]:
                selected = [by_id[bindings[n]] for n in side if bindings.get(n) in by_id]
                guests = [n for n in side if n in bindings and bindings[n] is None]
                rosters.append({"selected": selected, "guests": guests,
                                "locked": len(side) - len(selected) - len(guests)})
        mask_hidden_drivers(m, stages)
        catalog = ordered_maps()
        pool = [p for p in catalog if p["id"] in m["pool"]]
        can_update_pool = can and m["state"] in ("live", "finished")
        recorded = {game["map"] for stage in stages for game in stage["games"]}
        labels = m["sides"] if m["kind"] == "duel" else m["players"]
        order = m["ranking"] or sorted(range(len(overall)), key=lambda i: -overall[i])
        recorders = []
        candidates = []
        if admin() and m["state"] in ("live", "finished"):
            recorders = rows(
                """SELECT u.id,u.nick FROM match_recorders r
                JOIN visible_users u ON u.id=r.user_id WHERE r.match_id=? ORDER BY u.nick,u.id""",
                (key,),
            )
            candidates = rows(
                """SELECT id,nick FROM visible_users WHERE status='approved'
                AND city IS NOT NULL AND city!='' AND admin_role='' AND id!=?
                AND id NOT IN (SELECT user_id FROM match_recorders WHERE match_id=?)
                ORDER BY nick,id""",
                (m["owner"], key),
            )
        return render_template(
            "match.html",
            m=m,
            can_add_stage=can and ready,
            saved=saved,
            warnings=warnings,
            scoring_mode=scoring_mode,
            stages=stages,
            overall=overall,
            can=can,
            registered={
                r["alias"]: r for r in rows(
                    """SELECT d.nick AS alias,u.id,u.nick FROM match_drivers d
                       JOIN visible_users u ON d.user_id=u.id WHERE d.match_id=?""", (key,)
                )
            },
            recorders=recorders,
            candidates=candidates,
            version=version,
            pool=pool,
            can_update_pool=can_update_pool,
            can_edit_match=can_edit_match,
            lineup_choices=lineup_choices,
            rosters=rosters,
            nicks=choices,
            picker_maps=catalog if can_update_pool else [
                p for p in catalog if p["id"] in m["pool"] or p["id"] in recorded
            ],
            labels=labels,
            order=order,
        )

    @app.route("/matches/<int:key>/posters", methods=["GET", "POST"])
    def match_posters(key):
        system = admin() and g.user["admin_role"] == "system"
        if request.method == "POST" and not system:
            abort(403)
        m, stages, _ = snapshot(key)
        if m["state"] != "finished":
            abort(404)
        reports = report_parts(m, stages)
        if request.method == "POST":
            part = request.form.get("part")
            if part not in reports:
                abort(404)
            car, track = refresh_artwork(key, part, reports)
            if request.accept_mimetypes.best == "application/json":
                return {"src": url_for("race_poster", key=key, part=part, v=f"{car}-{track}")}
            return redirect(url_for("match_posters", key=key, _anchor=f"poster-{part}"), code=303)
        for report in reports.values():
            report["size"] = poster_size(m, stages, report["stage"])
        return render_template("match_posters.html", m=m, reports=reports, system=system)

    @app.get("/matches/<int:key>/posters/<part>.png")
    def race_poster(key, part):
        m, stages, overall = snapshot(key)
        if m["state"] != "finished":
            abort(404)
        report = report_parts(m, stages).get(part)
        if not report:
            abort(404)
        mask_hidden_drivers(m, stages)
        image = poster(
            m, stages, overall, report["stage"],
            car=report["car"], track=report["track"],
        )
        return Response(image, mimetype="image/png")
