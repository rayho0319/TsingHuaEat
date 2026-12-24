"""路由：整頁回傳完整 HTML，彈窗與局部更新回傳片段。"""
import json
from functools import wraps

from flask import Blueprint, Response, flash, g, get_flashed_messages, request, session

from . import catalog, members, places, views, wheel
from .members import UserError

bp = Blueprint("main", __name__)


def notify(content="", toast=None, status=200, **events):
    """回傳片段，並以 HX-Trigger 通知瀏覽器顯示提示或重新整理列表。"""
    if toast:
        events["toast"] = toast
    response = Response(str(content), status=status)
    if events:
        response.headers["HX-Trigger"] = json.dumps(events)
    return response


CATALOG_CHANGED = {"catalog-changed": True}


@bp.before_request
def load_user():
    # 瀏覽器不允許其他網站的表單帶上這個標頭，可阻擋跨站偽造請求
    if request.method not in ("GET", "HEAD", "OPTIONS") and "HX-Request" not in request.headers:
        return Response("不支援的請求來源", 400)
    g.user = members.find_user(session["uid"]) if "uid" in session else None
    if g.user is None:
        session.pop("uid", None)


@bp.errorhandler(UserError)
def show_error(error):
    # 表單會把訊息顯示在欄位旁，其他情況顯示為提示
    return notify(status=error.status, failure=str(error))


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
    message = next(iter(get_flashed_messages()), None)
    return str(views.page(tab, filters, g.user, content, message))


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
        drawable=len(catalog.draw_candidates(shops, filters, groups)),
        exact=len(catalog.apply_filters(shops, filters, groups, use_search=False)),
        top=catalog.leaderboard(shops),
    )
    return render_page("home", content, filters)


@bp.get("/restaurants")
def restaurants():
    filters = catalog.Filters.from_args(request.args)
    groups = members.groups(user_id())
    shops = catalog.all_restaurants()
    matched = catalog.apply_filters(shops, filters, groups)
    result = catalog.paginate(matched, filters.page, filters.page_size)
    return render_page("restaurants", views.restaurants_page(filters, result, groups, catalog.known_fields(shops)), filters)


@bp.get("/groups")
def groups():
    filters = catalog.Filters.from_args(request.args)
    return render_page("groups", views.groups_page(g.user, members.groups(user_id())), filters)


# ---- 抽選 ----


@bp.post("/pick")
def pick():
    filters = catalog.Filters.from_args(request.values)
    # 位置只從請求內容讀取，不放在網址，也不儲存
    position = places.parse_position(request.form.get("latitude"), request.form.get("longitude"))
    shops = catalog.all_restaurants()
    spin = wheel.spin(catalog.draw_candidates(shops, filters, members.groups(user_id()), position=position))
    if spin is None:
        raise UserError("沒有符合條件的餐廳，請放寬條件", 404)
    wheel.record_pick(spin.winner.id)
    return str(views.spin_result(spin, filters, position))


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
    members.save_review(user_id(), restaurant_id, request.form.get("rating"), request.form.get("comment", ""))
    return notify(details_content(restaurant_id), toast="評價已儲存", **CATALOG_CHANGED)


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
    members.delete_group(user_id(), group_id)
    return notify(toast="群組已刪除", **CATALOG_CHANGED)


@bp.post("/groups/<int:group_id>/restaurants/<int:restaurant_id>")
@login_required
def toggle_group_item(group_id, restaurant_id):
    get_restaurant(restaurant_id)
    members.toggle_group_item(user_id(), group_id, restaurant_id)
    return notify(toast="群組已更新", **CATALOG_CHANGED)


# ---- 帳號 ----


def refresh_with(message):
    flash(message)
    return Response(headers={"HX-Refresh": "true"})


@bp.get("/auth/<any(login, register):mode>")
def auth_form(mode):
    return str(views.auth_form(mode))


@bp.post("/auth/<any(login, register):mode>")
def auth(mode):
    action = members.login if mode == "login" else members.register
    uid = action(request.form.get("username", ""), request.form.get("password", ""))
    session.clear()
    session["uid"] = uid
    return refresh_with("已登入" if mode == "login" else "已註冊並登入")


@bp.post("/auth/logout")
def logout():
    session.clear()
    return refresh_with("已登出")
