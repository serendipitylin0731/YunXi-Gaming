import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from yunxi import create_app
from yunxi.core import connect


def photo(color="green"):
    data = io.BytesIO()
    Image.new("RGB", (100, 48), color).save(data, "PNG")
    data.seek(0)
    return data, "result.png"


class Workflows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = create_app(temp.name)
        self.app.config["TESTING"] = True
        self.db = connect(Path(temp.name) / "yunxi.sqlite3")
        self.addCleanup(self.db.close)
        runner = self.app.test_cli_runner()
        result = runner.invoke(
            args=["create-admin", "--uid", "1001", "--nick", "队务"],
            input="club-test-1001\nclub-test-1001\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.admin = self.login("1001")
        self.profile(self.admin)

    def login(self, uid):
        client = self.app.test_client()
        client.get("/login")
        self.post(client, "/login", uid=uid, password="club-test-" + uid)
        client.get("/account")
        return client

    def post(self, client, path, **data):
        if path.startswith("/matches/") and "version" not in data:
            page = client.get(path).get_data(as_text=True)
            match = re.search(r'name="version"\s+value="([0-9a-f]+)"', page)
            if match:
                data["version"] = match.group(1)
        with client.session_transaction() as session:
            data["_csrf"] = session["csrf"]
        return client.post(path, data=data)

    def scalar(self, sql, *args):
        return self.db.execute(sql, args).fetchone()[0]

    def profile(self, client):
        return self.post(
            client,
            "/account",
            city="1.32.00",
            ace1="1",
            ace2="2",
            t1="1.15.10",
            t2="1.45.29",
        )

    def register(self, uid, nick):
        guest = self.app.test_client()
        guest.get("/register")
        self.post(guest, "/register", uid=uid, nick=nick, password="club-test-" + uid)
        return self.scalar("SELECT id FROM users WHERE uid=?", uid)

    def person(self, uid, nick):
        key = self.register(uid, nick)
        self.post(self.admin, "/team", action="approve_user", user=key)
        client = self.login(uid)
        self.profile(client)
        return key, client

    def test_track_pickers_reflect_the_current_weekly_pool(self):
        account = self.admin.get("/account").get_data(as_text=True)
        self.assertRegex(account, r'name="city"\s+placeholder="1\.46\.38"')
        self.assertNotIn('data-name="11城"', account)
        self.post(self.admin, "/weeks", title="本周图池", deadline="2099-12-15T20:00")
        self.db.executemany(
            "INSERT INTO draws(week,map) VALUES(1,?)", [(1,), (2,), (3,)]
        )
        self.post(self.admin, "/maps", action="edit", map=2, tag="水图")
        week = self.admin.get("/weeks/1").get_data(as_text=True)
        self.assertIn('name="choice"', week)
        self.assertIn('data-name="荒墟日月"', week)
        self.assertIn('data-name="天工水城"', week)
        self.assertNotIn('data-name="八闽山海"', week)
        self.assertIn("八闽山海", week)  # Past draws still list the reclassified track.

    def test_access_and_team_transfers(self):
        key = self.register("1002", "新车手")
        waiting = self.login("1002")
        self.assertEqual(self.profile(waiting).status_code, 403)
        self.assertEqual(
            self.post(waiting, "/team", action="approve_user", user=key).status_code,
            403,
        )
        self.post(self.admin, "/team", action="approve_user", user=key)
        self.assertEqual(
            self.post(waiting, "/team", action="apply", team=2).status_code, 403
        )
        self.profile(waiting)
        examiner_id, examiner = self.person("1003", "考官")
        self.post(
            self.admin,
            "/team",
            action="assign",
            user=examiner_id,
            role="examiner",
            team=1,
        )
        self.post(waiting, "/team", action="apply", team=2)
        item = self.scalar("SELECT id FROM requests")
        self.post(examiner, "/team", action="accept", item=item)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", key), 2)
        self.assertEqual(
            self.post(examiner, "/team", action="remove", user=key).status_code, 403
        )
        captain_id, captain = self.person("1004", "一队队长")
        self.post(
            self.admin,
            "/team",
            action="assign",
            user=captain_id,
            team=1,
            role="captain",
        )
        self.post(captain, "/team", action="invite", user=key, team=1)
        invite = self.scalar("SELECT id FROM requests WHERE kind='invite'")
        self.assertEqual(
            self.post(examiner, "/team", action="accept", item=invite).status_code, 403
        )
        self.post(waiting, "/team", action="accept", item=invite)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", key), 1)
        self.post(captain, "/team", action="remove", user=key)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", key), 0)
        self.post(
            self.admin, "/team", action="assign", user=captain_id, team=1, role="admin"
        )
        self.assertEqual(
            self.post(
                captain, "/team", action="assign", user=key, team=1, role="admin"
            ).status_code,
            403,
        )
        self.assertEqual(
            captain.post("/team", data={"action": "approve_user"}).status_code, 400
        )

    def test_catalog_and_announcements(self):
        self.assertEqual(self.scalar("SELECT count(*) FROM maps"), 140)
        self.assertEqual(
            self.scalar("SELECT name FROM maps ORDER BY id LIMIT 1"), "荒墟日月"
        )
        self.post(
            self.admin,
            "/maps",
            action="add",
            name="车队自定义",
            stars=4,
            tag="水图",
            photo=photo(),
        )
        self.assertIn("车队自定义", self.admin.get("/maps").get_data(as_text=True))
        self.post(
            self.admin, "/maps", action="bulk", tag="水图", names="荒墟日月，11城"
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM maps WHERE tag='水图'"), 2)
        self.post(self.admin, "/maps", action="bulk", tag="水图", names="不存在")
        self.assertEqual(self.scalar("SELECT count(*) FROM maps WHERE tag='水图'"), 2)
        self.post(
            self.admin, "/announcements", title="练习日", body="周末集合", photo=photo()
        )
        self.assertIn("练习日", self.admin.get("/").get_data(as_text=True))
        pic = self.scalar("SELECT photo FROM news")
        self.assertEqual(self.admin.get(f"/media/{pic}").mimetype, "image/webp")

    def test_week_vote_replacement_ranking_and_raffle(self):
        _, member = self.person("1002", "云曦")
        self.post(self.admin, "/weeks", title="周末计时", deadline="2099-12-15T20:00")
        path = "/weeks/1"
        for idx in (0, 1, 1):
            with patch(
                "yunxi.weeks.secrets.choice",
                side_effect=lambda pool, index=idx: pool[index],
            ):
                self.post(self.admin, path, action="draw")
        draws = self.db.execute("SELECT map FROM draws").fetchall()
        self.assertEqual(len(draws), 3)
        choices = [draws[0][0], draws[1][0]]
        self.post(self.admin, path, action="poll", choice=choices)
        self.post(member, path, action="vote", choice=choices[1])
        self.post(member, path, action="vote", choice=choices[0])
        self.assertEqual(self.scalar("SELECT sum(votes) FROM options"), 1)
        self.post(self.admin, path, action="finalize", map=choices[0])
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "vote")
        self.post(self.admin, path, action="finalize", map=choices[1])
        self.post(member, path, action="submit", time="2.01.03", photo=photo())
        last = self.scalar("SELECT photo FROM entries")
        self.post(member, path, action="submit", time="1.20.03", photo=photo("red"))
        self.assertEqual(self.admin.get(f"/media/{last}").status_code, 404)
        self.post(self.admin, path, action="submit", time="1.21.01", photo=photo())
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 2)
        self.assertEqual(
            self.scalar("SELECT time FROM entries ORDER BY ticks"), "1.20.03"
        )
        self.assertIn("1.20.03", self.admin.get("/").get_data(as_text=True))
        self.post(self.admin, path, action="raffle", lo=1, hi=2, count=1)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 0)
        self.db.execute("UPDATE weeks SET deadline='2001-01-01T00:00:00'")
        self.post(member, path, action="submit", time="0.30.00", photo=photo())
        self.assertEqual(
            self.scalar("SELECT time FROM entries ORDER BY ticks"), "1.20.03"
        )
        for _ in range(3):
            self.post(self.admin, path, action="raffle", lo=1, hi=2, count=1)
        self.assertEqual(self.scalar("SELECT count(DISTINCT user) FROM prizes"), 2)
        self.assertEqual(self.scalar("SELECT max(round) FROM prizes"), 2)

    def test_duel_corrections_and_posters(self):
        _, host = self.person("1002", "发起人")
        self.post(
            host,
            "/matches",
            kind="duel",
            name="秋季挑战",
            start="2026-12-10T20:00",
            mode="竞速",
            roster0="外援甲",
            roster1="外援乙",
            target=2,
            pool_mode="custom",
            pool=[1, 2],
        )
        p = "/matches/1"
        self.assertEqual(self.post(host, p, action="approve").status_code, 403)
        self.post(self.admin, p, action="approve")
        self.post(
            host,
            p,
            action="add_game",
            stage=1,
            map=1,
            score0=5,
            score1=5,
            version="expired",
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 0)
        for stage in (1, 2):
            self.post(
                host, p, action="add_game", stage=stage, map=3, score0=1, score1=0
            )
            self.post(
                host, p, action="add_game", stage=stage, map=1, score0=3, score1=2
            )
            self.post(host, p, action="set_winner", stage=stage, winner=0)
            if stage == 1:
                self.post(host, p, action="add_set", mode="道具")
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 2)
        self.post(host, p, action="finish")
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        for part in ("1", "2", "summary"):
            response = host.get(f"{p}/posters/{part}.png")
            with Image.open(io.BytesIO(response.data)) as image:
                self.assertEqual((image.format, image.width), ("PNG", 1200))
        self.assertIn("下载总战报", host.get(p).get_data(as_text=True))
        self.post(
            host, p, action="edit_game", stage=2, game=2, map=2, score0=9, score1=1
        )
        self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
        self.assertEqual(host.get(f"{p}/posters/2.png").status_code, 404)
        self.post(host, p, action="finish")
        self.assertEqual(self.scalar("SELECT scores FROM games WHERE id=2"), "[9, 1]")

    def test_free_for_all_manual_ranking(self):
        self.post(
            self.admin,
            "/matches",
            kind="ffa",
            name="混战",
            start="2026-12-10T20:00",
            mode="竞速",
            players="甲、乙、丙",
            pool_mode="all",
        )
        p = "/matches/1"
        self.post(self.admin, p, action="approve")
        self.post(
            self.admin,
            p,
            action="add_game",
            stage=1,
            map=1,
            score0=10,
            score1=9,
            score2=5,
        )
        self.post(self.admin, p, action="finish", pos0=1, pos1=1, pos2=3)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
        self.post(self.admin, p, action="finish", pos0=2, pos1=1, pos2=3)
        self.assertEqual(
            json.loads(self.scalar("SELECT ranking FROM matches")), [1, 0, 2]
        )
        response = self.admin.get(p + "/posters/summary.png")
        self.assertEqual(response.mimetype, "image/png")
        self.assertIn("最终排名", self.admin.get(p).get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
