"""房間的畫面元件。只有這裡使用疊加條件的介面，其他頁面的篩選欄位不受影響。

會隨其他成員改變的部分（票數、名單、抽選）都有固定 ID，每次同步時各自替換，
自己正在操作的表單欄位不會被重新產生。
"""
import json
from functools import lru_cache

import segno
from flask import url_for
from htpy import (
    a, b, button, div, fieldset, form, fragment, h1, h2, h3, input, label, legend, li, output, p, section, small,
    span, strong, ul,
)
from markupsafe import Markup

from . import catalog, i18n, views
from .i18n import shop_name, t
from .views import MODAL, SILENT

# 同一時間只送一個請求：同步遇到其他請求時略過，操作則排隊，避免舊畫面蓋掉新畫面
POLL_SYNC = {"hx-sync": "#room:drop"}
ACTION = SILENT | {"hx-sync": "#room:queue all", "hx-include": "#roomPoll"}


# ---- 房間列表、加入、結束 ----


def rooms_page(user, joined, invited):
    if user is None:
        return message_page(t("一起選"), t("創建一個房間，把連結傳給朋友，合併大家的條件再抽一家。"), login=True)
    return div(".wrap.account-page")[
        div(".page-head")[
            h1[t("一起選")],
            not any(r.host_id == user["id"] for r in joined)
            and button(".primary", type="button", hx_post=url_for("main.open_room"), hx_disabled_elt="this", **SILENT)[
                t("創建房間")
            ],
        ],
        p[t("創建一個房間，把連結傳給朋友，合併大家的條件再抽一家。")],
        invited and section[h2[t("收到的邀請")], div(".groups")[(invite_row(r) for r in invited)]],
        section[
            h2[t("進行中的房間")],
            div(".groups")[
                [
                    div(".group")[
                        div[h3[room_title(r)], p[until(r)]],
                        a(".secondary", href=url_for("main.room", token=r.token))[t("回到房間")],
                    ]
                    for r in joined
                ]
                or p(".empty")[t("目前沒有房間。")]
            ],
        ],
    ]


def invite_row(r):
    return div(".group")[
        div[h3[room_title(r)], p[until(r)]],
        button(".primary", type="button", hx_post=url_for("main.join_room", token=r.token), **SILENT)[t("加入")],
        button(".link", type="button", hx_delete=url_for("main.decline_room", token=r.token), **SILENT)[t("拒絕")],
    ]


def room_title(r):
    return fragment[span(translate="no")[r.host_name], t("的房間")]


def until(r):
    return t("{time} 結束", time=r.expires_at[-5:])


def message_page(heading, text, login=False, action=None):
    return div(".wrap.narrow")[
        h1[heading],
        p[text],
        login and fragment[
            views.login_link(t("用 Google 登入"), ".primary.full"),
            p(".muted")[t("如果 Google 顯示無法登入，請改用 Safari 或 Chrome 開啟這個網址，不要在聊天 App 裡開啟。")],
        ],
        action,
    ]


def join_page(room, user):
    heading = fragment[t("加入"), i18n.current() == "en" and " ", room_title(room)]
    if user is None:
        return message_page(heading, t("登入後就能加入，和大家一起選要吃什麼。"), login=True)
    if room.kicked:
        return message_page(t("無法加入"), t("你已被房主移出這個房間。"))
    return message_page(
        heading, t("加入後選好你的條件，會和其他人的合併計算。"),
        action=button(
            ".primary.full", type="button", hx_post=url_for("main.join_room", token=room.token),
            hx_disabled_elt="this", **SILENT,
        )[t("加入房間")],
    )


# ---- 房間 ----


