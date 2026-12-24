"""畫面元件：以 htpy 用 Python 產生 HTML，文字會自動跳脫。"""
from collections import Counter
from functools import lru_cache, wraps
from math import radians
from urllib.parse import quote

from flask import url_for
from htpy import (
    a, article, aside, b, body, button, dialog, div, fieldset, footer, form, fragment, h1, h2, h3, head,
    header, html, input, label, legend, li, link, main, meta, nav, ol, option, output, p, path, script,
    section, select, small, span, strong, svg, textarea, title, ul,
)
from markupsafe import Markup

from . import catalog, members, places, ranking

CONTACT_EMAIL = "hushcoder0319@gmail.com"  # 公開的聯絡信箱

MODAL = {"hx-target": "#modalBody", "hx-swap": "innerHTML"}
SILENT = {"hx-swap": "none"}  # 只觸發事件或提示，不替換內容
EXACT = {"hx-vals": '{"exact": "1"}'}  # 只抽完全符合條件的店
SUBMIT = {"hx-disabled-elt": "find button"}  # 送出期間停用按鈕，避免重複送出

# 主選單圖示（24×24 線條）
ICONS = {
    "home": "M4 4h16v16H4zM8.5 8.5h.01M15.5 8.5h.01M12 12h.01M8.5 15.5h.01M15.5 15.5h.01",
    "restaurants": "M4 6h10M4 12h10M4 18h10M18 6h2M18 12h2M18 18h2",
    "rooms": "M8.5 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6M3 19c.6-3.5 2.7-5 5.5-5s4.9 1.5 5.5 5M16 11a2.5 2.5 0 1 0 0-5M16.5 14c2.3.2 3.9 1.7 4.5 4.5",
    "account": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8M4 20.5c.8-4 4-5.5 8-5.5s7.2 1.5 8 5.5",
}


def cached(component):
    """保留產生過的 HTML。只用在結果完全由參數決定的元件，減少每次請求的運算時間。"""

    @lru_cache(maxsize=512)
    @wraps(component)
    def render(*args):
        return Markup(str(component(*args)))

    return render


# ---- 共用 ----


@cached
def page_head():
    return head[
        meta(charset="utf-8"),
        meta(name="viewport", content="width=device-width,initial-scale=1,viewport-fit=cover"),
        meta(name="theme-color", content="#fdeff0"),
        title["清華吃：欸，等一下要吃什麼？"],
        link(rel="stylesheet", href=url_for("static", filename="style.css")),
        script(src=url_for("static", filename="vendor/htmx.min.js"), defer=True),
        script(src=url_for("static", filename="app.js"), defer=True),
    ]


def page(tab, filters, user, content, message=None):
    return html(lang="zh-Hant")[
        page_head(),
        body(class_=f"page-{tab}")[
            a(".skip-link", href="#main")["跳到主要內容"],
            header[
                div(".wrap.bar")[
                    a(".brand", href=url_for("main.home") + filters.query(), translate="no")["清華吃"],
                    nav_links(tab, filters, user),
                    account(user, filters),
                ]
            ],
            main("#main")[content],
            footer["清華吃 Tsing Hua Eat，清大學生課程專案 ", a(".link", href=url_for("main.privacy"))["隱私權政策"]],
            dialog("#modal", aria_label="詳細內容")[
                form(method="dialog")[button(".close", aria_label="關閉")["✕"]],
                div("#modalBody"),
            ],
            div("#toast", role="status", data_message=message),
        ],
    ]


def nav_links(tab, filters, user):
    """寬螢幕顯示在頂欄，手機固定在畫面底部。"""
    tabs = (("home", "抽一家"), ("restaurants", "餐廳列表"), ("rooms", "一起選"), ("account", "帳號"))
    waiting = {"rooms": user["room_invites"], "account": user["friend_requests"]} if user else {}
    return nav("#nav.main-nav", aria_label="主選單")[
        (
            a(
                href=url_for(f"main.{name}") + filters.query(),
                aria_current="page" if name == tab else None,
            )[svg(viewBox="0 0 24 24", aria_hidden="true")[path(d=ICONS[name])],
                text,
                waiting.get(name, 0) > 0 and span(".badge", aria_label=f"{waiting[name]} 個新邀請")[str(waiting[name])],
            ]
            for name, text in tabs
        )
    ]


