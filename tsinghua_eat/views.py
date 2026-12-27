"""畫面元件：以 htpy 用 Python 產生 HTML，文字會自動跳脫。"""
import json
from collections import Counter
from functools import lru_cache, wraps
from math import radians

from flask import url_for
from htpy import (
    a, article, aside, b, body, button, dialog, div, fieldset, footer, form, fragment, h1, h2, h3, head,
    header, html, input, label, legend, li, link, main, meta, nav, ol, option, output, p, path, script,
    section, select, small, span, strong, svg, textarea, title, ul,
)
from markupsafe import Markup

from . import catalog, hours, i18n, members, places, ranking
from .i18n import group_name, hours_note, shop_area, shop_info, shop_name, t

CONTACT_EMAIL = "hushcoder0319@gmail.com"  # 公開的聯絡信箱

MODAL = {"hx-target": "#modalBody", "hx-swap": "innerHTML"}
SILENT = {"hx-swap": "none"}  # 只觸發事件或提示，不替換內容
EXACT = {"hx-vals": '{"exact": "1"}'}  # 只抽完全符合條件的店
# 清淡程度的每種範圍，以兩個端點表示
LIGHTNESS_NAMES = {
    (0, 1): "只要輕", (1, 2): "只要中", (2, 3): "只要重", (0, 2): "輕到中", (1, 3): "中到重", catalog.LIGHTNESS_ANY: "不限",
}
SUBMIT = {"hx-disabled-elt": "find button"}  # 送出期間停用按鈕，避免重複送出

# 主選單圖示（24×24 線條）
ICONS = {
    "home": "M4 4h16v16H4zM8.5 8.5h.01M15.5 8.5h.01M12 12h.01M8.5 15.5h.01M15.5 15.5h.01",
    "restaurants": "M4 6h10M4 12h10M4 18h10M18 6h2M18 12h2M18 18h2",
    "rooms": "M8.5 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6M3 19c.6-3.5 2.7-5 5.5-5s4.9 1.5 5.5 5M16 11a2.5 2.5 0 1 0 0-5M16.5 14c2.3.2 3.9 1.7 4.5 4.5",
    "account": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 20.5c.8-4 4-5.5 8-5.5s7.2 1.5 8 5.5",
}


HTML_LANG = {"zh": "zh-Hant", "en": "en"}
# app.js 使用的提示文字
BROWSER_MESSAGES = {
    "offline": "連線失敗，請稍後再試",
    "title": "清華吃",
    "invite": "一起選等一下要吃什麼",
    "copied": "已複製",
    "copyFailed": "無法複製，請自行選取文字",
    "shareFailed": "無法使用，請改用 QR Code 或邀請好友",
    "needsHttps": "定位需要 HTTPS 網址，這次不計算距離",
    "noPermission": "沒有定位權限，這次不計算距離",
    "noLocation": "目前無法定位，這次不計算距離",
}


def cached(component):
    """保留產生過的 HTML。只用在結果完全由參數決定的元件，減少每次請求的運算時間。"""

    @lru_cache(maxsize=512)
    @wraps(component)
    def render(_language, *args):
        return Markup(str(component(*args)))

    @wraps(component)
    def with_language(*args):
        return render(i18n.current(), *args)

    return with_language


# ---- 共用 ----


@cached
def page_head():
    return head[
        meta(charset="utf-8"),
        meta(name="viewport", content="width=device-width,initial-scale=1,viewport-fit=cover"),
        meta(name="theme-color", content="#fdeff0"),
        title[t("清華吃：欸，等一下要吃什麼？")],
        link(rel="stylesheet", href=url_for("static", filename="style.css")),
        script(src=url_for("static", filename="vendor/htmx.min.js"), defer=True),
        script(src=url_for("static", filename="app.js"), defer=True),
    ]


def page(tab, filters, user, content, message=None):
    return html(lang=HTML_LANG[i18n.current()])[
        page_head(),
        body(class_=f"page-{tab}", data_messages=browser_messages())[
            a(".skip-link", href="#main")[t("跳到主要內容")],
            header[
                div(".wrap.bar")[
                    a(".brand", href=url_for("main.home") + filters.query(), translate="no")[t("清華吃")],
                    nav_links(tab, filters, user),
                    account(user, filters),
                    language_switch(),
                ]
            ],
            main("#main")[content],
            footer[t("清華吃 Tsing Hua Eat，清大學生課程專案 "), a(".link", href=url_for("main.guide"))[t("使用教學")], a(".link", href=url_for("main.privacy"))[t("隱私權政策")]],
            dialog("#modal", aria_label=t("詳細內容"))[
                form(method="dialog")[button(".close", aria_label=t("關閉"))["✕"]],
                div("#modalBody"),
            ],
            # 有 hx-confirm 的按鈕改用這個視窗詢問，文字由 app.js 填入
            dialog("#confirm", aria_labelledby="confirmTitle")[
                h2("#confirmTitle"),
                p("#confirmText"),
                form(".actions", method="dialog")[
                    button("#confirmYes.primary", value="yes"), button(".secondary", value="", autofocus=True)[t("取消")]
                ],
            ],
            div("#toast", role="status", data_message=message),
        ],
    ]


def nav_links(tab, filters, user):
    """寬螢幕顯示在頂欄，手機固定在畫面底部。"""
    tabs = (("home", t("抽一家")), ("restaurants", t("餐廳列表")), ("rooms", t("一起選")), ("account", t("帳號")))
    waiting = {"rooms": user["room_invites"], "account": user["friend_requests"]} if user else {}
    return nav("#nav.main-nav", aria_label=t("主選單"))[
        (
            a(
                # 房間有自己的條件，網址不帶列表的篩選與搜尋
                href=url_for(f"main.{name}") + ("" if name == "rooms" else filters.query()),
                aria_current="page" if name == tab else None,
            )[svg(viewBox="0 0 24 24", aria_hidden="true")[path(d=ICONS[name])],
                text,
                waiting.get(name, 0) > 0 and span(".badge", aria_label=t("{n} 個新邀請", n=waiting[name]))[str(waiting[name])],
            ]
            for name, text in tabs
        )
    ]


