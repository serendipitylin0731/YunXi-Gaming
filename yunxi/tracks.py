import hashlib
import re
from datetime import date

from flask import abort, flash, g, redirect, render_template, request, url_for

from .core import (
    MAP_ORDER,
    TAGS,
    Invalid,
    field,
    get,
    now,
    num,
    one,
    ordered_maps,
    require_admin,
    rows,
    run,
    upload,
)
from .markdown import announcement_markdown


def release_date(*, required=False):
    value = request.form.get("release_date", "").strip()
    if not value and not required:
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise Invalid("请填写有效的上线日期。") from None
    if value != parsed.isoformat():
        raise Invalid("上线日期请按 YYYY-MM-DD 填写。")
    return value


def announcement_body():
    source = request.form.get("body", "").replace("\r\n", "\n").replace("\r", "\n")
    if len(source) > 4000:
        abort(400, "公告正文最多 4000 个字符。")
    return source if source.strip() else ""


def announcement_version(item):
    return hashlib.sha256(repr(tuple(item)).encode()).hexdigest()


def discard_announcement_photo(key):
    if key is not None:
        run(
            """DELETE FROM media WHERE id=?
               AND NOT EXISTS (SELECT 1 FROM news WHERE photo=media.id)
               AND NOT EXISTS (SELECT 1 FROM week_notices WHERE photo=media.id)
               AND NOT EXISTS (SELECT 1 FROM entries WHERE photo=media.id)
               AND NOT EXISTS (SELECT 1 FROM maps WHERE image LIKE '%/media/' || media.id)""",
            (key,),
        )


def track_tags(values):
    return ",".join(tag for tag in TAGS if tag in values)


def selected_tags():
    values = request.form.getlist("tags")
    if not values and request.form.get("tag"):
        values = [request.form["tag"]]
    if not set(values) <= set(TAGS):
        raise Invalid("请选择有效标签。")
    return track_tags(values)


def track_attributes(key, tag, stars):
    # Use the catalog's exact sort order to reposition just this card.
    following = one(
        f"SELECT next_id FROM (SELECT id, lead(id) OVER (ORDER BY {MAP_ORDER}) next_id FROM maps m) WHERE id=?",
        (key,),
    )
    return {"tag": tag, "stars": stars, "next_id": following["next_id"]}


def routes(app):
    app.add_template_filter(announcement_markdown)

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
                maps = rows("SELECT id,name,tag FROM maps")
                missing = names - {m["name"] for m in maps}
                if missing:
                    raise Invalid("未找到赛道：" + "、".join(sorted(missing)))
                updates = []
                for m in maps:
                    labels = set(m["tag"].split(","))
                    labels.discard(tag)
                    if m["name"] in names:
                        labels.add(tag)
                    value = track_tags(labels)
                    if value != m["tag"]:
                        updates.append((value, m["id"]))
                g.db.executemany("UPDATE maps SET tag=? WHERE id=?", updates)
            elif action == "edit":
                k = num(request.form.get("map"), "赛道")
                track = get("maps", k)
                as_json = request.accept_mimetypes.best == "application/json"
                original = request.form.get("original_tags")
                original_stars = request.form.get("original_stars")
                if (original is not None and original != track["tag"]) or (
                    original_stars is not None and original_stars != str(track["stars"])
                ):
                    message = "赛道属性已更新，请核对最新星级和标签后再保存。"
                    if as_json:
                        return {"error": message, **track_attributes(k, track["tag"], track["stars"])}, 409
                    flash(message, "error")
                    return redirect(url_for("maps_page", _anchor=f"map-{k}"), code=303)
                try:
                    tags = selected_tags()
                    stars = num(request.form.get("stars", track["stars"]), "星级", 1, 7)
                except Invalid as error:
                    if as_json:
                        return {"error": str(error)}, 400
                    raise
                run("UPDATE maps SET tag=?,stars=? WHERE id=?", (tags, stars, k))
                if as_json:
                    return track_attributes(k, tags, stars) if "stars" in request.form else {"tag": tags}
                flash("赛道属性已保存。")
                return redirect(url_for("maps_page", _anchor=f"map-{k}"), code=303)
            elif action == "add":
                name = field("name", "赛道名称")
                stars = num(request.form.get("stars"), "星级", 1, 7)
                if one("SELECT id FROM maps WHERE name=?", (name,)):
                    raise Invalid("赛道名称已经存在。")
                launched = release_date()
                photo = upload()
                run(
                    "INSERT INTO maps(name,stars,image,tag,release_date) VALUES(?,?,?,?,?)",
                    (
                        name,
                        stars,
                        url_for("media", key=photo),
                        selected_tags(),
                        launched,
                    ),
                )
            elif action == "edit_date":
                key = num(request.form.get("map"), "赛道")
                get("maps", key)
                run(
                    "UPDATE maps SET release_date=? WHERE id=?",
                    (release_date(required=True), key),
                )
            else:
                abort(400)
            flash("图池已更新。")
            return redirect(url_for("maps_page"))
        return render_template("maps.html", maps=ordered_maps())

    @app.post("/announcements/preview")
    def preview_announcement():
        require_admin()
        return {"html": announcement_markdown(announcement_body())}

    @app.route("/announcements/<int:key>/edit", methods=["GET", "POST"])
    def edit_announcement(key):
        require_admin()
        item = get("news", key)
        version = announcement_version(item)
        if request.method == "POST":
            if request.form.get("version") != version:
                raise Invalid("公告已更新，请核对当前内容后再保存。")
            title = field("title", "标题")
            body = announcement_body()
            photo = upload(optional=True)
            if photo is None and not request.form.get("remove_photo"):
                photo = item["photo"]
            run(
                "UPDATE news SET title=?,body=?,photo=? WHERE id=?",
                (title, body, photo, key),
            )
            if photo != item["photo"]:
                discard_announcement_photo(item["photo"])
            flash("公告已修改。")
            return redirect(url_for("announcements", _anchor=f"news-{key}"), code=303)
        return render_template("edit_announcement.html", item=item, version=version)

    @app.route("/announcements", methods=["GET", "POST"])
    def announcements():
        if request.method == "POST":
            require_admin()
            if request.form.get("action") == "delete":
                key = num(request.form.get("id"), "公告")
                item = get("news", key)
                run("DELETE FROM news WHERE id=?", (key,))
                discard_announcement_photo(item["photo"])
            else:
                run(
                    "INSERT INTO news(title,body,photo,author,created) VALUES(?,?,?,?,?)",
                    (
                        field("title", "标题"),
                        announcement_body(),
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
                "SELECT n.*,coalesce(u.nick,'匿名发布') nick FROM news n LEFT JOIN visible_users u ON n.author=u.id ORDER BY n.id DESC"
            ),
        )
