"""房間的畫面元件。只有這裡使用疊加條件的介面，其他頁面的篩選欄位不受影響。

會隨其他成員改變的部分（票數、名單、抽選）都有固定 ID，每次同步時各自替換，
自己正在操作的表單欄位不會被重新產生。
"""
from functools import lru_cache

import segno
from flask import url_for
from htpy import (
    a, b, button, div, fieldset, form, fragment, h1, h2, h3, input, label, legend, li, output, p, section, small,
    span, strong, ul,
)
from markupsafe import Markup

from . import catalog, views
from .views import EXACT, MODAL, SILENT

# 同一時間只送一個請求：同步遇到其他請求時略過，操作則排隊，避免舊畫面蓋掉新畫面
POLL_SYNC = {"hx-sync": "#room:drop"}
ACTION = SILENT | {"hx-sync": "#room:queue all", "hx-include": "#roomPoll"}


# ---- 房間列表、加入、結束 ----


def rooms_page(user, joined, invited):
    if user is None:
        return message_page("一起選", "創建一個房間，把連結傳給朋友，合併大家的條件再抽一家。", login=True)
    return div(".wrap.account-page")[
        div(".page-head")[
            h1["一起選"],
            not any(r.host_id == user["id"] for r in joined)
            and button(".primary", type="button", hx_post=url_for("main.open_room"), hx_disabled_elt="this", **SILENT)[
                "創建房間"
            ],
        ],
        p["創建一個房間，把連結傳給朋友，合併大家的條件再抽一家。"],
        invited and section[h2["收到的邀請"], div(".groups")[(invite_row(r) for r in invited)]],
        section[
            h2["進行中的房間"],
            div(".groups")[
                [
                    div(".group")[
                        div[h3[room_title(r)], p[until(r)]],
                        a(".secondary", href=url_for("main.room", token=r.token))["回到房間"],
                    ]
                    for r in joined
                ]
                or p(".empty")["目前沒有房間。"]
            ],
        ],
    ]


def invite_row(r):
    return div(".group")[
        div[h3[room_title(r)], p[until(r)]],
        button(".primary", type="button", hx_post=url_for("main.join_room", token=r.token), **SILENT)["加入"],
        button(".link", type="button", hx_delete=url_for("main.decline_room", token=r.token), **SILENT)["拒絕"],
    ]


def room_title(r):
    return fragment[span(translate="no")[r.host_name], "的房間"]


def until(r):
    return f"{r.expires_at[-5:]} 結束"


def message_page(heading, text, login=False, action=None):
    return div(".wrap.narrow")[
        h1[heading],
        p[text],
        login and fragment[
            views.login_link("用 Google 登入", ".primary.full"),
            p(".muted")["如果 Google 顯示無法登入，請改用 Safari 或 Chrome 開啟這個網址，不要在聊天 App 裡開啟。"],
        ],
        action,
    ]


def join_page(room, user):
    heading = fragment["加入", room_title(room)]
    if user is None:
        return message_page(heading, "登入後就能加入，和大家一起選要吃什麼。", login=True)
    if room.kicked:
        return message_page("無法加入", "你已被房主移出這個房間。")
    return message_page(
        heading, "加入後選好你的條件，會和其他人的合併計算。",
        action=button(
            ".primary.full", type="button", hx_post=url_for("main.join_room", token=room.token),
            hx_disabled_elt="this", **SILENT,
        )["加入房間"],
    )


# ---- 房間 ----


def room_page(room, me, people, tally, options, last, groups, known, contacts):
    url = share_url(room)
    return div("#room.wrap.room")[
        div(".page-head")[
            div[h1[room_title(room)], p[f"房間和連結在 {until(room)}"]],
            leave_button(room, me),
        ],
        section(".share", aria_label="邀請朋友")[
            # 不支援系統分享的瀏覽器不顯示，由 app.js 判斷
            button(".primary", type="button", data_share=url, hidden=True)["分享連結"],
            button(".secondary", type="button", data_copy=url)["複製連結"],
            button(".secondary", MODAL, type="button", hx_get=url_for("main.room_qr", token=room.token))["QR Code"],
            button(".secondary", MODAL, type="button", hx_get=url_for("main.room_friends", token=room.token))["邀請好友"],
        ],
        div(".room-grid")[
            div[draw_panel(room, me, people, tally, options, last), member_list(room, me, people, contacts)],
            filter_form(room, me, people, tally, groups, known),
        ],
        poll(room),
    ]


def live(room, me, people, tally, options, last, known, contacts, fresh):
    """同步用的片段：每一塊都替換畫面上相同 ID 的元素。fresh 代表有還沒播放的抽選。"""
    return fragment[
        poll(room, oob=True),
        draw_panel(room, me, people, tally, options, last, oob=True, fresh=fresh),
        member_list(room, me, people, contacts, oob=True),
        counts(tally, people, known, oob=True),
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
    ]