def room_page(room, me, people, tally, options, last, groups, known, contacts):
    url = share_url(room)
    return div("#room.wrap.room")[
        div(".page-head")[
            div[h1[room_title(room)], p[t("房間和連結在 {time} 結束", time=room.expires_at[-5:])]],
            leave_button(room, me),
        ],
        section(".share", aria_label=t("邀請朋友"))[
            # 不支援系統分享的瀏覽器不顯示，由 app.js 判斷
            button(".primary", type="button", data_share=url, hidden=True)[t("分享連結")],
            button(".secondary", type="button", data_copy=url)[t("複製連結")],
            button(".secondary", MODAL, type="button", hx_get=url_for("main.room_qr", token=room.token))["QR Code"],
            button(".secondary", MODAL, type="button", hx_get=url_for("main.room_friends", token=room.token))[t("邀請好友")],
        ],
        div(".room-grid")[
            div[draw_panel(room, me, people, tally, options, last), member_list(room, me, people, contacts)],
            filter_form(room, me, people, tally, groups, known),
        ],
        poll(room),
    ]


def live(room, me, people, tally, options, last, known, contacts, fresh, groups=None, ask=None):
    """同步用的片段：每一塊都替換畫面上相同 ID 的元素。

    fresh 代表有還沒播放的抽選；有提供 groups 時一併替換自己的表單；ask 為要在彈窗詢問的內容。
    """
    return fragment[
        poll(room, oob=True),
        draw_panel(room, me, people, tally, options, last, oob=True, fresh=fresh),
        member_list(room, me, people, contacts, oob=True),
        # 表單內已經有最新的票數
        filter_form(room, me, people, tally, groups, known, oob=True)
        if groups is not None
        else counts(tally, people, known, oob=True),
        ask and div("#modalBody", hx_swap_oob="innerHTML")[ask],
        fresh and last and div("#modalBody", hx_swap_oob="innerHTML")[wheel(room, me, last)],
    ]


def poll(room, oob=False):
    """定時詢問房間有沒有變動；沒有變動時伺服器只回傳 204。分頁在背景時暫停。"""
    return form(
        "#roomPoll", POLL_SYNC | SILENT, hidden=True, hx_get=url_for("main.room_live", token=room.token),
        hx_trigger="every 3s [!document.hidden]", hx_swap_oob=oob and "true",
    )[
        input(type="hidden", name="version", value=str(room.version)),
        input(type="hidden", name="spins", value=str(room.spins)),
        input(type="hidden", name="locked", value=str(room.ready)),
    ]


def leave_button(room, me):
    host = room.host_id == me
    return button(
        ".secondary", ACTION, type="button", hx_delete=url_for("main.leave_room", token=room.token),
        hx_confirm=t("要關閉房間嗎？\n所有人都會離開，連結也會失效。") if host else t("要離開房間嗎？\n你選的條件會一起移除。"),
    )[t("關閉房間") if host else t("離開房間")]


def draw_panel(room, me, people, tally, options, last, oob=False, fresh=False):
    exact, count, host = len(options.exact), len(options.drawable), room.host_id == me
    return section("#roomDraw", hx_swap_oob=oob and "true")[
        views.match_counts(catalog.Matches(exact, count, [])),
        merged_note(tally, people),
        count > 0 and not exact and p[b[t("沒有店完全符合合併後的所有條件。")]],
        host and count > 0 and draw_button(room, t("從 {n} 家抽一家" if exact else "從放寬的 {n} 家抽一家", n=count), ".pick.full"),
        host and 0 < exact < count and draw_button(room, t("只抽完全符合的 {n} 家", n=exact), ".secondary.full", exact=True),
        exact != count and p(".muted")[
            t("放寬候選不一定符合條件，但符合的店更容易抽中。")
            if options.single
            else t("放寬候選只要符合一項條件，越多人選的越容易抽中。")
        ],
        not count
        and p(".no-match")[
            t("沒有店符合大家的條件。請"),
            t("提高預算、") if tally.budget < catalog.BUDGET_MAX else None,
            t("取消「只看營業中」、") if tally.open_now else None,
            t("減少排除的店，或多勾幾個選項。"),
        ],
        not host and p[t("大家選好後，由房主 {name} 抽選。", name=people[0].username)],
        # 轉盤還在轉時先不顯示，避免提前洩漏結果
        last and p(class_=["last-spin", {"after-spin": fresh}])[
            t("上次抽到 "), views.details_button(last.spin.winner, shop_name(last.spin.winner), ".link")
        ],
    ]


