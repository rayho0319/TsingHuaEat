"""房間的路由。畫面以定時詢問同步，每次異動後也會直接回傳最新的片段。"""
from flask import Response, flash, g, request, url_for

from . import catalog, friends, members, room_views, rooms, saved
from .i18n import t
from .members import UserError
from .routes import bp, login_required, notify, render_page, user_id


def show(content):
    return render_page("rooms", content, catalog.Filters())


def go(endpoint, message=None, **values):
    """讓瀏覽器換頁。"""
    if message:
        flash(message)
    return Response(headers={"HX-Redirect": url_for(endpoint, **values)})


def snapshot(room):
    """房間目前的狀態，供整頁與同步片段共用。"""
    shops = catalog.all_restaurants()
    people = rooms.members(room)
    return shops, {
        "room": room,
        "me": user_id(),
        "people": people,
        "tally": rooms.tally(people),
        "options": rooms.candidates(shops, people),
        "last": rooms.last_spin(room, shops),
        "known": catalog.known_fields(shops),
        "contacts": {f.id for f in friends.all_for(user_id())},
    }


def live(token, new_form=False, ask=None):
    """最新的片段。new_form 為真，或確定狀態與畫面上不同時，也重新產生自己的表單；ask 為要詢問房主的內容。"""
    room = rooms.find_joined(token, user_id())
    fresh = room.spins > request.values.get("spins", room.spins, type=int)
    if new_form or request.values.get("locked", room.ready, type=int) != room.ready:
        groups = members.groups(user_id())
    else:
        groups = None
    return str(room_views.live(**snapshot(room)[1], fresh=fresh, groups=groups, ask=ask)), fresh


@bp.get("/rooms", endpoint="rooms")
def rooms_page():
    mine = (rooms.joined_by(user_id()), rooms.invited_to(user_id())) if g.user else ([], [])
    return show(room_views.rooms_page(g.user, *mine))


@bp.post("/rooms")
@login_required
def open_room():
    return go("main.room", token=rooms.open_room(user_id(), members.groups(user_id())))


@bp.get("/rooms/<token>")
def room(token):
    try:
        found = rooms.find(token, user_id())
    except UserError as error:
        return show(room_views.message_page("找不到房間", t("{error}。請朋友重新創建一間，再傳連結給你。", error=t(str(error))))), 404
    if not found.joined:
        return show(room_views.join_page(found, g.user))
    return show(room_views.room_page(**snapshot(found)[1], groups=members.groups(user_id())))


@bp.get("/rooms/<token>/live")
def room_live(token):
    try:
        found = rooms.find(token, user_id())
    except UserError as error:
        return go("main.rooms", str(error))
    if not found.joined:
        return go("main.rooms", "你已被移出房間" if found.kicked else "你已離開房間")
    if request.args.get("version", type=int) == found.version:
        return Response(status=204)
    return live(token)[0]


@bp.post("/rooms/<token>/join")
@login_required
def join_room(token):
    rooms.join(rooms.find(token, user_id()), user_id(), members.groups(user_id()))
    return go("main.room", token=token)


@bp.delete("/rooms/<token>")
@login_required
def leave_room(token):
    found = rooms.find_joined(token, user_id())
    rooms.leave(found, user_id())
    return go("main.rooms", "房間已關閉" if found.host_id == user_id() else "已離開房間")


@bp.post("/rooms/<token>/filters")
@login_required
def room_filters(token):
    found = rooms.find_joined(token, user_id())
    rooms.set_filters(found, user_id(), catalog.Filters.from_args(request.form), members.groups(user_id()))
    return live(token)[0]


@bp.post("/rooms/<token>/ready")
@login_required
def room_ready(token):
    rooms.set_ready(rooms.find_joined(token, user_id()), user_id(), request.form.get("ready") == "1")
    return live(token)[0]


@bp.get("/rooms/<token>/saved")
@login_required
def room_saved_filters(token):
    found = rooms.find_joined(token, user_id())
    return str(room_views.apply_menu(found, saved.all_for(user_id()), members.groups(user_id())))


@bp.post("/rooms/<token>/saved/<int:saved_id>")
@login_required
def apply_saved_filter(token, saved_id):
    """以儲存的條件取代自己目前的選擇，並重新產生自己的表單。"""
    found, groups = rooms.find_joined(token, user_id()), members.groups(user_id())
    rooms.set_filters(found, user_id(), saved.find(user_id(), saved_id).filters, groups)
    page, fresh = live(token, new_form=True)
    events = {} if fresh else {"close-modal": True}  # 有新的抽選時，彈窗要留著播放轉盤
    return notify(page, toast="條件已套用", **events)


@bp.post("/rooms/<token>/draw")
@login_required
def draw_room(token):
    found = rooms.find_joined(token, user_id(), host=True)
    people = rooms.members(found)
    exact, again = "exact" in request.form, "again" in request.form
    # 房主的畫面最多晚 3 秒，所以由伺服器判斷要不要先詢問
    waiting = [m for m in people if not m.ready]
    if waiting and "anyway" not in request.form:
        return live(token, ask=room_views.confirm_draw(found, waiting, exact, again))[0]
    rooms.draw(found, catalog.all_restaurants(), people, exact, again)
    return live(token)[0]


@bp.delete("/rooms/<token>/members/<int:member_id>")
@login_required
def kick_member(token, member_id):
    rooms.kick(rooms.find_joined(token, user_id(), host=True), member_id)
    return live(token)[0]


@bp.get("/rooms/<token>/qr")
@login_required
def room_qr(token):
    return str(room_views.qr_code(rooms.find_joined(token, user_id())))


@bp.get("/rooms/<token>/friends")
@login_required
def room_friends(token):
    found = rooms.find_joined(token, user_id())
    member_ids = {m.id for m in rooms.members(found)}
    return str(room_views.friend_picker(found, friends.accepted(user_id()), member_ids, rooms.invited_ids(found)))


@bp.post("/rooms/<token>/invites/<int:friend_id>")
@login_required
def invite_friend(token, friend_id):
    found = rooms.find_joined(token, user_id())
    if friend_id not in {f.id for f in friends.accepted(user_id())}:
        raise UserError("只能邀請好友", 403)
    rooms.invite(found, user_id(), friend_id)
    return notify(t("已邀請"), toast="邀請已送出")


@bp.delete("/rooms/<token>/invites")
@login_required
def decline_room(token):
    rooms.decline(rooms.find(token, user_id()), user_id())
    return go("main.rooms", "已拒絕邀請")