def leave_button(room, me):
    host = room.host_id == me
    return button(
        ".secondary", ACTION, type="button", hx_delete=url_for("main.leave_room", token=room.token),
        hx_confirm="要關閉房間嗎？所有人都會離開，連結也會失效。" if host else "要離開房間嗎？你選的條件會一起移除。",
    )["關閉房間" if host else "離開房間"]


def draw_panel(room, me, people, tally, options, last, oob=False, fresh=False):
    exact, count, host = len(options.exact), len(options.drawable), room.host_id == me
    return section("#roomDraw", hx_swap_oob=oob and "true")[
        views.match_counts(catalog.Matches(exact, count, [])),
        merged_note(tally, people),
        count > 0 and not exact and p[b["沒有店完全符合合併後的所有條件。"]],
        host and count > 0 and draw_button(room, f"從{'放寬的 ' if not exact else ' '}{count} 家抽一家", ".pick.full"),
        host and 0 < exact < count and draw_button(room, f"只抽完全符合的 {exact} 家", ".secondary.full", exact=True),
        exact != count and p(".muted")["放寬候選只要符合一項條件，越多人選的越容易抽中。"],
        not count
        and p(".no-match")[
            "沒有店符合大家的條件。請",
            "提高預算、" if tally.budget < catalog.BUDGET_MAX else None,
            "取消「只看營業中」、" if tally.open_now else None,
            "減少排除的店，或多勾幾個選項。",
        ],
        not host and p[f"大家選好後，由房主 {people[0].username} 抽選。"],
        # 轉盤還在轉時先不顯示，避免提前洩漏結果
        last and p(class_=["last-spin", {"after-spin": fresh}])[
            "上次抽到 ", views.details_button(last.spin.winner, last.spin.winner.name, ".link")
        ],
    ]


def draw_button(room, text, selector, exact=False):
    return button(
        selector, ACTION | (EXACT if exact else {}), type="button",
        hx_post=url_for("main.draw_room", token=room.token), hx_disabled_elt="this",
    )[text]


def merged_note(tally, people):
    """用一行文字說明每項條件取聯集後的內容；沒有人限制的條件不列出。"""

    def chosen(choices, numbers):
        return "、".join(choice for choice, n in zip(choices, numbers) if n)

    waits = [m.filters.waiting for m in people if m.filters.waits_limited]
    tastes = [m.filters.lightness for m in people if m.filters.lightness_limited]
    pools = [m.candidates for m in people if m.candidates is not None]
    parts = [
        chosen(catalog.AREAS, tally.areas),
        chosen(catalog.CATEGORIES, tally.categories),
        chosen(catalog.TYPES, tally.types),
        waits and f"等待{views.up_to(catalog.WAITING)[max(waits)]}",
        tastes and "清淡程度" + "或".join(catalog.LIGHTNESS_CHOICES[i] for i in sorted(set(tastes))),
        pools and f"候選群組共 {len(frozenset().union(*pools))} 家",
    ]
    text = "｜".join(filter(None, parts))
    return p(".merged")["合併條件：", text or "還沒有人設定"]


def member_list(room, me, people, contacts, oob=False):
    return section("#roomMembers", hx_swap_oob=oob and "true")[
        h2[f"成員（{len(people)}）"],
        ul(".members")[
            (
                li[
                    span[
                        b(translate="no")[m.username], m.id == room.host_id and "（房主）", m.id == me and "（你）"
                    ],
                    m.id != me
                    and m.id not in contacts
                    and button(
                        ".link", type="button", hx_post=url_for("main.add_friend", friend_id=m.id),
                        hx_swap="outerHTML", hx_target="this", aria_label=f"加 {m.username} 為好友",
                    )["加好友"],
                    room.host_id == me
                    and m.id != me
                    and button(
                        ".link", ACTION, type="button",
                        hx_delete=url_for("main.kick_member", token=room.token, member_id=m.id),
                        hx_confirm=f"要把「{m.username}」移出房間嗎？對方不能再用這個連結加入。",
                        aria_label=f"移出 {m.username}",
                    )["移出"],
                ]
                for m in people
            )
        ],
    ]


# ---- 疊加的篩選條件 ----


def votes(key, number, oob=False):
    return span(
        f"#n-{key}", class_=["votes", {"none": not number}], hx_swap_oob=oob and "true", aria_label=f"{number} 人選"
    )[str(number)]


def lowest_budget(tally, people, oob=False):
    return p("#n-budget.shared-note", hx_swap_oob=oob and "true")[
        "大家取最低：", strong[f"${tally.budget}"], len(people) > 1 and f"（{tally.budget_by}）"
    ]