def account(user, filters):
    if user:
        return div("#account")[
            a(".username", href=url_for("main.account") + filters.query(), translate="no")[user["username"]]
        ]
    return div("#account")[login_link("用 Google 登入", ".quiet")]


def login_link(text, selector):
    return a(selector, href=url_for("main.google_login"))[text]


def options(choices, selected):
    return (option(value=str(value), selected=value == selected)[text] for value, text in choices.items())


def form_error():
    return p(".form-error", role="alert", data_error=True, hidden=True)


def hidden_inputs(filters, names):
    return (input(type="hidden", name=k, value=str(v)) for k, v in filters.pairs() if k in names)


def price(r):
    return span(class_=["price", {"unknown": not r.has_price}])[r.price_label]


def place(r):
    return f"{r.area_group}，{r.category}"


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
                    h1["欸，", span["等一下要吃什麼？"]],
                    p["設好條件，", span["讓轉盤替你決定。"]],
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
                    div(".panel-head")[h2["條件"], a(".link", href=url_for("main.home"), data_clear=True)["清除條件"]],
                    filter_actions(),
                    filter_fields(filters, groups, known),
                ],
            ]
        ],
        div(".wrap")[leaderboard(top)],
    ]


def no_match(filters, relaxations):
    problem = "現在沒有符合條件又在營業的餐廳" if filters.open_now else "沒有餐廳符合這些條件"
    if relaxations:
        return f"{problem}，放寬其中一項就找得到："
    return f"{problem}。只放寬一項還是找不到，請少選幾項條件。"


def match_counts(matches):
    return p(".match-counts")[
        span["完全符合 ", b[str(matches.exact)], " 家"], span["放寬候選 ", b[str(matches.drawable)], " 家"]
    ]


def relax_links(options, endpoint):
    """一鍵放寬：每個連結只改一項條件，並標出放寬後有幾家。"""
    return options and div(".relax")[
        (a(".secondary", href=url_for(endpoint) + f.query())[f"{text}（{count} 家）"] for text, f, count in options)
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
                p[b["沒有店完全符合所有條件。"]],
                matches.relaxations and p["放寬其中一項就找得到："],
                relax_links(matches.relaxations, "main.home"),
            ],
            pick_button(f"從放寬的 {drawable} 家抽一家"),
            p(".pick-hint")["放寬候選只符合部分條件，", span["符合越多越容易抽中。"]],
        ]
    return div("#pickActions")[
        match_counts(matches),
        pick_button(f"從 {drawable} 家抽一家"),
        div(".exact-actions")[
            exact < drawable and pick_button(f"只抽完全符合的 {exact} 家", ".quiet", **EXACT),
            button(".quiet", type="submit", form="filters")[f"看這 {exact} 家"],
        ],
        exact != drawable
        and p(".pick-hint")["放寬候選至少符合一項條件，", span["符合越多越容易抽中。"]],
    ]


