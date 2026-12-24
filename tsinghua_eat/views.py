"""畫面元件：以 htpy 用 Python 產生 HTML，文字會自動跳脫。"""
from urllib.parse import quote

from flask import url_for
from htpy import (
    a, article, aside, b, body, br, button, dialog, div, em, footer, form, fragment, h1, h2, h3, head,
    header, html, input, label, link, main, meta, nav, option, output, p, script, section, select, small,
    span, strong, textarea, title,
)

from . import catalog, members, wheel

MODAL = {"hx-target": "#modalBody", "hx-swap": "innerHTML"}
SILENT = {"hx-swap": "none"}  # 只觸發事件或提示，不替換內容


# ---- 共用 ----


def page(tab, filters, user, content, message=None):
    return html(lang="zh-Hant")[
        head[
            meta(charset="utf-8"),
            meta(name="viewport", content="width=device-width,initial-scale=1"),
            meta(name="theme-color", content="#163d31"),
            title["清華吃 T.H.E."],
            link(rel="stylesheet", href=url_for("static", filename="style.css")),
            script(src=url_for("static", filename="vendor/htmx.min.js"), defer=True),
            script(src=url_for("static", filename="app.js"), defer=True),
        ],
        body[
            header[
                div(".wrap.nav")[
                    a(".brand", href=url_for("main.home") + filters.query())[
                        span(".logo")["食"],
                        div[
                            strong["清華吃 ", small["T.H.E."]],
                            div(".subtitle")["Tsing Hua Eat · 今天吃什麼？"],
                        ],
                    ],
                    nav_links(tab, filters),
                    account(user),
                ]
            ],
            main(".wrap")[content],
            footer["清華吃 Tsing Hua Eat · Student project prototype · Made for exploration"],
            dialog("#modal")[
                form(method="dialog")[button(".close", aria_label="關閉")["✕"]],
                div("#modalBody"),
            ],
            div("#toast", role="status", data_message=message),
        ],
    ]


def nav_links(tab, filters):
    tabs = (("home", "首頁（篩選器）"), ("restaurants", "餐廳列表"), ("groups", "自訂群組"))
    return nav("#nav.nav-links")[
        (
            a(
                class_=["nav-btn", {"active": name == tab}],
                href=url_for(f"main.{name}") + filters.query(),
                aria_current="page" if name == tab else None,
            )[text]
            for name, text in tabs
        )
    ]


def account(user):
    if user:
        return div("#account")[
            span(".muted")[f"嗨，{user['username']} "],
            button(".authbtn", hx_post=url_for("main.logout"), **SILENT)["登出"],
        ]
    return div("#account")[login_button("登入", ".authbtn"), login_button("註冊", ".authbtn", "register")]


def login_button(text, selector, mode="login"):
    return button(selector, MODAL, type="button", hx_get=url_for("main.auth_form", mode=mode))[text]


def section_head(eyebrow, heading, action):
    return div(".section-head")[div[span(".eyebrow")[eyebrow], h2[heading]], action]


def options(choices, selected):
    return (option(value=str(value), selected=value == selected)[text] for value, text in choices.items())


def hidden_inputs(pairs):
    return (input(type="hidden", name=name, value=str(value)) for name, value in pairs)


def restaurant_tags(r):
    return div(".tags")[(span(".tag")[t] for t in (r.area_group, r.category, r.price_label, r.rating_label))]


# ---- 首頁 ----


def home_page(filters, groups):
    return fragment[
        section(".hero")[
            div[
                span(".eyebrow")["NTHU FOOD DISCOVERY"],
                h1["今天，吃點", br, em["喜歡的。"]],
                p["預算、口味、心情都交給你決定。", br, "剩下的，讓清華吃幫你選。"],
                a(".primary", href=url_for("main.restaurants") + filters.query())["瀏覽餐廳列表 →"],
            ],
            div(".hero-art", aria_hidden="true")[span["🍜"], span["🍱"], span["🥗"]],
        ],
        section(".filter-section")[aside(".panel.filters")[filter_form(filters, groups)]],
    ]