def account(user, filters):
    if user:
        return div("#account")[
            a(".username", href=url_for("main.account") + filters.query(), translate="no")[user["username"]]
        ]
    return div("#account")[login_link(t("登入"), ".quiet")]


@cached
def language_switch():
    """「中文｜EN」：目前的語言反白，按下後反白滑到另一邊，再重新載入頁面。"""
    chosen = i18n.current()
    other = "en" if chosen == "zh" else "zh"
    return button(
        ".language", SILENT, type="button", hx_post=url_for("main.language"), hx_vals=json.dumps({"lang": other}),
        hx_trigger="click delay:220ms", data_lang=chosen, data_other=other,
        aria_label="Switch to English" if other == "en" else "切換為中文", lang=HTML_LANG[other],
    )[span(lang="zh-Hant")["中文"], span(lang="en")["EN"]]


def browser_messages():
    return json.dumps(translated(BROWSER_MESSAGES), ensure_ascii=False)


def login_link(text, selector):
    return a(selector, href=url_for("main.google_login"))[text]


def translated(choices):
    return {value: t(text) for value, text in choices.items()}


def listed(names):
    return t("、").join(map(t, names))


def options(choices, selected):
    return (option(value=str(value), selected=value == selected)[text] for value, text in choices.items())


def form_error():
    return p(".form-error", role="alert", data_error=True, hidden=True)


def hidden_inputs(filters, names):
    return (input(type="hidden", name=k, value=str(v)) for k, v in filters.pairs() if k in names)


def price(r):
    return span(class_=["price", {"unknown": not r.has_price}])[price_label(r)]


def price_label(r):
    return t(r.price_label)


def original_name(r):
    """英文版附上中文店名，才能對照店家招牌。"""
    return shop_name(r) != r.name and p(".original-name", lang="zh-Hant")[r.name]


def place(r):
    return t("{area}，{category}", area=t(r.area_group), category=listed(r.categories))


def shop_icon(r):
    return span(".shop-icon", aria_hidden="true")[r.icon]


def pick_button(text, selector=".pick", **attributes):
    return button(
        selector, MODAL, type="button", hx_post=url_for("main.pick"), hx_include="#filters",
        hx_disabled_elt="this", **attributes,
    )[text]


# ---- 首頁 ----


def home_page(filters, groups, known, matches, top):
    return fragment[
        section(".picker")[
            div(".wrap.picker-grid")[
                div(".pitch")[
                    h1[t("欸，"), span[t("等一下要吃什麼？")]],
                    p[t("設好條件，"), span[t("讓轉盤替你決定。")], a(".guide-link", href=url_for("main.guide"))[t("第一次來？看使用教學")]],
                    pick_actions(filters, matches),
                ],
                form(
                    "#filters.conditions",
                    action=url_for("main.restaurants"),
                    # 條件一變更就同步到網址、導覽列與按鈕上的家數
                    hx_get=url_for("main.home"),
                    hx_trigger="change",
                    hx_target="#nav",
                    hx_select="#nav",
                    hx_select_oob="#pickActions",
                    hx_swap="outerHTML",
                    hx_replace_url="true",
                    hx_disinherit="*",
                )[
                    hidden_inputs(filters, ("applied", "search", "sort", "page_size")),
                    div(".panel-head")[h2[t("條件")], a(".link", href=url_for("main.home"), data_clear=True)[t("清除條件")]],
                    filter_actions(),
                    filter_fields(filters, groups, known),
                ],
            ]
        ],
        div(".wrap")[leaderboard(top)],
    ]


def no_match(filters, relaxations):
    problem = t("現在沒有符合條件又在營業的餐廳") if filters.open_now else t("沒有餐廳符合這些條件")
    if relaxations:
        return t("{problem}，放寬其中一項就找得到：", problem=problem)
    return t("{problem}。只放寬一項還是找不到，請少選幾項條件。", problem=problem)


def match_counts(matches):
    return p(".match-counts")[
        span[t("完全符合 "), b[str(matches.exact)], t(" 家")], span[t("放寬候選 "), b[str(matches.drawable)], t(" 家")]
    ]


def relax_links(options, endpoint):
    """一鍵放寬：每個連結只改一項條件，並標出放寬後有幾家。"""
    return options and div(".relax")[
        (a(".secondary", href=url_for(endpoint) + f.query())[t("{text}（{n} 家）", text=text, n=count)] for text, f, count in options)
    ]


def pick_actions(filters, matches):
    exact, drawable = matches.exact, matches.drawable
    if not drawable:
        return div("#pickActions", role="status")[
            match_counts(matches),
            div(".no-match")[
                p[no_match(filters, matches.relaxations)], relax_links(matches.relaxations, "main.home")
            ],
        ]
    if not exact:
        return div("#pickActions", role="status")[
            match_counts(matches),
            div(".no-match")[
                p[b[t("沒有店完全符合所有條件。")]],
                matches.relaxations and p[t("放寬其中一項就找得到：")],
                relax_links(matches.relaxations, "main.home"),
            ],
            pick_button(t("從放寬的 {n} 家抽一家", n=drawable)),
            p(".pick-hint")[
                t("放寬候選都不符合這項條件。")
                if filters.single_preference
                else (t("放寬候選只符合部分條件，"), span[t("符合越多越容易抽中。")])
            ],
        ]
    return div("#pickActions")[
        match_counts(matches),
        pick_button(t("從 {n} 家抽一家", n=drawable)),
        div(".exact-actions")[
            exact < drawable and pick_button(t("只抽完全符合的 {n} 家", n=exact), ".quiet", **EXACT),
            button(".quiet", type="submit", form="filters")[t("看這 {n} 家", n=exact)],
        ],
        exact != drawable
        and p(".pick-hint")[
            (t("放寬候選不一定符合條件，"), span[t("但符合的店更容易抽中。")])
            if filters.single_preference
            else (t("放寬候選至少符合一項條件，"), span[t("符合越多越容易抽中。")])
        ],
    ]