def panel_pick(filters, matches):
    """餐廳列表的抽選按鈕，說明會從哪些店抽。"""
    exact, drawable = matches.exact, matches.drawable
    if not drawable:
        note, action = "沒有店可以抽，請先放寬條件。", None
    elif not exact:
        note = f"沒有店完全符合，會放寬到只符合部分條件的 {drawable} 家。"
        action = f"放寬條件，從 {drawable} 家抽一家"
    else:
        note = exact != drawable and "也會抽到只符合部分條件的店，符合越多越容易抽中。"
        action = f"從 {drawable} 家抽一家"
    return div("#panelPick")[
        div(".panel-note")[
            match_counts(matches), note and p[note], filters.search and p["搜尋文字不影響抽選。"]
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
    return (levels[0], *(f"{levels[0]}到{level}" for level in levels[1:-1]), "不限")


def filter_fields(filters, groups, known, nearby=True):
    """首頁、餐廳列表與編輯條件共用的篩選欄位。"""
    return fragment[
        div(".fields-main")[
            label(".switch.open-now")[
                input(type="checkbox", name="open", value="1", checked=filters.open_now), "只看現在營業中的店"
            ],
            # 沒有 name，所以不會進入網址；勾選後才由 app.js 詢問定位權限
            nearby and label(".switch.nearby")[
                input("#nearby", type="checkbox", autocomplete="off"), "離我越近，越容易抽中"
            ],
            div(".field-row")[
                label(for_="budget")["預算上限"], strong["$", output("#budgetLabel")[str(filters.budget)]]
            ],
            input(
                "#budget", type="range", name="budget", value=str(filters.budget), data_output="budgetLabel",
                min=str(catalog.BUDGET_MIN), max=str(catalog.BUDGET_MAX), step=str(catalog.BUDGET_STEP),
            ),
            div(".range-label")[span[f"${catalog.BUDGET_MIN}"], span[f"${catalog.BUDGET_MAX}"]],
            "waiting" in known and slider("等待時間", "waiting", catalog.WAITING, up_to(catalog.WAITING), filters.waiting),
            "lightness" in known
            and slider(
                "清淡程度", "lightness", catalog.LIGHTNESS_CHOICES, catalog.LIGHTNESS_CHOICES, filters.lightness
            ),
        ],
        div(".fields-chips")[
            chips("區域", "area", catalog.AREAS, filters.areas),
            chips("種類", "category", catalog.CATEGORIES, filters.categories),
            "type" in known and chips("餐廳類型", "type", catalog.TYPES, filters.types),
        ],
        group_fields(filters, groups),
    ]


def group_fields(filters, groups, everything="全部餐廳"):
    includes = {"": everything} | {g.id: g.name for g in groups if not g.is_exclude}
    excludes = {g.id: g.name for g in groups if g.is_exclude}
    # 還沒有排除群組時不送出 0，之後登入或建立群組才會自動套用
    none = 0 if excludes else ""
    excluded = catalog.excluded_group(filters, groups)
    return div(".fields-group")[
        div[
            label(".field", for_="groupFilter")["候選群組"],
            select("#groupFilter", name="group")[options(includes, filters.group)],
        ],
        div[
            label(".field", for_="excludeFilter")["排除群組"],
            select("#excludeFilter", name="exclude")[
                options({none: "無"} | excludes, excluded.id if excluded else none)
            ],
        ],
    ]


@cached
def chips(text, name, values, selected):
    return fieldset(class_=f"chips of-{len(values)}")[
        legend[text, " ", small["可複選"]],
        (
            label(".chip")[input(type="checkbox", name=name, value=v, checked=v in selected), v]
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
        h2["人氣餐廳"],
        p(".muted")[f"依評分和近 {ranking.RECENT_DAYS} 天的評論數排名"],
        ol(".menu")[(li(".restaurant")[menu_row(x.restaurant, ranking_note(x))] for x in ranked)]
        if ranked
        else p(".empty")["還沒有排名。替吃過的餐廳評分，就會出現在這裡。"],
    ]


def ranking_note(x):
    return f"{x.score:.0f} 分，近 {ranking.RECENT_DAYS} 天 {x.recent} 則評論"


# ---- 餐廳列表 ----


def restaurants_page(filters, result, groups, known, matches, relaxations):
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
        h1["餐廳列表"],
        div(".toolbar")[
            input(
                "#search", type="search", name="search", value=filters.search, aria_label="搜尋餐廳",
                placeholder="搜尋店名或區域，例如咖哩…", autocomplete="off",
            ),
            button(".secondary.filter-toggle", type="button", aria_expanded="false", aria_controls="filterPanel")[
                "篩選", span("#filterCount.badge", hidden=not count)[str(count)]
            ],
        ],
        aside("#filterPanel.conditions")[
            div(".panel-head")[h2["條件"], a(".link", href=here, data_clear=True)["清除條件"]],
            filter_actions(),
            filter_fields(filters, groups, known),
            panel_pick(filters, matches),
        ],
        div(".browse-main")[
            div(".results-head")[
                strong("#resultCount", role="status")[f"找到 {result.total} 家"],
                select(name="sort", aria_label="排序方式")[options(catalog.SORTS, filters.sort)],
                select(name="page_size", aria_label="每頁筆數")[options(catalog.PAGE_SIZES, filters.page_size)],
            ],
            results(filters, result, relaxations),
        ],
    ]


def results(filters, result, relaxations):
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
        div(".menu")[(article(".restaurant")[menu_row(r, r.hours, r.status())] for r in result.items)],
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
    rating = f"{r.rating_label}（{r.review_count} 則）" if r.avg_rating else None
    return fragment[
        div(".row-main")[
            h3[details_button(r, r.name, ".row-link")],
            p[place(r), rating and span(".rating")[rating]],
            p(".hours")[open_status(status), note],
        ],
        price(r),
    ]


def open_status(text):
    return text and span(class_=["status", {"open": text == "營業中"}])[text]


def details_button(r, text, selector=".secondary"):
    return button(selector, MODAL, type="button", hx_get=url_for("main.details", restaurant_id=r.id))[text]


def pagination(filters, result):
    here = url_for("main.restaurants")

    def step(text, number):
        if not 1 <= number <= result.total_pages:
            return button(".secondary", type="button", disabled=True)[text]
        return a(".secondary", href=here + filters.query(page=number))[text]

    return nav(".pagination", aria_label="分頁")[
        step("上一頁", result.number - 1),
        span(".muted")[f"第 {result.number} / {result.total_pages} 頁"],
        step("下一頁", result.number + 1),
    ]


# ---- 轉盤（彈窗內容） ----


def spin_result(spin, filters, position=None, exact=False):
    actions = div(".actions")[
        details_button(spin.winner, "看餐廳詳情", ".primary"),
        button(
            ".secondary", MODAL | (EXACT if exact else {}), type="button",
            hx_post=url_for("main.pick") + filters.query(),
        )["再抽一次"],
    ]
    return spin_view(spin, match_note(spin.winner, filters, position), actions)


def spin_view(spin, note, actions):
    if not spin.slices:
        return div(".spin")[
            ticket(spin.winner), note, p(".muted")["符合條件的只有這家店，不用轉了。"], actions,
        ]
    return div(".spin")[
        div(".stage")[
            div(".while-spinning")[
                h2["轉盤轉動中…"], button(".link", type="button", data_skip_spin=True)["直接看結果"]
            ],
            div(".after-spin")[ticket(spin.winner)],
        ],
        div(".wheel-frame", aria_hidden="true")[
            div(".wheel", style=f"--rotation:{spin.rotation}deg;background:{wheel_colors(spin.slices)}")[
                wheel_labels(spin.slices)
            ]
        ],
        len({round(s.angle, 3) for s in spin.slices}) > 1 and p(".muted")["格子越大，越容易抽中。"],
        div(".after-spin")[note, actions],
    ]


def match_note(r, filters, position):
    checks = catalog.preferences(r, filters)
    matched = [name for name, ok in checks.items() if ok]
    meters = places.distance(r.area, position)
    return fragment[
        checks and p(".match-note")[f"符合 {len(checks)} 項條件中的 {len(matched)} 項：{'、'.join(matched)}"],
        meters is not None and p(".match-note")[f"直線距離約 {places.distance_label(meters)}"],
    ]


def wheel_labels(slices):
    """每格的店名；同名分店加上地點，字級縮放到放得進該格。"""
    names = Counter(s.restaurant.name for s in slices)
    for s in slices:
        r = s.restaurant
        text = shorten(f"{r.name} {r.area}", 10) if names[r.name] > 1 else shorten(r.name, 8)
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
        div(".ticket-main")[span["今天吃"], h2[r.name]],
        div(".ticket-stub")[span[r.area], strong[r.price_label]],
    ]


# ---- 餐廳詳情與評價（彈窗內容） ----


def details(r, user, groups, reviews_section, own_review):
    map_url = "https://www.google.com/maps/search/?api=1&query=" + quote(f"{r.name} 國立清華大學")
    return fragment[
        div(".details-head")[shop_icon(r), div[h2[r.name], p[place(r)]], price(r)],
        div(".info")[
            p[r.area, "，", a(href=map_url, target="_blank", rel="noopener")["在 Google 地圖查看"]],
            (p[icon == "🕒" and open_status(r.status()), text] for icon, text in r.info),
            r.types and p[f"餐廳類型：{'、'.join(r.types)}"],
            r.waiting and p[f"等待時間：{r.waiting}"],
            r.lightness and p[f"清淡程度：{r.lightness}"],
        ],
        h3["加入我的群組"],
        group_choices(r, groups) if user else p(".muted")["登入後即可管理群組"],
        reviews_section,
        review_form(r, own_review) if user else login_link("用 Google 登入後評分", ".secondary.full"),
    ]


def group_choices(r, groups):
    if not groups:
        return p["尚無群組"]
    return [group_checkbox(g, r, g.name + ("（排除）" if g.is_exclude else "")) for g in groups]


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
            h3[f"評價（{result.total}）"],
            select(name="sort", aria_label="評價排序", hx_get=here)[options(members.REVIEW_SORTS, sort)],
        ],
        [review(v, sort, result.number) for v in result.items]
        or p(".muted")["還沒有評價。吃過的話，留下第一則吧。"],
        result.total_pages > 1
        and div(".pagination")[
            step("上一頁", result.number - 1),
            span(".muted")[f"第 {result.number} / {result.total_pages} 頁"],
            step("下一頁", result.number + 1),
        ],
    ]