def draw_button(room, text, selector, exact=False, anyway=False, again=False):
    """anyway 代表房主已經知道有人還沒確定，仍然要抽；again 代表跳過上次抽到的店。"""
    values = {name: "1" for name, on in (("exact", exact), ("anyway", anyway), ("again", again)) if on}
    return button(
        selector, ACTION | ({"hx-vals": json.dumps(values)} if values else {}), type="button",
        hx_post=url_for("main.draw_room", token=room.token), hx_disabled_elt="this",
    )[text]


def confirm_draw(room, waiting, exact, again=False):
    """還有人沒確定時，抽選前先詢問房主。"""
    return div(".confirm-draw")[
        h2[t("還有 {n} 人沒確定條件", n=len(waiting))],
        ul[(li[b(translate="no")[m.username], m.id == room.host_id and t("（你）")] for m in waiting)],
        p[t("現在抽的話，會用他們目前選的條件。確定要抽嗎？")],
        div(".actions")[
            draw_button(room, t("仍要抽"), ".primary", exact, anyway=True, again=again),
            form(method="dialog")[button(".secondary")[t("再等一下")]],
        ],
    ]


def taste_text(levels):
    """大家接受的清淡程度取聯集後的說明。"""
    if len(levels) == len(catalog.LIGHTNESS):
        return t("輕到重")  # 與不限不同：沒有資料的店不符合
    name = views.LIGHTNESS_NAMES.get((min(levels), max(levels) + 1)) if levels != {0, 2} else None
    return t(name) if name else t("或").join(t(catalog.LIGHTNESS[i]) for i in sorted(levels))


def merged_note(tally, people):
    """用一行文字說明每項條件取聯集後的內容；沒有人限制的條件不列出。"""

    def chosen(choices, numbers):
        return views.listed(choice for choice, n in zip(choices, numbers) if n)

    waits = [m.filters.waiting for m in people if m.filters.waits_limited]
    tastes = {i for m in people if m.filters.lightness_limited for i in range(*m.filters.lightness)}
    pools = [m.candidates for m in people if m.candidates is not None]
    parts = [
        chosen(catalog.AREAS, tally.areas),
        chosen(catalog.CATEGORIES, tally.categories),
        chosen(catalog.TYPES, tally.types),
        waits and t("等待{value}", value=views.up_to(catalog.WAITING)[max(waits)]),
        tastes and t("清淡程度{value}", value=taste_text(tastes)),
        pools and t("候選群組共 {n} 家", n=len(frozenset().union(*pools))),
    ]
    text = t("｜").join(filter(None, parts))
    return p(".merged")[t("合併條件："), text or t("還沒有人設定")]


def member_list(room, me, people, contacts, oob=False):
    return section("#roomMembers", hx_swap_oob=oob and "true")[
        div(".members-head")[
            h2[t("成員（{n}）", n=len(people))], small[t("{n} 人已確定", n=sum(m.ready for m in people))]
        ],
        ul(".members")[
            (
                # 有固定 ID，狀態改變時外框才會有漸變效果
                li(f"#member-{m.id}", class_={"ready": m.ready})[
                    span[
                        b(translate="no")[m.username], m.id == room.host_id and t("（房主）"), m.id == me and t("（你）")
                    ],
                    m.ready and span(".ready-mark")[t("已確定")],
                    m.id != me
                    and m.id not in contacts
                    and button(
                        ".link", type="button", hx_post=url_for("main.add_friend", friend_id=m.id),
                        hx_swap="outerHTML", hx_target="this", aria_label=t("加 {name} 為好友", name=m.username),
                    )[t("加好友")],
                    room.host_id == me
                    and m.id != me
                    and button(
                        ".link", ACTION, type="button",
                        hx_delete=url_for("main.kick_member", token=room.token, member_id=m.id),
                        hx_confirm=t("要把「{name}」移出房間嗎？\n對方不能再用這個連結加入。", name=m.username),
                        aria_label=t("移出 {name}", name=m.username),
                    )[t("移出")],
                ]
                for m in people
            )
        ],
    ]