def panel_pick(filters, matches):
    """餐廳列表的抽選按鈕，說明會從哪些店抽。"""
    exact, drawable = matches.exact, matches.drawable
    if not drawable:
        note, action = t("沒有店可以抽，請先放寬條件。"), None
    elif not exact:
        note = (
            t("沒有店符合這項條件，會從其他 {n} 家抽。", n=drawable)
            if filters.single_preference
            else t("沒有店完全符合，會放寬到只符合部分條件的 {n} 家。", n=drawable)
        )
        action = t("放寬條件，從 {n} 家抽一家", n=drawable)
    else:
        note = exact != drawable and (
            t("也會抽到不符合條件的店，但符合的店更容易抽中。")
            if filters.single_preference
            else t("也會抽到只符合部分條件的店，符合越多越容易抽中。")
        )
        action = t("從 {n} 家抽一家", n=drawable)
    return div("#panelPick")[
        div(".panel-note")[
            match_counts(matches), note and p[note], filters.search and p[t("搜尋文字不影響抽選。")]
        ],
        action and pick_button(action, ".pick.full"),
    ]


@cached
def slider(text, name, levels, labels, value):
    """分級滑桿。levels 是滑桿下方的刻度，labels 是選到各刻度時顯示的文字。"""
    return fragment[
        div(".field-row")[label(for_=name)[text], strong[output(f"#{name}Label")[labels[value]]]],
        input(
            f"#{name}", type="range", name=name, value=str(value), min="0", max=str(len(levels) - 1),
            data_output=f"{name}Label", data_labels="|".join(labels), aria_valuetext=labels[value],
        ),
        div(".range-label")[(span[level] for level in levels)],
    ]


def up_to(levels):
    """選的是可接受的上限；拉到最右邊代表不限。"""
    return (t(levels[0]), *(t("{first}到{last}", first=t(levels[0]), last=t(level)) for level in levels[1:-1]), t("不限"))


def lightness_range(value, numbers=None):
    """以兩個端點選範圍的滑桿，由 app.js 讓端點不交錯並更新文字。numbers 是房間裡顯示在每一格上方的人數。"""
    low, high = value
    names = {f"{first},{last}": t(name) for (first, last), name in LIGHTNESS_NAMES.items()}
    ends = ((low, t("清淡程度，最清淡")), (high, t("清淡程度，最重")))

    def band(i, content):
        return span(class_={"in": low <= i < high})[content]

    return div(".range", data_labels=json.dumps(names, ensure_ascii=False), style=f"--low:{low};--high:{high}")[
        div(".field-row")[
            span[t("清淡程度"), numbers and small[t("能接受的範圍")]], strong[output[t(LIGHTNESS_NAMES[value])]]
        ],
        numbers and div(".bands")[(band(i, number) for i, number in enumerate(numbers))],
        div(".range-track")[
            (
                input(
                    type="range", name="lightness", value=str(end), min="0", max=str(len(catalog.LIGHTNESS)),
                    autocomplete="off", aria_label=text, aria_valuetext=t(LIGHTNESS_NAMES[value]),
                )
                for end, text in ends
            )
        ],
        div(".bands")[(band(i, t(level)) for i, level in enumerate(catalog.LIGHTNESS))],
    ]


@cached
def budget_slider(value):
    return fragment[
        div(".field-row")[label(for_="budget")[t("預算上限")], strong["$", output("#budgetLabel")[str(value)]]],
        input(
            "#budget", type="range", name="budget", value=str(value), data_output="budgetLabel",
            min=str(catalog.BUDGET_MIN), max=str(catalog.BUDGET_MAX), step=str(catalog.BUDGET_STEP),
        ),
        div(".range-label")[span[f"${catalog.BUDGET_MIN}"], span[f"${catalog.BUDGET_MAX}"]],
    ]


def filter_fields(filters, groups, known, nearby=True):
    """首頁、餐廳列表與編輯條件共用的篩選欄位。"""
    return fragment[
        div(".fields-main")[
            label(".switch.open-now")[
                input(type="checkbox", name="open", value="1", checked=filters.open_now), t("只看現在營業中的店")
            ],
            # 沒有 name，所以不會進入網址；勾選後才由 app.js 詢問定位權限
            nearby and label(".switch.nearby")[
                input("#nearby", type="checkbox", autocomplete="off"), t("離我越近，越容易抽中")
            ],
            budget_slider(filters.budget),
            "waiting" in known and slider(t("等待時間"), "waiting", tuple(map(t, catalog.WAITING)), up_to(catalog.WAITING), filters.waiting),
            "lightness" in known
            and lightness_range(filters.lightness),
        ],
        div(".fields-chips")[
            chips(t("區域"), "area", catalog.AREAS, filters.areas),
            chips(t("種類"), "category", catalog.CATEGORIES, filters.categories),
            "type" in known and chips(t("餐廳類型"), "type", catalog.TYPES, filters.types),
        ],
        group_fields(filters, groups),
    ]


def group_fields(filters, groups, everything=t("全部餐廳")):
    includes = {"": t(everything)} | {g.id: group_name(g) for g in groups if not g.is_exclude}
    excludes = {g.id: group_name(g) for g in groups if g.is_exclude}
    # 還沒有排除群組時不送出 0，之後登入或建立群組才會自動套用
    none = 0 if excludes else ""
    excluded = catalog.excluded_group(filters, groups)
    return div(".fields-group")[
        div[
            label(".field", for_="groupFilter")[t("候選群組")],
            select("#groupFilter", name="group")[options(includes, filters.group)],
        ],
        div[
            label(".field", for_="excludeFilter")[t("排除群組")],
            select("#excludeFilter", name="exclude")[
                options({none: t("無")} | excludes, excluded.id if excluded else none)
            ],
        ],
    ]


@cached
def chips(text, name, values, selected):
    return fieldset(class_=f"chips of-{len(values)}")[
        legend[text, " ", small[t("可複選")]],
        (
            label(".chip")[input(type="checkbox", name=name, value=v, checked=v in selected), t(v)]
            for v in values
        ),
    ]