def review(v, sort, page_number):
    like_url = url_for("main.like", review_id=v["id"], sort=sort, page=page_number)
    return div(".review")[
        div(".review-head")[
            div[b(translate="no")[v["username"]], span(".stars", role="img", aria_label=f"{v['rating']} 顆星")["★" * v["rating"] + "☆" * (5 - v["rating"])]],
            button(
                class_=["secondary", "like", {"liked": v["liked"]}],
                type="button",
                aria_pressed="true" if v["liked"] else "false",
                aria_label=f"按讚，目前 {v['likes']} 個讚",
                hx_post=like_url,
            )[f"👍 {v['likes']}"],
        ],
        p[v["comment"]],
        span(".muted")[v["created_at"]],
    ]


def review_form(r, own):
    rating = str(own["rating"] if own else 5)
    # 更新時，內容有改變才能送出（app.js 控制按鈕，伺服器也會檢查）
    return form(MODAL | SUBMIT, hx_post=url_for("main.save_review", restaurant_id=r.id), data_needs_change=bool(own))[
        h3["我的評價" if own else "留下評價"],
        label(".field", for_="rating")["星等 ", output("#ratingLabel")[rating], " / 5"],
        input("#rating", type="range", name="rating", min="1", max="5", value=rating, data_output="ratingLabel"),
        label(".field", for_="comment")["評論（選填）"],
        textarea("#comment", name="comment", rows="3", maxlength="500", placeholder="例如：牛肉麵湯頭很濃，中午要排隊…")[
            own["comment"] if own else ""
        ],
        form_error(),
        own and p(".muted")["改變評分或評論後才能更新。"],
        button(".primary.full", disabled=bool(own))["更新評價" if own else "送出評價"],
    ]


