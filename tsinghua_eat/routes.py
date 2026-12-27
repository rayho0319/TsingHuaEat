"""路由：整頁回傳完整 HTML，彈窗與局部更新回傳片段。"""
import json
from functools import wraps
from urllib.parse import urlsplit

from flask import (
    Blueprint, Response, current_app, flash, g, get_flashed_messages, redirect, request, session, url_for,
)

from . import catalog, friends, google, guide, i18n, members, places, ranking, saved, views, wheel
from .i18n import t
from .members import UserError

bp = Blueprint("main", __name__)


def notify(content="", toast=None, status=200, **events):
    """回傳片段，並以 HX-Trigger 通知瀏覽器顯示提示或重新整理列表。"""
    if toast:
        events["toast"] = t(toast)
    response = Response(str(content), status=status)
    if events:
        response.headers["HX-Trigger"] = json.dumps(events)
    return response


CATALOG_CHANGED = {"catalog-changed": True}


@bp.before_request
def load_user():
    i18n.use(request.cookies.get(i18n.COOKIE))
    # 瀏覽器不允許其他網站的表單帶上這個標頭，可阻擋跨站偽造請求
    if request.method not in ("GET", "HEAD", "OPTIONS") and "HX-Request" not in request.headers:
        return Response("不支援的請求來源", 400)
    g.user = members.find_user(session["uid"]) if "uid" in session else None
    if g.user is None:
        session.pop("uid", None)


@bp.teardown_request
def reset_language(_error=None):
    i18n.use(None)


@bp.errorhandler(UserError)
def show_error(error):
    # 表單會把訊息顯示在欄位旁，其他情況顯示為提示
    return notify(status=error.status, failure=t(str(error)))


def user_id():
    return g.user["id"] if g.user else None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            raise UserError("請先登入", 401)
        return view(*args, **kwargs)

    return wrapped


def get_restaurant(restaurant_id):
    restaurant = catalog.find(restaurant_id)
    if restaurant is None:
        raise UserError("找不到餐廳", 404)
    return restaurant


def render_page(tab, content, filters):
    message = next(reversed(get_flashed_messages()), None)  # 只顯示最新的一則
    return str(views.page(tab, filters, g.user, content, message and t(message)))


# ---- 頁面 ----


@bp.get("/")
def home():
    filters = catalog.Filters.from_args(request.args)
    shops = catalog.all_restaurants()
    groups = members.groups(user_id())
    content = views.home_page(
        filters,
        groups,
        catalog.known_fields(shops),
        catalog.count_matches(shops, filters, groups),
        top=ranking.leaderboard(shops, ranking.activity()),
    )
    return render_page("home", content, filters)


@bp.get("/restaurants")
def restaurants():
    filters = catalog.Filters.from_args(request.args)
    groups = members.groups(user_id())
    shops = catalog.all_restaurants()
    matched = catalog.apply_filters(shops, filters, groups)
    result = catalog.paginate(matched, filters.page, filters.page_size)
    content = views.restaurants_page(
        filters,
        result,
        groups,
        catalog.known_fields(shops),
        catalog.count_matches(shops, filters, groups),
        [] if matched else catalog.relaxations(shops, filters, groups),
        catalog.similar(shops, filters),
    )
    return render_page("restaurants", content, filters)


@bp.get("/account")
def account():
    filters = catalog.Filters.from_args(request.args)
    content = (
        views.account_page(
            g.user, members.groups(user_id()), saved.all_for(user_id()),
            friends.all_for(user_id()), filters,
        )
        if g.user
        else views.account_intro()
    )
    return render_page("account", content, filters)


@bp.get("/groups")
def groups():
    """舊網址，群組已移到帳號頁。"""
    return redirect(url_for("main.account"))


@bp.get("/guide", endpoint="guide")
def guide_page():
    return render_page("guide", guide.page(), catalog.Filters())


@bp.get("/privacy")
def privacy():
    return render_page("privacy", views.privacy_page(), catalog.Filters())


@bp.post("/language")
def language():
    """記住選擇的語言，並重新載入目前的頁面。"""
    chosen = request.form.get("lang")
    if chosen not in i18n.LANGUAGES:
        raise UserError("沒有這個語言")
    response = Response(headers={"HX-Refresh": "true"})
    response.set_cookie(
        i18n.COOKIE, chosen, max_age=365 * 24 * 3600, samesite="Lax", httponly=True,
        secure=current_app.config["SESSION_COOKIE_SECURE"],
    )
    return response


# ---- 抽選 ----


@bp.post("/pick")
def pick():
    filters = catalog.Filters.from_args(request.values)
    # 位置只從請求內容讀取，不放在網址，也不儲存
    position = places.parse_position(request.form.get("latitude"), request.form.get("longitude"))
    shops = catalog.all_restaurants()
    exact = "exact" in request.values
    candidates = catalog.draw_candidates(shops, filters, members.groups(user_id()), position=position, exact=exact)
    spin = wheel.spin(candidates, skip=request.form.get("last", type=int))
    if spin is None:
        raise UserError("沒有符合條件的餐廳，請放寬條件", 404)
    wheel.record_pick(spin.winner.id)
    return str(views.spin_result(spin, filters, position, exact))