def leaderboard(ranked):
    return section(
        "#leaderboard",
        # 評價後更新
        hx_get=url_for("main.home"),
        hx_trigger="catalog-changed from:body",
        hx_select="#leaderboard",
        hx_swap="outerHTML",
        hx_disinherit="*",
    )[
        h2[t("人氣餐廳")],
        p(".muted")[t("依評分和近 {days} 天的評論數排名", days=ranking.RECENT_DAYS)],
        ol(".menu")[(li(".restaurant")[menu_row(x.restaurant, ranking_note(x))] for x in ranked)]
        if ranked
        else p(".empty")[t("還沒有排名。替吃過的餐廳評分，就會出現在這裡。")],
    ]


def ranking_note(x):
    return t("{score:.0f} 分，近 {days} 天 {n} 則評論", score=x.score, days=ranking.RECENT_DAYS, n=x.recent)


# ---- 餐廳列表 ----


def restaurants_page(filters, result, groups, known, matches, relaxations, similar=()):
    here = url_for("main.restaurants")
    count = filters.active_count
    return form(
        "#filters.wrap.browse",
        action=here,
        hx_get=here,
        hx_trigger="input changed delay:250ms from:#search, change, submit",
        hx_target="#results",
        hx_select="#results",
        hx_select_oob="#resultCount,#filterCount,#panelPick,#nav",
        hx_swap="outerHTML",
        hx_replace_url="true",
        hx_disinherit="*",
    )[
        hidden_inputs(filters, ("applied",)),
        h1[t("餐廳列表")],
        div(".toolbar")[
            input(
                "#search", type="search", name="search", value=filters.search, aria_label=t("搜尋餐廳"),
                placeholder=t("搜尋店名或區域，例如咖哩…"), autocomplete="off",
            ),
            button(".secondary.filter-toggle", type="button", aria_expanded="false", aria_controls="filterPanel")[
                t("篩選"), span("#filterCount.badge", hidden=not count)[str(count)]
            ],
        ],
        aside("#filterPanel.conditions")[
            div(".panel-head")[h2[t("條件")], a(".link", href=here, data_clear=True)[t("清除條件")]],
            filter_actions(),
            filter_fields(filters, groups, known),
            panel_pick(filters, matches),
        ],
        div(".browse-main")[
            div(".results-head")[
                strong("#resultCount", role="status")[t("找到 {n} 家", n=result.total)],
                select(name="sort", aria_label=t("排序方式"))[options(translated(catalog.SORTS), filters.sort)],
                select(name="page_size", aria_label=t("每頁筆數"))[options(translated(catalog.PAGE_SIZES), filters.page_size)],
            ],
            results(filters, result, relaxations, similar),
        ],
    ]


def results(filters, result, relaxations, similar):
    moment = hours.now()
    matched = [r for r in result.items if r.id not in similar]
    guesses = [r for r in result.items if r.id in similar]  # 一定排在最後

    def menu(restaurants):
        return div(".menu")[(article(".restaurant")[menu_row(r, hours_note(r, moment), r.status(moment))] for r in restaurants)]

    return div(
        "#results",
        # 在彈窗中評價或調整群組後，重新載入目前這一頁的結果
        hx_get=url_for("main.restaurants") + filters.query(),
        hx_trigger="catalog-changed from:body",
        hx_select="#results",
        hx_select_oob="#resultCount,#panelPick",
        hx_swap="outerHTML",
        hx_disinherit="*",
    )[
        matched and menu(matched),
        guesses and [h2(".similar")[t("你是不是要找")], menu(guesses)],
        pagination(filters, result)
        if result.total
        else div(".empty")[
            p[no_match(filters, relaxations)],
            relax_links(relaxations, "main.restaurants"),
        ],
    ]


@cached
def menu_row(r, note, status=None):
    """像菜單一樣：左邊店名、右邊價格。整列都可以點開詳情。"""
    rating = t("{rating}（{n} 則）", rating=r.rating_label, n=r.review_count) if r.avg_rating else None
    return fragment[
        div(".row-main")[
            h3[details_button(r, shop_name(r), ".row-link")],
            p[place(r), rating and span(".rating")[rating]],
            p(".hours")[open_status(status), status and t("・"), span[note]],
        ],
        price(r),
    ]


def open_status(text):
    return text and span(class_=["status", {"open": text == "營業中"}])[t(text)]


def details_button(r, text, selector=".secondary"):
    return button(selector, MODAL, type="button", hx_get=url_for("main.details", restaurant_id=r.id))[text]


def pagination(filters, result):
    here = url_for("main.restaurants")

    def step(selector, text, number):
        if not 1 <= number <= result.total_pages:
            return button(selector, type="button", disabled=True)[text]
        # 只換掉結果，不更動網址；篩選更新中不翻頁，避免舊條件的結果蓋掉新的
        return button(
            selector,
            type="button",
            hx_get=here + filters.query(page=number),
            hx_target="#results",
            hx_select="#results",
            hx_swap="outerHTML show:window:top",
            hx_sync="#filters:drop",
        )[text]

    return nav(".pagination", aria_label=t("分頁"))[
        step("#previousPage.secondary", t("上一頁"), result.number - 1),
        span(".muted")[t("第 {page} / {pages} 頁", page=result.number, pages=result.total_pages)],
        step("#nextPage.secondary", t("下一頁"), result.number + 1),
    ]


# ---- 轉盤（彈窗內容） ----


def spin_result(spin, filters, position=None, exact=False):
    # 再抽一次時維持相同範圍，並跳過剛抽到的店
    again = {"last": spin.winner.id} | ({"exact": "1"} if exact else {})
    actions = div(".actions")[
        details_button(spin.winner, t("看餐廳詳情"), ".primary"),
        button(
            ".secondary", MODAL, type="button",
            hx_post=url_for("main.pick") + filters.query(), hx_vals=json.dumps(again),
        )[t("再抽一次")],
    ]
    return spin_view(spin, match_note(spin.winner, filters, position), actions)