# ---- 自訂群組 ----


def kind_label(group):
    return "排除群組" if group.is_exclude else "候選群組"


def group_card(g, groups, saved_filters):
    return div(".group")[
        div[h3[g.name], p[f"{len(g.items)} 家，{kind_label(g)}"]],
        button(".secondary", MODAL, type="button", hx_get=url_for("main.manage_group", group_id=g.id))["選餐廳"],
        button(
            ".link", MODAL, type="button", hx_get=url_for("main.rename_form", group_id=g.id),
            aria_label=f"改名：{g.name}",
        )["改名"],
        button(
            ".link", type="button", hx_delete=url_for("main.delete_group", group_id=g.id),
            hx_confirm=delete_warning(g, groups, saved_filters), aria_label=f"刪除{g.name}", **SILENT,
        )["刪除"],
    ]


def delete_warning(group, groups, saved_filters):
    """刪除前說明有幾組儲存條件會受影響，以及會變成什麼。"""
    used = sum(s.uses(group) for s in saved_filters)
    if not used:
        return f"要刪除「{group.name}」嗎？刪除後無法復原。"
    default = "全部餐廳"
    if group.is_exclude:
        default = next((g.name for g in groups if g.is_exclude and g != group), "無")
    return (
        f"要刪除「{group.name}」嗎？\n\n有 {used} 組儲存條件使用這個群組，"
        f"刪除後它們的{kind_label(group)}會變回預設（{default}）。\n\n刪除後無法復原。"
    )


