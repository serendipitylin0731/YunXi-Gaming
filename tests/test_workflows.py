import io
import json
import re
import tempfile
import unittest
from contextlib import closing
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from yunxi import create_app, posters
from yunxi.core import MAP_ORDER, connect, setup
from yunxi.posters import round_card, row_sizes


def photo(color="green", size=(100, 48)):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, "PNG")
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
            args=["create-admin", "--uid", "12341001", "--nick", "队务"],
            input="club-test-12341001\nclub-test-12341001\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.admin = self.login("12341001")

    def login(self, uid):
        client = self.app.test_client()
        client.get("/login")
        result = self.post(client, "/login", uid=uid, password="club-test-" + uid)
        if result.location == "/login/city":
            client.get("/login/city")
            self.post(client, "/login/city", city="1.32.00", avatar=photo())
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

    def replay(self, map_id, stamp, serial="TEST1234"):
        track = self.scalar("SELECT name FROM maps WHERE id=?", map_id)
        return f"【飞车录像分享】【{track}{stamp}】【口令码{serial}】"

    def test_uid_requires_eight_ascii_digits(self):
        client = self.app.test_client()
        for path in ("/register", "/login"):
            self.assertIn('pattern="[0-9]{8}"', client.get(path).get_data(as_text=True))
        fields = dict(nick="新车手", city="1.32.00", password="club-test-00001234", team=1)
        for uid in ("", "1234567", "123456789", "a2345678", "１２３４５６７８",
                    "1234 567", " 12345678", "12345678 ", "12345678\n"):
            self.post(client, "/register", uid=uid, **fields)
            self.assertEqual(self.scalar("SELECT count(*) FROM users"), 1)
        self.post(client, "/register", uid="00001234", **fields)
        self.assertEqual(self.scalar("SELECT uid FROM users WHERE nick='新车手'"), "00001234")
        self.post(self.admin, "/reviews/registration", action="approve_user",
                  user=self.scalar("SELECT id FROM users WHERE uid='00001234'"))
        self.assertEqual(self.post(client, "/login", uid=" 00001234", **fields).location, "/login")
        self.assertEqual(self.post(client, "/login", uid="00001234", **fields).location, "/login/city")
        result = self.app.test_cli_runner().invoke(
            args=["create-admin", "--uid", "1234567", "--nick", "管理员"],
            input="club-test-invalid\nclub-test-invalid\n",
        )
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("8 位数字", result.output)

    def test_assessment_publishing_and_poster_access(self):
        guest = self.app.test_client()
        guest.get("/register")
        _, member = self.person("12341002", "队员", team=1)
        uid, officer = self.person("12341003", "管理", team=2)
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        page = "/announcements?kind=assessment"
        edit = "/announcements/2/edit"

        def version():
            return re.search(r'name="version" value="([^"]*)"', officer.get(edit).get_data(as_text=True))[1]

        self.assertIn(f'href="{page}"', officer.get("/announcements").get_data(as_text=True))
        self.assertNotIn(edit, member.get(page).get_data(as_text=True))
        self.assertIn('data-open-dialog="publish-assessment"', officer.get(page).get_data(as_text=True))
        self.assertEqual(member.get(edit).status_code, 403)
        self.assertEqual(self.post(member, edit, title="不可发布", body="内容").status_code, 403)
        self.assertEqual(self.admin.post(edit, data={"title": "缺少凭证"}).status_code, 400)
        self.assertEqual(self.post(guest, edit, title="访客").location, "/login")
        self.post(officer, page, title="无内容")
        self.assertEqual(self.scalar("SELECT count(*) FROM news WHERE kind='assessment'"), 0)
        self.post(self.admin, "/announcements", title="内部通知", body="内部安排", photo=photo())
        self.assertEqual(self.post(
            officer, page, title="入队条件", body="**公开内容**", photo=photo(size=(90, 160))
        ).location, page)
        first = self.scalar("SELECT photo FROM news WHERE kind='assessment'")
        first_version = version()
        for client, path in ((guest, "/"), (member, page)):
            html = client.get(path).get_data(as_text=True)
            self.assertIn("<strong>公开内容</strong>", html)
            if client is guest:
                self.assertNotIn("内部通知", html)
            self.assertIn(f'src="/media/{first}"', html)
            self.assertNotIn("编辑公告", html)
        self.assertEqual(guest.get(f"/media/{first}").mimetype, "image/webp")
        self.assertNotIn("公开内容", member.get("/").get_data(as_text=True))
        self.assertIn("内部通知", member.get("/").get_data(as_text=True))
        for bad in (photo(), photo(size=(100, 100)), [photo(size=(20, 30)), photo(size=(20, 30))]):
            self.post(officer, edit, title="无效", version=first_version, photo=bad)
            self.assertEqual(version(), first_version)
        self.post(officer, edit, title="只改正文", body="更新", version=first_version)
        self.assertEqual(self.scalar("SELECT photo FROM news WHERE kind='assessment'"), first)
        self.post(self.admin, edit, title="过期", body="旧", version=first_version)
        self.assertEqual(self.scalar("SELECT title FROM news WHERE kind='assessment'"), "只改正文")
        self.post(self.admin, edit, title="只有海报", photo=photo("blue", (110, 180)), version=version())
        second = self.scalar("SELECT photo FROM news WHERE kind='assessment'")
        self.assertNotEqual(first, second)
        self.assertEqual(guest.get(f"/media/{first}").location, "/login")
        self.assertEqual(guest.get(f"/media/{second}").status_code, 200)
        self.post(officer, edit, title="文字版", body="新说明", remove_photo=1, version=version())
        self.assertIsNone(self.scalar("SELECT photo FROM news WHERE kind='assessment'"))
        self.assertIn("新说明", guest.get("/").get_data(as_text=True))
        self.assertEqual(guest.get(f"/media/{second}").location, "/login")
        self.assertEqual(self.post(officer, "/announcements", action="delete", id=2).status_code, 404)
        self.post(officer, page, title="新版", body="最新要求")
        self.assertNotIn("新说明", guest.get("/").get_data(as_text=True))
        self.post(officer, page, action="delete", id=3)
        self.assertIn("新说明", guest.get("/").get_data(as_text=True))
        self.post(officer, page, action="delete", id=2)
        self.assertIn("暂无考核公告", guest.get("/").get_data(as_text=True))
        self.assertEqual(self.scalar("SELECT count(*) FROM news WHERE kind='assessment'"), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM news"), 1)

    def test_banner_rotation_across_auth_account_and_week(self):
        client = self.app.test_client()
        self.db.execute("UPDATE users SET city=NULL WHERE id=1")
        self.db.execute("INSERT INTO weeks(title,deadline,state,map) VALUES('本期练习','2099-01-01','open',2)")
        cars, tracks = [], []

        def banner(path):
            html = client.get(path).get_data(as_text=True)
            cars.append(re.search(r'/static/report-cars/(\w+)\.webp', html)[1])
            if path != "/weeks/1":
                tracks.append(re.search(r'/static/tracks/(\d+\.webp)', html)[1])
            else:
                self.assertIn('src="' + self.scalar("SELECT image FROM maps WHERE id=2") + '"', html)

        with patch("yunxi.choice", side_effect=lambda pool: pool[0]):
            for path in ("/", "/register", "/login", "/login"):
                banner(path)
            self.post(client, "/login", uid="12341001", password="club-test-12341001")
            banner("/login/city")
            self.post(client, "/login/city", city="1.32.00")
            for path in ("/account", "/weeks/1", "/weeks/1", "/account", "/"):
                banner(path)
        self.assertEqual(len(cars), len(set(cars)))
        self.assertTrue(all(a != b for a, b in pairwise(tracks)))

    def test_match_directory_uses_distinct_random_tracks_across_all_stages(self):
        def create(title, pool):
            self.post(self.admin, "/matches", name=title, start="2099-01-01T20:00", kind="ffa",
                      players="甲、乙", mode="竞速", pool=pool)

        def game(stage, track):
            self.db.execute("INSERT INTO games(stage,map,scores) VALUES(?,?,'[]')", (stage, track))

        def covers():
            html = self.admin.get("/matches").get_data(as_text=True)
            return re.findall(r'class="race-sigil">\s*<img src="([^"]+)"', html)

        images = dict(self.db.execute("SELECT id,image FROM maps"))
        create("多局", [1, 2, 3])
        game(1, 1)
        game(1, 1)
        game(1, 2)
        create("同图", [1])
        game(2, 1)
        create("未开跑", [4, 5])
        self.db.execute("INSERT INTO sets(match,mode) VALUES(1,'竞速')")
        game(4, 3)
        first = covers()
        second = covers()
        for result in (first, second):
            self.assertEqual(len(set(result)), 3)
            self.assertEqual(result[1], images[1])
        self.assertEqual({first[2], second[2]}, {images[2], images[3]})
        self.assertEqual({first[0], second[0]}, {images[4], images[5]})
        create("相同图池", [1])
        game(5, 1)
        self.assertEqual(len(set(covers())), 4)

    def test_registration_requires_team_and_city(self):
        client = self.app.test_client()
        page = client.get("/register").get_data(as_text=True)
        self.assertRegex(page, r'name="city"\s+placeholder="2\.11\.52"')
        self.assertIn("极限计时成绩，切勿谎报", page)
        self.assertLess(page.index("请通过考核之后再进行注册"), page.index('name="uid"'))
        self.assertIn('href="/">查看考核公告', page)
        self.assertNotIn("请通过考核之后再进行注册", client.get("/login").get_data(as_text=True))
        data = dict(uid="12341002", nick="新车手", password="club-test-12341002")
        self.assertIn('name="team" required', page)
        self.assertNotIn('value="4"', page)
        for selection in ({}, {"team": ""}, {"team": 0}, {"team": 4}, {"team": "admin"}):
            self.post(client, "/register", **data, **selection, city="1.32.00")
            self.assertEqual(self.scalar("SELECT count(*) FROM users WHERE uid='12341002'"), 0)
        data["team"] = 3
        for value in ("", "invalid", "0.00.00", "1.60.00"):
            self.post(client, "/register", **data, city=value)
            self.assertEqual(
                self.scalar("SELECT count(*) FROM users WHERE uid='12341002'"), 0
            )
        self.post(client, "/register", **data, city="1.32.00")
        uid = self.scalar("SELECT id FROM users WHERE uid='12341002'")
        self.assertEqual(
            self.scalar("SELECT count(*) FROM personal_times WHERE user_id=?", uid), 0
        )
        self.assertIn("新车手 · 三队·休闲组", self.admin.get("/reviews/registration").get_data(as_text=True))
        self.assertNotIn("新车手", self.admin.get("/team?team=3").get_data(as_text=True))
        self.assertEqual(self.post(client, "/login", **data).location, "/login")
        self.assertEqual(client.get("/team").location, "/login")
        self.post(self.admin, "/team", action="approve_user", user=uid)
        client.get("/login")
        self.assertEqual(self.post(client, "/login", **data).location, "/login/city")
        page = client.get("/login/city").get_data(as_text=True)
        self.assertIn("选择头像", page)
        self.assertNotIn('name="city"', page)
        self.post(client, "/login/city")
        self.assertEqual(client.get("/team").location, "/login")
        self.post(client, "/login/city", avatar=(io.BytesIO(b"bad"), "test.png"))
        self.assertEqual(client.get("/team").location, "/login")
        self.assertEqual(self.post(client, "/login/city", avatar=photo()).location, "/")
        self.assertIn("新车手", client.get("/team?team=3").get_data(as_text=True))
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", uid), 3)
        for path in ("/account", f"/members/{uid}"):
            page = client.get(path).get_data(as_text=True)
            self.assertIn("1.32.00", page)
        self.post(client, "/account", city="1.32.01")
        self.assertEqual(
            self.scalar("SELECT city FROM users WHERE id=?", uid), "1.32.00"
        )

    def test_avatar_and_city_required_together(self):
        self.db.execute("UPDATE users SET city=NULL, avatar=NULL WHERE id=1")
        client = self.admin
        self.assertEqual(client.get("/account").location, "/login")
        client.get("/login")
        credentials = dict(uid="12341001", password="club-test-12341001")
        self.post(client, "/login", **credentials)
        client.get("/login/city")
        self.post(client, "/login/city", city="1.31.00")
        self.assertIsNone(self.scalar("SELECT city FROM users"))
        self.assertEqual(client.get("/team").location, "/login")
        self.post(client, "/login/city", city="1.31.00", avatar=photo())
        self.assertEqual(client.get("/team").status_code, 200)
        self.assertIsNotNone(self.scalar("SELECT avatar FROM users"))
        fresh = self.app.test_client()
        fresh.get("/login")
        self.assertEqual(self.post(fresh, "/login", **credentials).location, "/")

    def test_legacy_city_required_before_session(self):
        uid, client = self.person("12341002", "原成员", team=1)
        self.db.execute("UPDATE users SET city=NULL WHERE id=?", (uid,))
        self.assertEqual(client.get("/account").location, "/login")
        client.get("/login")
        self.assertEqual(client.get("/login/city").location, "/login")
        credentials = dict(uid="12341002", password="club-test-12341002")
        self.assertEqual(
            self.post(client, "/login", **credentials).location, "/login/city"
        )
        client.get("/login/city")
        for value in ("", "0.00.00", "1.32.01"):
            self.post(client, "/login/city", city=value)
            self.assertIsNone(self.scalar("SELECT city FROM users WHERE id=?", uid))
            self.assertEqual(client.get("/matches").location, "/login")
            with client.session_transaction() as session:
                self.assertNotIn("user", session)
        self.assertEqual(self.post(client, "/login/city", city="1.30.00").location, "/")
        self.assertEqual(client.get("/team").status_code, 200)
        self.assertEqual(
            self.scalar("SELECT city FROM users WHERE id=?", uid), "1.30.00"
        )
        self.assertEqual(client.get("/login/city").location, "/login")

    def test_city_setup_expires_and_password_reset_cancels_it(self):
        self.db.execute("UPDATE users SET city=NULL WHERE id=1")
        client = self.app.test_client()
        for expire in (True, False):
            client.get("/login")
            self.post(client, "/login", uid="12341001", password="club-test-12341001")
            client.get("/login/city")
            if expire:
                with client.session_transaction() as session:
                    session["city_setup"] = (1, 0, 0)
            else:
                self.db.execute(
                    "UPDATE users SET session_version=session_version+1 WHERE id=1"
                )
            self.assertEqual(
                self.post(client, "/login/city", city="1.30.00").location, "/login"
            )
            self.assertEqual(client.get("/team").location, "/login")

    def test_city_warning_only_for_recorder_when_limit_drops(self):
        uid, driver = self.person("12341002", "参赛车手", team=1)
        rid, recorder = self.person("12341003", "记分员", team=1)
        track = self.scalar("SELECT id FROM maps WHERE name='11城'")
        for mid, category in enumerate(("组队竞速", "个人竞速", "其他", "计时"), 1):
            self.post(self.admin, "/matches", kind="ffa", name="练习", category=category,
                      start="2099-01-01T12:00", mode="测试", players_ids=[uid, rid],
                      players="外援", pool_mode="all")
            path = f"/matches/{mid}"
            self.post(self.admin, path, action="grant_recorder", user=rid)
            fields = dict(action="add_game", stage=mid, map=track, time2="0.59.00")
            def record(**values):
                self.post(recorder, path, **(fields | values))
                return recorder.get(path).get_data(as_text=True)

            marker = 'id="city-warning"'
            if mid == 1:
                self.assertNotIn(marker, record(time0="1.31.50", time1="未完成"))
                page = record(time0="1.31.49", time1="1.31.00")
                self.assertEqual(page.count(marker), 1)
                modal = page.split(marker)[1].split("</dialog>")[0]
                for text in ("参赛车手", "记分员", "1.32.00", "0.51 秒", "1.31.99"):
                    self.assertIn(text, modal)
                self.assertNotIn("外援", modal)
                for client in (recorder, driver, self.admin):
                    self.assertNotIn(marker, client.get(path).get_data(as_text=True))
                self.assertNotIn(marker, record(time0="1.31.49"))
                self.assertIn(marker, record(action="edit_game", game=2, time0="1.31.10"))
            elif mid == 2:
                self.assertIn(marker, record(time0="1.31.59"))
                self.assertNotIn(marker, record(time0="1.31.89"))
            else:
                self.assertNotIn(marker, record(time0="1.25.00"))
        self.assertEqual(self.scalar("SELECT city FROM users WHERE id=?", uid), "1.32.00")

    def test_city_report_limits(self):
        track = self.scalar("SELECT id FROM maps WHERE name='11城'")
        query = "SELECT time FROM personal_times WHERE user_id=1 AND map=?"
        self.post(self.admin, "/account", action="city", city="1.31.99")
        self.assertEqual(self.scalar(query, track), "1.31.99")
        self.post(self.admin, "/account", action="city", city="1.32.00")
        self.assertEqual(self.scalar(query, track), "1.31.99")
        for n, category, result, limit, over in (
            (1, "组队竞速", "0.59.75", "1.00.25", "1.00.26"),
            (2, "个人竞速", "1.00.12", "1.00.12", "1.00.13"),
        ):
            self.post(
                self.admin,
                "/matches",
                kind="ffa",
                name="比赛",
                start="2099-01-01T12:00",
                mode="测试",
                category=category,
                players_ids=[1],
                players="外援",
                pool_mode="all",
            )
            path = f"/matches/{n}"
            self.post(
                self.admin, path, action="add_game", stage=n, map=track, time0=result
            )
            self.assertIn(limit, self.admin.get("/account").get_data(as_text=True))
            previous = self.scalar(query, track)
            self.post(self.admin, "/account", action="city", city=over)
            self.assertEqual(self.scalar(query, track), previous)
            self.post(self.admin, "/account", action="city", city=limit)
            self.assertEqual(self.scalar(query, track), limit)
        self.assertIn("0.59.75", self.admin.get("/team?team=4").get_data(as_text=True))

    def test_personal_avatar(self):
        self.post(self.admin, "/account", action="avatar", avatar=photo())
        key = self.scalar("SELECT avatar FROM users")
        url = f"/media/{key}"
        self.assertEqual(
            Image.open(io.BytesIO(self.admin.get(url).data)).size, (256, 256)
        )
        self.assertEqual(self.app.test_client().get(url).status_code, 302)
        self.assertIn(url, self.admin.get("/team?team=4").get_data(as_text=True))
        big = io.BytesIO()
        Image.new("RGB", (4097, 1)).save(big, "PNG")
        animation = io.BytesIO()
        Image.new("RGB", (10, 10)).save(
            animation,
            "PNG",
            save_all=True,
            append_images=[Image.new("RGB", (10, 10), "red")],
        )
        for invalid in (
            b"invalid",
            big.getvalue(),
            animation.getvalue(),
            photo()[0].getvalue() + bytes(2 * 1024 * 1024),
        ):
            response = self.post(
                self.admin,
                "/account",
                action="avatar",
                avatar=(io.BytesIO(invalid), "avatar.png"),
            )
            response.request.input_stream.close()
            self.assertEqual(response.status_code, 303)
            self.assertEqual(self.scalar("SELECT avatar FROM users"), key)
        self.admin.get("/account")  # Consume validation messages.
        self.post(self.admin, "/account", action="avatar", avatar=photo("red"))
        self.assertEqual(self.admin.get(url).status_code, 404)
        page = self.admin.get("/account").get_data(as_text=True)
        self.assertIn("修改图像", page)
        for text in ("恢复默认头像", "已通过", "保存头像", "4096", "2 MB"):
            self.assertNotIn(text, page)
        self.assertEqual(
            self.post(self.admin, "/account", action="remove_avatar").status_code, 400
        )
        self.assertIsNotNone(self.scalar("SELECT avatar FROM users"))
        self.assertEqual(self.scalar("SELECT count(*) FROM media"), 1)

    def test_personal_password(self):
        other = self.login("12341001")
        change = {
            "action": "password",
            "current_password": "club-test-12341001",
            "new_password": "replacement-12341001",
            "confirm_password": "replacement-12341001",
        }
        for invalid in (
            {"current_password": "incorrect"},
            {"confirm_password": "mismatch"},
        ):
            self.post(self.admin, "/account", **(change | invalid))
            self.assertEqual(self.scalar("SELECT session_version FROM users"), 0)
        self.assertEqual(self.post(self.admin, "/account", **change).location, "/login")
        self.assertEqual(other.get("/account").location, "/login")
        old = self.login("12341001")
        self.assertEqual(old.get("/account").location, "/login")
        self.post(old, "/login", uid="12341001", password=change["new_password"])
        self.assertEqual(old.get("/account").status_code, 200)

    def register(self, uid, nick, team=1):
        guest = self.app.test_client()
        guest.get("/register")
        self.post(guest, "/register", uid=uid, nick=nick, password="club-test-" + uid, city="1.32.00", team=team)
        return self.scalar("SELECT id FROM users WHERE uid=?", uid)

    def person(self, uid, nick, team=None):
        key = self.register(uid, nick, team or 1)
        self.post(self.admin, "/team", action="approve_user", user=key)
        client = self.login(uid)
        if not team:
            self.post(self.admin, "/team", action="remove", user=key)
        return key, client

    def test_shared_track_dialog(self):
        for path in ("/weeks/new", "/matches/new", "/maps"):
            with self.subTest(path=path):
                page = self.admin.get(path).get_data(as_text=True)
                self.assertEqual(page.count('<dialog id="track-dialog"'), 1)
                self.assertIn('aria-controls="track-dialog"', page)
                for control in ("search", "stars", "tag-mode", "apply"):
                    self.assertIn(f'id="picker-{control}"', page)
                for prefix in ("picker", "map") if path == "/maps" else ("picker",):
                    self.assertEqual(page.count(f'name="{prefix}-stars"'), 7)
                    self.assertIn(f'name="{prefix}-tags"', page)
                    self.assertIn(f'name="{prefix}-exclude"', page)
                    self.assertIn(f'name="{prefix}-tag-mode" value="all"', page)

    def test_track_pickers_reflect_the_current_weekly_pool(self):
        self.post(self.admin, "/weeks", title="本周图池", deadline="2099-12-15T20:00")
        self.db.executemany(
            "INSERT INTO draws(week,map) VALUES(1,?)", [(1,), (2,), (3,)]
        )
        self.post(self.admin, "/maps", action="edit", map=2, tags=["联赛", "水图"])
        week = self.admin.get("/weeks/1").get_data(as_text=True)
        candidates = week.split('name="choice"', 1)[1].split("</select>", 1)[0]
        self.assertIn('data-name="荒墟日月"', candidates)
        self.assertIn('data-name="天工水城"', candidates)
        self.assertNotIn('data-name="八闽山海"', candidates)
        self.assertIn(
            'data-name="八闽山海"', week
        )  # Direct selection and history still include the track.

    def test_manual_week_selection_can_use_water_tracks(self):
        _, member = self.person("12341002", "组员")
        self.post(self.admin, "/maps", action="edit", map=2, tags=["联赛", "水图"])
        fields = {"title": "指定地图", "deadline": "2099-12-15T20:00"}
        self.post(self.admin, "/weeks", **fields, map=2)
        week = self.db.execute("SELECT state,map FROM weeks WHERE id=1").fetchone()
        self.assertEqual(tuple(week), ("open", 2))
        self.post(self.admin, "/weeks", **fields)
        self.db.execute("UPDATE weeks SET state='vote' WHERE id=2")
        self.db.execute("INSERT INTO options(week,map,votes) VALUES(2,1,1)")
        self.assertEqual(
            self.post(member, "/weeks/2", action="select", map=2).status_code, 403
        )
        self.post(self.admin, "/weeks/2", action="select", map=2)
        week = self.db.execute("SELECT state,map FROM weeks WHERE id=2").fetchone()
        self.assertEqual(tuple(week), ("open", 2))
        self.assertEqual(self.scalar("SELECT votes FROM options WHERE week=2"), 1)

    def test_review_center_separates_requests_and_permissions(self):
        uid = self.register("12341002", "待审核车手")
        regs = self.admin.get("/reviews/registration").get_data(as_text=True)
        self.assertIn("待审核车手", regs)
        self.assertIn('href="/reviews/registration"', self.admin.get("/team").get_data(as_text=True))
        self.assertNotIn('href="/reviews"', self.admin.get("/").get_data(as_text=True))
        self.assertNotIn("待审核车手", self.admin.get("/team").get_data(as_text=True))
        self.post(self.admin, "/reviews/registration", action="approve_user", user=uid)
        racer = self.login("12341002")
        self.assertEqual(racer.get("/reviews/registration").status_code, 403)
        self.assertEqual(racer.get("/reviews/matches").status_code, 404)

        self.assertEqual(self.admin.get("/reviews/team").status_code, 404)
        self.assertEqual(racer.get("/reviews").status_code, 403)
        self.assertEqual(
            self.post(racer, "/team", action="add", user=uid, team=2).status_code, 403
        )
        self.post(self.admin, "/team", action="add", user=uid, team=2)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", uid), 2)

        self.assertNotIn("赛事审核", regs)
        self.assertEqual(self.admin.get("/reviews/matches").status_code, 404)

    def test_login_redirects_only_valid_sessions(self):
        self.assertEqual(self.admin.get("/login").location, "/")
        self.assertEqual(self.admin.get("/register").location, "/")
        self.assertEqual(self.app.test_client().get("/login").status_code, 200)
        self.db.execute("UPDATE users SET session_version=session_version+1")
        self.assertEqual(self.admin.get("/login").status_code, 200)

    def test_page_back_links_follow_navigation_hierarchy(self):
        guest = self.app.test_client()

        def back_links(path, status=200):
            client = guest if path in ("/login", "/register") else self.admin
            response = client.get(path)
            self.assertEqual(response.status_code, status)
            return re.findall(r'<a\b[^>]*\bdata-page-back\b[^>]*>', response.get_data(as_text=True))

        for path in ("/", "/weeks", "/matches", "/maps", "/team", "/team?team=2&q=云",
                     "/announcements", "/announcements?kind=assessment", "/account"):
            with self.subTest(path=path):
                self.assertEqual(back_links(path), [])

        for path, parent in (
            ("/login", "/"), ("/register", "/"), ("/weeks/notice", "/weeks#week-notice"),
            ("/matches/new", "/matches"), ("/maps/1", "/maps"),
            ("/members/1", "/team"), ("/team/external", "/team"), ("/reviews/registration", "/team"),
        ):
            with self.subTest(path=path):
                links = back_links(path)
                self.assertEqual(len(links), 1)
                self.assertIn(f'href="{parent}"', links[0])

        for path, status, parent in (
            ("/weeks/notice/4", 404, "/weeks"), ("/matches/999/edit", 404, "/"),
            ("/matches/999/posters", 404, "/matches"), ("/logout", 405, "/"),
        ):
            with self.subTest(path=path):
                links = back_links(path, status)
                self.assertEqual(len(links), 1)
                self.assertIn(f'href="{parent}"', links[0])

        self.assertEqual(self.post(self.admin, "/weeks").location, "/weeks/new")
        self.assertEqual(self.post(self.admin, "/matches", kind="duel").location, "/matches/new")

    def test_admin_match_starts_immediately(self):
        uid, racer = self.person("12341002", "参赛车手", team=1)
        data = dict(
            kind="ffa",
            name="直接开赛",
            start="2099-12-01T20:00",
            mode="竞速",
            players="甲、乙",
            pool_mode="all",
        )
        for role in ("member", "captain", "examiner"):
            self.db.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
            self.assertNotIn(
                'id="create-match"', racer.get("/matches").get_data(as_text=True)
            )
            self.assertEqual(racer.get("/matches/new").status_code, 403)
            self.assertEqual(self.post(racer, "/matches", **data).status_code, 403)
        self.assertEqual(self.scalar("SELECT count(*) FROM matches"), 0)
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        listing = racer.get("/matches").get_data(as_text=True)
        self.assertIn('href="/matches/new"', listing)
        self.assertNotIn('id="roster-picker"', listing)
        self.assertIn('id="roster-picker"', racer.get("/matches/new").get_data(as_text=True))
        response = self.post(racer, "/matches/new", **data)
        self.assertEqual(response.location, "/matches/1")
        self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
        self.assertEqual(self.scalar("SELECT owner FROM matches"), uid)
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="")
        self.assertEqual(self.post(racer, "/matches", **data).status_code, 403)
        self.assertIn("直接开赛", racer.get("/").get_data(as_text=True))
        self.post(
            racer, "/matches/1", action="add_game", stage=1, map=1, time0="2.11.52"
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 1)

    def test_bulk_tag_updates_preserve_other_labels(self):
        self.post(self.admin, "/maps", action="edit", map=1, tags=["水图", "联赛"])
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=1"), "水图,联赛")
        self.post(self.admin, "/maps", action="bulk", tag="联赛", names="八闽山海")
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=1"), "水图")
        self.assertIn("联赛", self.scalar("SELECT tag FROM maps WHERE id=2").split(","))

    def test_bulk_tag_list_rejects_stale_membership(self):
        with self.admin.session_transaction() as session:
            csrf = session["csrf"]
        fields = {"action": "bulk", "tag": "道具", "names": "八闽山海", "original_members": "", "_csrf": csrf}
        headers = {"Accept": "application/json"}
        self.post(self.admin, "/maps", action="edit", map=1, tags=["水图", "道具"])
        stale = self.admin.post("/maps", data=fields, headers=headers)
        self.assertEqual(stale.status_code, 400)
        self.assertIn("名单已被其他人修改", stale.json["error"])
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=1"), "水图,道具")
        fields["original_members"] = "1"
        saved = self.admin.post("/maps", data=fields, headers=headers)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json["updated"], {"1": "水图", "2": "联赛,道具"})

    def test_track_manager_checks_permissions_and_preserves_newer_edits(self):
        _, member = self.person("12341002", "组员")
        editor = 'data-open-dialog="track-manager"'
        catalog = self.admin.get("/maps").get_data(as_text=True)
        self.assertEqual(catalog.count(editor), 1)
        self.assertNotIn('data-open-dialog="edit-track-', catalog)
        self.assertNotIn('value="edit_date"', catalog)
        form = catalog.split('<form id="edit-track"', 1)[1].split("</form>", 1)[0]
        for name in ("map", "stars", "tags", "release_date", "original_release_date"):
            self.assertIn(f'name="{name}"', form)
        member_page = member.get("/maps").get_data(as_text=True)
        self.assertNotIn(editor, member_page)
        self.assertNotIn('id="track-manager"', member_page)

        original = self.scalar("SELECT tag FROM maps WHERE id=1")
        fields = dict(action="edit", map=1, original_tags=original, tags=["水图", "联赛"])
        self.assertEqual(self.post(member, "/maps", **fields).status_code, 403)
        response = self.post(self.admin, "/maps", **fields)
        self.assertEqual(response.location, "/maps#map-1")
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=1"), "水图,联赛")

        with self.admin.session_transaction() as session:
            fields["_csrf"] = session["csrf"]
        headers = {"Accept": "application/json"}
        fields["tags"] = ["道具"]
        stale = self.admin.post("/maps", data=fields, headers=headers)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.get_json()["tag"], "水图,联赛")
        fields["original_tags"] = "水图,联赛"
        saved = self.admin.post("/maps", data=fields, headers=headers)
        self.assertEqual(saved.get_json(), {"tag": "道具"})
        fields["original_tags"] = "道具"
        fields.pop("tags")
        cleared = self.admin.post("/maps", data=fields, headers=headers)
        self.assertEqual(cleared.get_json(), {"tag": ""})
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=1"), "")

    def test_track_details_save_atomically_and_detect_date_conflicts(self):
        with self.admin.session_transaction() as session:
            csrf = session["csrf"]

        def details():
            return tuple(self.db.execute("SELECT stars,tag,release_date FROM maps WHERE id=1").fetchone())

        before = details()
        data = {
            "action": "edit", "map": 1, "stars": 1, "tags": ["联赛", "巅峰赛"], "_csrf": csrf,
            "original_stars": before[0], "original_tags": before[1], "original_release_date": before[2],
        }

        def submit(**changes):
            return self.admin.post("/maps", data=data | changes, headers={"Accept": "application/json"})

        self.assertEqual(submit(release_date="2026-02-29").status_code, 400)
        self.assertEqual(details(), before)
        saved = submit(release_date="2016-01-01")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(details(), (1, "联赛,巅峰赛", "2016-01-01"))
        self.assertEqual(saved.json["release_date"], "2016-01-01")
        self.assertEqual(saved.json["next_id"], self.scalar("SELECT id FROM maps WHERE name='大坝'"))
        data.update(original_stars=1, original_tags="联赛,巅峰赛", original_release_date="2016-01-01")
        self.db.execute("UPDATE maps SET release_date='2021-01-01' WHERE id=1")
        stale = submit(stars=5, tags=["水图"], release_date="")
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json["release_date"], "2021-01-01")
        self.assertEqual(details(), (1, "联赛,巅峰赛", "2021-01-01"))
        cleared = submit(release_date="", original_release_date="2021-01-01")
        self.assertEqual(cleared.status_code, 200)
        self.assertIsNone(cleared.json["release_date"])
        self.assertEqual(details(), (1, "联赛,巅峰赛", None))

    def test_track_star_edit_survives_restart_and_rejects_stale_updates(self):
        key = self.scalar("SELECT id FROM maps WHERE name='桃源剑阁'")
        _, member = self.person("12341002", "组员")
        data = dict(action="edit", map=key, original_stars=4, stars=3, tags=["联赛"])
        self.assertEqual(self.post(member, "/maps", **data).status_code, 403)
        with self.admin.session_transaction() as session:
            data["_csrf"] = session["csrf"]

        def submit(**changes):
            return self.admin.post(
                "/maps", data=data | changes, headers={"Accept": "application/json"}
            )

        for stars in [0, 8, "2.5", ""]:
            self.assertEqual(submit(stars=stars).status_code, 400)
        saved = submit()
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json["stars"], 3)
        self.assertEqual(saved.json["tag"], "联赛")
        stale = submit(stars=5, tags=["道具"])
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json["stars"], 3)
        setup(Path(self.db.execute("PRAGMA database_list").fetchone()[2]))
        self.assertEqual(self.scalar("SELECT stars FROM maps WHERE id=?", key), 3)
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=?", key), "联赛")

    def test_weekly_assignments_exclude_item_tracks(self):
        self.post(self.admin, "/maps", action="edit", map=2, tags=["联赛", "道具"])
        fields = {"title": "周练习", "deadline": "2099-12-15T20:00"}
        self.post(self.admin, "/weeks", **fields, map=2)
        self.assertEqual(self.scalar("SELECT count(*) FROM weeks"), 0)
        self.post(self.admin, "/weeks", **fields)
        self.db.executemany("INSERT INTO draws(week,map) VALUES(1,?)", [(1,), (2,), (3,)])
        week = self.admin.get("/weeks/1").get_data(as_text=True)
        self.assertNotIn('data-name="八闽山海"', week)
        self.post(self.admin, "/weeks/1", action="select", map=2)
        self.assertEqual(self.scalar("SELECT state FROM weeks WHERE id=1"), "draft")
        self.post(
            self.admin, "/weeks/1", action="poll", choice=[1, 2],
            vote_deadline="2099-12-14T20:00",
        )
        self.assertEqual(self.scalar("SELECT state FROM weeks WHERE id=1"), "draft")

        self.db.execute("UPDATE weeks SET state='vote',vote_deadline='2099-12-14T20:00:00' WHERE id=1")
        self.db.executemany("INSERT INTO options(week,map,votes) VALUES(1,?,?)", [(1, 0), (2, 5)])
        self.post(self.admin, "/weeks/1", action="vote", choice=2)
        self.assertEqual(self.scalar("SELECT votes FROM options WHERE week=1 AND map=2"), 5)
        with patch("yunxi.weeks.now", return_value="2099-12-14T20:00:00"):
            self.admin.get("/")
        self.assertEqual(self.scalar("SELECT map FROM weeks WHERE id=1"), 1)

    def test_map_order_and_older_additions(self):
        def cards(client, path):
            html = client.get(path).get_data(as_text=True)
            return re.findall(
                r'class="map-card"\s+data-id="\d+"\s+data-name="([^"]+)"', html
            )

        _, viewer = self.person("12342003", "图鉴查阅")
        catalog = cards(viewer, "/maps")
        self.assertEqual(catalog[:4], ["大坝", "滨海沙滩", "中国城", "老街管道"])
        self.assertEqual(cards(self.admin, "/matches/new"), catalog)
        self.assertLess(catalog.index("11城"), catalog.index("八闽山海"))
        self.assertLess(catalog.index("八闽山海"), catalog.index("荒墟日月"))
        # The catalogue lists Los Angeles first, but the ice track launched two months earlier.
        self.assertLess(catalog.index("极地冰镇"), catalog.index("洛杉矶"))
        self.assertEqual(
            self.scalar("SELECT count(*) FROM maps WHERE release_date IS NOT NULL"), 140
        )
        for name, date_value in [
            ("日期未知", ""),
            ("A 练习赛道", ""),
            ("补录旧图", "2017-12-01"),
        ]:
            self.post(
                self.admin,
                "/maps",
                action="add",
                name=name,
                stars=1,
                tag="联赛",
                photo=photo(),
                release_date=date_value,
            )
        ordered = cards(viewer, "/maps")
        self.assertEqual(
            ordered[:7], ["补录旧图", *catalog[:4], "A 练习赛道", "日期未知"]
        )
        self.assertEqual(ordered[7:], catalog[4:])
        key = self.scalar("SELECT id FROM maps WHERE name='日期未知'")
        for date_value in ("", "2017-02-30"):
            self.post(
                self.admin,
                "/maps",
                action="edit_date",
                map=key,
                release_date=date_value,
            )
            self.assertIsNone(
                self.scalar("SELECT release_date FROM maps WHERE id=?", key)
            )
        self.post(
            self.admin, "/maps", action="edit_date", map=key, release_date="2017-12-15"
        )
        self.assertEqual(self.scalar("SELECT tag FROM maps WHERE id=?", key), "联赛")
        self.assertEqual(cards(viewer, "/maps")[:2], ["补录旧图", "日期未知"])
        self.post(self.admin, "/maps", action="edit", map=key, tag="水图")
        self.assertEqual(
            self.scalar("SELECT release_date FROM maps WHERE id=?", key), "2017-12-15"
        )

    def test_migrate_existing_map_order(self):
        for preview_schema in (False, True):
            with (
                self.subTest(preview_schema=preview_schema),
                tempfile.TemporaryDirectory() as directory,
            ):
                path = Path(directory) / "old.sqlite3"
                with closing(connect(path)) as db:
                    db.execute(
                        "CREATE TABLE maps(id INTEGER PRIMARY KEY,name TEXT UNIQUE,stars INTEGER,image TEXT,tag TEXT)"
                    )
                    db.executemany(
                        "INSERT INTO maps VALUES(?,?,3,'/map.webp','联赛')",
                        [
                            (80, "洛杉矶"),
                            (3, "极地冰镇"),
                            (20, "旧库自建"),
                            (21, "旧库自建二"),
                        ],
                    )
                    if preview_schema:
                        db.execute(
                            "ALTER TABLE maps ADD COLUMN release_order INTEGER NOT NULL DEFAULT 0"
                        )
                setup(path)
                with closing(connect(path)) as db:
                    tracks = db.execute(
                        f"SELECT m.* FROM maps m ORDER BY {MAP_ORDER}"
                    ).fetchall()
                    self.assertEqual([row["id"] for row in tracks], [3, 80, 20, 21])
                    self.assertEqual(
                        [row["release_date"] for row in tracks],
                        ["2018-01-18", "2018-03-23", None, None],
                    )
                    self.assertTrue(all(row["tag"] == "联赛" for row in tracks))
                    db.execute("UPDATE maps SET release_date='2018-04-01' WHERE id=80")
                setup(path)
                with closing(connect(path)) as db:
                    self.assertEqual(
                        db.execute(
                            "SELECT release_date FROM maps WHERE id=80"
                        ).fetchone()[0],
                        "2018-04-01",
                    )

    def test_home_links_to_roulette_and_keeps_weekly_assignment(self):
        self.db.execute(
            "INSERT INTO weeks(title, deadline, state, map) VALUES(?, ?, 'open', ?)",
            ("本期练习", "2099-01-01T20:00:00", 2),
        )
        home = self.admin.get("/").get_data(as_text=True)
        self.assertIn('href="/maps#roulette"', home)
        self.assertNotIn("<canvas", home)
        self.assertNotIn("最新赛道", home)
        self.assertNotIn("车队总览", home)
        self.assertIn('class="home-weekly panel" href="/weeks/1"', home)
        self.assertIn('href="/weeks/1#submit-week-result"', home)
        self.assertNotIn("作业详情", home)
        self.assertIn("本期练习", home)
        self.assertIn("一队·竞速组作业", home)
        self.assertIn("八闽山海", home)
        week = self.admin.get("/weeks/1").get_data(as_text=True)
        self.assertIn('href="/weeks" data-page-back', week)

    def test_home_rotates_bundled_artwork_per_visitor(self):
        guest = self.app.test_client()
        self.admin.delete_cookie("yunxi.scene")
        # Force the same draw every time to verify exclusion, not chance.
        self.admin.get("/weeks?team=1")
        with patch("yunxi.choice", side_effect=lambda pool: pool[0]):
            scenes = []
            for client in (guest, self.admin, guest, self.admin):
                response = client.get("/")
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                self.assertFalse(
                    any(h.startswith("session=") for h in response.headers.getlist("Set-Cookie"))
                )
                html = response.get_data(as_text=True)
                car = re.search(r'class="hero-car" src="/static/report-cars/(\w+)\.webp\?v=\d+"', html)[1]
                track = re.search(r'class="hero-track" src="([^"]+)"', html)[1]
                self.assertIn(car, posters.REPORT_CARS)
                self.assertRegex(track, r"^/static/tracks/[0-9]+\.webp$")
                self.assertTrue((posters.ROOT / track[1:]).is_file())
                scenes.append((car, track))
        self.assertEqual(scenes[0], scenes[1])
        self.assertEqual(scenes[2], scenes[3])
        self.assertNotEqual(scenes[0][0], scenes[2][0])
        self.assertNotEqual(scenes[0][1], scenes[2][1])

    def test_home_uses_each_skin_once_per_browser_cycle(self):
        guest = self.app.test_client()
        # Start with the old single-car cookie. Unrecognised names must never become paths.
        guest.set_cookie("yunxi.scene", "t1:1.webp")
        cars = ("t1", "t1_5", "a37", "a66")
        with patch("yunxi.REPORT_CARS", cars), patch("yunxi.choice", side_effect=lambda pool: pool[0]):
            seen = ["t1"]
            for _ in range(2 * len(cars) - 1):
                body = guest.get("/").get_data(as_text=True)
                seen.append(re.search(r'class="hero-car" src="/static/report-cars/(\w+)\.webp', body)[1])
            self.assertEqual(set(seen[:4]), set(cars))
            self.assertEqual(set(seen[4:]), set(cars))
            self.assertEqual(seen[1], "a37")
            self.assertNotEqual(seen[3], seen[4])
            guest.set_cookie("yunxi.scene", "t1:invalid:unknown")
            self.assertIn("/static/report-cars/a37.webp", guest.get("/").get_data(as_text=True))
            self.assertNotIn("unknown", guest.get_cookie("yunxi.scene").value)

    def test_home_ranking_caps_rows_after_filtering_but_counts_all_visible_entries(self):
        _, member = self.person("12341002", "车手", team=1)
        self.db.execute(
            "INSERT INTO weeks(title,deadline,state,map) VALUES('练习','2099-01-01T20:00','open',2)"
        )
        for n in reversed(range(17)):
            driver = self.db.execute(
                """INSERT INTO users(uid,nick,password,status,team,system_only)
                   VALUES(?,?,'','approved',1,?)""",
                (str(23450000 + n), f"选手{n}", n == 0),
            ).lastrowid
            self.db.execute(
                """INSERT INTO entries(week,user,time,ticks,updated,passcode)
                   VALUES(1,?,?,?,'2026-12-26','TEST')""",
                (driver, f"1.45.{n:02d}", 10500 + n),
            )
        for client, first in ((member, 1), (self.admin, 0)):
            html = client.get("/").get_data(as_text=True)
            self.assertIn(f"{17 - first} 人已提交", html)
            self.assertNotIn("#submit-week-result", html)
            self.assertEqual(
                re.findall(r"<td>\s*(选手\d+)\s*</td>", html),
                [f"选手{n}" for n in range(first, first + 15)],
            )
        guest = self.app.test_client().get("/").get_data(as_text=True)
        self.assertNotIn("人已提交", guest)
        self.assertNotIn("#submit-week-result", guest)
        self.assertNotIn("选手", guest)

    def test_access_and_team_transfers(self):
        key = self.register("12341002", "新车手")
        waiting = self.login("12341002")
        self.assertEqual(waiting.get("/account").location, "/login")
        self.post(self.admin, "/team", action="approve_user", user=key)
        waiting = self.login("12341002")
        self.post(self.admin, "/team", action="remove", user=key)
        self.assertEqual(
            self.post(waiting, "/team", action="add", user=key, team=2).status_code, 403
        )
        examiner_id, examiner = self.person("12341003", "副队长")
        self.post(
            self.admin,
            "/team",
            action="assign",
            user=examiner_id,
            role="examiner",
            team=1,
        )
        self.post(examiner, "/team", action="add", member_uid="12341002", team=2)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", key), 2)
        self.assertEqual(
            self.post(examiner, "/team", action="remove", user=key).status_code, 403
        )
        captain_id, captain = self.person("12341004", "一队队长")
        self.post(
            self.admin,
            "/team",
            action="assign",
            user=captain_id,
            team=1,
            role="captain",
        )
        self.post(captain, "/team", action="add", user=key, team=1)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", key), 1)
        self.post(captain, "/team", action="remove", user=key)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", key), 0)
        self.assertEqual(
            captain.post("/team", data={"action": "approve_user"}).status_code, 400
        )

    def test_restore_rejected_registration(self):
        path = "/reviews/registration"
        manager, officer = self.person("12341002", "管理")
        key = self.register("12341003", "待复审", team=3)
        dot = 'class="review-dot"'
        self.assertNotIn(dot, officer.get("/team").get_data(as_text=True))
        self.post(self.admin, "/team", action="set_admin", user=manager, admin_role="admin")
        self.assertIn(dot, officer.get("/team").get_data(as_text=True))
        sql = "SELECT * FROM users WHERE id=?"
        original = dict(self.db.execute(sql, (key,)).fetchone())
        self.post(officer, path, action="reject_user", user=key)
        self.assertNotIn(dot, officer.get("/team").get_data(as_text=True))
        self.assertIn("恢复审核", self.admin.get(path).get_data(as_text=True))
        self.assertNotIn("待复审", officer.get(path).get_data(as_text=True))
        restore = dict(action="restore_review", user=key)
        self.assertEqual(self.post(officer, path, **restore).status_code, 403)
        self.assertEqual(self.scalar("SELECT status FROM users WHERE id=?", key), "rejected")
        self.post(self.admin, path, **restore)
        self.assertEqual(dict(self.db.execute(sql, (key,)).fetchone()), original)
        self.assertIn(dot, self.admin.get("/team").get_data(as_text=True))
        self.assertNotIn("恢复审核", self.admin.get(path).get_data(as_text=True))
        self.assertIn("待复审", officer.get(path).get_data(as_text=True))
        self.assertEqual(self.login("12341003").get("/account").location, "/login")
        self.post(officer, path, action="approve_user", user=key)
        self.assertNotIn(dot, self.admin.get("/team").get_data(as_text=True))
        self.post(self.admin, path, **restore)
        self.assertEqual(self.login("12341003").get("/account").status_code, 200)

    def test_delete_account_permissions_and_registration(self):
        path = "/reviews/registration"
        uid, officer = self.person("12341002", "普通管理")
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        pending = self.register("12341003", "待审")
        for url, target in (("/team?team=4", uid), (path, pending)):
            self.assertNotIn("删除账号", officer.get(url).get_data(as_text=True))
            self.assertEqual(
                self.post(
                    officer, url, action="delete_account", user=target
                ).status_code,
                403,
            )
            self.assertIn("删除账号", self.admin.get(url).get_data(as_text=True))
        self.post(self.admin, "/team", action="delete_account", user=1)
        self.assertEqual(
            self.scalar("SELECT admin_role FROM users WHERE id=1"), "system"
        )
        self.post(self.admin, path, action="reject_user", user=pending)
        self.post(self.admin, path, action="delete_account", user=pending)
        fresh = self.register("12341003", "再注册")
        self.assertNotEqual(fresh, pending)
        self.post(self.admin, path, action="delete_account", user=fresh)
        self.assertEqual(self.scalar("SELECT count(*) FROM users WHERE uid='12341003'"), 0)

    def test_delete_account_history_and_sessions(self):
        uid, racer = self.person("12341002", "老车手", team=1)
        self.post(racer, "/account", action="avatar", avatar=photo())
        self.post(
            self.admin, "/weeks", title="练习", deadline="2099-12-12T20:00", map=3
        )
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=1")  # Legacy week
        self.post(racer, "/weeks/1", action="submit", time="1.12.34", photo=photo())
        self.post(
            self.admin, "/weeks/1", action="submit", passcode=self.replay(3, "01:13:34")
        )
        self.post(
            self.admin,
            "/matches",
            kind="ffa",
            name="比赛",
            start="2099-12-12T12:00",
            mode="练习",
            category="计时",
            players_ids=[uid, 1],
            pool_mode="all",
        )
        self.post(self.admin, "/matches/1", action="grant_recorder", user=uid)
        self.post(
            racer,
            "/matches/1",
            action="add_game",
            stage=1,
            map=3,
            time0="1.11.11",
            time1="1.22.22",
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 2)
        self.db.execute(
            "INSERT INTO news(title,body,author,created) VALUES('旧公告','内容',?,'2026-01-01')",
            (uid,),
        )
        listing = "/team?team=1&q=12341002"
        result = self.post(self.admin, listing, action="delete_account", user=uid)
        self.assertEqual(result.location, listing)
        self.assertEqual(self.admin.get(f"/members/{uid}").status_code, 404)
        self.assertEqual(self.scalar("SELECT count(*) FROM media WHERE id NOT IN (SELECT avatar FROM users WHERE avatar IS NOT NULL)"), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 1)
        self.assertFalse(self.db.execute("PRAGMA foreign_key_check").fetchall())
        self.assertIn("1.11.11", self.admin.get("/matches/1").get_data(as_text=True))
        week = self.admin.get("/weeks/1").get_data(as_text=True)
        self.assertIn("已删除账号", week)
        self.assertIn("1.12.34", week)
        board = self.admin.get("/maps/3").get_data(as_text=True)
        self.assertNotIn("1.12.34", board)
        self.assertNotIn("1.11.11", board)
        self.assertIn("1.22.22", board)
        self.assertIn("旧公告", self.admin.get("/announcements").get_data(as_text=True))
        new = self.register("12341002", "新车手")
        self.assertNotEqual(new, uid)
        self.assertEqual(racer.get("/team").location, "/login")
        self.post(self.admin, "/team", action="delete_account", user=uid)
        self.assertEqual(
            self.scalar("SELECT status FROM users WHERE id=?", new), "pending"
        )

    def test_system_password_reset(self):
        uid, racer = self.person("12341002", "车手")
        second = self.login("12341002")
        new = "replacement-test-12341002"
        data = {
            "action": "reset_password",
            "user": uid,
            "new_password": new,
            "confirm_password": new,
        }
        self.assertNotIn("重置密码", racer.get("/team").get_data(as_text=True))
        self.assertEqual(self.post(racer, "/team", **data).status_code, 403)
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        self.assertEqual(self.post(racer, "/team", **data).status_code, 403)
        self.assertNotIn("重置密码", racer.get("/team").get_data(as_text=True))
        for invalid in ("short", "club-test-12341002", "         "):
            self.post(
                self.admin,
                "/team",
                **dict(data, new_password=invalid, confirm_password=invalid),
            )
        self.post(self.admin, "/team", **dict(data, confirm_password="different"))
        self.assertEqual(
            self.scalar("SELECT session_version FROM users WHERE id=?", uid), 0
        )
        self.post(self.admin, "/team", **data)
        self.assertEqual(self.admin.get("/team").status_code, 200)
        self.assertEqual(racer.get("/team").location, "/login")
        self.assertEqual(
            self.post(second, "/team", action="assign", user=1).location, "/login"
        )
        old = self.login("12341002")
        self.assertEqual(old.get("/team").location, "/login")
        self.post(old, "/login", uid="12341002", password=new)
        self.assertEqual(old.get("/team").status_code, 200)
        self.assertEqual(
            self.post(self.admin, "/team", **dict(data, user=1)).location, "/login"
        )
        self.assertEqual(self.admin.get("/team").location, "/login")

    def test_system_only_account_visibility(self):
        key, hidden = self.person("12341002", "内部车手", team=1)
        officer_id, officer = self.person("12341003", "管理车手", team=1)
        _, viewer = self.person("12341004", "公开车手", team=1)
        self.post(
            self.admin, "/team", action="set_admin", user=officer_id, admin_role="admin"
        )
        self.post(
            self.admin, "/weeks", title="本周练习", deadline="2099-12-15T12:00", map=3
        )
        self.post(
            hidden, "/weeks/1", action="submit", passcode=self.replay(3, "01:11:11")
        )
        self.post(
            self.admin,
            "/matches",
            kind="ffa",
            name="练习",
            start="2099-01-01T12:00",
            mode="竞速",
            category="个人竞速",
            players_ids=[key, 1],
            pool_mode="all",
        )
        self.db.execute("UPDATE matches SET owner=? WHERE id=1", (key,))
        self.db.execute("UPDATE users SET system_only=1 WHERE id=?", (key,))
        for path in ("/team", "/weeks/1", "/maps/3", "/matches", "/matches/1", "/"):
            with self.subTest(path=path):
                self.assertIn("内部车手", self.admin.get(path).get_data(as_text=True))
                for client in (officer, viewer):
                    page = client.get(path).get_data(as_text=True)
                    self.assertNotIn("内部车手", page)
                    self.assertNotIn(self.replay(3, "01:11:11"), page)
        self.assertEqual(officer.get(f"/members/{key}").status_code, 404)
        self.assertEqual(self.admin.get(f"/members/{key}").status_code, 200)
        self.assertEqual(
            self.post(
                officer, "/team", action="assign", user=key, role="member", team=1
            ).status_code,
            404,
        )
        for client, count in ((viewer, 3), (self.admin, 4)):
            page = client.get("/").get_data(as_text=True)
            self.assertRegex(page, rf"(?s)<b>{count}</b><span><svg[^>]*>\s*<use href=\"#i-people\" />\s*</svg>车队成员</span>")
        self.assertEqual(self.login("12341002").get("/account").status_code, 200)

    def test_member_search(self):
        _, viewer = self.person("12341002", "一队车手", team=1)
        key, _ = self.person("12341003", "SunRise", team=3)
        self.person("12341004", "Sun未分队")
        officer_id, officer = self.person("12341005", "管理", team=1)
        self.post(self.admin, "/team", action="set_admin", user=officer_id, admin_role="admin")
        page = self.admin.get("/team?q=sun").get_data(as_text=True)
        self.assertIn("SunRise", page)
        self.assertIn("Sun未分队", page)
        self.assertIn("保存备注", page)
        self.assertIn("SunRise", self.admin.get("/team?q=41003").get_data(as_text=True))
        self.assertNotIn("SunRise", self.admin.get("/team?q=41004").get_data(as_text=True))
        data = dict(action="save_note", user=key, note="  Morning伙伴  ")
        result = self.post(self.admin, "/team?team=1&q=sun", **data)
        self.assertEqual(result.location, "/team?team=1&q=sun")
        self.assertIn("Morning伙伴(SunRise)", self.admin.get(result.location).get_data(as_text=True))
        self.assertIn("SunRise", self.admin.get("/team?q=morning").get_data(as_text=True))
        for client in (viewer, officer):
            page = client.get("/team?team=3").get_data(as_text=True)
            for hidden in ("Morning伙伴", "保存备注", "搜索车队成员"):
                self.assertNotIn(hidden, page)
            self.assertEqual(client.get("/team?q=sun").status_code, 403)
            self.assertEqual(self.post(client, "/team", **data).status_code, 403)
        self.post(self.admin, "/team", action="set_admin", user=officer_id, admin_role="system")
        self.assertNotIn("SunRise", officer.get("/team?q=morning").get_data(as_text=True))
        result = self.post(self.admin, "/team?team=1&q=sun", **dict(data, note="x" * 61))
        self.assertEqual(result.location, "/team?team=1&q=sun")
        self.assertEqual(self.scalar("SELECT note FROM member_notes"), "Morning伙伴")
        self.post(self.admin, "/team", **dict(data, note="新备注"))
        self.assertEqual(self.scalar("SELECT note FROM member_notes"), "新备注")
        self.post(self.admin, "/team", **dict(data, note=" "))
        self.assertEqual(self.scalar("SELECT count(*) FROM member_notes"), 0)

    def test_combined_member_settings(self):
        key, officer = self.person("12341002", "管理车手")
        second, _ = self.person("12341003", "成员乙")
        data = {
            "action": "save_settings",
            "user": key,
            "team": 2,
            "role": "captain",
            "admin_role": "admin",
        }
        self.post(self.admin, "/team", **data)
        sql = "SELECT team,role,admin_role FROM users WHERE id=?"
        self.assertEqual(
            tuple(self.db.execute(sql, (key,)).fetchone()), (2, "captain", "admin")
        )
        data.update(user=second, admin_role="system")
        self.assertEqual(self.post(officer, "/team", **data).status_code, 403)
        self.assertEqual(
            tuple(self.db.execute(sql, (second,)).fetchone()), (0, "member", "")
        )
        data.update(user=1, admin_role="")
        self.post(self.admin, "/team", **data)
        self.assertEqual(
            tuple(self.db.execute(sql, (1,)).fetchone()), (0, "member", "system")
        )

    def test_independent_admin_membership(self):
        uid, officer = self.person("12341002", "兼任车手")
        self.post(
            self.admin, "/team", action="assign", user=uid, team=1, role="captain"
        )
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        info = "SELECT team,role,admin_role FROM users WHERE id=?"
        self.assertEqual(
            tuple(self.db.execute(info, (uid,)).fetchone()), (1, "captain", "admin")
        )
        page = self.admin.get("/team").get_data(as_text=True)
        self.assertIn('rank-captain">队长</span>', page)
        page = self.admin.get("/team?team=4").get_data(as_text=True)
        self.assertIn('rank-admin">管理员</span>', page)
        self.assertIn('rank-captain">队长</span>', page)
        self.assertIn('一队·竞速组</small>', page)
        self.assertIn("<h1>管理员</h1>", page)
        self.assertIn("<span>管理员</span>", officer.get("/account").get_data(as_text=True))
        self.assertIn("系统管理员", page)
        self.assertNotIn("申请加入", page)
        self.assertEqual(officer.get("/reviews/registration").status_code, 200)
        self.assertEqual(
            self.post(
                officer, "/team", action="set_admin", user=uid, admin_role="system"
            ).status_code,
            403,
        )
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="")
        self.assertEqual(
            tuple(self.db.execute(info, (uid,)).fetchone()), (1, "captain", "")
        )
        self.assertEqual(officer.get("/reviews").status_code, 403)
        self.post(self.admin, "/team", action="set_admin", user=1, admin_role="")
        self.assertEqual(
            self.scalar("SELECT admin_role FROM users WHERE id=1"), "system"
        )
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        self.post(self.admin, "/team", action="remove", user=uid)
        self.assertEqual(
            tuple(self.db.execute(info, (uid,)).fetchone()), (0, "member", "admin")
        )

    def test_legacy_admin_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "yunxi.sqlite3"
            with closing(connect(path)) as db:
                db.executescript("""
                    CREATE TABLE users(id INTEGER PRIMARY KEY,role TEXT,team INTEGER);
                    INSERT INTO users VALUES (1,'system',3),(2,'admin',2),(3,'examiner',1),(4,'member',3);
                    CREATE TABLE requests(state TEXT);
                    INSERT INTO requests VALUES ('pending'),('approved');
                """)
                setup(path)
                setup(path)
                self.assertEqual(
                    list(
                        map(
                            tuple,
                            db.execute(
                                "SELECT role,admin_role,team FROM users ORDER BY id"
                            ),
                        )
                    ),
                    [
                        ("member", "system", 0),
                        ("member", "admin", 2),
                        ("examiner", "", 1),
                        ("member", "", 0),
                    ],
                )
                self.assertEqual(
                    db.execute(
                        "SELECT count(*) FROM requests WHERE state='pending'"
                    ).fetchone()[0],
                    0,
                )

    def test_team_priority_and_badges(self):
        _, viewer = self.person("12341002", "A普通", team=1)
        for uid, nick, role, level in [
            ("12341003", "B管理", "member", "admin"),
            ("12341004", "C副队", "examiner", ""),
            ("12341005", "D队长", "captain", "admin"),
            ("12341006", "E系统", "member", "system"),
        ]:
            key, _ = self.person(uid, nick)
            self.post(
                self.admin,
                "/team",
                action="save_settings",
                user=key,
                team=1,
                role=role,
                admin_role=level,
            )
        page = viewer.get("/team").get_data(as_text=True)
        self.assertEqual(
            re.findall(r'class="driver-name"[^>]*>([^<]+)', page),
            ["D队长", "C副队", "E系统", "B管理", "A普通"],
        )
        self.assertNotIn("<th>职务</th>", page)
        headlines = re.findall(r'<div class="member-headline">(.*?)</div>', page, re.S)
        self.assertEqual(headlines[0].count('class="role-tag '), 2)
        self.assertNotIn("role-tag", headlines[-1])
        self.assertEqual(page.count('rank-admin">管理员</span>'), 2)
        self.assertIn('rank-examiner">副队长</span>', page)
        self.assertIn('rank-captain">队长</span>', page)
        self.assertNotIn("/team?team=4", page)
        self.assertNotIn("未分队", page)

    def test_team_tabs_and_third_team_permissions(self):
        captain_id, captain = self.person("12341002", "休闲队长", team=3)
        other_id, other = self.person("12341003", "竞速成员", team=1)
        uid, racer = self.person("12341004", "新人")
        self.post(
            self.admin,
            "/team",
            action="assign",
            user=captain_id,
            team=3,
            role="captain",
        )
        page = captain.get("/team").get_data(as_text=True)
        for label in (
            "一队·竞速组",
            "二队·娱乐组",
            "三队·休闲组",
        ):
            self.assertIn(label, page)
        for hidden in ("未分队", "/team?team=4", "新人"):
            self.assertNotIn(hidden, page)
        self.assertIn('name="member_uid"', page)
        for client in (captain, other, racer):
            for group in (0, 4):
                self.assertEqual(client.get(f"/team?team={group}").status_code, 403)
        self.assertEqual(captain.get(f"/members/{uid}").status_code, 404)
        self.assertNotIn("新人", captain.get("/matches").get_data(as_text=True))
        self.assertIn("休闲队长", page)
        self.assertNotIn("竞速成员", page)
        self.assertEqual(page.count('<table class="team-list'), 1)
        self.assertNotIn("休闲队长", other.get("/team?team=1").get_data(as_text=True))
        self.assertIn("新人", self.admin.get("/team?team=0").get_data(as_text=True))
        self.assertEqual(
            self.post(
                captain, "/team", action="add", user=other_id, team=3
            ).status_code,
            403,
        )
        result = self.post(
            captain, "/team?team=3", action="add", member_uid="12341004", team=3
        )
        self.assertEqual(result.location, "/team?team=3")
        self.assertIn("任命副队长", captain.get("/team").get_data(as_text=True))
        self.post(captain, "/team", action="set_examiner", user=uid, role="examiner")
        self.assertIn("卸任副队长", captain.get("/team").get_data(as_text=True))
        self.assertEqual(
            self.scalar("SELECT role FROM users WHERE id=?", uid), "examiner"
        )
        self.assertIn(
            "三队·休闲组 · 副队长", racer.get("/account").get_data(as_text=True)
        )
        self.assertEqual(
            self.post(racer, "/team", action="remove", user=other_id).status_code, 403
        )
        self.post(captain, "/team", action="remove", user=uid)
        self.assertEqual(self.scalar("SELECT team FROM users WHERE id=?", uid), 0)

    def test_week_team_constraint_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.db"
            with closing(connect(path)) as db:
                db.execute("""CREATE TABLE weeks(id INTEGER PRIMARY KEY, title TEXT NOT NULL,
                    deadline TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft', map INTEGER REFERENCES maps,
                    vote_deadline TEXT, team INTEGER NOT NULL DEFAULT 1 CHECK(team IN (1,2)))""")
                db.execute("PRAGMA foreign_keys=OFF")
                db.execute(
                    "INSERT INTO weeks(title,deadline,team) VALUES('二队','2099',2)"
                )
                db.execute(
                    "CREATE TABLE draws(id INTEGER PRIMARY KEY, week INTEGER REFERENCES weeks, map INTEGER)"
                )
                db.execute("INSERT INTO draws VALUES(1,1,1)")
                db.execute("""CREATE TABLE entries(week INTEGER REFERENCES weeks,
                    user INTEGER, time TEXT, ticks INTEGER, photo INTEGER, updated TEXT,
                    passcode TEXT, PRIMARY KEY(week,user))""")
                db.execute("INSERT INTO entries VALUES(1,1,'1.22.33',8233,NULL,'2026','proof')")
            setup(path)
            setup(path)
            with closing(connect(path)) as db:
                db.execute(
                    "INSERT INTO weeks(title,deadline,team) VALUES('三队','2099',3)"
                )
                self.assertEqual(
                    db.execute("SELECT team FROM weeks WHERE id=2").fetchone()[0], 3
                )
                self.assertEqual(
                    db.execute(
                        "SELECT team FROM weeks JOIN draws ON week=weeks.id"
                    ).fetchone()[0],
                    2,
                )
                self.assertEqual(
                    tuple(db.execute(
                        "SELECT w.unified,e.team,e.passcode FROM entries e JOIN weeks w ON w.id=e.week"
                    ).fetchone()),
                    (0, 2, "proof"),
                )
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_week_team_access(self):
        _, one = self.person("12341002", "一队成员", team=1)
        _, two = self.person("12341003", "二队成员", team=2)
        _, three = self.person("12341005", "三队成员", team=3)
        _, waiting = self.person("12341004", "待分队")
        fields = dict(deadline="2099-12-01T20:00", map=3)
        for team in (1, 2, 3):
            self.post(self.admin, "/weeks/new", target_team=team, action="select",
                      title=f"练习第{team}组", **fields)
        listing = self.admin.get("/weeks").get_data(as_text=True)
        self.assertNotIn('aria-label="作业队伍"', listing)
        for team, client in [(1, one), (2, two), (3, three)]:
            self.assertIn(f"练习第{team}组", listing)
            other = team % 3 + 1
            for path in ("/", f"/weeks?team={other}"):
                page = client.get(path).get_data(as_text=True)
                self.assertIn(f"练习第{team}组", page)
                self.assertNotIn(f"练习第{other}组", page)
                self.assertNotIn('aria-label="作业队伍"', page)
            self.assertEqual(client.get(f"/weeks/{team}").status_code, 200)
            path = f"/weeks/{other}"
            self.assertEqual(client.get(path).status_code, 403)
            self.assertEqual(client.get(f"{path}?team={team}&view=board").status_code, 403)
            for action in ("vote", "submit"):
                self.assertEqual(
                    self.post(client, path, action=action, team=other).status_code, 403
                )
            self.assertIn(f"练习第{other}组", self.admin.get(path).get_data(as_text=True))
        self.assertIn("暂未分队", waiting.get("/weeks").get_data(as_text=True))
        self.assertEqual(waiting.get("/weeks/1").status_code, 403)
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=2")  # Legacy week
        self.post(two, "/weeks/2", action="submit", time="1.12.34", photo=photo())
        proof = f"/media/{self.scalar('SELECT photo FROM entries')}"
        self.assertEqual(one.get(proof).status_code, 404)
        self.assertEqual(two.get(proof).status_code, 200)
        self.assertEqual(self.admin.get(proof).status_code, 200)

    def test_edit_published_week_permissions_and_results(self):
        uid, client = self.person("12341002", "成员", team=2)
        self.post(
            self.admin,
            "/weeks/new",
            team=2,
            title="初版",
            map=3,
            deadline="2099-12-01T20:00",
        )
        path = "/weeks/1/edit"

        def version():
            page = self.admin.get(path).get_data(as_text=True)
            return re.search(r'name="version" value="(.*?)"', page)[1]

        fields = dict(
            version=version(), title="修改", deadline="2099-12-02T20:00", map=1
        )
        for role in ("member", "captain", "examiner"):
            self.db.execute("UPDATE users SET role=? WHERE id=?", (role, uid))
            self.assertNotIn(path, client.get("/weeks/1").get_data(as_text=True))
            self.assertEqual(client.get(path).status_code, 403)
            self.assertEqual(self.post(client, path, **fields).status_code, 403)
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "初版")
        self.db.execute("UPDATE users SET admin_role='admin',team=1 WHERE id=?", (uid,))
        self.assertIn(path, client.get("/weeks/1").get_data(as_text=True))
        self.assertIn('href="/weeks/1" data-page-back', client.get(path).get_data(as_text=True))
        self.assertEqual(self.post(client, path, team=1, **fields).location, "/weeks/1")
        row = self.db.execute("SELECT team,title,map,deadline FROM weeks").fetchone()
        self.assertEqual(tuple(row), (2, "修改", 1, "2099-12-02T20:00:00"))
        self.post(self.admin, path, title="过期", version=fields["version"])
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "修改")
        proof = {"action": "submit", "passcode": self.replay(1, "01:11:11")}
        self.post(client, "/weeks/1", submitted_map=3, **proof)
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 0)
        self.post(client, "/weeks/1", submitted_map=1, **proof)
        self.assertNotIn('name="map"', self.admin.get(path).get_data(as_text=True))
        self.post(self.admin, path, version=version(), title="换图", map=3)
        self.assertEqual(self.scalar("SELECT map FROM weeks"), 1)
        self.post(self.admin, path, version=version(), title="保留记录")
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "保留记录")
        self.assertEqual(self.scalar("SELECT passcode FROM entries"), proof["passcode"])
        self.db.execute("UPDATE weeks SET deadline='2020-12-01T20:00:00'")
        self.post(self.admin, path, **dict(fields, version=version()))
        self.assertEqual(
            self.scalar("SELECT deadline FROM weeks"), "2099-12-02T20:00:00"
        )
        self.db.execute("UPDATE weeks SET deadline='2020-12-01T20:00:00'")
        self.post(self.admin, "/weeks/1", action="raffle", prize_name="1.88", lo=1, hi=1, count=1)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 1)
        self.post(self.admin, path, **dict(fields, version=version()))
        self.assertEqual(
            self.scalar("SELECT deadline FROM weeks"), "2020-12-01T20:00:00"
        )

    def test_edit_week_vote_preserves_ballots(self):
        self.db.execute("""INSERT INTO weeks(title,deadline,state,vote_deadline)
            VALUES('原名','2099-01-02T00:00:00','vote','2099-01-01T00:00:00')""")
        self.db.execute("INSERT INTO options VALUES(1,1,5)")
        path = "/weeks/1/edit"
        page = self.admin.get(path).get_data(as_text=True)
        version = re.search(r'name="version" value="(.*?)"', page)[1]
        fields = dict(title="新名", deadline="2099-02-02T00:00", version=version)
        self.post(self.admin, path, vote_deadline="2099-02-03T00:00", **fields)
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "原名")
        self.post(self.admin, path, vote_deadline="2099-02-01T00:00", **fields)
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "新名")
        self.assertEqual(self.scalar("SELECT votes FROM options"), 5)
        self.assertEqual(
            self.scalar("SELECT vote_deadline FROM weeks"), "2099-02-01T00:00:00"
        )

    def test_new_week_settings_page(self):
        listing = self.admin.get("/weeks").get_data(as_text=True)
        self.assertIn('href="/weeks/new"', listing)
        self.assertNotIn('id="create-week"', listing)
        page = self.admin.get("/weeks/new").get_data(as_text=True)
        self.assertIn('href="/weeks" data-page-back', page)
        self.assertIn('name="deadline"', page)
        self.assertIn('id="weekly-reel"', page)
        self.assertIn('name="target_team"', page)
        self.assertIn('name="title"', page)
        self.assertNotIn('id="choose-week-map"', page)
        self.assertEqual(self.scalar("SELECT count(*) FROM weeks"), 0)
        _, racer = self.person("12341002", "车手")
        self.assertEqual(racer.get("/weeks/new").status_code, 403)
        result = self.post(
            self.admin, "/weeks/new", title="独立设置", deadline="2099-12-01T20:00"
        )
        self.assertEqual(result.location, "/weeks/1")
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "draft")

    def test_named_raffle_team_range_and_winner_badges(self):
        drivers = [self.person(f"2234110{i}", f"车手{i}", team=2 if i == 4 else 1)
                   for i in range(1, 5)]
        self.post(self.admin, "/weeks/new", action="select_all", title="抽奖",
                  deadline="2099-12-01T20:00", map=2)
        path = "/weeks/1"
        for i, (_, client) in enumerate(drivers):
            self.post(client, path, action="submit", passcode=self.replay(2, f"01:2{i}:01"))
        draw = {"action": "raffle", "team": 1, "prize_name": " 1.88 ", "lo": 2, "hi": 3, "count": 2}
        self.post(self.admin, path, **draw)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 0)
        self.db.execute("UPDATE weeks SET deadline='2020-01-01'")
        page = self.admin.get(path).get_data(as_text=True)
        self.assertEqual(page.count('id="draw-week-prize"'), 1)
        self.assertLess(page.index('name="prize_name"'), page.index('name="team"'))
        self.assertIn('data-places="[1, 2, 3]"', page)
        self.assertEqual(self.post(drivers[0][1], path, **draw).status_code, 403)
        for invalid in ({"prize_name": " "}, {"prize_name": "字" * 31}, {"team": 3},
                        {"team": 2}, {"lo": 0}, {"hi": 4}, {"count": 3}, {"count": 0}):
            self.post(self.admin, path, **(draw | invalid))
            self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 0)
        self.post(self.admin, path, **draw)
        self.assertEqual(
            list(map(tuple, self.db.execute("SELECT user,place,round,prize_name FROM prizes ORDER BY place"))),
            [(drivers[1][0], 2, 1, "1.88"), (drivers[2][0], 3, 1, "1.88")],
        )
        self.post(self.admin, path, **draw)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 2)
        for team in (1, 2):
            self.post(self.admin, path, action="raffle", team=team, lo=1, hi=1,
                      count=1, prize_name="0.88")
        self.assertEqual(self.scalar("SELECT round FROM prizes WHERE user=?", drivers[0][0]), 2)
        self.assertEqual(self.scalar("SELECT round FROM prizes WHERE user=?", drivers[3][0]), 1)
        html = drivers[0][1].get(path).get_data(as_text=True)
        self.assertNotIn("作业奖励", html)
        self.assertNotIn('id="week-raffle"', html)
        self.assertEqual(html.count('class="winner-prize"'), 4)
        for uid, _ in drivers:
            row = html.split(f'href="/members/{uid}"', 1)[1].split("</tr>", 1)[0]
            prize = self.scalar("SELECT prize_name FROM prizes WHERE user=?", uid)
            self.assertIn(f"<span>{prize}</span>", row)

    def test_prize_name_migration_preserves_earlier_draws(self):
        self.post(self.admin, "/weeks", title="旧作业", deadline="2099-12-01T20:00", map=3)
        self.post(self.admin, "/weeks/1", action="submit", passcode=self.replay(3, "01:21:30"))
        self.db.execute("UPDATE weeks SET deadline='2020-01-01'")
        self.db.execute("DROP TABLE prizes")
        self.db.execute("""CREATE TABLE prizes(id INTEGER PRIMARY KEY, week INTEGER, round INTEGER,
                           user INTEGER, place INTEGER, lo INTEGER, hi INTEGER, UNIQUE(week,user))""")
        self.db.execute("INSERT INTO prizes VALUES(10,1,1,1,1,1,1)")
        path = self.db.execute("PRAGMA database_list").fetchone()["file"]
        setup(path)
        self.assertEqual(tuple(self.db.execute("SELECT * FROM prizes").fetchone()),
                         (10, 1, 1, 1, 1, 1, 1, ""))
        self.assertIn("<span>中奖</span>", self.admin.get("/weeks/1").get_data(as_text=True))
        self.db.execute("UPDATE prizes SET prize_name='1.88'")
        setup(path)
        self.assertEqual(self.scalar("SELECT prize_name FROM prizes"), "1.88")
        self.post(self.admin, "/weeks/1", action="raffle", team=2, prize_name="其他",
                  lo=1, hi=1, count=1)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 1)

    def test_publish_all_teams_separate_rankings(self):
        members = {
            t: self.person(f"1234200{t}", f"车手{t}", team=t)[1] for t in (1, 2, 3)
        }
        fields = {"title": "三队练习", "deadline": "2099-12-01T20:00", "map": 2,
                  "action": "select_all", "team": 2}
        path = "/weeks/1"
        self.assertEqual(self.post(members[2], "/weeks/new", **fields).status_code, 403)
        self.post(self.admin, "/weeks/new", **(fields | {"map": ""}))
        self.assertEqual(self.scalar("SELECT count(*) FROM weeks"), 0)
        self.assertEqual(self.post(self.admin, "/weeks/new", **fields).location, path)
        self.post(self.admin, "/weeks/new", **fields)
        self.assertEqual(self.scalar("SELECT count(*) FROM weeks"), 1)
        self.assertEqual(self.scalar("SELECT unified FROM weeks"), 1)
        for team, client in members.items():
            page = client.get(path).get_data(as_text=True)
            self.assertEqual(page.count('id="submit-week-result"'), 1)
            self.assertNotIn('name="photo"', page)
            self.post(client, path, action="submit", team=team % 3 + 1,
                      passcode=self.replay(2, f"01:4{team}:00", f"ABCD123{team}"))
        self.assertEqual(self.scalar("SELECT count(DISTINCT team) FROM entries WHERE week=1"), 3)
        for viewer in (*members.values(), self.admin):
            listing = viewer.get("/weeks").get_data(as_text=True)
            self.assertEqual(listing.count('href="/weeks/1"'), 1)
            self.assertIn("3 人已提交", listing)

        def check_columns(viewer, own_team=None, url=path):
            detail = viewer.get(url).get_data(as_text=True)
            self.assertNotIn("week-tabs", detail)
            self.assertNotIn('id="week-notice"', detail)
            self.assertEqual(detail.count('class="result-board"'), 3)
            columns = re.findall(r'<section [^>]*data-team="([123])"[^>]*>(.*?)</table>', detail, re.S)
            self.assertEqual([int(team) for team, _ in columns], [1, 2, 3])
            for number, column in columns:
                team = int(number)
                self.assertIn(f'id="team-board-{team}"', detail)
                self.assertIn(f"1.4{team}.00", column)
                self.assertNotIn(f"1.4{team % 3 + 1}.00", column)
                self.assertIn('rank r1">01', column)
                self.assertNotIn('rank r2"', column)
                if own_team is None or own_team == team:
                    self.assertIn(f"ABCD123{team}", column)
                else:
                    self.assertNotIn(f"ABCD123{team}", detail)

        check_columns(self.admin)
        check_columns(members[1], 1, f"{path}?team=3")
        for team, client in members.items():
            check_columns(client, team)
            home = client.get("/").get_data(as_text=True)
            self.assertIn('href="/weeks/1"', home)
            self.assertIn(f"1.4{team}.00", home)
            self.assertNotIn(f"1.4{team % 3 + 1}.00", home)
            self.assertIn('rank r1">01', home)
            self.assertNotIn('rank r2"', home)
        edit = path + "/edit"
        page = self.admin.get(edit).get_data(as_text=True)
        self.assertNotIn('name="map"', page)
        version = re.search(r'name="version" value="(.*?)"', page)[1]
        self.post(self.admin, edit, title="练习更新", version=version)
        for client in members.values():
            self.assertIn("练习更新", client.get("/weeks").get_data(as_text=True))
        self.db.execute("UPDATE weeks SET deadline='2020-01-01T00:00:00'")
        for team in members:
            self.post(self.admin, path, action="raffle", prize_name=f"奖励{team}", team=team, lo=1, hi=1, count=1)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes WHERE round=1 AND place=1"), 3)
        page = members[1].get(path).get_data(as_text=True)
        self.assertNotIn("draw-week-prize", page)
        admin_page = self.admin.get(path).get_data(as_text=True)
        self.assertNotIn("team-prizes", admin_page)
        self.assertNotIn("draw-week-prize", admin_page)  # Nobody left to draw.
        for team in members:
            for html in (page, admin_page):
                column = html.split(f'id="team-board-{team}"', 1)[1].split("</section>", 1)[0]
                self.assertIn(f"车手{team}", column)
                self.assertIn(f"奖励{team}", column.split("</tr>")[-2])
                self.assertNotIn(f"奖励{team % 3 + 1}", column)
        ids = re.findall(r'\sid="([^"]+)"', admin_page)
        self.assertEqual(len(ids), len(set(ids)))
        self.post(self.admin, path, action="delete")
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 0)
        for client in members.values():
            self.assertEqual(client.get(path).status_code, 404)

    def test_unified_week_uses_member_team_for_self_and_proxy(self):
        uid, driver = self.person("12342001", "参赛车手", team=3)
        officer_id, officer = self.person("12342002", "队务员", team=2)
        waiting_id, waiting = self.person("12342003", "待分队")
        self.post(self.admin, "/team", action="set_admin", user=officer_id, admin_role="admin")
        self.post(self.admin, "/weeks/new", title="统一代录", deadline="2099-12-01T20:00",
                  map=2, team=1, action="select_all")
        path = "/weeks/1"
        record = path + "/submit-for"
        fields = {"passcode": self.replay(2, "01:39:88"), "team": 1}
        self.post(waiting, path, action="submit", **fields)
        self.assertNotIn("统一代录", waiting.get("/weeks").get_data(as_text=True))
        self.assertEqual(waiting.get(path + "?team=1&view=board").status_code, 403)
        self.assertEqual(self.post(driver, record, submit_for=officer_id, **fields).status_code, 403)
        self.assertEqual(self.post(officer, record, submit_for=waiting_id, **fields).status_code, 403)
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 0)
        page = officer.get(path + "?team=1").get_data(as_text=True)
        self.assertIn("12342001", page)
        self.post(officer, path, action="submit", **fields)
        self.post(officer, record, submit_for=uid, **fields)
        self.assertEqual(self.scalar("SELECT team FROM entries WHERE user=?", officer_id), 2)
        self.assertEqual(self.scalar("SELECT team FROM entries WHERE user=?", uid), 3)
        self.db.execute("UPDATE users SET team=1 WHERE id=?", (uid,))
        self.post(driver, path, action="submit", passcode=self.replay(2, "01:38:60"))
        self.assertEqual(self.scalar("SELECT count(*) FROM entries WHERE user=?", uid), 1)
        self.assertEqual(self.scalar("SELECT team FROM entries WHERE user=?", uid), 1)
        self.assertIn("1.38.60", driver.get(path).get_data(as_text=True))
        page = officer.get(path + "?team=3").get_data(as_text=True)
        self.assertEqual(page.count('class="result-board"'), 2)
        self.assertIn("1.38.60", page)
        self.assertIn("1.39.88", page)
        self.assertIn("暂无成绩", page)

    def test_merged_week_link_preserves_submission_but_not_stale_admin_actions(self):
        uid, driver = self.person("12342002", "车手", team=2)
        self.post(self.admin, "/weeks/new", title="合并练习", deadline="2099-12-01T20:00",
                  action="select_all", map=2)
        self.db.execute("""INSERT INTO weeks(title,deadline,state,team,merged_into)
                           VALUES('旧入口','2099','merged',2,1)""")
        page = driver.get("/weeks/2", follow_redirects=True)
        self.assertEqual(page.request.path, "/weeks/1")
        self.assertNotIn("旧入口", driver.get("/weeks").get_data(as_text=True))
        with driver.session_transaction() as session:
            data = {"action": "submit", "passcode": self.replay(2, "01:40:01"), "_csrf": session["csrf"]}
        driver.post("/weeks/2", data=data, follow_redirects=True)
        self.post(self.admin, "/weeks/2", action="delete")
        self.assertEqual(tuple(self.db.execute("SELECT user,week,team FROM entries").fetchone()), (uid, 1, 2))

    def test_publish_all_teams_from_draw(self):
        fields = dict(title="抽图练习", deadline="2099-12-01T20:00", team=3)
        self.post(self.admin, "/weeks/new", action="draw", **fields)
        chosen = self.scalar("SELECT map FROM draws")
        page = self.admin.get("/weeks/1").get_data(as_text=True)
        self.assertIn("三队统一布置", page)
        self.assertIn("仅发布到当前队", page)
        self.post(self.admin, "/weeks/1", action="select_all", map=chosen, **fields)
        self.assertEqual(self.scalar("SELECT count(*) FROM weeks"), 1)
        row = self.db.execute("SELECT state,map,unified FROM weeks").fetchone()
        self.assertEqual(tuple(row), ("open", chosen, 1))
        self.assertEqual(self.scalar("SELECT count(*) FROM draws"), 1)

    def test_inline_week_draw_and_publish(self):
        with self.admin.session_transaction() as session:
            form = dict(
                _csrf=session["csrf"],
                title="测试",
                team=2,
                deadline="2099-12-01T20:00",
                action="draw",
            )
        headers = {"Accept": "application/json"}
        first = self.admin.post("/weeks/new", data=form, headers=headers).get_json()
        path = first["week_url"]
        self.assertEqual(path, "/weeks/1")
        self.assertEqual(self.scalar("SELECT team FROM weeks"), 2)
        form.update(team=1, title="冬季训练", deadline="2099-12-02T20:00")
        second = self.admin.post(path, data=form, headers=headers).get_json()
        self.assertEqual(len(second["draws"]), 2)
        self.assertEqual(self.scalar("SELECT team FROM weeks"), 2)
        self.assertEqual(self.scalar("SELECT count(*) FROM weeks"), 1)
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "冬季训练")
        self.assertEqual(
            self.scalar("SELECT deadline FROM weeks"), "2099-12-02T20:00:00"
        )
        form.update(action="select", target_team=3, map=second["map"])
        self.admin.post(path, data=form)
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "open")
        self.assertEqual(self.scalar("SELECT team FROM weeks"), 3)
        self.assertEqual(self.scalar("SELECT unified FROM weeks"), 0)

    def test_week_notice_without_title(self):
        self.db.execute("""INSERT INTO week_notices(team,title,body,updated)
            VALUES(1,'原有通知内容','','2026-12-01')""")
        page = self.admin.get("/weeks?team=1").get_data(as_text=True)
        self.assertNotIn('id="announcement-form"', page)
        self.assertIn('href="/weeks/notice"', page)
        page = self.admin.get("/weeks/notice").get_data(as_text=True)
        self.assertNotIn('name="title"', page)
        self.assertIn("原有通知内容</textarea>", page)
        version = re.search(r'name="version" value="([a-f0-9]+)"', page)[1]
        self.post(self.admin, "/weeks/notice", version=version, photo=photo())
        page = self.admin.get("/weeks?team=2").get_data(as_text=True)
        self.assertIn('alt="作业公告配图"', page)
        self.assertNotIn('name="title"', page)

    def test_week_notice_is_shared_and_separate_from_club_news(self):
        _, racer = self.person("12341002", "车手", team=2)
        _, other = self.person("12341003", "其他队员", team=1)
        self.post(self.admin, "/announcements", title="全队通知", body="车队活动")
        self.post(
            self.admin,
            "/weeks/new",
            title="练习",
            team=2,
            deadline="2099-12-01T20:00",
            map=3,
        )
        path = "/weeks/notice"
        fields = dict(body="**不晚于周五**")
        listing = self.admin.get("/weeks?team=2").get_data(as_text=True)
        self.assertIn("车队作业", listing)
        self.assertNotIn('name="title"', listing)
        self.assertIn(
            'name="title"', self.admin.get("/announcements").get_data(as_text=True)
        )
        self.post(self.admin, path, body="  ")
        self.assertEqual(self.scalar("SELECT count(*) FROM week_notices"), 0)
        self.assertEqual(racer.get(path).status_code, 403)
        self.assertEqual(self.post(racer, path, **fields).status_code, 403)
        self.assertEqual(
            self.post(self.admin, "/weeks/notice/4", **fields).status_code, 404
        )
        self.post(self.admin, path, photo=photo(), **fields)
        image = f"/media/{self.scalar('SELECT photo FROM week_notices')}"
        self.assertEqual(other.get(image).status_code, 200)
        self.assertEqual(racer.get(image).status_code, 200)
        self.assertEqual(self.app.test_client().get(image).status_code, 302)
        page = racer.get("/weeks").get_data(as_text=True)
        self.assertIn("<strong>不晚于周五</strong>", page)
        self.assertNotIn("week-notice-editor", page)
        for viewer in (racer, self.admin):
            detail = viewer.get("/weeks/1").get_data(as_text=True)
            for text in ("不晚于周五", image, 'id="week-notice"', "/weeks/notice"):
                self.assertNotIn(text, detail)
        for route in ("/", "/announcements"):
            page = self.admin.get(route).get_data(as_text=True)
            self.assertIn("全队通知", page)
            self.assertNotIn("不晚于周五", page)
        self.assertIn("不晚于周五", other.get("/weeks").get_data(as_text=True))

        def version():
            page = self.admin.get(path).get_data(as_text=True)
            return re.search(r'name="version" value="([a-f0-9]+)"', page)[1]

        old = version()
        result = self.post(self.admin, path + "?week=1", version=old, body="更新说明")
        self.assertEqual(result.location, "/weeks#week-notice")
        self.post(self.admin, path, action="delete", version=old)
        self.assertIn("更新说明", racer.get("/weeks").get_data(as_text=True))
        self.assertIn("更新说明", other.get("/weeks").get_data(as_text=True))
        self.assertEqual(racer.get(image).status_code, 200)
        self.post(self.admin, path, action="delete", version=version())
        self.assertEqual(racer.get(image).status_code, 404)
        self.assertEqual(self.scalar("SELECT count(*) FROM week_notices"), 0)
        self.assertEqual(self.scalar("SELECT title FROM news"), "全队通知")
        self.assertEqual(self.scalar("SELECT title FROM weeks"), "练习")

    def test_announcement_markdown_preview_and_publication(self):
        draft = (
            "## 周训练\n\n**集合**\n第二行\n\n- `十一城`\n- [地图](/maps)\n\n"
            "> 准时签到\n\n![路线图](/static/mark.svg)\n\n"
            "| 图片 | 圈数 |\n| --- | --- |\n| 路线图 | 2 |\n\n"
            "<aside>原样文字</aside>\n\n[危险目标](javascript:unused) "
            "![非法图片](data:text/plain,hello) [不安全](jav&#x61;script:unused)"
        )
        path = "/announcements/preview"
        guest = self.app.test_client()
        guest.get("/login")
        _, member = self.person("12342001", "队员")
        self.assertEqual(self.post(guest, path, body=draft).location, "/login")
        self.assertEqual(self.post(member, path, body=draft).status_code, 403)
        self.assertEqual(self.admin.post(path, data={"body": draft}).status_code, 400)
        self.assertEqual(self.post(self.admin, path, body="长" * 4001).status_code, 400)
        code = self.post(self.admin, path, body="    <路线>\r\n    继续")
        self.assertIn("<pre><code>&lt;路线&gt;\n继续", code.get_json()["html"])
        preview = self.post(self.admin, path, body=draft)
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(self.scalar("SELECT count(*) FROM news"), 0)
        rendered = preview.get_json()["html"]
        for part in (
            "<h2>周训练</h2>",
            "<strong>集合</strong><br />\n第二行",
            "<ul>",
            "<li><code>十一城</code></li>",
            '<a href="/maps">地图</a>',
            "<blockquote>",
            '<img src="/static/mark.svg" alt="路线图"',
            "<table>",
            "&lt;aside&gt;原样文字&lt;/aside&gt;",
        ):
            self.assertIn(part, rendered)
        self.assertNotRegex(rendered, r'(?:href|src)="(?:javascript|data):')
        self.assertNotIn("<aside>", rendered)
        self.post(
            self.admin, "/announcements", title="周训练安排", body=draft, photo=photo()
        )
        self.assertEqual(self.scalar("SELECT body FROM news"), draft)
        pic = self.scalar("SELECT photo FROM news")
        for url in ("/announcements", "/"):
            page = member.get(url).get_data(as_text=True)
            self.assertIn(rendered, page)
            self.assertIn(f'src="/media/{pic}"', page)

    def test_edit_published_announcements_preserves_date_and_updates_photo(self):
        self.post(self.admin, "/announcements", title="旧训练", body="历史安排")
        self.post(
            self.admin, "/announcements", title="周训练", body="**集合**", photo=photo()
        )
        path = "/announcements/2/edit"
        guest = self.app.test_client()
        self.assertEqual(guest.get(path).location, "/login")
        _, member = self.person("12342002", "车手")
        self.assertEqual(
            self.post(member, path, title="越权", body="测试").status_code, 403
        )

        def version(url):
            page = self.admin.get(url).get_data(as_text=True)
            return re.search(r'name="version" value="([0-9a-f]+)"', page).group(1)

        previous = version(path)
        photo_id, author, created = self.db.execute(
            "SELECT photo,author,created FROM news WHERE id=2"
        ).fetchone()
        response = self.post(
            self.admin, path, title="训练变更", body="**新时间**", version=previous
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, "/announcements#news-2")
        self.assertEqual(
            tuple(
                self.db.execute(
                    "SELECT photo,author,created FROM news WHERE id=2"
                ).fetchone()
            ),
            (photo_id, author, created),
        )
        for url in ("/", "/announcements"):
            html = member.get(url).get_data(as_text=True)
            self.assertIn("训练变更", html)
            self.assertIn("<strong>新时间</strong>", html)
            self.assertIn(f'src="/media/{photo_id}"', html)

        self.post(self.admin, path, title="失效修改", version=previous)
        self.assertEqual(self.scalar("SELECT title FROM news WHERE id=2"), "训练变更")
        replacement = self.post(
            self.admin,
            path,
            title="训练变更",
            body="**新时间**",
            photo=photo("blue"),
            version=version(path),
        )
        self.assertEqual(replacement.status_code, 303)
        new_photo = self.scalar("SELECT photo FROM news WHERE id=2")
        self.assertNotEqual(new_photo, photo_id)
        self.assertEqual(member.get(f"/media/{photo_id}").status_code, 404)
        self.assertEqual(guest.get(f"/media/{new_photo}").location, "/login")
        self.assertEqual(member.get(f"/media/{new_photo}").status_code, 200)
        self.post(
            self.admin,
            path,
            title="训练变更",
            body="**新时间**",
            remove_photo="1",
            version=version(path),
        )
        self.assertIsNone(self.scalar("SELECT photo FROM news WHERE id=2"))
        self.assertEqual(member.get(f"/media/{new_photo}").status_code, 404)

        older = "/announcements/1/edit"
        self.post(
            self.admin,
            older,
            title="旧训练修订",
            body="历史安排",
            version=version(older),
        )
        home = member.get("/").get_data(as_text=True)
        self.assertIn("训练变更", home)
        self.assertNotIn("旧训练修订", home)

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
        water_tracks = """SELECT group_concat(name, '，') FROM (
            SELECT name FROM maps WHERE instr(',' || tag || ',', ',水图,') > 0 ORDER BY id
        )"""
        self.assertEqual(self.scalar(water_tracks), "荒墟日月，11城")
        self.post(self.admin, "/maps", action="bulk", tag="水图", names="不存在")
        self.assertEqual(self.scalar(water_tracks), "荒墟日月，11城")
        self.post(
            self.admin,
            "/announcements",
            title="练习日",
            body="周末集合\n准时出发",
            photo=photo(),
        )
        self.assertIn("练习日", self.admin.get("/").get_data(as_text=True))
        self.assertIn(
            "周末集合<br />\n准时出发",
            self.admin.get("/announcements").get_data(as_text=True),
        )
        pic = self.scalar("SELECT photo FROM news")
        self.assertEqual(self.admin.get(f"/media/{pic}").mimetype, "image/webp")

    def test_weekly_draw_returns_result_and_ballot_without_redirect(self):
        self.post(self.admin, "/weeks", title="转盘作业", deadline="2099-12-15T20:00")
        path = "/weeks/1"
        with self.admin.session_transaction() as session:
            csrf = session["csrf"]
        for index in range(2):
            with patch(
                "yunxi.weeks.secrets.choice",
                side_effect=lambda pool, index=index: pool[index],
            ):
                response = self.admin.post(
                    path,
                    data={"_csrf": csrf, "action": "draw"},
                    headers={"Accept": "application/json"},
                )
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertEqual(len(payload["draws"]), index + 1)
            self.assertEqual(payload["draws"][-1]["map"], payload["map"])
            self.assertEqual(payload["draws"][-1]["name"], payload["winner"])
            self.assertIn(payload["winner"], payload["pool"])
            self.assertEqual([track["name"] for track in payload["tracks"]], payload["pool"])
            self.assertTrue(payload["tracks"][index]["image"])
            self.assertEqual(len(payload["candidate_ids"]), index + 1)
        self.db.execute("UPDATE weeks SET state='open', map=1 WHERE id=1")
        conflict = self.admin.post(
            path,
            data={"_csrf": csrf, "action": "draw"},
            headers={"Accept": "application/json"},
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(self.scalar("SELECT count(*) FROM draws WHERE week=1"), 2)

    def test_week_vote_replacement_ranking_and_raffle(self):
        _, member = self.person("12341002", "云曦", team=1)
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
        for deadline in ("", "2001-01-01T00:00", "2099-12-15T20:00"):
            self.post(
                self.admin, path, action="poll", choice=choices, vote_deadline=deadline
            )
            self.assertEqual(self.scalar("SELECT state FROM weeks"), "draft")
        self.post(
            self.admin,
            path,
            action="poll",
            choice=choices,
            vote_deadline="2099-12-14T20:00",
        )
        ballot = member.get(path).get_data(as_text=True)
        for choice in choices:
            self.assertIn(f'name="choice" value="{choice}"', ballot)
        self.post(member, path, action="vote", choice=choices[1])
        self.post(member, path, action="vote", choice=choices[0])
        self.assertEqual(self.scalar("SELECT sum(votes) FROM options"), 1)
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "vote")
        # A POST at the exact cutoff tallies the poll before rejecting a late vote.
        with patch("yunxi.weeks.now", return_value="2099-12-14T20:00:00"):
            self.post(self.admin, path, action="vote", choice=choices[0])
        self.assertEqual(self.scalar("SELECT sum(votes) FROM options"), 1)
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "open")
        self.assertEqual(self.scalar("SELECT map FROM weeks"), choices[1])
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=1")  # Legacy week
        self.post(member, path, action="submit", proof_type="qr", time="invalid")
        week = member.get(path).get_data(as_text=True)
        self.assertRegex(week, r'name="time"\s+placeholder="2\.11\.52"')
        self.assertIn("成绩请按 分.秒.百分秒 填写，例如 2.11.52。", week)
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
        self.post(self.admin, path, action="raffle", prize_name="1.88", lo=1, hi=2, count=1)
        self.assertEqual(self.scalar("SELECT count(*) FROM prizes"), 0)
        self.db.execute("UPDATE weeks SET deadline='2001-01-01T00:00:00'")
        self.post(member, path, action="submit", time="0.30.00", photo=photo())
        self.assertEqual(
            self.scalar("SELECT time FROM entries ORDER BY ticks"), "1.20.03"
        )
        for _ in range(3):
            self.post(self.admin, path, action="raffle", prize_name="1.88", lo=1, hi=2, count=1)
        self.assertEqual(self.scalar("SELECT count(DISTINCT user) FROM prizes"), 2)
        self.assertEqual(self.scalar("SELECT max(round) FROM prizes"), 2)

    def test_delete_week_cleans_records_and_reserves_old_url(self):
        user, member = self.person("12341002", "参赛成员", team=1)
        self.post(self.admin, "/weeks", title="待删除作业", deadline="2099-12-15T20:00")
        self.db.execute("UPDATE weeks SET state='open',map=1 WHERE id=1")
        self.db.execute("INSERT INTO draws(week,map) VALUES(1,1)")
        self.db.execute("INSERT INTO options VALUES(1,1,1)")
        self.db.execute("INSERT INTO voters VALUES(1,?)", (user,))
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=1")  # Legacy week
        self.post(member, "/weeks/1", action="submit", time="2.11.52", photo=photo())
        self.db.execute(
            "INSERT INTO prizes(week,round,user,place,lo,hi) VALUES(1,1,?,1,1,1)",
            (user,),
        )
        screenshot = self.scalar("SELECT photo FROM entries WHERE week=1")
        self.post(self.admin, "/weeks", title="其他作业", deadline="2099-12-18T20:00")
        self.db.execute("UPDATE weeks SET state='open',map=2 WHERE id=2")
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=2")  # Legacy week
        self.post(member, "/weeks/2", action="submit", time="2.11.52", photo=photo())
        other_screenshot = self.scalar("SELECT photo FROM entries WHERE week=2")

        self.assertNotIn(
            ">删除作业</button>", member.get("/weeks/1").get_data(as_text=True)
        )
        self.assertEqual(
            self.post(member, "/weeks/1", action="delete").status_code, 403
        )
        self.assertEqual(
            self.admin.post("/weeks/1", data={"action": "delete"}).status_code, 400
        )
        self.assertIn(
            ">删除作业</button>", self.admin.get("/weeks/1").get_data(as_text=True)
        )
        response = self.post(self.admin, "/weeks/1", action="delete")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], "/weeks")
        self.assertNotIn("待删除作业", self.admin.get("/weeks").get_data(as_text=True))
        self.assertEqual(self.admin.get("/weeks/1").status_code, 404)
        self.assertEqual(self.admin.get(f"/media/{screenshot}").status_code, 404)
        self.assertEqual(self.admin.get(f"/media/{other_screenshot}").status_code, 200)
        for table in ("draws", "options", "voters", "entries", "prizes"):
            self.assertEqual(
                self.scalar(f"SELECT count(*) FROM {table} WHERE week=1"), 0
            )

        self.post(self.admin, "/weeks/2", action="delete")
        self.post(self.admin, "/weeks", title="新作业", deadline="2099-12-20T20:00")
        self.assertEqual(
            self.post(self.admin, "/weeks/2", action="delete").status_code, 404
        )
        self.assertEqual(self.admin.get("/weeks/3").status_code, 200)

    def test_existing_poll_can_set_deadline_and_settles_tie_on_homepage(self):
        self.db.execute(
            "INSERT INTO weeks(title, deadline, state) VALUES(?, ?, 'vote')",
            ("并列验证", "2099-12-15T20:00:00"),
        )
        self.db.executemany("INSERT INTO draws(week,map) VALUES(1,?)", [(2,), (1,)])
        self.db.executemany(
            "INSERT INTO options(week,map,votes) VALUES(1,?,1)", [(1,), (2,)]
        )
        guest = self.app.test_client()
        guest.get("/")
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "vote")
        self.post(
            self.admin,
            "/weeks/1",
            action="vote_deadline",
            vote_deadline="2099-12-14T20:00",
        )
        with patch("yunxi.weeks.now", return_value="2099-12-15T10:00:00"):
            home = guest.get("/").get_data(as_text=True)
        self.assertEqual(self.scalar("SELECT state FROM weeks"), "open")
        self.assertEqual(self.scalar("SELECT map FROM weeks"), 2)
        self.assertNotIn("八闽山海", home)
        self.assertIn("八闽山海", self.admin.get("/").get_data(as_text=True))

    def test_guest_routes_require_login_and_home_only_shows_assessment(self):
        self.post(self.admin, "/announcements", title="内部旧公告", photo=photo())
        self.post(self.admin, "/announcements", title="首页公告", photo=photo("blue"))
        self.post(
            self.admin, "/weeks", title="登录后可见的作业", deadline="2099-12-20T20:00", map=2
        )
        pub = self.scalar("SELECT photo FROM news WHERE id=2")
        private = self.scalar("SELECT photo FROM news WHERE id=1")
        guest = self.app.test_client()
        for path in ("/", "/login", "/register", "/static/mark.svg"):
            with closing(guest.get(path)) as response:
                self.assertEqual(response.status_code, 200, path)
        home = guest.get("/").get_data(as_text=True)
        self.assertIn("暂无考核公告", home)
        self.assertNotIn("车队成员", home)
        self.assertNotIn("首页公告", home)
        self.assertIn("首页公告", self.admin.get("/").get_data(as_text=True))
        self.assertNotIn("登录后可见的作业", home)
        for path in (
            "/maps", "/weeks", "/weeks/1", "/matches", "/matches/1",
            "/matches/1/posters/summary.png", "/announcements", "/team",
            "/reviews", "/account", f"/media/{private}", f"/media/{pub}",
            "/announcements/assessment", "/announcements/assessment/edit",
        ):
            response = guest.get(path)
            self.assertEqual(response.location, "/login", path)
            self.assertEqual(response.status_code, 302, path)
        self.assertEqual(guest.post("/maps", data={"action": "edit"}).location, "/login")
        self.assertIn("登录后可见的作业", self.admin.get("/").get_data(as_text=True))
        self.assertEqual(self.admin.get(f"/media/{private}").headers["Cache-Control"], "no-store")

    def test_edit_duel_rosters(self):
        uid, viewer = self.person("12341002", "车手一", team=1)
        other, _ = self.person("12341003", "车手二", team=2)
        self.post(self.admin, "/matches", kind="duel", name="训练", roster0_ids=[uid],
                  roster1="外援", start="2099-01-01T20:00", pool_mode="all")
        path = "/matches/1"
        self.assertNotIn('id="roster-picker"', viewer.get(path).get_data(as_text=True))
        self.post(self.admin, path, action="add_set", lineup0=[0], lineup1=[0], category="个人竞速")
        self.post(self.admin, path, action="add_game", stage=1, map=3, time0="1.10.01", time1="1.12.01")
        for bad in ({"roster0": "", "roster1": "乙"}, {"roster0_ids": [uid], "roster1_ids": [uid]},
                    {"roster0": "车手一", "roster1": "外援"}):
            self.post(self.admin, path, action="edit_match", name="无效修改", **bad)
            self.assertEqual(self.scalar("SELECT name FROM matches"), "训练")
        self.post(self.admin, "/team/external", match=1, driver="外援", user=other)
        self.post(self.admin, path, action="edit_match", roster0_ids=[other], roster1_ids=[uid])
        self.assertEqual(json.loads(self.scalar("SELECT players FROM matches")), [["外援"], ["车手一"]])
        self.post(self.admin, path, action="edit_match", roster0_ids=[other], roster1="新人")
        self.assertEqual(json.loads(self.scalar("SELECT lineup FROM sets")), [["车手一"], ["外援"]])
        self.assertEqual(self.scalar("SELECT user_id FROM match_drivers WHERE nick='车手一'"), uid)
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 2)
        self.post(self.admin, path, action="set_winner", stage=1, winner=0)
        self.post(self.admin, path, action="add_set", lineup0=[0], lineup1=[0], category="个人竞速")
        self.assertEqual(json.loads(self.scalar("SELECT lineup FROM sets WHERE id=2")), [["外援"], ["新人"]])

    def test_match_info_editing(self):
        uid, recorder = self.person("12341002", "记分员", team=1)
        self.post(self.admin, "/matches", kind="duel", name="旧名称", roster0="甲",
                  roster1="乙", start="2099-01-01T20:00", pool_mode="all")
        path = "/matches/1"
        self.post(self.admin, path, action="grant_recorder", user=uid)
        info = dict(action="edit_match", name="冬季赛", start="2099-02-01T18:15",
                    side0="竞速组", side1="娱乐组")
        self.assertNotIn("编辑比赛", recorder.get(path).get_data(as_text=True))
        self.assertEqual(self.post(recorder, path, **info).status_code, 403)
        for invalid in (dict(name=" "), dict(version="expired"), dict(start="bad"), dict(side1="")):
            self.post(self.admin, path, **(info | invalid))
            self.assertEqual(self.scalar("SELECT name FROM matches"), "旧名称")
        self.post(self.admin, path, **info)
        page = recorder.get(path).get_data(as_text=True)
        for value in ("冬季赛", "2099-02-01 18:15", "竞速组", "娱乐组"):
            self.assertIn(value, page)
        self.post(self.admin, path, action="add_set", lineup0=[0], lineup1=[0], category="个人竞速")
        self.post(self.admin, path, action="add_game", stage=1, map=3, time0="1.10.52")
        self.post(self.admin, path, action="set_winner", stage=1, winner=0)
        self.post(self.admin, path, action="finish")
        before = self.admin.get(path + "/posters").get_data(as_text=True)
        src = re.search(r'<img [^>]+src="([^"]+/posters/1.png[^"]+)"', before)[1]
        self.post(self.admin, path, **(info | dict(start="2099-03-01T16:00", name="决赛")))
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        self.assertEqual(self.scalar("SELECT winner FROM sets"), 0)
        self.assertIn("1.10.52", self.scalar("SELECT times FROM games"))
        after = self.admin.get(path + "/posters").get_data(as_text=True)
        self.assertIn(src, after)
        self.assertIn("决赛", after)
        self.assertIn("决赛", recorder.get("/matches").get_data(as_text=True))

    def test_finished_ffa_info_editing(self):
        self.post(self.admin, "/matches", kind="ffa", name="混战", mode="计时", players="甲、乙",
                  start="2099-01-01T20:00", pool_mode="all")
        path = "/matches/1"
        self.post(self.admin, path, action="add_game", stage=1, map=3, time0="1.10.52")
        self.post(self.admin, path, action="finish", pos0=2, pos1=1)
        self.post(self.admin, path, action="edit_match", name="新混战", mode="个人挑战")
        self.assertEqual(self.scalar("SELECT mode FROM sets"), "个人挑战")
        self.assertEqual(self.scalar("SELECT category FROM sets"), "计时")
        self.assertEqual(self.scalar("SELECT ranking FROM matches"), "[1, 0]")
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")

    def test_live_match_pool_updates(self):
        uid, recorder = self.person("12341002", "记分员", team=1)
        self.post(self.admin, "/matches", kind="ffa", name="图池测试", mode="竞速",
                  start="2099-01-01T20:00", players="甲、乙", category="个人竞速",
                  pool_mode="custom", pool=[1, 2])
        path = "/matches/1"
        game = dict(action="add_game", stage=1, map=1, time0="1.20.00")
        self.post(self.admin, path, **game)
        update = dict(action="update_pool", pool=[2, 3])
        self.assertNotIn("修改图池", recorder.get(path).get_data(as_text=True))
        self.assertEqual(self.post(recorder, path, **update).status_code, 403)
        self.post(self.admin, path, action="grant_recorder", user=uid)
        for pool in ([], [2, 999999]):
            self.post(recorder, path, action="update_pool", pool=pool)
        self.post(recorder, path, version="expired", **update)
        self.assertEqual(json.loads(self.scalar("SELECT pool FROM matches")), [1, 2])
        self.post(recorder, path, **update)
        self.assertEqual(json.loads(self.scalar("SELECT pool FROM matches")), [2, 3])
        page = recorder.get(path).get_data(as_text=True)
        self.assertIn('data-track-browse="2,3"', page)
        self.assertIn('data-archived selected', page)
        self.assertIn("修改图池", page)
        self.assertEqual(self.scalar("SELECT map FROM games"), 1)
        self.post(recorder, path, **game)
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 1)
        self.post(recorder, path, action="edit_game", stage=1, game=1, map=1, time0="1.19.00")
        self.assertEqual(json.loads(self.scalar("SELECT times FROM games"))[0], "1.19.00")
        self.post(recorder, path, **dict(game, map=3))
        self.post(recorder, path, action="edit_game", stage=1, game=2, map=1, time0="1.18.00")
        self.assertEqual(self.scalar("SELECT map FROM games WHERE id=2"), 3)
        self.post(recorder, path, action="finish", pos0=1, pos1=2)
        self.post(self.admin, path, action="update_pool", pool=[1])
        self.assertEqual(json.loads(self.scalar("SELECT pool FROM matches")), [1])
        self.assertIn("修改图池", recorder.get(path).get_data(as_text=True))
        self.post(recorder, path, **game)
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 3)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        self.assertEqual(json.loads(self.scalar("SELECT ranking FROM matches")), [0, 1])
        for gid in (3, 2, 1):
            self.post(recorder, path, action="remove_game", stage=1, game=gid)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
        self.assertIsNone(self.scalar("SELECT ranking FROM matches"))

    def test_finished_duel_corrections(self):
        uid, recorder = self.person("12341002", "记分员", team=1)
        self.post(self.admin, "/matches", kind="duel", name="训练", roster0_ids=[uid],
                  roster1="乙", start="2099-01-01T20:00", pool_mode="all")
        path = "/matches/1"
        lineup = {"action": "add_set", "lineup0": [0], "lineup1": [0], "category": "个人竞速"}
        game = {"action": "add_game", "stage": 1, "map": 3, "time0": "1.20.00", "score0": 1}
        self.post(self.admin, path, **lineup)
        self.post(self.admin, path, **game)
        self.post(self.admin, path, action="set_winner", stage=1, winner=0)
        self.post(self.admin, path, action="finish")
        self.assertEqual(self.post(recorder, path, **game).status_code, 403)
        self.post(self.admin, path, action="grant_recorder", user=uid)
        page = recorder.get(path).get_data(as_text=True)
        self.assertIn("补录第 2 小局", page)
        self.assertNotIn("更正最终排名", page)
        self.post(recorder, path, **game)
        self.post(recorder, path, action="set_winner", stage=1, winner=1)
        self.assertEqual(self.scalar("SELECT winner FROM sets"), 1)
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 2)
        self.post(recorder, path, action="remove_game", stage=1, game=2)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 1)
        self.post(recorder, path, **lineup)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 2)

    def test_match_recorder_permissions(self):
        _, host = self.person("12341002", "记分车手")
        uid, recorder = self.person("12341003", "记分员")
        for n in (1, 2):
            self.post(
                self.admin,
                "/matches",
                kind="ffa",
                name="比赛",
                start="2099-01-01T12:00",
                players="甲、乙",
                mode="竞速",
                pool_mode="all",
            )
        path = "/matches/1"
        grant = dict(action="grant_recorder", user=uid)
        game = dict(action="add_game", stage=1, map=1, time0="2.11.52", score0=1)
        self.assertEqual(self.post(host, path, **grant).status_code, 403)
        self.assertEqual(self.post(recorder, path, **game).status_code, 403)
        self.assertEqual(self.post(self.admin, path, **grant).status_code, 303)
        for client in (recorder, host):
            page = client.get(path).get_data(as_text=True)
            self.assertNotIn("记分权限", page)
            self.assertNotIn('id="recorders"', page)
            self.assertNotIn('/matches/1/posters', page)
            self.assertEqual(client.get(path + "/posters").status_code, 404)
        self.assertIn('id="recorders"', self.admin.get(path).get_data(as_text=True))
        self.assertEqual(self.post(recorder, path, **game).status_code, 302)
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 1)
        self.assertEqual(
            self.post(recorder, "/matches/2", **dict(game, stage=2)).status_code, 403
        )
        for action in ("delete", "approve", "grant_recorder", "revoke_recorder"):
            self.assertEqual(
                self.post(recorder, path, action=action, user=uid).status_code, 403
            )
        self.post(self.admin, path, action="revoke_recorder", user=uid)
        self.assertEqual(self.post(recorder, path, **game).status_code, 403)
        self.post(self.admin, path, **grant)
        self.post(self.admin, path, action="delete")
        self.assertEqual(self.scalar("SELECT count(*) FROM match_recorders"), 0)

    def test_admin_delete_match(self):
        host_id, host = self.person("12341002", "记分车手")
        _, moderator = self.person("12341003", "赛事管理")
        self.db.execute("UPDATE users SET admin_role='admin' WHERE uid='12341003'")
        data = dict(
            kind="ffa",
            name="测试删除",
            start="2099-01-01T12:00",
            players="甲、乙",
            mode="竞速",
            pool_mode="all",
        )
        path = "/matches/1"
        self.post(moderator, "/matches", **data)
        self.post(moderator, path, action="grant_recorder", user=host_id)
        self.post(
            host,
            path,
            action="add_game",
            stage=1,
            map=1,
            time0="2.11.52",
            time1="2.12.52",
            score0=1,
        )
        self.post(host, path, action="finish", pos0=1, pos1=2)
        self.assertNotIn("删除比赛", host.get(path).get_data(as_text=True))
        self.assertEqual(self.post(host, path, action="delete").status_code, 403)
        self.assertIn("删除比赛", moderator.get(path).get_data(as_text=True))
        self.post(moderator, path, action="delete", version="expired")
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 1)
        self.assertEqual(
            self.post(moderator, path, action="delete").location, "/matches"
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 0)
        self.assertEqual(self.admin.get(path + "/posters/summary.png").status_code, 404)
        for client in (host, self.admin):
            self.assertNotIn("测试删除", client.get("/matches").get_data(as_text=True))
        self.post(self.admin, "/matches", **data)
        self.assertEqual(self.admin.get(path).status_code, 404)
        self.assertEqual(
            self.post(self.admin, "/matches/2", action="delete").status_code, 303
        )
        self.assertNotIn(
            "测试删除", self.admin.get("/matches").get_data(as_text=True)
        )

    def test_departure_keeps_race_names_without_profile_access(self):
        uid, _ = self.person("12341002", "原队员", team=1)
        second, _ = self.person("12341003", "转出成员", team=2)
        _, viewer = self.person("12341004", "观众", team=3)
        self.post(self.admin, "/team", action="save_note", user=uid, note="私人代号")
        self.post(self.admin, "/matches", kind="ffa", name="练习",
                  start="2099-01-01T12:00", mode="测试", category="个人竞速",
                  players_ids=[uid, second], pool_mode="all")
        path = "/matches/1"
        self.post(self.admin, path, action="add_game", stage=1, map=3, score0=5,
                  time0="1.09.20", time1="1.10.01")
        self.post(self.admin, path, action="finish", pos0=1, pos1=2)
        self.post(self.admin, "/team", action="remove", user=uid)
        self.post(self.admin, "/team", action="assign", user=second, team=0, role="member")
        page = viewer.get(path).get_data(as_text=True)
        for value in ("原队员", "转出成员", "1.09.20", "1.10.01", "5 分"):
            self.assertIn(value, page)
        for value in ("私人代号", "12341002", f'href="/members/{uid}"'):
            self.assertNotIn(value, page)
        self.assertEqual(viewer.get(f"/members/{uid}").status_code, 404)
        self.assertNotIn("原队员", viewer.get("/team").get_data(as_text=True))
        self.assertIn("1.09.20", self.admin.get(f"/members/{uid}").get_data(as_text=True))
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 2)
        self.db.execute("UPDATE users SET system_only=1 WHERE id=?", (uid,))
        self.assertNotIn("原队员", viewer.get(path).get_data(as_text=True))
        self.post(self.admin, path, action="delete")
        self.assertEqual(self.scalar("SELECT count(*) FROM former_drivers"), 0)

    def test_external_transfer_is_scoped_and_private(self):
        uid, viewer = self.person("12341002", "新队员", team=2)
        other, officer = self.person("12341003", "管理", team=1)
        self.post(self.admin, "/team", action="set_admin", user=other, admin_role="admin")
        self.post(self.admin, "/team", action="save_note", user=uid, note="朋友")
        for mid in (1, 2):
            self.post(self.admin, "/matches", kind="ffa", name=f"练习{mid}",
                      start="2099-01-01T12:00", mode="测试", category="组队竞速",
                      players_ids=[other], players="替身", pool_mode="all")
            self.post(self.admin, f"/matches/{mid}", action="add_game", stage=mid,
                      map=3, time0="1.10.01", time1="1.09.20")
        url = "/team/external"
        self.assertEqual(self.admin.get(url).get_data(as_text=True).count('data-driver="替身"'), 2)
        data = dict(match=1, driver="替身", user=uid)
        for client in (viewer, officer):
            self.assertEqual(client.get(url).status_code, 403)
            self.assertEqual(self.post(client, url, **data).status_code, 403)
        self.post(self.admin, url, **dict(data, user=other))
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 2)
        self.post(self.admin, url, **data)
        self.post(self.admin, url, **data)
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 3)
        self.assertEqual(self.admin.get(url).get_data(as_text=True).count('data-driver="替身"'), 1)
        for path in ("/team?team=2", "/matches/new", "/matches/1", "/maps/3", f"/members/{uid}"):
            self.assertIn("朋友(新队员)", self.admin.get(path).get_data(as_text=True))
            self.assertNotIn("朋友", officer.get(path).get_data(as_text=True))
        sql = "SELECT user_id FROM match_drivers WHERE match_id=? AND nick='替身'"
        self.assertEqual(self.scalar(sql, 1), uid)
        self.assertIsNone(self.scalar(sql, 2))
        self.assertIn("1.09.20", viewer.get(f"/members/{uid}").get_data(as_text=True))
        self.post(self.admin, "/matches/1", action="edit_game", stage=1, game=1,
                  map=3, time0="1.11.01", time1="1.07.20")
        self.assertIn("1.07.20", viewer.get(f"/members/{uid}").get_data(as_text=True))

    def test_revise_stage_with_rounds(self):
        uid, viewer = self.person("12341002", "新队员", team=2)
        self.post(self.admin, "/matches", kind="duel", name="训练", roster0="替补、甲",
                  roster1="乙", start="2099-01-01T12:00", pool_mode="all")
        path = "/matches/1"
        self.post(self.admin, path, action="add_set", lineup0=[1], lineup1=[0], category="个人竞速")
        self.post(self.admin, path, action="add_game", stage=1, map=3,
                  time0="1.00.01", time1="1.10.02", score0=7, score1=-2)
        self.post(self.admin, "/team/external", match=1, driver="甲", user=uid)
        data = dict(action="rename_set", stage=1, mode="新名称", category="组队竞速",
                    lineup0=[0, 1], lineup1=[0], scoring="wins", win_1=1)
        self.assertEqual(self.post(viewer, path, **data).status_code, 403)
        self.post(self.admin, path, **dict(data, lineup0=[0]))
        self.post(self.admin, path, **dict(data, win_1=""))
        self.assertEqual(self.scalar("SELECT win_mode FROM sets"), 0)
        self.post(self.admin, path, **data)
        self.assertEqual(self.scalar("SELECT win_mode FROM sets"), 1)
        self.assertEqual(json.loads(self.scalar("SELECT scores FROM games")), [0, 1])
        self.assertEqual(json.loads(self.scalar("SELECT times FROM games")), ["", "1.00.01", "1.10.02"])
        self.assertIn('name="points_1_0" value="7"', self.admin.get(path).get_data(as_text=True))
        self.post(self.admin, path, **dict(data, scoring="hp", hp0_0=4, hp0_1=5, hp1_0=6,
                                          loss_1_1=2, loss_1_2=3))
        self.assertEqual(json.loads(self.scalar("SELECT damage FROM games")), [0, 2, 3])
        self.post(self.admin, path, **dict(data, scoring="points", points_1_0=7, points_1_1=-2))
        self.assertEqual(json.loads(self.scalar("SELECT scores FROM games")), [7, -2])
        self.assertIsNone(self.scalar("SELECT initial_hp FROM sets"))
        self.assertIn("1.00.01", viewer.get(f"/members/{uid}").get_data(as_text=True))

    def test_driver_history_and_categories(self):
        self.post(
            self.admin,
            "/matches",
            kind="ffa",
            name="训练",
            start="2099-01-01T12:00",
            mode="测试",
            category="组队竞速",
            players_ids=[1],
            players="外援",
            pool_mode="all",
        )
        path = "/matches/1"
        for value in ("1.10.00", "1.11.00", "1.09.00", "1.12.00"):
            self.post(
                self.admin,
                path,
                action="add_game",
                stage=1,
                map=3,
                time0=value,
                time1="1.05.00",
            )
        page = self.admin.get("/members/1").get_data(as_text=True)
        self.assertIn("全部历史 · 4 条", page)
        board = self.admin.get("/maps/3").get_data(as_text=True)
        top = board.split("<details>")[0]
        self.assertNotIn("1.05.00", board)
        self.assertNotIn("外援", board)
        self.assertIn("1.09.00", top)
        self.assertIn("组队竞速", top)
        self.assertIn("1.11.00", top)
        self.assertNotIn("1.12.00", top)
        self.assertIn("1.12.00", board)
        match = self.admin.get(path).get_data(as_text=True)
        self.assertIn("1.05.00", match)
        self.assertNotIn("/drivers/external", match)
        self.assertEqual(self.admin.get("/drivers/external?nick=外援").status_code, 404)
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 4)
        self.db.execute("INSERT INTO race_times VALUES(1,'外援','1.05.00')")
        setup(Path(self.db.execute("PRAGMA database_list").fetchone()[2]))
        self.assertEqual(self.scalar("SELECT count(*) FROM race_times"), 4)
        self.assertIn("1.05.00", self.scalar("SELECT times FROM games WHERE id=1"))
        for category in ("其他", "个人竞速"):
            self.post(
                self.admin,
                path,
                action="rename_set",
                stage=1,
                mode="训练",
                category=category,
            )
            page = self.admin.get("/members/1").get_data(as_text=True)
            self.assertEqual("1.09.00" in page, category != "其他")
        self.post(self.admin, path, action="delete")
        self.assertNotIn("1.09.00", self.admin.get("/maps/3").get_data(as_text=True))

    def test_admin_week_entry_for_team_member(self):
        target, driver = self.person("12341002", "一队车手", team=1)
        other, _ = self.person("12341003", "二队车手", team=2)
        pending = self.register("12341004", "待审核", team=1)
        manager, officer = self.person("12341005", "管理员", team=2)
        self.post(self.admin, "/team", action="set_admin", user=manager, admin_role="admin")
        self.post(self.admin, "/weeks/new", team=1, title="代录", deadline="2099-12-15T20:00", map=3)
        path = "/weeks/1"
        page = officer.get(path).get_data(as_text=True)
        self.assertIn("一队车手（UID 12341002）", page)
        self.assertNotIn("二队车手", page)
        self.assertNotIn("待审核", page)
        self.assertNotIn('name="submit_for"', driver.get(path).get_data(as_text=True))
        self.assertIn('data-open-dialog="submit-week-result"', page)
        self.assertIn('data-open-dialog="record-week-result"', page)
        self.assertNotIn('record-week-result', driver.get(path).get_data(as_text=True))
        record = path + "/submit-for"
        self.assertIn(f'action="{record}"', page)
        fields = {"submitted_map": 3}
        code = self.replay(3, "01:34:56")
        blocked = self.post(officer, path, action="submit", submit_for=target, passcode=code, **fields)
        self.assertEqual(blocked.status_code, 403)
        for client, key in ((driver, target), (officer, other), (self.admin, pending)):
            response = self.post(client, record, **fields, submit_for=key, passcode=code)
            self.assertEqual(response.status_code, 403)
        self.post(officer, record, **fields, submit_for=target)
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 0)
        self.post(officer, record, **fields, submit_for=target, passcode=code)
        self.assertEqual(self.scalar("SELECT user FROM entries"), target)
        self.assertIn("1.34.56", driver.get(f"/members/{target}").get_data(as_text=True))
        self.assertNotIn('name="photo"', page)
        self.assertEqual(page.count('name="passcode" required'), 2)
        self.post(self.admin, record, **fields, submit_for=target, photo=photo())
        self.assertEqual(self.scalar("SELECT passcode FROM entries"), code)
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=1")  # Legacy week
        self.post(self.admin, record, **fields, submit_for=target, time="1.34.56", photo=photo())
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 1)
        page = driver.get(path).get_data(as_text=True)
        self.assertIn('data-open-dialog="week-proof"', page)
        self.assertIn('id="week-proof"', page)
        self.assertIsNone(self.scalar("SELECT passcode FROM entries"))
        self.db.execute("UPDATE weeks SET deadline='2020-01-01T00:00:00'")
        self.post(officer, record, **fields, submit_for=target, passcode="late")
        self.assertIsNone(self.scalar("SELECT passcode FROM entries"))

    def test_new_week_requires_code_without_image(self):
        _, client = self.person("12341002", "成员", team=1)
        self.post(self.admin, "/weeks", title="新作业", deadline="2099-12-15T20:00", map=3)
        path = "/weeks/1"
        page = client.get(path).get_data(as_text=True)
        self.assertNotIn("二维码图片", page)
        self.assertIn('name="passcode" required', page)
        self.assertNotIn('name="time"', page)
        self.assertIn("格式示例", page)
        example = re.search(r'id="submit-example"[^>]*>(.*?)</small>', page)[1]
        self.assertEqual(re.sub(r"<[^>]+>", "", example), "格式示例 " + self.replay(3, "02:11:52", "A1B2C3D4"))
        code = self.replay(3, "01:20:00")
        self.post(client, path, action="submit", passcode=code)
        previous = tuple(self.db.execute("SELECT * FROM entries").fetchone())
        self.assertEqual(self.scalar("SELECT ticks FROM entries"), 8000)
        before = self.scalar("SELECT count(*) FROM media")
        for invalid in ({}, {"passcode": "  "}, {"photo": photo()}, {"photo": photo(), "passcode": code},
                        {"proof_type": "qr", "passcode": code}, {"passcode": [code, code]}):
            self.post(client, path, action="submit", time="1.00.00", **invalid)
            self.assertEqual(tuple(self.db.execute("SELECT * FROM entries").fetchone()), previous)
        self.assertEqual(self.scalar("SELECT count(*) FROM media"), before)

    def test_replay_requires_full_share_and_correct_track_for_both_submitters(self):
        uid, driver = self.person("12341002", "成员", team=1)
        key = self.scalar("SELECT id FROM maps WHERE name='亚特兰蒂斯'")
        self.post(self.admin, "/weeks", title="计时", deadline="2099-12-15T20:00", map=key)
        path = "/weeks/1"
        code = "【飞车录像分享】【亚特兰蒂斯01:34:98】【口令码TEST1234】"
        self.post(driver, path, action="submit", passcode="  " + code + "\n", time="0.00.01")
        self.assertEqual(tuple(self.db.execute("SELECT time,ticks,passcode FROM entries").fetchone()),
                         ("1.34.98", 9498, code))
        invalid = [
            "TEST1234", code[8:], code[:-1], code + "尾部", "前缀" + code, code * 2,
            code.replace("飞车录像分享", "录像分享"), code.replace("亚特兰蒂斯", "11城"),
            code.replace("亚特兰蒂斯", ""), code.replace("口令码", "口令"),
        ]
        invalid += [code.replace("TEST1234", serial)
                    for serial in ("", "ABCD123", "ABCD12345", "ABCD-234", "１２３４５６７８")]
        invalid += [code.replace("01:34:98", stamp)
                    for stamp in ("1:34:98", "01.34.98", "00:00:00", "01:60:00", "01:34:0", "10:00:00")]
        for actor, url, fields in ((driver, path, {"action": "submit"}),
                                   (self.admin, path + "/submit-for", {"submit_for": uid})):
            for wrong in invalid:
                with self.subTest(path=url, wrong=wrong):
                    self.post(actor, url, **fields, passcode=wrong, time="0.00.01")
                    self.assertEqual(self.scalar("SELECT passcode FROM entries"), code)
                    self.assertEqual(self.scalar("SELECT time FROM entries"), "1.34.98")
        self.post(self.admin, path + "/submit-for", submit_for=uid,
                  passcode=self.replay(key, "00:59:08"))
        self.assertEqual(tuple(self.db.execute("SELECT user,time,ticks FROM entries").fetchone()),
                         (uid, "0.59.08", 5908))

    def test_weekly_proof_replacement(self):
        self.post(self.admin, "/weeks", title="提交凭证", deadline="2099-12-15T20:00", map=3)
        path = "/weeks/1"
        self.db.execute("UPDATE weeks SET passcode_only=0 WHERE id=1")  # Legacy week
        fields = dict(action="submit", time="1.01.02")
        self.post(self.admin, path, **fields, proof_type="qr", photo=photo())
        self.assertEqual(self.scalar("SELECT count(*) FROM media WHERE id NOT IN (SELECT avatar FROM users WHERE avatar IS NOT NULL)"), 1)
        for invalid in (dict(passcode="   "), dict(passcode="X", photo=photo())):
            self.post(self.admin, path, **fields, proof_type="code", **invalid)
            self.assertIsNotNone(self.scalar("SELECT photo FROM entries"))
        code = self.replay(3, "01:22:03")
        self.post(self.admin, path, **fields, proof_type="code", passcode=code)
        self.assertEqual(self.scalar("SELECT count(*) FROM media WHERE id NOT IN (SELECT avatar FROM users WHERE avatar IS NOT NULL)"), 0)
        self.assertEqual(self.scalar("SELECT time FROM entries"), "1.22.03")
        self.assertIn(code, self.admin.get(path).get_data(as_text=True))
        self.assertNotIn(code, self.app.test_client().get("/").get_data(as_text=True))
        self.post(self.admin, path, **fields, proof_type="qr", photo=photo())
        self.assertIsNone(self.scalar("SELECT passcode FROM entries"))
        self.assertEqual(self.scalar("SELECT count(*) FROM entries"), 1)

    def test_manual_week_driver_best(self):
        city = self.scalar("SELECT id FROM maps WHERE name='11城'")
        self.post(
            self.admin,
            "/weeks/new",
            action="select",
            title="手选",
            deadline="2099-12-15T20:00",
            map=city,
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM draws"), 0)
        self.post(
            self.admin, "/weeks/1", action="submit", passcode=self.replay(city, "01:01:02")
        )
        page = self.admin.get("/members/1").get_data(as_text=True)
        self.assertNotIn("车队作业 · 手选", page)
        self.assertIn("1.01.02", page)
        self.assertIn('id="record-search"', page)
        self.assertIn('id="record-stars"', page)
        self.assertIn("计时", page)
        self.assertIn("1.01.02", self.admin.get("/account").get_data(as_text=True))
        self.post(
            self.admin, "/weeks/1", action="submit", passcode=self.replay(city, "01:00:02")
        )
        self.assertIn("1.00.02", self.admin.get("/team?team=4").get_data(as_text=True))
        self.assertNotIn("1.01.02", self.admin.get(f"/maps/{city}").get_data(as_text=True))

    def test_duel_health_and_points(self):
        self.post(
            self.admin, "/matches", kind="duel", name="滴血测试", target=2,
            start="2099-01-01T20:00", pool_mode="all", roster0="甲、乙", roster1="丙",
        )
        path = "/matches/1"

        def record(action, **data):
            self.post(self.admin, path, action=action, stage=1, **data)
            return self.admin.get(path).get_data(as_text=True)

        lineup = dict(lineup0=[0, 1], lineup1=[0], category="个人竞速")
        health = dict(scoring="hp", hp0_0=3, hp0_1=4, hp1_0=5)
        record("add_set", **lineup, scoring="hp")
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 0)
        page = record("add_set", **lineup, **health)
        self.assertIn("血量 4 / 4", page)
        self.assertEqual(page.count("累计伤害 0"), 2)
        game = dict(map=1, time0="1.10.00", time2="未完成", damage2=1)
        record("add_game", **game, damage1=1)
        record("add_game", **game, damage0=-1)
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 0)
        page = record("add_game", **game, damage0=5)
        self.assertIn("血量 0 / 3", page)
        self.assertIn("甲</span><b>-3", page)
        self.assertIn("丙</span><b>-1", page)
        self.assertIn("累计伤害 1", page)
        self.assertIn("累计伤害 3", page)
        self.assertNotIn("乙</span><b>-", page)
        self.assertNotIn("扣血 · 局前", page)
        self.assertIn('name="damage0"', page)
        self.assertIsNone(self.scalar("SELECT winner FROM sets"))
        record("lineup", scoring="points", **lineup)
        page = record("add_game", **game, damage0=1)
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 2)
        self.assertIn("血量 3 / 5", page)
        self.assertEqual(page.count("甲</span><b>-"), 1)
        self.assertEqual(page.count("丙</span><b>-1"), 2)
        self.assertIn("累计伤害 2", page)
        self.assertIn("累计伤害 3", page)
        page = record("edit_game", **game, game=1, damage0=1)
        self.assertIn("血量 1 / 3", page)
        self.assertEqual(page.count("累计伤害 2"), 2)
        page = record("remove_game", game=1)
        self.assertIn("血量 2 / 3", page)
        record("set_winner", winner=0)
        page = record("add_set", scoring="points", **lineup)
        self.assertIn("第 2 大局 · 累计小分", page)
        self.assertEqual(page.count("累计伤害 1"), 2)
        self.assertIsNone(self.scalar("SELECT initial_hp FROM sets WHERE id=2"))

    def test_duel_win_mode_requires_one_winner_and_recounts_rounds(self):
        from flask import g

        from yunxi.racing import snapshot

        uid, recorder = self.person("12341002", "记分员", team=1)
        self.post(
            self.admin, "/matches", kind="duel", name="胜局制", target=2,
            start="2099-01-01T20:00", pool_mode="all", roster0="甲", roster1="乙",
        )
        path = "/matches/1"
        lineup = {"lineup0": [0], "lineup1": [0], "category": "组队竞速"}
        self.post(self.admin, path, action="add_set", scoring="wins", **lineup)

        def standings():
            with self.app.app_context():
                g.db = self.db
                return snapshot(1)[1:]

        game = {
            "action": "add_game", "stage": 1, "map": 1, "time0": "1.00.00",
            "time1": "1.10.22", "score0": -80, "score1": 77,
        }
        self.assertEqual(self.post(recorder, path, **game, round_winner=0).status_code, 403)
        self.post(self.admin, path, action="grant_recorder", user=uid)
        self.post(recorder, path, action="lineup", stage=1, **lineup)
        for invalid in ({}, {"round_winner": 2}, {"round_winner": [0, 1]},
                        {"round_winner": 0, "time0": "", "time1": ""}):
            self.post(recorder, path, **(game | invalid))
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 0)

        for winner in (0, 0, 1):
            self.post(recorder, path, **game, round_winner=winner)
        self.post(recorder, path, action="lineup", stage=1, scoring="points", **lineup)
        stages, overall = standings()
        first = stages[0]
        self.assertTrue(first["win_mode"])
        self.assertEqual([r["scores"] for r in first["games"]], [[1, 0], [1, 0], [0, 1]])
        self.assertEqual([r["cumulative"] for r in first["games"]], [[1, 0], [2, 0], [2, 1]])
        self.assertEqual(first["totals"], [2, 1])
        self.assertIsNone(first["winner"])
        self.assertEqual(overall, [0, 0])
        page = recorder.get(path).get_data(as_text=True)
        self.assertIn('name="round_winner"', page)
        self.assertNotIn('name="score0"', page)
        self.assertIn("累计 2 : 1", page)
        self.assertIn("结束大局并记录大分", page)

        edit = game | {"action": "edit_game", "game": 1, "round_winner": 1}
        self.post(recorder, path, **edit)
        stages, _ = standings()
        self.assertEqual([r["cumulative"] for r in stages[0]["games"]], [[0, 1], [1, 1], [1, 2]])
        self.post(recorder, path, action="remove_game", stage=1, game=2)
        stages, _ = standings()
        self.assertEqual(stages[0]["totals"], [0, 2])
        self.assertIsNone(stages[0]["winner"])

        self.post(recorder, path, action="set_winner", stage=1, winner=0)
        self.post(recorder, path, action="add_set", scoring="points", **lineup)
        stages, overall = standings()
        self.assertEqual(overall, [1, 0])
        self.assertFalse(stages[1]["win_mode"])
        self.assertEqual(stages[1]["totals"], [0, 0])

    def test_duel_first_set_after_match_creation(self):
        _, viewer = self.person("12341002", "观众", team=1)
        result = self.post(
            self.admin, "/matches", kind="duel", name="先建比赛",
            start="2099-01-01T20:00", pool_mode="custom", pool=[1, 2],
            roster0="甲、乙", roster1="丙、丁",
        )
        path = "/matches/1"
        self.assertEqual(result.location, path)
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 0)
        page = self.admin.get(path).get_data(as_text=True)
        self.assertIn('data-open-dialog="add-stage"', page)
        self.assertIn("设置第 1 大局", page)
        self.assertNotIn("累计小分", page)
        self.assertNotIn('id="finish-match"', page)
        self.assertNotIn('id="add-stage"', viewer.get(path).get_data(as_text=True))
        fields = dict(action="add_set", mode="竞速", category="个人竞速", lineup0=[1])
        self.assertEqual(self.post(viewer, path, **fields, lineup1=[0]).status_code, 403)
        self.post(self.admin, path, **fields)
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 0)
        self.post(self.admin, path, **fields, lineup1=[0])
        self.post(self.admin, path, **fields, lineup1=[1])
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 1)
        self.assertEqual(json.loads(self.scalar("SELECT lineup FROM sets")), [["乙"], ["丙"]])
        self.assertEqual(self.scalar("SELECT category FROM sets"), "个人竞速")

    def test_duel_recorder_can_continue_or_finish_regardless_of_legacy_target(self):
        uid, recorder = self.person("12341002", "记分员", team=1)
        _, viewer = self.person("12341003", "观众", team=1)
        self.assertNotIn('name="target"', self.admin.get("/matches/new").get_data(as_text=True))
        self.post(self.admin, "/matches/new", kind="duel", name="自由大分",
                  start="2099-01-01T20:00", pool_mode="all", roster0="甲", roster1="乙")
        path = "/matches/1"
        self.db.execute("UPDATE matches SET target=1")
        self.post(self.admin, path, action="grant_recorder", user=uid)
        for stage, winner in enumerate((0, 0, 1), 1):
            self.post(recorder, path, action="add_set", lineup0=[0], lineup1=[0])
            self.post(recorder, path, action="add_game", stage=stage, map=1,
                      score0=2, score1=1, time0="2.11.52", time1="2.12.53")
            self.post(recorder, path, action="finish")
            self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
            self.post(recorder, path, action="set_winner", stage=stage, winner=winner)
            page = recorder.get(path).get_data(as_text=True)
            self.assertIn('id="add-stage"', page)
            self.assertIn('id="finish-match"', page)
            self.assertNotIn("大分抢", page)
        self.assertEqual(self.post(viewer, path, action="finish").status_code, 403)
        self.post(recorder, path, action="finish")
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        self.assertIn('id="add-stage"', recorder.get(path).get_data(as_text=True))
        self.assertNotIn('id="add-stage"', viewer.get(path).get_data(as_text=True))
        self.post(recorder, path, action="remove_set", stage=2)
        self.assertEqual(self.scalar("SELECT count(*) FROM sets"), 2)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        with patch.object(posters, "scoreboard", wraps=posters.scoreboard) as board:
            self.assertEqual(viewer.get(path + "/posters/summary.png").status_code, 200)
            self.assertIsNone(board.call_args.args[2])

    def test_duel_disallows_shared_drivers(self):
        for rosters in (
            dict(roster0_ids=[1], roster1_ids=[1]),
            dict(roster0_ids=[1], roster1="队务"),
            dict(roster0="Racer", roster1="ＲＡＣＥＲ"),
        ):
            self.post(
                self.admin,
                "/matches",
                kind="duel",
                name="名单检查",
                start="2099-01-01T20:00",
                mode="竞速",
                target=2,
                pool_mode="all",
                **rosters,
            )
            self.assertEqual(self.scalar("SELECT count(*) FROM matches"), 0)

    def test_duel_ranks_active_drivers_and_shows_signed_changes(self):
        self.post(self.admin, "/matches", kind="duel", name="排位", mode="竞速",
                  start="2099-01-01T20:00", target=1, pool_mode="all",
                  roster0="甲、乙、丙、丁", roster1="戊、己、庚")
        path = "/matches/1"
        self.post(
            self.admin,
            path,
            action="add_set",
            mode="竞速",
            category="组队竞速",
            lineup0=[0, 1, 2, 3],
            lineup1=[0, 1, 2],
        )
        data = dict(
            stage=1,
            map=1,
            score0=-3,
            score1=0,
            time0="2.00.05",
            time1="",
            time2="未完成",
            time3="2.01.01",
            time4="1.59.95",
            time5="2.00.05",
            time6="2.03.05",
        )
        self.post(self.admin, path, action="add_game", **data)
        page = self.admin.get(path).get_data(as_text=True)
        card = page.split('<article class="round-column"', 1)[1].split("</article>", 1)[0]
        self.assertNotIn("<form", card)
        self.assertIn('data-open-dialog="edit-game-1"', card)
        for target in ("add-game-1", "edit-game-1"):
            self.assertIn(f'<dialog class="form-dialog round-dialog" id="{target}"', page)
            self.assertIn(f'form="{target}-form"', page)
        self.assertNotIn("乙", card)
        self.assertLess(card.index("戊"), card.index("甲"))
        self.assertLess(card.index("庚"), card.index("丙"))
        self.assertEqual(card.count('class="place"'), 6)
        self.assertEqual(card.count("+0.10 秒"), 2)
        self.assertIn("+3.10 秒", card)
        self.assertNotIn("B 队", card)
        self.assertIn("<b>-3</b>", card)
        data.update(score0="", score1=4, time4="", time0="1.59.85")
        self.post(self.admin, path, action="edit_game", game=1, **data)
        page = self.admin.get(path).get_data(as_text=True)
        self.assertIn("+0.20 秒", page)
        self.assertIn("<b>+4</b>", page)
        self.assertIn("<strong>4</strong>", page)
        self.assertNotIn("<b>-3</b>", page)

    def test_car_skins_have_transparent_backgrounds(self):
        catalog = json.loads((posters.ROOT / "data/car-skins.json").read_text("utf-8"))
        self.assertEqual(len(catalog), len({(item["model"], item["skin"]) for item in catalog}))
        self.assertEqual(len(catalog), len(set(posters.REPORT_CARS)))
        self.assertEqual(
            {item["model"] for item in catalog},
            {item["model"] for item in catalog if item["skin"] == "原皮"},
        )
        for skin in posters.REPORT_CARS:
            self.assertRegex(skin, r"^[ta]\d+(?:_[a-z0-9]+)?$")
            path = posters.ROOT / "static/report-cars" / f"{skin}.webp"
            with self.subTest(skin=skin), Image.open(path) as sprite:
                self.assertEqual(sprite.getchannel("A").getextrema(), (0, 255))
                # Upright mechs such as 鸭宝超人 also need to fit the banner.
                self.assertGreater(sprite.width, sprite.height * 0.8)

    def test_poster_random_artwork_and_pinned_downloads(self):
        a, b, c = self.db.execute("SELECT image FROM maps ORDER BY id LIMIT 3")
        stages = [{"games": [a, b, a]}, {"games": [b, c]}]
        tracks = posters.poster_tracks(stages, stages[0])
        self.assertEqual(tracks, [a["image"], b["image"]])
        self.assertEqual(posters.poster_tracks(stages), [*tracks, c["image"]])
        cars = posters.REPORT_CARS
        with patch.object(posters, "choice", side_effect=[cars[0], tracks[1], cars[-1], tracks[0]]):
            first = posters.race_scene(tracks)
            second = posters.race_scene(tracks)
        self.assertNotEqual(first, second)
        self.assertEqual(first, posters.race_scene(tracks, car=0, track=1))
        self.assertEqual(second, posters.race_scene(tracks, car=len(cars) - 1, track=0))

    def test_duel_poster_row_sizes(self):
        for count, expected in [
            (1, [1]), (6, [6]), (7, [7]), (9, [9]), (10, [5, 5]), (15, [8, 7]),
            (18, [9, 9]), (20, [10, 10]), (21, [7, 7, 7]),
        ]:
            self.assertEqual(row_sizes(count), expected)

    def test_win_card_shows_only_winner_below_track_name(self):
        game = dict(self.db.execute("SELECT name, stars, image FROM maps LIMIT 1").fetchone())
        game["cumulative"] = [8, 7]
        for side, result in enumerate(("竞速组 胜", "娱乐组 胜")):
            with patch("yunxi.posters.label") as draw:
                round_card({**game, "round_winner": side, "scores": [1 - side, side]}, 15, ["竞速组", "娱乐组"])
            labels = [(call.args[3], call.args[2]) for call in draw.call_args_list]
            self.assertEqual([text for text, _ in labels], [
                "R 15", "★" * game["stars"], game["name"], result,
            ])
            self.assertGreater(labels[-1][1], labels[-2][1])

    def test_duel_posters_show_damaged_drivers_without_times(self):
        _, viewer = self.person("12341002", "观众", team=1)
        self.post(
            self.admin, "/matches", kind="duel", name="车队练习", target=2,
            start="2099-01-01T20:00", pool_mode="all", roster0_ids=[1],
            roster0="替补", roster1="车手甲、车手乙", side0="竞速组", side1="娱乐组",
        )
        path = "/matches/1"
        for stage, count, winner in [(1, 1, 0), (2, 2, 1), (3, 15, 0)]:
            self.post(
                self.admin, path, action="add_set", scoring=("points", "wins", "hp")[stage - 1],
                lineup0=[0, 1], lineup1=[0, 1], category="组队竞速",
                hp0_0=4, hp0_1=3, hp1_0=5, hp1_1=3,
            )
            for track in range(1, count + 1):
                self.post(
                    self.admin, path, action="add_game", stage=stage, map=track,
                    time0="1.59.95", time2="2.00.05", time3="未完成", damage2=1,
                    score0=21, score1=15, round_winner=1,
                )
            self.post(self.admin, path, action="set_winner", stage=stage, winner=winner)
        self.post(self.admin, path, action="finish")
        self.db.execute("UPDATE users SET system_only=1 WHERE id=1")

        gallery = viewer.get(path + "/posters").get_data(as_text=True)
        sizes = {
            int(key): (int(width), int(height))
            for width, height, key in re.findall(
                r'<img [^>]*width="(\d+)" height="(\d+)"[^>]+src="[^"]+/posters/(\d+)\.png', gallery
            )
        }
        self.assertEqual(set(sizes), {1, 2, 3})
        self.assertGreater(sizes[1][1], sizes[1][0])

        # Check the rendered labels without relying on a particular installed font.
        labels = []
        draw_text = ImageDraw.ImageDraw.text

        def capture(draw, xy, text, *args, **kwargs):
            labels.append(text)
            return draw_text(draw, xy, text, *args, **kwargs)

        with patch.object(ImageDraw.ImageDraw, "text", capture):
            for stage in (1, 2, 3):
                response = viewer.get(f"{path}/posters/{stage}.png")
                self.assertEqual(response.mimetype, "image/png")
                with Image.open(io.BytesIO(response.data)) as image:
                    self.assertEqual(image.size, sizes[stage])
                    image.verify()
        content = "".join(labels)
        for value in ("小局积分", "胜局制", "娱乐组 胜", "累计伤害", "车手甲", "-1", "—", "R 15", "21", "15", "荒墟日月"):
            self.assertIn(value, labels if value.isdigit() else content)
        page = viewer.get(path).get_data(as_text=True)
        self.assertNotIn("round-dialog", page)
        for value in ("匿名车手", "1.59.95", "+0.10", "未完成"):
            self.assertNotIn(value, content)
            self.assertIn(value, page)
        self.assertNotIn("A", labels)
        self.assertNotIn("B", labels)
        self.assertNotIn("队务", content)
        self.assertNotIn("替补", content)
        self.assertNotIn("车手乙", content)
        self.assertEqual(labels.count("-1"), 5)

    def test_duel_corrections_and_posters(self):
        host_id, host = self.person("12341002", "记分车手")
        self.post(
            self.admin,
            "/matches",
            kind="duel",
            name="秋季挑战",
            start="2026-12-10T20:00",
            mode="竞速",
            roster0_ids=[1],
            roster0="外援甲",
            roster1="外援乙",
            target=2,
            pool_mode="custom",
            pool=[1, 2],
        )
        p = "/matches/1"
        self.post(self.admin, p, action="grant_recorder", user=host_id)
        self.assertEqual(self.post(host, p, action="approve").status_code, 403)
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
        self.post(
            host,
            p,
            action="add_game",
            stage=1,
            map=1,
            score0=3,
            score1=2,
            time0="2.11.52",
            time1="未完成",
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 0)
        self.post(host, p, action="add_set", mode="竞速", lineup0=[0], lineup1=[0])
        self.assertEqual(
            json.loads(self.scalar("SELECT lineup FROM sets")), [["队务"], ["外援乙"]]
        )
        self.post(
            host,
            p,
            action="add_game",
            stage=1,
            map=1,
            score0=3,
            score1=2,
            time0="",
        )
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 0)
        for stage in (1, 2):
            self.post(
                host, p, action="add_game", stage=stage, map=3, score0=1, score1=0
            )
            self.post(
                host,
                p,
                action="add_game",
                stage=stage,
                map=1,
                score0=3,
                score1=2,
                time0="2.11.52",
                time1="未完成",
            )
            self.post(host, p, action="set_winner", stage=stage, winner=0)
            if stage == 1:
                self.post(
                    host, p, action="add_set", mode="道具", lineup0=[1], lineup1=[0]
                )
        self.assertEqual(self.scalar("SELECT count(*) FROM games"), 2)
        page = host.get(p).get_data(as_text=True)
        self.assertEqual(page.count('<article class="round-column"'), 2)
        self.assertIn("未完成", page)
        self.assertEqual(
            json.loads(self.scalar("SELECT lineup FROM sets WHERE id=2")),
            [["外援甲"], ["外援乙"]],
        )
        self.assertEqual(
            json.loads(self.scalar("SELECT times FROM games WHERE id=2")),
            ["2.11.52", "未完成"],
        )
        self.post(host, p, action="lineup", stage=2, lineup0=[0], lineup1=[0])
        self.assertEqual(
            json.loads(self.scalar("SELECT lineup FROM sets WHERE id=2"))[0], ["外援甲"]
        )
        self.post(host, p, action="finish")
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        page = host.get(p).get_data(as_text=True)
        gallery = p + "/posters"
        self.assertIn('href="/matches" data-page-back', page)
        self.assertIn('href="/matches/1/posters"', page)
        self.assertNotIn('class="poster"', page)
        page = host.get(gallery).get_data(as_text=True)
        self.assertIn(f'href="{p}" data-page-back', page)
        self.assertNotIn("重新生成", page)
        self.assertNotIn("scoreboard", page)
        self.assertNotIn('id="recorders"', page)
        urls = re.findall(r'<img [^>]+src="([^"]+/posters/\w+\.png\?v=\d+-0)"', page)
        self.assertEqual(len(urls), 3)
        self.assertEqual(len({url.split("?v=")[1] for url in urls}), 3)
        self.assertEqual(page.count(f'href="{urls[0]}"'), 3)
        self.assertEqual(host.get(urls[0]).data, host.get(urls[0] + "&car=1&track=2").data)
        self.assertEqual(self.post(host, gallery, part="summary").status_code, 403)
        self.assertEqual(self.admin.get(gallery).get_data(as_text=True).count("重新生成"), 3)
        with self.admin.session_transaction() as session:
            csrf = session["csrf"]
        response = self.admin.post(
            gallery, data={"_csrf": csrf, "part": "summary"},
            headers={"Accept": "application/json"},
        )
        self.assertEqual(response.status_code, 200)
        refreshed = host.get(gallery).get_data(as_text=True)
        self.assertEqual(refreshed.count(response.json["src"]), 4)
        self.assertNotIn(urls[0], refreshed)
        self.assertIn(urls[1], refreshed)
        self.assertIn(urls[2], refreshed)
        for part in ("1", "2", "summary"):
            response = host.get(f"{p}/posters/{part}.png")
            with Image.open(io.BytesIO(response.data)) as image:
                self.assertEqual(image.format, "PNG")
                if part != "summary":
                    self.assertGreater(image.height, image.width)
                image.verify()
        self.assertIn("下载总战报", host.get(gallery).get_data(as_text=True))
        self.post(
            host,
            p,
            action="edit_game",
            stage=2,
            game=2,
            map=2,
            score0=9,
            score1=1,
            time0="2.09.22",
            time1="2.11.52",
        )
        self.assertEqual(self.scalar("SELECT state FROM matches"), "finished")
        self.assertEqual(host.get(gallery).status_code, 200)
        self.assertEqual(host.get(f"{p}/posters/2.png").status_code, 200)
        self.assertEqual(self.scalar("SELECT scores FROM games WHERE id=2"), "[9, 1]")

    def test_poster_refresh_is_system_only(self):
        uid, officer = self.person("12341002", "管理", team=1)
        _, viewer = self.person("12341003", "队员", team=1)
        self.post(self.admin, "/team", action="set_admin", user=uid, admin_role="admin")
        self.post(officer, "/matches", kind="ffa", name="练习", mode="个人竞速",
                  start="2099-01-01T20:00", pool_mode="all", players="甲、乙")
        path = "/matches/1"
        gallery = path + "/posters"
        self.assertEqual(self.post(self.admin, gallery, part="summary").status_code, 404)
        for track in (1, 2):
            self.post(officer, path, action="add_game", stage=1, map=track, time0="1.12.03")
        self.post(officer, path, action="finish", pos0=1, pos1=2)
        for client in (officer, viewer):
            page = client.get(gallery).get_data(as_text=True)
            self.assertIn("下载总战报", page)
            self.assertNotIn("重新生成", page)
            self.assertEqual(self.post(client, gallery, part="summary").status_code, 403)
        self.assertEqual(self.scalar("SELECT count(*) FROM poster_artwork"), 0)
        self.assertEqual(self.post(self.admin, gallery, part="1").status_code, 404)
        self.assertEqual(self.post(self.admin, gallery, part="summary").status_code, 303)
        self.assertEqual(self.scalar("SELECT count(*) FROM poster_artwork"), 1)
        self.post(self.admin, path, action="delete")
        self.assertEqual(self.scalar("SELECT count(*) FROM poster_artwork"), 0)

    def test_free_for_all_manual_ranking(self):
        _, viewer = self.person("12341002", "观众", team=1)
        self.post(
            self.admin,
            "/matches",
            kind="ffa",
            name="混战",
            start="2026-12-10T20:00",
            mode="竞速",
            players_ids=[1],
            players="乙、丙",
            pool_mode="all",
        )
        p = "/matches/1"
        self.post(
            self.admin,
            p,
            action="add_game",
            stage=1,
            map=1,
            score0=10,
            score1=9,
            score2=5,
            time0="2.11.52",
            time1="2.15.50",
            time2="未完成",
        )
        self.post(
            self.admin, p, action="add_game", stage=1, map=2,
            score0=0, score1=99, score2=-2, time0="2.05.15", time1="", time2="1.52.33",
        )
        self.post(self.admin, p, action="finish", pos0=1, pos1=1, pos2=3)
        self.assertEqual(self.scalar("SELECT state FROM matches"), "live")
        self.post(self.admin, p, action="finish", pos0=2, pos1=1, pos2=3)
        self.assertEqual(
            json.loads(self.scalar("SELECT ranking FROM matches")), [1, 0, 2]
        )
        self.db.execute("UPDATE users SET system_only=1 WHERE id=1")
        with patch.object(posters, "label", wraps=posters.label) as draw:
            response = viewer.get(p + "/posters/summary.png")
        self.assertEqual(response.mimetype, "image/png")
        with Image.open(io.BytesIO(response.data)) as image:
            image.verify()
        labels = [(c.args[0], str(c.args[3])) for c in draw.call_args_list]
        self.assertNotIn("队务", "".join(s for _, s in labels))
        cards = {s: img for img, s in labels if s.startswith("R ")}
        self.assertEqual(list(cards), ["R 01", "R 02"])
        self.assertEqual([s for _, s in labels if s.endswith(" 分")], ["9 分", "10 分", "3 分"])
        drivers = {"匿名车手 1", "乙", "丙"}
        for number, expected in [
            (1, ["匿名车手 1", "+10", "乙", "+9", "丙", "+5"]),
            (2, ["丙", "-2", "匿名车手 1", "0"]),
        ]:
            card = cards[f"R {number:02}"]
            texts = [s for img, s in labels if img is card]
            self.assertIn(self.scalar("SELECT name FROM maps WHERE id=?", number), texts)
            results = [s for s in texts if s in drivers or re.fullmatch(r"[+-]\d+|0", s)]
            self.assertEqual(results, expected)
        self.assertIn("最终排名", self.admin.get(p).get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