def spin_view(spin, note, actions):
    if not spin.slices:
        return div(".spin")[
            ticket(spin.winner), note,
            p(".muted")[
                t("除了上次抽到的，符合條件的只剩這家店。") if spin.skipped else t("符合條件的只有這家店，不用轉了。")
            ],
            actions,
        ]
    return div(".spin")[
        div(".stage")[
            div(".while-spinning")[
                h2[t("轉盤轉動中…")], button(".link", type="button", data_skip_spin=True)[t("直接看結果")]
            ],
            div(".after-spin")[ticket(spin.winner)],
        ],
        div(".wheel-frame", aria_hidden="true")[
            div(".wheel", style=f"--rotation:{spin.rotation}deg;background:{wheel_colors(spin.slices)}")[
                wheel_labels(spin.slices)
            ]
        ],
        len({round(s.angle, 3) for s in spin.slices}) > 1 and p(".muted")[t("格子越大，越容易抽中。")],
        div(".after-spin")[note, actions],
    ]


def match_note(r, filters, position):
    checks = catalog.preferences(r, filters)
    matched = [name for name, ok in checks.items() if ok]
    meters = places.distance(r.area, position)
    return fragment[
        checks and p(".match-note")[
            t("符合 {asked} 項條件中的 {n} 項：{names}", asked=len(checks), n=len(matched), names=listed(matched))
            if matched
            else t("放寬抽中，不符合你選的{names}", names=listed(checks))
        ],
        meters is not None and p(".match-note")[t("直線距離約 {distance}", distance=places.distance_label(meters))],
    ]


def wheel_labels(slices):
    """每格的店名；同名分店加上地點，字級縮放到放得進該格。"""
    names = Counter(s.restaurant.name for s in slices)
    for s in slices:
        r = s.restaurant
        text = shorten(f"{shop_name(r)} {shop_area(r)}", 10) if names[r.name] > 1 else shorten(shop_name(r), 8)
        # 店名從外緣往圓心排，越靠圓心越窄，所以字越多字級越小。單位是轉盤直徑的百分比
        angle = radians(min(s.angle, 60))
        size = min(43.5 * angle / (1.1 + angle * text_width(text)), 4.8)
        yield span(style=f"--angle:{s.middle - 90:.2f}deg;--size:{size:.2f}")[text]


def text_width(text):
    """以全形字為 1 估計寬度。"""
    return sum(0.6 if char.isascii() else 1 for char in text)


def shorten(text, width):
    if text_width(text) <= width:
        return text
    while text_width(text) > width - 1:
        text = text[:-1]
    return text + "…"


def wheel_colors(slices):
    """相鄰兩格不同色；格數為奇數時，最後一格用第三種顏色。"""
    colors = [("var(--slip)", "var(--tint)")[i % 2] for i in range(len(slices))]
    if len(slices) % 2:
        colors[-1] = "var(--line)"
    stops = (f"{color} {s.start:.2f}deg {s.start + s.angle:.2f}deg" for color, s in zip(colors, slices))
    return f"conic-gradient({','.join(stops)})"


def ticket(r):
    """抽選結果：蓋在點菜單上的紅框章。"""
    return div(".ticket")[
        div(".ticket-main")[span[t("今天吃")], h2[shop_name(r)], original_name(r)],
        div(".ticket-stub")[span[shop_area(r)], strong[price_label(r)]],
    ]


# ---- 餐廳詳情與評價（彈窗內容） ----


def details(r, user, groups, reviews_section, own_review):
    return fragment[
        div(".details-head")[shop_icon(r), div[h2[shop_name(r)], original_name(r), p[place(r)]], price(r)],
        div(".info")[
            p[shop_area(r), t("，"), a(href=places.map_url(r.area), target="_blank", rel="noopener")[t("在 Google 地圖查看")]],
            (p[icon == "🕒" and open_status(r.status()), text] for icon, text in shop_info(r)),
            r.types and p[t("餐廳類型：{value}", value=listed(r.types))],
            r.waiting and p[t("等待時間：{value}", value=t(r.waiting))],
            r.lightness and p[t("清淡程度：{value}", value=t(r.lightness))],
        ],
        h3[t("加入我的群組")],
        group_choices(r, groups) if user else p(".muted")[t("登入後即可管理群組")],
        reviews_section,
        review_form(r, own_review) if user else login_link(t("用 Google 登入後評分"), ".secondary.full"),
    ]


def group_choices(r, groups):
    if not groups:
        return p[t("尚無群組")]
    return [group_checkbox(g, r, group_name(g) + (t("（排除）") if g.is_exclude else "")) for g in groups]


def group_checkbox(group, r, text):
    return label(".group-option")[
        input(
            type="checkbox",
            checked=r.id in group.items,
            hx_post=url_for("main.toggle_group_item", group_id=group.id, restaurant_id=r.id),
            **SILENT,
        ),
        text,
    ]


def reviews_section(restaurant_id, result, sort):
    here = url_for("main.reviews", restaurant_id=restaurant_id)

    def step(text, number):
        enabled = 1 <= number <= result.total_pages
        return button(
            ".secondary", type="button", disabled=not enabled, hx_get=f"{here}?sort={sort}&page={number}"
        )[text]

    return section("#reviews", hx_target="#reviews", hx_swap="outerHTML")[
        div(".reviews-head")[
            h3[t("評價（{n}）", n=result.total)],
            select(name="sort", aria_label=t("評價排序"), hx_get=here)[options(translated(members.REVIEW_SORTS), sort)],
        ],
        [review(v, sort, result.number) for v in result.items]
        or p(".muted")[t("還沒有評價。吃過的話，留下第一則吧。")],
        result.total_pages > 1
        and div(".pagination")[
            step(t("上一頁"), result.number - 1),
            span(".muted")[t("第 {page} / {pages} 頁", page=result.number, pages=result.total_pages)],
            step(t("下一頁"), result.number + 1),
        ],
    ]


