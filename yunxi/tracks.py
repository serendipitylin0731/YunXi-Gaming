import re

from flask import abort, flash, g, redirect, render_template, request, url_for

from .core import (
    TAGS,
    Invalid,
    field,
    get,
    now,
    num,
    one,
    require_admin,
    rows,
    run,
    upload,
)


def routes(app):
    @app.route("/maps", methods=["GET", "POST"])
    def maps_page():
        if request.method == "POST":
            require_admin()
            action = request.form.get("action")
            tag = request.form.get("tag", "")
            if tag not in ("", *TAGS):
                raise Invalid("请选择有效标签。")
            if action == "bulk":
                if not tag:
                    raise Invalid("请选择需要设置的标签。")
                names = {
                    n.strip()
                    for n in re.split(
                        r"[,，、;；\n]+", field("names", "赛道列表", 10000, True)
                    )
                    if n.strip()
                }
                known = {m["name"]: m["id"] for m in rows("SELECT id,name FROM maps")}
                missing = names - known.keys()
                if missing:
                    raise Invalid("未找到赛道：" + "、".join(sorted(missing)))
                run("UPDATE maps SET tag='' WHERE tag=?", (tag,))
                g.db.executemany(
                    "UPDATE maps SET tag=? WHERE id=?", [(tag, known[n]) for n in names]
                )
            elif action == "edit":
                k = num(request.form.get("map"), "赛道")
                get("maps", k)
                run("UPDATE maps SET tag=? WHERE id=?", (tag, k))
            elif action == "add":
                name = field("name", "赛道名称")
                stars = num(request.form.get("stars"), "星级", 1, 7)
                if one("SELECT id FROM maps WHERE name=?", (name,)):
                    raise Invalid("赛道名称已经存在。")
                photo = upload()
                run(
                    "INSERT INTO maps(name,stars,image,tag) VALUES(?,?,?,?)",
                    (name, stars, url_for("media", key=photo), tag),
                )
            else:
                abort(400)
            flash("图池已更新。")
            return redirect(url_for("maps_page"))
        return render_template(
            "maps.html", maps=[dict(m) for m in rows("SELECT * FROM maps ORDER BY id")]
        )

    @app.route("/announcements", methods=["GET", "POST"])
    def announcements():
        if request.method == "POST":
            require_admin()
            if request.form.get("action") == "delete":
                key = num(request.form.get("id"), "公告")
                item = get("news", key)
                run("DELETE FROM news WHERE id=?", (key,))
                if item["photo"]:
                    run("DELETE FROM media WHERE id=?", (item["photo"],))
            else:
                run(
                    "INSERT INTO news(title,body,photo,author,created) VALUES(?,?,?,?,?)",
                    (
                        field("title", "标题"),
                        field("body", "正文", 4000, True),
                        upload(optional=True),
                        g.user["id"],
                        now(),
                    ),
                )
            flash("公告栏已更新。")
            return redirect(url_for("announcements"))
        return render_template(
            "news.html",
            news=rows(
                "SELECT n.*,u.nick FROM news n JOIN users u ON n.author=u.id ORDER BY n.id DESC"
            ),
        )