# ---- 餐廳詳情與評價 ----


def reviews_section(restaurant_id):
    sort = request.args.get("sort", "newest")
    if sort not in members.REVIEW_SORTS:
        sort = "newest"
    rows = members.reviews(restaurant_id, user_id(), sort)
    result = catalog.paginate(rows, request.args.get("page", 1, type=int), members.REVIEWS_PER_PAGE)
    return views.reviews_section(restaurant_id, result, sort)


def details_content(restaurant_id):
    restaurant = get_restaurant(restaurant_id)
    own = members.own_review(restaurant_id, user_id()) if g.user else None
    return views.details(restaurant, g.user, members.groups(user_id()), reviews_section(restaurant_id), own)


@bp.get("/restaurants/<int:restaurant_id>")
def details(restaurant_id):
    return str(details_content(restaurant_id))


@bp.get("/restaurants/<int:restaurant_id>/reviews")
def reviews(restaurant_id):
    get_restaurant(restaurant_id)
    return str(reviews_section(restaurant_id))


@bp.post("/restaurants/<int:restaurant_id>/reviews")
@login_required
def save_review(restaurant_id):
    get_restaurant(restaurant_id)
    counted = members.save_review(
        user_id(), restaurant_id, request.form.get("rating"), request.form.get("comment", "")
    )
    message = "評價已儲存"
    if not counted:
        message = t(
            "評價已儲存，近 {days} 天已計入 {limit} 次，這次不計入近期評論數",
            days=ranking.RECENT_DAYS, limit=ranking.PERSON_LIMIT,
        )
    return notify(details_content(restaurant_id), toast=message, **CATALOG_CHANGED)


@bp.post("/reviews/<int:review_id>/like")
@login_required
def like(review_id):
    return str(reviews_section(members.toggle_like(user_id(), review_id)))


# ---- 自訂群組 ----


@bp.get("/groups/new")
@login_required
def group_form():
    return str(views.group_form())


@bp.post("/groups")
@login_required
def create_group():
    members.create_group(user_id(), request.form.get("name", ""), request.form.get("kind", "include"))
    return notify(toast="群組建立成功", **CATALOG_CHANGED, **{"close-modal": True})


@bp.get("/groups/<int:group_id>")
@login_required
def manage_group(group_id):
    return str(views.manage_group(members.find_group(user_id(), group_id), catalog.all_restaurants()))


@bp.delete("/groups/<int:group_id>")
@login_required
def delete_group(group_id):
    group, reset = members.delete_group(user_id(), group_id)
    message = "群組已刪除"
    if reset:
        message = t("群組已刪除，{n} 組儲存條件的{kind}已改為預設", n=reset, kind=views.kind_label(group))
    return notify(toast=message, **CATALOG_CHANGED)


@bp.get("/groups/<int:group_id>/name")
@login_required
def rename_form(group_id):
    return str(views.rename_form(members.find_group(user_id(), group_id)))


@bp.post("/groups/<int:group_id>/name")
@login_required
def rename_group(group_id):
    members.rename_group(user_id(), group_id, request.form.get("name", ""))
    return notify(toast="群組已改名", **CATALOG_CHANGED, **{"close-modal": True})


@bp.post("/groups/<int:group_id>/restaurants/<int:restaurant_id>")
@login_required
def toggle_group_item(group_id, restaurant_id):
    get_restaurant(restaurant_id)
    members.toggle_group_item(user_id(), group_id, restaurant_id)
    return notify(toast="群組已更新", **CATALOG_CHANGED)


# ---- 儲存的條件 ----


@bp.get("/filters")
def saved_filters():
    """「套用條件」的選單，套用後留在原本的頁面。"""
    if g.user is None:
        return str(views.saved_intro("套用條件"))
    on_list = urlsplit(request.headers.get("HX-Current-URL", "")).path == url_for("main.restaurants")
    return str(
        views.apply_menu(
            saved.all_for(user_id()),
            members.groups(user_id()),
            catalog.Filters.from_args(request.args),
            "main.restaurants" if on_list else "main.home",
        )
    )


@bp.get("/filters/new")
def save_filter_form():
    if g.user is None:
        return str(views.saved_intro("儲存條件"))
    filters = catalog.Filters.from_args(request.args)
    return str(views.save_filter_form(filters, members.groups(user_id()), saved.all_for(user_id())))