# ---- 疊加的篩選條件 ----


def votes(key, number, oob=False):
    return span(
        f"#n-{key}", class_=["votes", {"none": not number}], hx_swap_oob=oob and "true", aria_label=t("{n} 人選", n=number)
    )[str(number)]


def lowest_budget(tally, people, oob=False):
    return p("#n-budget.shared-note", hx_swap_oob=oob and "true")[
        t("大家取最低："), strong[f"${tally.budget}"], len(people) > 1 and t("（{name}）", name=tally.budget_by)
    ]


def excluded_note(tally, oob=False):
    return p("#n-excluded.shared-note", hx_swap_oob=oob and "true")[
        t("大家的排除群組共跳過 {n} 家。", n=tally.excluded)
    ]


def _counted(tally, known):
    yield "open", (tally.open_now,)
    yield "area", tally.areas
    yield "category", tally.categories
    for name, numbers in (("type", tally.types), ("waiting", tally.waiting), ("lightness", tally.lightness)):
        if name in known:
            yield name, numbers


def counts(tally, people, known, oob=False):
    return fragment[
        lowest_budget(tally, people, oob),
        excluded_note(tally, oob),
        (votes(f"{name}-{i}", n, oob) for name, numbers in _counted(tally, known) for i, n in enumerate(numbers)),
    ]


def filter_form(room, me, people, tally, groups, known, oob=False):
    mine = next(m.filters for m in people if m.id == me)
    return form(
        "#roomFilters.conditions", SILENT | {"hx-sync": "#room:queue all", "hx-include": "#roomPoll"},
        hx_post=url_for("main.room_filters", token=room.token), hx_trigger="change", autocomplete="off",
        hx_swap_oob=oob and "true",
    )[
        div(".panel-head")[h2[t("我的條件")], small[t("數字是選的人數")]],
        # 確定後整組欄位停用，取消確定才能再修改
        fieldset(".lock", disabled=bool(room.ready))[_fields(room, tally, people, mine, groups, known)],
        div(".ready-bar")[
            button(
                "#readyButton.secondary.full" if room.ready else "#readyButton.primary.full", ACTION, type="button",
                hx_post=url_for("main.room_ready", token=room.token), hx_disabled_elt="this",
                hx_vals=json.dumps({"ready": "" if room.ready else "1"}),
            )[t("取消確定，修改條件") if room.ready else t("確定條件")],
        ],
    ]


def _fields(room, tally, people, mine, groups, known):
    return fragment[
        div(".filter-actions")[
            button(
                ".secondary", MODAL, type="button", hx_get=url_for("main.room_saved_filters", token=room.token),
                hx_sync="this",
            )[t("套用條件")]
        ],
        label(".switch.open-now")[
            input(type="checkbox", name="open", value="1", checked=mine.open_now),
            span[t("只看現在營業中的店"), small[t("有人勾選就生效")]],
            votes("open-0", tally.open_now),
        ],
        div(".field-row")[label(for_="budget")[t("我的預算上限")], strong["$", output("#budgetLabel")[str(mine.budget)]]],
        input(
            "#budget", type="range", name="budget", value=str(mine.budget), data_output="budgetLabel",
            min=str(catalog.BUDGET_MIN), max=str(catalog.BUDGET_MAX), step=str(catalog.BUDGET_STEP),
        ),
        div(".range-label")[span[f"${catalog.BUDGET_MIN}"], span[f"${catalog.BUDGET_MAX}"]],
        lowest_budget(tally, people),
        "waiting" in known
        and stops(t("等待時間"), t("最久可以等到"), "waiting", catalog.WAITING, mine.waiting, tally.waiting, ".prefix"),
        "lightness" in known
        and views.lightness_range(mine.lightness, [votes(f"lightness-{i}", n) for i, n in enumerate(tally.lightness)]),
        vote_chips(t("區域"), "area", catalog.AREAS, mine.areas, tally.areas),
        vote_chips(t("種類"), "category", catalog.CATEGORIES, mine.categories, tally.categories),
        "type" in known and vote_chips(t("餐廳類型"), "type", catalog.TYPES, mine.types, tally.types),
        views.group_fields(mine, groups, t("不指定")),
        excluded_note(tally),
    ]