def filter_form(filters, groups):
    includes = {None: "全部餐廳"} | {g.id: g.name for g in groups if not g.is_exclude}
    return form(
        action=url_for("main.restaurants"),
        # 條件一變更就同步到網址與導覽列，切換頁面時不會遺失
        hx_get=url_for("main.home"),
        hx_trigger="change",
        hx_target="#nav",
        hx_select="#nav",
        hx_swap="outerHTML",
        hx_replace_url="true",
        hx_disinherit="*",
    )[
        hidden_inputs(filters.pairs(skip=("budget", "area", "category", "group", "exclude", "page"))),
        h3["篩選條件 ", a(".link", href=url_for("main.home"))["重設"]],
        label(for_="budget")["最高預算 ", strong["NT$ ", output("#budgetLabel")[str(filters.budget)]]],
        input(
            "#budget", type="range", name="budget", value=str(filters.budget), data_output="budgetLabel",
            min=str(catalog.BUDGET_MIN), max=str(catalog.BUDGET_MAX), step=str(catalog.BUDGET_STEP),
        ),
        div(".range-label")[span[f"NT$ {catalog.BUDGET_MIN}"], span[f"NT$ {catalog.BUDGET_MAX}"]],
        check_group("餐廳區域", "area", catalog.AREAS, filters.areas),
        check_group("餐點種類", "category", catalog.CATEGORIES, filters.categories),
        label(for_="groupFilter")["自訂群組"],
        select("#groupFilter", name="group")[
            (option(value=str(k or ""), selected=k == filters.group)[text] for k, text in includes.items())
        ],
        label(".check")[
            input(type="checkbox", name="exclude", value="1", checked=filters.exclude), " 排除「不吃清單」"
        ],
        button(".primary.full", MODAL, type="button", hx_post=url_for("main.pick"), hx_include="closest form")[
            "🎲 幫我隨機選一家"
        ],
        button(".outline.full", type="submit")["📋 查看符合條件的餐廳"],
        button(".outline.full", MODAL, type="button", hx_get=url_for("main.leaderboard"), hx_params="none")[
            "🏆 查看前 5 名熱門排行榜"
        ],
        div(".hint")["登入後可以儲存個人群組、留下評價。"],
    ]


def check_group(text, name, values, selected):
    return div(role="group", aria_label=text)[
        div(".group-label")[text, " ", small(".muted")["（不勾代表不限）"]],
        div(".check-group")[
            (
                label[input(type="checkbox", name=name, value=v, checked=v in selected), f" {v}"]
                for v in values
            )
        ],
    ]


# ---- 餐廳列表 ----


def restaurants_page(filters, result):
    here = url_for("main.restaurants")
    return section("#explore")[
        section_head(
            "EXPLORE", "餐廳列表", a(".outline.small", href=url_for("main.home") + filters.query())["⚙️ 調整篩選條件"]
        ),
        form(
            action=here,
            hx_get=here,
            hx_trigger="input changed delay:250ms from:#search, change, submit",
            hx_target="#results",
            hx_select="#results",
            hx_select_oob="#resultCount,#nav",
            hx_swap="outerHTML",
            hx_replace_url="true",
        )[
            hidden_inputs(filters.pairs(skip=("search", "sort", "page_size", "page"))),
            input(
                "#search", type="search", name="search", value=filters.search, aria_label="搜尋餐廳",
                placeholder="🔍 搜尋店名、區域或關鍵字（如：麥、咖哩、麵）",
            ),
            div(".results-head")[
                strong("#resultCount", role="status")[f"找到 {result.total} 家餐廳"],
                div(".results-options")[
                    select(name="page_size", aria_label="每頁筆數")[options(catalog.PAGE_SIZES, filters.page_size)],
                    select(name="sort", aria_label="排序方式")[options(catalog.SORTS, filters.sort)],
                ],
            ],
        ],
        results(filters, result),
    ]


def results(filters, result):
    return div(
        "#results",
        # 在彈窗中評價或調整群組後，重新載入目前這一頁的結果
        hx_get=url_for("main.restaurants") + filters.query(),
        hx_trigger="catalog-changed from:body",
        hx_select="#results",
        hx_select_oob="#resultCount",
        hx_swap="outerHTML",
        hx_disinherit="*",
    )[
        div(".cards")[(restaurant_card(r) for r in result.items)],
        pagination(filters, result)
        if result.total
        else div(".empty")["沒有符合條件的餐廳，試著調整關鍵字或回到首頁調整條件吧！"],
    ]


def restaurant_card(r):
    return article(".restaurant")[
        div(".food-icon", aria_hidden="true")[r.icon],
        div(".restaurant-content")[
            h3[r.name],
            restaurant_tags(r),
            p[r.description],
            div(".restaurant-bottom")[b[f"{r.review_count} 則評價"], details_button(r, "查看詳情 →")],
        ],
    ]