@bp.post("/filters")
@login_required
def create_saved_filter():
    """新增一組條件；有指定 target 時，改為覆蓋那一組。"""
    filters = catalog.Filters.from_args(request.form)
    groups = members.groups(user_id())
    if target := request.form.get("target", type=int):
        toast = t("已覆蓋「{name}」", name=saved.overwrite(user_id(), target, filters, groups))
    else:
        saved.create(user_id(), request.form.get("name", ""), filters, groups)
        toast = "條件已儲存"
    return notify(toast=toast, **{"close-modal": True})


@bp.get("/filters/<int:saved_id>")
@login_required
def edit_filter_form(saved_id):
    known = catalog.known_fields(catalog.all_restaurants())
    return str(views.edit_filter_form(saved.find(user_id(), saved_id), members.groups(user_id()), known))


@bp.post("/filters/<int:saved_id>")
@login_required
def update_saved_filter(saved_id):
    filters = catalog.Filters.from_args(request.form)
    saved.update(user_id(), saved_id, request.form.get("name", ""), filters, members.groups(user_id()))
    return notify(toast="條件已更新", **CATALOG_CHANGED, **{"close-modal": True})


@bp.delete("/filters/<int:saved_id>")
@login_required
def delete_saved_filter(saved_id):
    saved.delete(user_id(), saved_id)
    return notify(toast="條件已刪除", **CATALOG_CHANGED)


# ---- 好友 ----


@bp.get("/friends/new")
@login_required
def friend_form():
    return str(views.friend_form(friends.my_code(user_id())))


@bp.post("/friends")
@login_required
def add_friend_by_code():
    done = friends.add_by_code(user_id(), request.form.get("code", ""))
    return notify(toast="已成為好友" if done else "已送出好友邀請", **CATALOG_CHANGED, **{"close-modal": True})


@bp.post("/friends/code")
@login_required
def renew_friend_code():
    friends.renew_code(user_id())
    return notify(views.friend_form(friends.my_code(user_id())), toast="已換成新的好友代碼")


@bp.post("/friends/<int:friend_id>")
@login_required
def add_friend(friend_id):
    """送出或接受邀請。回傳的文字會取代房間裡的「加好友」按鈕。"""
    done = friends.add(user_id(), friend_id)
    text = "已成為好友" if done else "已送出好友邀請"
    return notify(t(text), toast=text, **CATALOG_CHANGED)


@bp.delete("/friends/<int:friend_id>")
@login_required
def remove_friend(friend_id):
    friends.remove(user_id(), friend_id)
    return notify(toast="好友名單已更新", **CATALOG_CHANGED)


# ---- 帳號 ----


@bp.get("/account/name")
@login_required
def nickname_form():
    return str(views.nickname_form(g.user))


@bp.post("/account/name")
@login_required
def rename_user():
    members.rename_user(user_id(), request.form.get("username", ""))
    flash("暱稱已更新")
    return Response(headers={"HX-Refresh": "true"})


def callback_url():
    return url_for("main.google_callback", _external=True)


def previous_page():
    """登入後回到原本的頁面，只接受本站的路徑。"""
    url = urlsplit(request.referrer or "")
    if url.netloc != request.host or url.path.startswith("/auth/"):
        return url_for("main.home")
    return "/" + url.path.lstrip("/\\") + (f"?{url.query}" if url.query else "")


def back_with(message, page=None):
    flash(message)
    return redirect(page or url_for("main.home"))


def sign_in(uid):
    session.clear()
    session["uid"] = uid


@bp.get("/auth/google")
def google_login():
    if not google.is_configured():
        return back_with("尚未設定 Google 登入")
    url, checks = google.start(callback_url())
    session["login"] = checks | {"page": previous_page()}
    return redirect(url)


@bp.get("/auth/google/callback")
def google_callback():
    checks = session.pop("login", None)
    if "error" in request.args:
        return back_with("已取消登入", checks and checks["page"])
    try:
        google_id = google.finish(request.args.get("code"), request.args.get("state", ""), checks, callback_url())
    except google.GoogleError as error:
        current_app.logger.warning("Google 登入失敗：%s", error)
        return back_with("登入沒有完成，請再試一次")
    uid = members.find_google_user(google_id)
    if uid is None:
        session["newcomer"] = {"google_id": google_id, "page": checks["page"]}
        return redirect(url_for("main.nickname"))
    sign_in(uid)
    return back_with("已登入", checks["page"])


@bp.get("/auth/nickname")
def nickname():
    if "newcomer" not in session:
        return redirect(url_for("main.home"))
    return render_page("nickname", views.nickname_page(), catalog.Filters())


@bp.post("/auth/nickname")
def save_nickname():
    newcomer = session.get("newcomer")
    if not newcomer:
        raise UserError("登入已逾時，請重新登入", 401)
    sign_in(members.register(newcomer["google_id"], request.form.get("username", "")))
    flash("帳號建立完成")
    return Response(headers={"HX-Redirect": newcomer["page"]})


@bp.post("/auth/logout")
def logout():
    session.clear()
    flash("已登出")
    return Response(headers={"HX-Redirect": url_for("main.home")})