def review(v, sort, page_number):
    like_url = url_for("main.like", review_id=v["id"], sort=sort, page=page_number)
    return div(".review")[
        div(".review-head")[
            div[b(translate="no")[v["username"]], span(".stars", role="img", aria_label=t("{n} 顆星", n=v['rating']))["★" * v["rating"] + "☆" * (5 - v["rating"])]],
            button(
                class_=["secondary", "like", {"liked": v["liked"]}],
                type="button",
                aria_pressed="true" if v["liked"] else "false",
                aria_label=t("按讚，目前 {n} 個讚", n=v['likes']),
                hx_post=like_url,
            )[f"👍 {v['likes']}"],
        ],
        p[v["comment"]],
        span(".muted")[v["created_at"]],
    ]


def star_picker(rating):
    """五顆星，點第幾顆就是幾分。還沒評過時不預選，必須自己選。"""
    return fieldset(".star-picker")[
        legend(".field")[t("星等")],
        (
            label(".star")[
                input(
                    type="radio", name="rating", value=str(n), checked=n == rating, required=True,
                    autocomplete="off", aria_label=t("{n} 顆星", n=n),
                )
            ]
            for n in range(1, 6)
        ),
    ]


def review_form(r, own):
    # 更新時，內容有改變才能送出（app.js 控制按鈕，伺服器也會檢查）
    return form(MODAL | SUBMIT, hx_post=url_for("main.save_review", restaurant_id=r.id), data_needs_change=bool(own))[
        h3[t("我的評價") if own else t("留下評價")],
        star_picker(own["rating"] if own else None),
        label(".field", for_="comment")[t("評論（選填）")],
        textarea("#comment", name="comment", rows="3", maxlength="500", placeholder=t("例如：牛肉麵湯頭很濃，中午要排隊…"))[
            own["comment"] if own else ""
        ],
        form_error(),
        own and p(".muted")[t("改變評分或評論後才能更新。")],
        button(".primary.full", disabled=bool(own))[t("更新評價") if own else t("送出評價")],
    ]


# ---- 自訂群組 ----


def kind_label(group):
    return t("排除群組") if group.is_exclude else t("候選群組")


def group_card(g, groups, saved_filters):
    return div(".group")[
        div[h3[group_name(g)], p[t("{n} 家，{kind}", n=len(g.items), kind=kind_label(g))]],
        button(".secondary", MODAL, type="button", hx_get=url_for("main.manage_group", group_id=g.id), aria_label=t("編輯{name}", name=group_name(g)))[t("編輯")],
        button(
            ".link", MODAL, type="button", hx_get=url_for("main.rename_form", group_id=g.id),
            aria_label=t("改名：{name}", name=group_name(g)),
        )[t("改名")],
        button(
            ".link", type="button", hx_delete=url_for("main.delete_group", group_id=g.id),
            hx_confirm=delete_warning(g, groups, saved_filters), aria_label=t("刪除{name}", name=group_name(g)), **SILENT,
        )[t("刪除")],
    ]


def delete_warning(group, groups, saved_filters):
    """刪除前說明有幾組儲存條件會受影響，以及會變成什麼。"""
    used = sum(s.uses(group) for s in saved_filters)
    if not used:
        return t("要刪除「{name}」嗎？\n刪除後無法復原。", name=group_name(group))
    default = t("全部餐廳")
    if group.is_exclude:
        default = next((group_name(g) for g in groups if g.is_exclude and g != group), t("無"))
    return (
        t("要刪除「{name}」嗎？\n有 {n} 組儲存條件使用這個群組，刪除後它們的{kind}會變回預設（{default}）。\n刪除後無法復原。", name=group_name(group), n=used, kind=kind_label(group), default=default)
    )


def manage_group(group, restaurants):
    return fragment[
        h2[group_name(group)],
        p(".muted")[t("勾選想加入的餐廳，變更會立即儲存。")],
        (group_checkbox(group, r, t("{name}（{area}）", name=shop_name(r), area=shop_area(r))) for r in restaurants),
    ]


def group_form():
    return form(SILENT | SUBMIT, hx_post=url_for("main.create_group"))[
        h2[t("建立群組")],
        label(".field", for_="newName")[t("群組名稱")],
        input("#newName", type="text", name="name", maxlength="40", required=True, autocomplete="off", placeholder=t("例如：下課想吃…")),
        label(".field", for_="newKind")[t("群組用途")],
        select("#newKind", name="kind")[
            option(value="include")[t("候選：可以只從這裡抽")],
            option(value="exclude")[t("排除：抽選時跳過")],
        ],
        form_error(),
        button(".primary.full")[t("建立群組")],
    ]


def rename_form(group):
    return form(SILENT | SUBMIT, hx_post=url_for("main.rename_group", group_id=group.id))[
        h2[t("群組改名")],
        label(".field", for_="newName")[t("群組名稱")],
        input("#newName", type="text", name="name", value=group_name(group), maxlength="40", required=True, autocomplete="off"),
        form_error(),
        button(".primary.full")[t("儲存")],
    ]


# ---- 儲存的條件 ----


def filter_actions():
    """條件區的「套用條件」與「儲存條件」，附上目前表單的內容。"""
    return div(".filter-actions")[
        (
            button(".secondary", MODAL, type="button", hx_get=url_for(endpoint), hx_include="#filters")[text]
            for text, endpoint in ((t("套用條件"), "main.saved_filters"), (t("儲存條件"), "main.save_filter_form"))
        )
    ]


def describe(filters, groups):
    """用一行文字說明條件內容。"""
    names = {g.id: group_name(g) for g in groups}
    excluded = catalog.excluded_group(filters, groups)
    parts = [
        t("預算 ${budget}", budget=filters.budget),
        filters.open_now and t("營業中"),
        filters.waits_limited and t("等待{value}", value=up_to(catalog.WAITING)[filters.waiting]),
        filters.lightness_limited and t("清淡程度{value}", value=t(LIGHTNESS_NAMES[filters.lightness])),
        *(listed(values) for values in (filters.areas, filters.categories, filters.types)),
        t("候選：{name}", name=names.get(filters.group) or t("全部餐廳")),
        t("排除：{name}", name=group_name(excluded) if excluded else t("無")),
    ]
    return t("｜").join(filter(None, parts))


