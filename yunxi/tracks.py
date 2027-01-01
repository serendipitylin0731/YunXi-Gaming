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


ANNOUNCEMENT_KINDS = {"general": "普通公告", "assessment": "考核公告"}


def latest_announcement(kind):
    return one("SELECT * FROM news WHERE kind=? ORDER BY id DESC LIMIT 1", (kind,))


def announcement_url(kind, key=None):
    return url_for(
        "announcements", kind=kind if kind != "general" else None,
        _anchor=f"news-{key}" if key else None,
    )


def announcement_fields(kind, current_photo=None):
    title = field("title", "标题")
    body = announcement_body()
    if len(request.files.getlist("photo")) > 1:
        raise Invalid("一条公告只能上传一张图片。")
    photo = upload(optional=True, portrait=kind == "assessment")
    if photo is None and not request.form.get("remove_photo"):
        photo = current_photo
    if kind == "assessment" and not body and photo is None:
        raise Invalid("请填写考核正文或上传竖版海报。")
    return title, body, photo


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


def track_attributes(key, tag, stars, launched):
    # Use the catalog's exact sort order to reposition just this card.
    following = one(
        f"SELECT next_id FROM (SELECT id, lead(id) OVER (ORDER BY {MAP_ORDER}) next_id FROM maps m) WHERE id=?",
        (key,),
    )
    return {
        "tag": tag,
        "stars": stars,
        "release_date": launched,
        "next_id": following["next_id"],
    }


def edit_track():
    key = num(request.form.get("map"), "赛道")
    track = get("maps", key)
    as_json = request.accept_mimetypes.best == "application/json"
    back = url_for("maps_page", _anchor=f"map-{key}")
    originals = {
        "original_tags": track["tag"],
        "original_stars": str(track["stars"]),
        "original_release_date": track["release_date"] or "",
    }
    if any(request.form.get(name, value) != value for name, value in originals.items()):
        message = "这条赛道已被其他人修改。已载入最新资料，请核对后再保存。"
        if as_json:
            current = track_attributes(
                key, track["tag"], track["stars"], track["release_date"]
            )
            return {"error": message, **current}, 409
        flash("这条赛道已被其他人修改，请核对后再保存。", "error")
        return redirect(back, code=303)

    # A date-only form from an already open tab must preserve the other fields.
    date_only = request.form["action"] == "edit_date"
    try:
        launched = track["release_date"]
        if date_only or "release_date" in request.form:
            launched = release_date(required=date_only)
        stars, tags = track["stars"], track["tag"]
        if not date_only:
            stars = num(request.form.get("stars", stars), "星级", 1, 7)
            # An unchecked group sends no tags. The editor still sends original_tags.
            if any(name in request.form for name in ("tags", "tag", "original_tags")):
                tags = selected_tags()
    except Invalid as error:
        if as_json:
            return {"error": str(error)}, 400
        raise
    run(
        "UPDATE maps SET tag=?, stars=?, release_date=? WHERE id=?",
        (tags, stars, launched, key),
    )
    if as_json:
        if "stars" not in request.form and "release_date" not in request.form:
            return {"tag": tags}
        return track_attributes(key, tags, stars, launched)
    flash("赛道资料已保存。")
    return redirect(back, code=303)


def update_tag_members(tag):
    if not tag:
        raise Invalid("请选择需要设置的标签。")
    names = {
        n.strip()
        for n in re.split(r"[,，、;；\n]+", field("names", "赛道列表", 10000, True))
        if n.strip()
    }
    maps = rows("SELECT id,name,tag FROM maps ORDER BY id")
    missing = names - {m["name"] for m in maps}
    if missing:
        raise Invalid("未找到赛道：" + "、".join(sorted(missing)))
    # A bulk replacement must not overwrite a membership change since opening the editor.
    original = request.form.get("original_members")
    members = ",".join(str(m["id"]) for m in maps if tag in m["tag"].split(","))
    if original is not None and original != members:
        raise Invalid("这个标签的名单已被其他人修改，未保存。请刷新图鉴后核对。")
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
    return updates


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
                try:
                    updates = update_tag_members(tag)
                except Invalid as error:
                    if request.accept_mimetypes.best == "application/json":
                        return {"error": str(error)}, 400
                    raise
                if request.accept_mimetypes.best == "application/json":
                    return {"updated": {key: value for value, key in updates}}
            elif action in ("edit", "edit_date"):
                return edit_track()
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
            else:
                abort(400)
            flash("图池已更新。")
            return redirect(url_for("maps_page"))
        return render_template("maps.html", maps=ordered_maps())

    @app.post("/announcements/preview")
    def preview_announcement():
        require_admin()
        return {"html": announcement_markdown(announcement_body())}

    @app.get("/announcements/assessment")
    @app.get("/announcements/assessment/edit")
    def legacy_assessment():
        return redirect(announcement_url("assessment"))

    @app.route("/announcements/<int:key>/edit", methods=["GET", "POST"])
    def edit_announcement(key):
        require_admin()
        item = get("news", key)
        kind = g.announcement_kind = item["kind"]
        version = announcement_version(item)
        if request.method == "POST":
            if request.form.get("version") != version:
                raise Invalid("公告已更新，请核对当前内容后再保存。")
            title, body, photo = announcement_fields(kind, item["photo"])
            run(
                "UPDATE news SET title=?,body=?,photo=? WHERE id=?",
                (title, body, photo, key),
            )
            if photo != item["photo"]:
                discard_announcement_photo(item["photo"])
            flash("公告已修改。")
            return redirect(announcement_url(kind, key), code=303)
        return render_template(
            "edit_announcement.html", item=item, version=version, label=ANNOUNCEMENT_KINDS[kind],
        )

    @app.route("/announcements", methods=["GET", "POST"])
    def announcements():
        kind = request.args.get("kind", "general")
        if kind not in ANNOUNCEMENT_KINDS:
            abort(400)
        if request.method == "POST":
            require_admin()
            if request.form.get("action") == "delete":
                key = num(request.form.get("id"), "公告")
                item = get("news", key)
                if item["kind"] != kind:
                    abort(404)
                run("DELETE FROM news WHERE id=?", (key,))
                discard_announcement_photo(item["photo"])
            else:
                title, body, photo = announcement_fields(kind)
                run(
                    "INSERT INTO news(title,body,photo,author,created,kind) VALUES(?,?,?,?,?,?)",
                    (title, body, photo, g.user["id"], now(), kind),
                )
            flash("公告栏已更新。")
            return redirect(announcement_url(kind), code=303)
        return render_template(
            "news.html", active=kind, kinds=ANNOUNCEMENT_KINDS, announcement_url=announcement_url,
            news=rows(
                """SELECT n.*,coalesce(u.nick,'匿名发布') nick FROM news n
                   LEFT JOIN visible_users u ON n.author=u.id ORDER BY n.id DESC"""
            ),
        )