def manage_group(group, restaurants):
    return fragment[
        h2[group.name],
        p(".muted")["勾選想加入的餐廳，變更會立即儲存。"],
        (group_checkbox(group, r, f"{r.name}（{r.area}）") for r in restaurants),
    ]


def group_form():
    return form(SILENT | SUBMIT, hx_post=url_for("main.create_group"))[
        h2["建立群組"],
        label(".field", for_="newName")["群組名稱"],
        input("#newName", type="text", name="name", maxlength="40", required=True, autocomplete="off", placeholder="例如：下課想吃…"),
        label(".field", for_="newKind")["群組用途"],
        select("#newKind", name="kind")[
            option(value="include")["候選：可以只從這裡抽"],
            option(value="exclude")["排除：抽選時跳過"],
        ],
        form_error(),
        button(".primary.full")["建立群組"],
    ]


def rename_form(group):
    return form(SILENT | SUBMIT, hx_post=url_for("main.rename_group", group_id=group.id))[
        h2["群組改名"],
        label(".field", for_="newName")["群組名稱"],
        input("#newName", type="text", name="name", value=group.name, maxlength="40", required=True, autocomplete="off"),
        form_error(),
        button(".primary.full")["儲存"],
    ]


# ---- 儲存的條件 ----


def filter_actions():
    """條件區的「套用條件」與「儲存條件」，附上目前表單的內容。"""
    return div(".filter-actions")[
        (
            button(".secondary", MODAL, type="button", hx_get=url_for(endpoint), hx_include="#filters")[text]
            for text, endpoint in (("套用條件", "main.saved_filters"), ("儲存條件", "main.save_filter_form"))
        )
    ]


def describe(filters, groups):
    """用一行文字說明條件內容。"""
    names = {g.id: g.name for g in groups}
    excluded = catalog.excluded_group(filters, groups)
    parts = [
        f"預算 ${filters.budget}",
        filters.open_now and "營業中",
        filters.waits_limited and f"等待{up_to(catalog.WAITING)[filters.waiting]}",
        filters.lightness_limited and f"清淡程度{catalog.LIGHTNESS_CHOICES[filters.lightness]}",
        *("、".join(values) for values in (filters.areas, filters.categories, filters.types)),
        f"候選：{names.get(filters.group, '全部餐廳')}",
        f"排除：{excluded.name if excluded else '無'}",
    ]
    return "｜".join(filter(None, parts))


def saved_intro(heading):
    return fragment[
        h2[heading],
        p["登入後可以把常用的條件存起來，下次一鍵套用。"],
        login_link("用 Google 登入", ".primary.full"),
    ]


def apply_menu(saved_filters, groups, current, endpoint):
    """只換條件，搜尋文字、排序與每頁筆數維持不變。"""
    view_state = {"search": current.search, "sort": current.sort, "page_size": current.page_size}
    return fragment[
        h2["套用條件"],
        div(".saved-list")[
            (
                a(href=url_for(endpoint) + s.filters.query(**view_state))[b[s.name], span[describe(s.filters, groups)]]
                for s in saved_filters
            )
        ]
        if saved_filters
        else p(".empty")["還沒有儲存的條件。設好條件後，按「儲存條件」就會出現在這裡。"],
        saved_filters and a(".link", href=url_for("main.account"))["編輯我的條件"],
    ]


def name_field(value=""):
    return fragment[
        label(".field", for_="savedName")["條件名稱"],
        input(
            "#savedName", type="text", name="name", value=value, maxlength="40", required=True,
            autocomplete="off", placeholder="例如：下課快速吃…",
        ),
    ]


def save_filter_form(filters, groups):
    return form(SILENT | SUBMIT, hx_post=url_for("main.create_saved_filter"))[
        h2["儲存條件"],
        p(".muted")[describe(filters, groups)],
        (input(type="hidden", name=k, value=str(v)) for k, v in filters.pairs()),
        name_field(),
        form_error(),
        button(".primary.full")["儲存"],
    ]