def saved_intro(heading):
    return fragment[
        h2[heading],
        p[t("登入後可以把常用的條件存起來，下次一鍵套用。")],
        login_link(t("用 Google 登入"), ".primary.full"),
    ]


def apply_menu(saved_filters, groups, current, endpoint):
    """只換條件，搜尋文字、排序與每頁筆數維持不變。"""
    view_state = {"search": current.search, "sort": current.sort, "page_size": current.page_size}
    return fragment[
        h2[t("套用條件")],
        div(".saved-list")[
            (
                a(href=url_for(endpoint) + s.filters.query(**view_state))[b[s.name], span[describe(s.filters, groups)]]
                for s in saved_filters
            )
        ]
        if saved_filters
        else p(".empty")[t("還沒有儲存的條件。設好條件後，按「儲存條件」就會出現在這裡。")],
        saved_filters and a(".link", href=url_for("main.account"))[t("編輯我的條件")],
    ]


def name_field(value=""):
    return fragment[
        label(".field", for_="savedName")[t("條件名稱")],
        input(
            "#savedName", type="text", name="name", value=value, maxlength="40", required=True,
            autocomplete="off", placeholder=t("例如：下課快速吃…"),
        ),
    ]


def save_filter_form(filters, groups, saved_filters):
    targets = {"": t("新增一組條件")} | {s.id: t("覆蓋「{name}」", name=s.name) for s in saved_filters}
    return form(SILENT | SUBMIT, hx_post=url_for("main.create_saved_filter"))[
        h2[t("儲存條件")],
        p(".muted")[describe(filters, groups)],
        (input(type="hidden", name=k, value=str(v)) for k, v in filters.pairs()),
        saved_filters and fragment[
            label(".field", for_="saveTarget")[t("儲存方式")],
            select("#saveTarget", name="target")[options(targets, "")],
        ],
        fieldset("#newFilter")[name_field()],  # 選擇覆蓋時由 app.js 隱藏
        form_error(),
        button(".primary.full")[t("儲存")],
    ]


def edit_filter_form(saved, groups, known):
    return form(SILENT | SUBMIT, hx_post=url_for("main.update_saved_filter", saved_id=saved.id))[
        h2[t("編輯條件")],
        name_field(saved.name),
        div(".conditions.edit-conditions")[filter_fields(saved.filters, groups, known, nearby=False)],
        form_error(),
        button(".primary.full")[t("儲存變更")],
    ]


def saved_card(s, groups):
    return div(".group")[
        div[h3[s.name], p[describe(s.filters, groups)]],
        a(".secondary", href=url_for("main.home") + s.filters.query(), aria_label=t("套用{name}", name=s.name))[t("套用")],
        button(
            ".link", MODAL, type="button", hx_get=url_for("main.edit_filter_form", saved_id=s.id),
            aria_label=t("編輯{name}", name=s.name),
        )[t("編輯")],
        button(
            ".link", type="button", hx_delete=url_for("main.delete_saved_filter", saved_id=s.id),
            hx_confirm=t("要刪除「{name}」嗎？\n刪除後無法復原。", name=s.name), aria_label=t("刪除{name}", name=s.name), **SILENT,
        )[t("刪除")],
    ]


# ---- 帳號頁 ----


def account_page(user, groups, saved_filters, friends, filters):
    return div(".wrap.account-page")[
        div(".page-head")[
            div[h1[t("帳號")], p[t("暱稱："), b(translate="no")[user["username"]]]],
            div(".actions")[
                button(".secondary", MODAL, type="button", hx_get=url_for("main.nickname_form"))[t("改暱稱")],
                button(".secondary", type="button", hx_post=url_for("main.logout"), **SILENT)[t("登出")],
            ],
        ],
        div(
            "#mine",
            # 群組與條件互相影響（改名、刪除），所以一起更新
            hx_get=url_for("main.account") + filters.query(),
            hx_trigger="catalog-changed from:body",
            hx_select="#mine",
            hx_select_oob="#nav",  # 更新好友邀請數
            hx_swap="outerHTML",
            hx_disinherit="*",
        )[
            section[
                div(".page-head")[h2[t("我的條件")]],
                div(".groups")[
                    [saved_card(s, groups) for s in saved_filters]
                    or p(".empty")[t("還沒有儲存的條件。到「抽一家」或「餐廳列表」設好條件，再按「儲存條件」。")]
                ],
            ],
            section[
                div(".page-head")[
                    h2[t("我的群組")],
                    button(".primary", MODAL, type="button", hx_get=url_for("main.group_form"))[t("建立群組")],
                ],
                div(".groups")[
                    [group_card(g, groups, saved_filters) for g in groups]
                    or p(".empty")[t("還沒有群組。建立一個，把常吃的餐廳收在一起。")]
                ],
            ],
            section[
                div(".page-head")[
                    h2[t("好友")],
                    button(".primary", MODAL, type="button", hx_get=url_for("main.friend_form"))[t("加好友")],
                ],
                div(".groups")[
                    # 等你回覆的邀請排在最前面
                    [friend_card(f) for f in sorted(friends, key=lambda f: not f.incoming)]
                    or p(".empty")[t("還沒有好友。加了好友，創建房間時可以直接邀請。")]
                ],
            ],
        ],
    ]


def friend_card(f):
    status = t("想加你為好友") if f.incoming else None if f.accepted else t("等待對方接受")
    action, question = (
        (t("拒絕"), None) if f.incoming else (t("刪除"), t("要刪除好友「{name}」嗎？", name=f.username)) if f.accepted else (t("取消邀請"), None)
    )
    url = url_for("main.add_friend", friend_id=f.id)
    return div(".group")[
        div[h3(translate="no")[f.username], status and p[status]],
        f.incoming and button(".primary", type="button", hx_post=url, **SILENT)[t("接受")],
        button(
            ".link", type="button", hx_delete=url, hx_confirm=question, aria_label=t("{action}：{name}", action=action, name=f.username), **SILENT
        )[action],
    ]