def details_button(r, text, selector=".outline.small"):
    return button(selector, MODAL, type="button", hx_get=url_for("main.details", restaurant_id=r.id))[text]


def pagination(filters, result):
    here = url_for("main.restaurants")

    def step(text, number):
        if not 1 <= number <= result.total_pages:
            return button(".outline.small", disabled=True)[text]
        return a(".outline.small", href=here + filters.query(page=number))[text]

    return nav(".pagination", aria_label="分頁")[
        step("← 上一頁", result.number - 1),
        span(".muted")[f"第 {result.number} / {result.total_pages} 頁"],
        step("下一頁 →", result.number + 1),
    ]


# ---- 轉盤與排行榜（彈窗內容） ----


def spin_result(spin, filters):
    winner = spin.winner
    summary = p(".muted")[f"{winner.category} · {winner.price_label}"]
    if not spin.items:
        return div(".spin")[
            span(".eyebrow")["ONLY ONE MATCH"],
            h2["今天就是它：", em[f"{winner.icon} {winner.name}"]],
            p(".muted")["目前篩選條件下只有這 1 家餐廳符合，不用轉盤直接吃！"],
            summary,
            details_button(winner, "查看餐廳評價", ".primary"),
        ]
    return div(".spin")[
        button(".outline.small.skip", type="button", data_skip_spin=True)["⏭️ Skip"],
        div(".spin-title")[
            div(".while-spinning")[span(".eyebrow")["WHEEL OF FORTUNE"], h2["命運的轉盤..."]],
            div(".after-spin")[span(".eyebrow")["🎉 TODAY'S PICK 🎉"], h2["今天吃：", em[winner.name]]],
        ],
        div(".wheel-frame", aria_hidden="true")[
            div(".wheel", style=f"--rotation:{spin.rotation}deg")[
                (
                    span(style=f"--angle:{(i + 0.5) * wheel.SLICE_ANGLE - 90}deg")[
                        r.name if len(r.name) <= 6 else r.name[:6] + "..."
                    ]
                    for i, r in enumerate(spin.items)
                )
            ]
        ],
        div(".after-spin")[
            summary,
            div(".actions")[
                details_button(winner, "查看餐廳評價", ".primary"),
                button(".outline", MODAL, type="button", hx_post=url_for("main.pick") + filters.query())["再抽一次"],
            ],
        ],
    ]


def leaderboard(restaurants):
    return fragment[
        span(".eyebrow")["TOP 5 LEADERBOARD"],
        h2["🏆 清華吃熱門排行榜"],
        p(".muted")["根據使用者評分與隨機抽選熱度計算"],
        div(".ranking")[
            (
                div(".rank")[
                    b[f"#{i}"],
                    div[h3[f"{r.icon} {r.name}"], span(".muted")[f"{r.rating_label} · 歷史熱度：{r.picks}"]],
                    details_button(r, "查看"),
                ]
                for i, r in enumerate(restaurants, 1)
            )
        ],
    ]


# ---- 餐廳詳情與評價（彈窗內容） ----


def details(r, user, groups, reviews_section, own_review):
    map_url = "https://www.google.com/maps/search/?api=1&query=" + quote(f"{r.name} 國立清華大學")
    return fragment[
        span(".eyebrow")["RESTAURANT DETAILS"],
        h2[f"{r.icon} {r.name}"],
        p[f"{r.description} · {r.area}"],
        a(".outline.small.map-link", href=map_url, target="_blank", rel="noopener")["📍 在 Google Maps 查看位置"],
        restaurant_tags(r),
        h3["加入我的群組"],
        group_choices(r, groups) if user else p(".muted")["登入後即可管理群組"],
        reviews_section,
        review_form(r, own_review) if user else login_button("登入後留下評價", ".outline.full"),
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
            ".outline.small", type="button", disabled=not enabled, hx_get=f"{here}?sort={sort}&page={number}"
        )[text]

    return section("#reviews", hx_target="#reviews", hx_swap="outerHTML")[
        div(".reviews-head")[
            h3[f"使用者評價 ({result.total})"],
            select(name="sort", aria_label="評價排序", hx_get=here)[options(members.REVIEW_SORTS, sort)],
        ],
        [review(v, sort, result.number) for v in result.items]
        or p(".muted")["還沒有人留下評價，來當第一位吧！"],
        result.total_pages > 1
        and div(".pagination")[
            step("← 上一頁", result.number - 1),
            span(".muted")[f"第 {result.number} / {result.total_pages} 頁"],
            step("下一頁 →", result.number + 1),
        ],
    ]