def excluded_note(tally, oob=False):
    return p("#n-excluded.shared-note", hx_swap_oob=oob and "true")[
        f"大家的排除群組共跳過 {tally.excluded} 家。"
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
        div(".panel-head")[h2["我的條件"], small["數字是選的人數"]],
        div(".filter-actions")[
            button(
                ".secondary", MODAL, type="button", hx_get=url_for("main.room_saved_filters", token=room.token),
                hx_sync="this",
            )["套用條件"]
        ],
        label(".switch.open-now")[
            input(type="checkbox", name="open", value="1", checked=mine.open_now),
            span["只看現在營業中的店", small["有人勾選就生效"]],
            votes("open-0", tally.open_now),
        ],
        div(".field-row")[label(for_="budget")["我的預算上限"], strong["$", output("#budgetLabel")[str(mine.budget)]]],
        input(
            "#budget", type="range", name="budget", value=str(mine.budget), data_output="budgetLabel",
            min=str(catalog.BUDGET_MIN), max=str(catalog.BUDGET_MAX), step=str(catalog.BUDGET_STEP),
        ),
        div(".range-label")[span[f"${catalog.BUDGET_MIN}"], span[f"${catalog.BUDGET_MAX}"]],
        lowest_budget(tally, people),
        "waiting" in known
        and stops("等待時間", "最久可以等到", "waiting", catalog.WAITING, mine.waiting, tally.waiting, ".prefix"),
        "lightness" in known
        and stops("清淡程度", "選一個", "lightness", catalog.LIGHTNESS_CHOICES, mine.lightness, tally.lightness),
        vote_chips("區域", "area", catalog.AREAS, mine.areas, tally.areas),
        vote_chips("種類", "category", catalog.CATEGORIES, mine.categories, tally.categories),
        "type" in known and vote_chips("餐廳類型", "type", catalog.TYPES, mine.types, tally.types),
        views.group_fields(mine, groups, "不指定"),
        excluded_note(tally),
    ]


def stops(text, hint, name, choices, mine, numbers, selector=""):
    """每一格一個圓圈，圈內是人數。prefix 代表選某一格時，左邊的格子也算選到。"""
    return fieldset(f".stops.of-{len(choices)}{selector}")[
        legend[text, " ", small[hint]],
        (
            label(".stop")[
                input(type="radio", name=name, value=str(i), checked=i == mine), votes(f"{name}-{i}", numbers[i]), choice
            ]
            for i, choice in enumerate(choices)
        ),
    ]


def vote_chips(text, name, choices, mine, numbers):
    return fieldset(class_=f"chips of-{len(choices)}")[
        legend[text, " ", small["可複選"]],
        (
            label(".chip")[
                input(type="checkbox", name=name, value=choice, checked=choice in mine), choice,
                votes(f"{name}-{i}", numbers[i]),
            ]
            for i, choice in enumerate(choices)
        ),
    ]


# ---- 彈窗 ----


def wheel(room, me, last):
    return views.spin_view(
        last.spin,
        last.asked > 0 and p(".match-note")[f"大家提出 {last.asked} 項條件，這家符合其中 {last.votes} 項"],
        div(".actions")[
            views.details_button(last.spin.winner, "看餐廳詳情", ".primary"),
            # 再抽一次時維持相同範圍
            room.host_id == me and draw_button(room, "再抽一次", ".secondary", last.exact),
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
        h2["掃描加入房間"],
        div(role="img", aria_label="房間連結的 QR Code")[qr_svg(url_for("main.room", token=room.token, _external=True))],
        p(".muted")[until(room)],
    ]


def apply_menu(room, saved_filters, groups):
    return fragment[
        h2["套用條件"],
        p(".muted")["會取代你在這個房間裡的選擇，不影響其他人。"],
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
        else p(".empty")["還沒有儲存的條件。可以先到「抽一家」或「餐廳列表」設好條件，再按「儲存條件」。"],
    ]


def friend_picker(room, contacts, member_ids, invited):
    def state(f):
        if f.id in member_ids:
            return span(".muted")["已在房間"]
        if f.id in invited:
            return span(".muted")["已邀請"]
        return button(
            ".secondary", type="button", hx_post=url_for("main.invite_friend", token=room.token, friend_id=f.id),
            hx_swap="outerHTML", hx_target="this", aria_label=f"邀請 {f.username}",
        )["邀請"]

    return fragment[
        h2["邀請好友"],
        p(".muted")["對方打開清華吃時，會在「一起選」看到邀請。"],
        ul(".members")[(li[b(translate="no")[f.username], state(f)] for f in contacts)]
        if contacts
        else p(".empty")["還沒有好友。可以在帳號頁加好友，或在房間成員旁按「加好友」。"],
    ]