def stops(text, hint, name, choices, mine, numbers, selector=""):
    """每一格一個圓圈，圈內是人數。prefix 代表選某一格時，左邊的格子也算選到。"""
    return fieldset(f".stops.of-{len(choices)}{selector}")[
        legend[text, " ", small[hint]],
        (
            label(".stop")[
                input(type="radio", name=name, value=str(i), checked=i == mine), votes(f"{name}-{i}", numbers[i]), t(choice)
            ]
            for i, choice in enumerate(choices)
        ),
    ]


def vote_chips(text, name, choices, mine, numbers):
    return fieldset(class_=f"chips of-{len(choices)}")[
        legend[text, " ", small[t("可複選")]],
        (
            label(".chip")[
                input(type="checkbox", name=name, value=choice, checked=choice in mine), t(choice),
                votes(f"{name}-{i}", numbers[i]),
            ]
            for i, choice in enumerate(choices)
        ),
    ]


# ---- 彈窗 ----


def wheel(room, me, last):
    return views.spin_view(
        last.spin,
        last.asked > 0 and p(".match-note")[t("大家提出 {asked} 項條件，這家符合其中 {votes} 項", asked=last.asked, votes=last.votes)],
        div(".actions")[
            views.details_button(last.spin.winner, t("看餐廳詳情"), ".primary"),
            # 再抽一次時維持相同範圍，並跳過上次抽到的店
            room.host_id == me and draw_button(room, t("再抽一次"), ".secondary", last.exact, again=True),
        ],
    )


def share_url(room):
    # Google 不允許在 App 內建瀏覽器登入；這個參數會讓 LINE 改用外部瀏覽器開啟
    return url_for("main.room", token=room.token, openExternalBrowser=1, _external=True)


@lru_cache(maxsize=32)
def qr_svg(url):
    # 固定遮罩可省下大部分運算；自動挑選只影響極少數難掃的圖形
    return Markup(segno.make(url, error="l", mask=3, micro=False, boost_error=False).svg_inline(omitsize=True))


def qr_code(room):
    return div(".qr")[
        h2[t("掃描加入房間")],
        div(role="img", aria_label=t("房間連結的 QR Code"))[qr_svg(url_for("main.room", token=room.token, _external=True))],
        p(".muted")[until(room)],
    ]


def apply_menu(room, saved_filters, groups):
    return fragment[
        h2[t("套用條件")],
        p(".muted")[t("會取代你在這個房間裡的選擇，不影響其他人。")],
        div(".saved-list")[
            (
                button(
                    ACTION, type="button", hx_disabled_elt="this",
                    hx_post=url_for("main.apply_saved_filter", token=room.token, saved_id=s.id),
                )[b[s.name], span[views.describe(s.filters, groups)]]
                for s in saved_filters
            )
        ]
        if saved_filters
        else p(".empty")[t("還沒有儲存的條件。可以先到「抽一家」或「餐廳列表」設好條件，再按「儲存條件」。")],
    ]


def friend_picker(room, contacts, member_ids, invited):
    def state(f):
        if f.id in member_ids:
            return span(".muted")[t("已在房間")]
        if f.id in invited:
            return span(".muted")[t("已邀請")]
        return button(
            ".secondary", type="button", hx_post=url_for("main.invite_friend", token=room.token, friend_id=f.id),
            hx_swap="outerHTML", hx_target="this", aria_label=t("邀請 {name}", name=f.username),
        )[t("邀請")]

    return fragment[
        h2[t("邀請好友")],
        p(".muted")[t("對方打開清華吃時，會在「一起選」看到邀請。")],
        ul(".members")[(li[b(translate="no")[f.username], state(f)] for f in contacts)]
        if contacts
        else p(".empty")[t("還沒有好友。可以在帳號頁加好友，或在房間成員旁按「加好友」。")],
    ]