def review(v, sort, page_number):
    like_url = url_for("main.like", review_id=v["id"], sort=sort, page=page_number)
    return div(".review")[
        div(".review-head")[
            b[f"{v['username']} · {'★' * v['rating']}{'☆' * (5 - v['rating'])}"],
            button(
                class_=["outline", "small", "like", {"liked": v["liked"]}],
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
    return form(MODAL, hx_post=url_for("main.save_review", restaurant_id=r.id))[
        h3["更新我的評價" if own else "留下評價"],
        label(".field", for_="rating")["星等 ", output("#ratingLabel")[rating], " / 5"],
        input("#rating", type="range", name="rating", min="1", max="5", value=rating, data_output="ratingLabel"),
        label(".field", for_="comment")["評論（選填）"],
        textarea("#comment", name="comment", rows="3", maxlength="500", placeholder="分享你的用餐經驗")[
            own["comment"] if own else ""
        ],
        button(".primary.full")["更新評價" if own else "送出評價"],
    ]


# ---- 自訂群組 ----


def groups_page(user, groups):
    new_button = (
        button(".outline", MODAL, type="button", hx_get=url_for("main.group_form"))["＋ 建立群組"]
        if user
        else login_button("＋ 建立群組", ".outline")
    )
    return section(".groups-section")[
        section_head("PERSONALIZE", "我的餐廳群組", new_button),
        div(
            "#groups.group-list",
            hx_get=url_for("main.groups"),
            hx_trigger="catalog-changed from:body",
            hx_select="#groups",
            hx_swap="outerHTML",
            hx_disinherit="*",
        )[[group_card(g) for g in groups] or p["還沒有群組"] if user else groups_intro()],
    ]


def groups_intro():
    return div(".group-card")[
        h3["建立你的專屬清單"],
        p["登入後可建立我的最愛、不吃清單，並與篩選器整合。"],
        login_button("登入開始使用", ".outline"),
    ]


def group_card(g):
    icon, kind = ("🚫", "排除清單") if g.is_exclude else ("💚", "收藏清單")
    return div(".group-card")[
        h3[f"{icon} {g.name}"],
        p[f"{len(g.items)} 家餐廳 · {kind}"],
        button(".outline.small", MODAL, type="button", hx_get=url_for("main.manage_group", group_id=g.id))["管理餐廳"],
        " ",
        button(
            ".link", type="button", hx_delete=url_for("main.delete_group", group_id=g.id),
            hx_confirm="確定刪除此群組？", **SILENT,
        )["刪除"],
    ]


def manage_group(group, restaurants):
    return fragment[
        h2[group.name],
        p(".muted")["勾選想加入的餐廳，變更會立即儲存。"],
        (group_checkbox(group, r, f"{r.name}（{r.area}）") for r in restaurants),
    ]


def group_form():
    return form(hx_post=url_for("main.create_group"), **SILENT)[
        h2["建立自訂群組"],
        label(".field", for_="newName")["群組名稱"],
        input("#newName", type="text", name="name", maxlength="40", required=True, placeholder="例如：下課想吃"),
        label(".field", for_="newKind")["群組用途"],
        select("#newKind", name="kind")[
            option(value="include")["收藏清單（可用於篩選）"],
            option(value="exclude")["排除清單（不參與抽選）"],
        ],
        button(".primary.full")["建立"],
    ]


# ---- 登入與註冊 ----


def auth_form(mode):
    is_login = mode == "login"
    return form(hx_post=url_for("main.auth", mode=mode), **SILENT)[
        h2["歡迎回來" if is_login else "加入清華吃"],
        p(".muted")["此為原型帳號，請勿使用平常的重要密碼。"],
        label(".field", for_="username")["帳號"],
        input("#username", type="text", name="username", autocomplete="username", maxlength="32", required=True),
        label(".field", for_="password")["密碼"],
        input(
            "#password", type="password", name="password", required=True,
            autocomplete="current-password" if is_login else "new-password",
        ),
        button(".primary.full")["登入" if is_login else "註冊"],
        p(".muted")[
            "還沒有帳號？ " if is_login else "已經有帳號？ ",
            login_button("立即註冊", ".link", "register") if is_login else login_button("前往登入", ".link"),
        ],
    ]