def edit_filter_form(saved, groups, known):
    return form(SILENT | SUBMIT, hx_post=url_for("main.update_saved_filter", saved_id=saved.id))[
        h2["編輯條件"],
        name_field(saved.name),
        div(".conditions.edit-conditions")[filter_fields(saved.filters, groups, known, nearby=False)],
        form_error(),
        button(".primary.full")["儲存變更"],
    ]


def saved_card(s, groups):
    return div(".group")[
        div[h3[s.name], p[describe(s.filters, groups)]],
        a(".secondary", href=url_for("main.home") + s.filters.query(), aria_label=f"套用{s.name}")["套用"],
        button(
            ".link", MODAL, type="button", hx_get=url_for("main.edit_filter_form", saved_id=s.id),
            aria_label=f"編輯{s.name}",
        )["編輯"],
        button(
            ".link", type="button", hx_delete=url_for("main.delete_saved_filter", saved_id=s.id),
            hx_confirm=f"要刪除「{s.name}」嗎？刪除後無法復原。", aria_label=f"刪除{s.name}", **SILENT,
        )["刪除"],
    ]


# ---- 帳號頁 ----


def account_page(user, groups, saved_filters, friends, filters):
    return div(".wrap.account-page")[
        div(".page-head")[
            div[h1["帳號"], p["暱稱：", b(translate="no")[user["username"]]]],
            div(".actions")[
                button(".secondary", MODAL, type="button", hx_get=url_for("main.nickname_form"))["改暱稱"],
                button(".secondary", type="button", hx_post=url_for("main.logout"), **SILENT)["登出"],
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
                div(".page-head")[h2["我的條件"]],
                div(".groups")[
                    [saved_card(s, groups) for s in saved_filters]
                    or p(".empty")["還沒有儲存的條件。到「抽一家」或「餐廳列表」設好條件，再按「儲存條件」。"]
                ],
            ],
            section[
                div(".page-head")[
                    h2["我的群組"],
                    button(".primary", MODAL, type="button", hx_get=url_for("main.group_form"))["建立群組"],
                ],
                div(".groups")[
                    [group_card(g, groups, saved_filters) for g in groups]
                    or p(".empty")["還沒有群組。建立一個，把常吃的餐廳收在一起。"]
                ],
            ],
            section[
                div(".page-head")[
                    h2["好友"],
                    button(".primary", MODAL, type="button", hx_get=url_for("main.friend_form"))["加好友"],
                ],
                div(".groups")[
                    # 等你回覆的邀請排在最前面
                    [friend_card(f) for f in sorted(friends, key=lambda f: not f.incoming)]
                    or p(".empty")["還沒有好友。加了好友，創建房間時可以直接邀請。"]
                ],
            ],
        ],
    ]


def friend_card(f):
    status = "想加你為好友" if f.incoming else None if f.accepted else "等待對方接受"
    action, question = (
        ("拒絕", None) if f.incoming else ("刪除", f"要刪除好友「{f.username}」嗎？") if f.accepted else ("取消邀請", None)
    )
    url = url_for("main.add_friend", friend_id=f.id)
    return div(".group")[
        div[h3(translate="no")[f.username], status and p[status]],
        f.incoming and button(".primary", type="button", hx_post=url, **SILENT)["接受"],
        button(
            ".link", type="button", hx_delete=url, hx_confirm=question, aria_label=f"{action}：{f.username}", **SILENT
        )[action],
    ]


def friend_form():
    return form(SILENT | SUBMIT, hx_post=url_for("main.add_friend_by_name"))[
        h2["加好友"],
        p(".muted")["輸入對方的完整暱稱，對方接受後就會成為好友。"],
        label(".field", for_="friendName")["對方的暱稱"],
        input("#friendName", type="text", name="name", maxlength="20", required=True, autocomplete="off", spellcheck="false"),
        form_error(),
        button(".primary.full")["送出邀請"],
    ]