def friend_form(code):
    """加好友的彈窗：自己的好友代碼，以及輸入對方代碼的欄位。"""
    shown = f"{code[:3]}-{code[3:]}"
    return div(".friend-codes")[
        h2[t("加好友")],
        h3[t("你的好友代碼")],
        div(".code-row")[
            strong(".code", translate="no")[shown],
            button(".secondary", type="button", data_copy=shown)[t("複製")],
            button(
                ".secondary", MODAL, type="button", hx_post=url_for("main.renew_friend_code"),
                hx_confirm=t("要換一組新代碼嗎？\n舊的代碼會立即失效，現有的好友不受影響。"),
            )[t("換新代碼")],
        ],
        form(SILENT | SUBMIT, hx_post=url_for("main.add_friend_by_code"))[
            label(for_="friendCode")[t("對方的好友代碼")],
            div(".code-row")[
                input(
                    "#friendCode.code", type="text", name="code", required=True, placeholder="XXX-XXX",
                    pattern="[A-Za-z]{3}-?[A-Za-z]{3}", title=t("好友代碼是 6 個英文字母"),
                    autocomplete="off", autocapitalize="characters", spellcheck="false",
                ),
                button(".primary")[t("送出邀請")],
            ],
            form_error(),
        ],
    ]


def nickname_form(user):
    return form(SILENT | SUBMIT, hx_post=url_for("main.rename_user"))[
        h2[t("改暱稱")],
        p(".muted")[t("暱稱會公開顯示，已經留下的評價也會一起更新。")],
        label(".field", for_="newNickname")[t("暱稱（2–20 字）")],
        input(
            "#newNickname", type="text", name="username", value=user["username"], autocomplete="off",
            spellcheck="false", minlength="2", maxlength="20", required=True,
        ),
        form_error(),
        button(".primary.full")[t("儲存")],
    ]


def account_intro():
    return div(".wrap.account-page")[
        div(".page-head")[h1[t("帳號")]],
        div(".empty")[
            p[t("登入後可以儲存常用的條件，把常吃的餐廳收進候選群組，不想抽到的放進排除群組。")],
            login_link(t("用 Google 登入"), ".primary"),
        ],
    ]


# ---- 第一次登入 ----


def nickname_page():
    return div(".wrap.narrow")[
        h1[t("取個暱稱")],
        p[t("Google 登入成功。暱稱會公開顯示在你的評價旁，"), t("不想讓人認出來的話，請不要用本名。")],
        form(SILENT | SUBMIT, hx_post=url_for("main.save_nickname"))[
            label(".field", for_="username")[t("暱稱（2–20 字）")],
            input(
                "#username", type="text", name="username", autocomplete="off", spellcheck="false",
                minlength="2", maxlength="20", required=True, autofocus=True,
            ),
            form_error(),
            button(".primary.full")[t("完成")],
        ],
        p(".muted")[t("我們只會取得 Google 帳號的識別碼，不會取得你的姓名、信箱或密碼。")],
    ]


# ---- 隱私權政策 ----

PRIVACY = (
    ("我們會儲存的資料", (
        "Google 帳號識別碼：Google 提供的一串代號，只用來確認是同一個人登入。",
        "你取的暱稱，以及你留下的評分、評論、評價時間和按讚。",
        "你每次送出或更新評價的時間，用來計算人氣排名和防止洗評論。",
        "你建立的群組和群組裡的餐廳，以及你儲存的篩選條件。",
        "你的好友代碼、好友名單與好友邀請。",
        "你參加的房間、在房間裡選的條件，以及抽選結果。房間最長 90 分鐘，過期後會在有人創建新房間時刪除。",
        "每家餐廳被抽中的總次數，不會記錄是誰抽的。",
    )),
    ("我們不會取得的資料", ("你在 Google 上的姓名、信箱、頭像和密碼。",)),
    ("公開的內容", ("暱稱、評分、評論、評價時間和讚數，任何人都看得到。群組、儲存的條件和好友名單只有你自己看得到。",
        "在房間裡，其他成員會看到你的暱稱、每個選項的人數、預算最低的人是誰、你是否已確定條件，以及抽選結果；看不到你其他的選擇和群組內容。",)),
    ("位置", ("只有在你勾選「離我越近，越容易抽中」並同意後才會取得，用來計算當次抽選的距離，不會儲存。",)),
    ("Cookie", ("只使用維持登入、顯示提示和記住語言所需的 Cookie，沒有廣告或追蹤用途。",)),
    ("資料的使用與存放", (
        "資料只用來提供本網站的功能，不會出售，也不會用於廣告。",
        "網站和資料庫由 Cloudflare 代管，登入由 Google 處理；它們提供服務時可能會處理 IP 位址等連線資料。",
    )),
)


def privacy_page():
    return div(".wrap.narrow.policy")[
        h1[t("隱私權政策")],
        p(".muted")[t("最後更新：2026 年 12 月 25 日")],
        p[t("清華吃是清大學生的課程專案。不登入也能瀏覽餐廳和抽選；登入後，我們會依以下方式處理你的資料。")],
        ([h2[t(heading)], ul[(li[t(item)] for item in items)]] for heading, items in PRIVACY),
        h2[t("查詢、更正或刪除資料")],
        p[
            t("請寫信到 "), a(href=f"mailto:{CONTACT_EMAIL}")[CONTACT_EMAIL],
            t("，並附上你的暱稱。確認身分後，我們會協助查詢、更正，或刪除帳號與相關資料。"),
            t("資料會保留到你要求刪除，或網站停止服務為止。"),
        ],
        p[t("你也可以在 "), a(href="https://myaccount.google.com/connections", rel="noopener")[t("Google 帳號的連結設定")], t(" 取消本網站的登入授權。")],
        p[t("政策若有修改，會更新在這個頁面。")],
    ]