def nickname_form(user):
    return form(SILENT | SUBMIT, hx_post=url_for("main.rename_user"))[
        h2["改暱稱"],
        p(".muted")["暱稱會公開顯示，已經留下的評價也會一起更新。"],
        label(".field", for_="newNickname")["暱稱（2–20 字）"],
        input(
            "#newNickname", type="text", name="username", value=user["username"], autocomplete="off",
            spellcheck="false", minlength="2", maxlength="20", required=True,
        ),
        form_error(),
        button(".primary.full")["儲存"],
    ]


def account_intro():
    return div(".wrap.account-page")[
        div(".page-head")[h1["帳號"]],
        div(".empty")[
            p["登入後可以儲存常用的條件，把常吃的餐廳收進候選群組，不想抽到的放進排除群組。"],
            login_link("用 Google 登入", ".primary"),
        ],
    ]


# ---- 第一次登入 ----


def nickname_page():
    return div(".wrap.narrow")[
        h1["取個暱稱"],
        p["Google 登入成功。暱稱會公開顯示在你的評價旁，", "不想讓人認出來的話，請不要用本名。"],
        form(SILENT | SUBMIT, hx_post=url_for("main.save_nickname"))[
            label(".field", for_="username")["暱稱（2–20 字）"],
            input(
                "#username", type="text", name="username", autocomplete="off", spellcheck="false",
                minlength="2", maxlength="20", required=True, autofocus=True,
            ),
            form_error(),
            button(".primary.full")["完成"],
        ],
        p(".muted")["我們只會取得 Google 帳號的識別碼，不會取得你的姓名、信箱或密碼。"],
    ]


# ---- 隱私權政策 ----

PRIVACY = (
    ("我們會儲存的資料", (
        "Google 帳號識別碼：Google 提供的一串代號，只用來確認是同一個人登入。",
        "你取的暱稱，以及你留下的評分、評論、評價時間和按讚。",
        "你每次送出或更新評價的時間，用來計算人氣排名和防止洗評論。",
        "你建立的群組和群組裡的餐廳，以及你儲存的篩選條件。",
        "你的好友名單與好友邀請。",
        "你參加的房間、在房間裡選的條件，以及抽選結果。房間最長 3 小時，過期後會在有人創建新房間時刪除。",
        "每家餐廳被抽中的總次數，不會記錄是誰抽的。",
    )),
    ("我們不會取得的資料", ("你在 Google 上的姓名、信箱、頭像和密碼。",)),
    ("公開的內容", ("暱稱、評分、評論、評價時間和讚數，任何人都看得到。群組、儲存的條件和好友名單只有你自己看得到。",
        "在房間裡，其他成員會看到你的暱稱、每個選項的人數、預算最低的人是誰，以及抽選結果；看不到你其他的選擇和群組內容。",)),
    ("位置", ("只有在你勾選「離我越近，越容易抽中」並同意後才會取得，用來計算當次抽選的距離，不會儲存。",)),
    ("Cookie", ("只使用維持登入和顯示提示所需的 Cookie，沒有廣告或追蹤用途。",)),
    ("資料的使用與存放", (
        "資料只用來提供本網站的功能，不會出售，也不會用於廣告。",
        "網站和資料庫由 Cloudflare 代管，登入由 Google 處理；它們提供服務時可能會處理 IP 位址等連線資料。",
    )),
)


def privacy_page():
    return div(".wrap.narrow.policy")[
        h1["隱私權政策"],
        p(".muted")["最後更新：2026 年 12 月 25 日"],
        p["清華吃是清大學生的課程專案。不登入也能瀏覽餐廳和抽選；登入後，我們會依以下方式處理你的資料。"],
        ([h2[heading], ul[(li[item] for item in items)]] for heading, items in PRIVACY),
        h2["查詢、更正或刪除資料"],
        p[
            "請寫信到 ", a(href=f"mailto:{CONTACT_EMAIL}")[CONTACT_EMAIL],
            "，並附上你的暱稱。確認身分後，我們會協助查詢、更正，或刪除帳號與相關資料。",
            "資料會保留到你要求刪除，或網站停止服務為止。",
        ],
        p["你也可以在 ", a(href="https://myaccount.google.com/connections", rel="noopener")["Google 帳號的連結設定"], " 取消本網站的登入授權。"],
        p["政策若有修改，會更新在這個頁面。"],
    ]
