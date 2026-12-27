"""使用教學頁。示意圖直接用網站的畫面元件產生，畫面改版或切換語言時會一起更新。"""
from flask import url_for
from htpy import a, b, button, details, div, figure, fragment, h1, h2, h3, input, li, nav, ol, p, section, span, strong, summary

from . import catalog, room_views, rooms, saved, views
from .i18n import t
from .members import Group

# 示意圖用的餐廳與群組，內容固定，不讀資料庫
SHOP = catalog.Restaurant(0, "蘇記牛肉麵", "麵食", "小吃部", "", 0, 85, 160, 4.5, 12)
GROUPS = (Group(1, "我的最愛", "include", frozenset(range(5))), Group(2, "不吃清單", "exclude", frozenset(range(2))))


@views.cached
def page():
    return div(".wrap.guide")[
        h1[t("使用教學")],
        p[t("不知道要吃什麼時，設好條件，讓轉盤幫你選一家清大校內的餐廳。")],
        quick_start(),
        nav(".guide-toc", aria_label=t("目錄"))[
            (a(".secondary", href=f"#{key}")[text] for key, text in (
                ("guide-draw", t("抽一家")), ("guide-find", t("找餐廳")), ("guide-account", t("登入後")),
                ("guide-friends", t("和朋友一起選")), ("guide-faq", t("常見問題")),
            ))
        ],
        draw(), find(), account(), friends(), questions(),
        div(".guide-end")[a(".pick", href=url_for("main.home"))[t("開始抽")]],
    ]


def quick_start():
    return section(".quick-start")[
        h2[t("30 秒上手")],
        ol[
            li[b[t("設條件")], span[t("在首頁選預算和想吃的種類，不選也可以。")]],
            li[b[t("按「抽一家」")], span[t("轉盤會從符合的餐廳裡抽。")]],
            li[b[t("看結果")], span[t("不滿意就再抽一次。")]],
        ],
    ]


def part(key, heading, note, *steps):
    return section(".guide-part", id=f"guide-{key}")[
        div(".guide-head")[h2[heading], note and span[note]], ol(".steps")[steps]
    ]


def step(heading, text, *demo):
    """一個步驟：左邊說明，右邊示意圖。示意圖不能操作，朗讀軟體也會略過。"""
    return li(".step")[
        div(".step-text")[h3[heading], p[text]],
        demo and figure(".demo", inert=True, aria_hidden="true")[span(".demo-tag")[t("示意圖")], demo],
    ]


def draw():
    return part(
        "draw", t("抽一家"), t("不用登入"),
        step(
            t("設定條件"),
            t("超過預算的店不會出現。等待時間選最久能等多久，清淡程度拖兩端選範圍。沒有設定的條件就是不限。"),
            div(".conditions")[
                views.budget_slider(150),
                views.slider(t("等待時間"), "waiting", tuple(map(t, catalog.WAITING)), views.up_to(catalog.WAITING), 1),
                views.lightness_range((0, 2)),
                views.chips(t("區域"), "area", catalog.AREAS, ("水木",)),
            ],
        ),
        step(
            t("看懂兩個數字"),
            t("「完全符合」是每項條件都符合的店。「放寬候選」只要符合其中一項，但符合越多越容易抽中。想要條件全中，就按「只抽完全符合的」。"),
            views.match_counts(catalog.Matches(6, 33, [])),
            div(".demo-buttons")[
                button(".pick", type="button")[t("從 {n} 家抽一家", n=33)],
                button(".quiet", type="button")[t("只抽完全符合的 {n} 家", n=6)],
            ],
        ),
        step(
            t("看抽選結果"),
            t("轉盤停下後會顯示抽中的店，可以看詳情，或用同樣的條件再抽一次。再抽時會跳過剛抽到的店。"),
            views.ticket(SHOP),
            div(".actions")[
                button(".primary", type="button")[t("看餐廳詳情")], button(".secondary", type="button")[t("再抽一次")]
            ],
        ),
        step(
            t("想走近一點"),
            t("勾選後，瀏覽器會詢問你的位置，離你越近的店越容易抽中。位置只用來算這次的距離，不會儲存。"),
            div(".conditions")[
                div(".switch")[input(type="checkbox", checked=True), t("離我越近，越容易抽中")]
            ],
        ),
    )


def find():
    return part(
        "find", t("找餐廳"), t("不用登入"),
        step(
            t("搜尋"),
            t("在「餐廳列表」輸入店名、區域或菜色。只打幾個字、打成同音字，或打錯一個字，通常也找得到。"),
            input(type="search", value=t("蘇牛")),
            div(".menu")[div(".restaurant")[views.menu_row(SHOP, t("至 {time}", time="20:00"), "營業中")]],
        ),
        step(
            t("篩選和排序"),
            t("手機按「篩選」打開條件，電腦的條件在左邊。這裡只會列出每項條件都符合的店，也可以依評分或價格排序。"),
            div(".toolbar")[
                button(".secondary.filter-toggle", type="button")[t("篩選"), span(".badge")["2"]],
                span(".demo-select")[t("評分最高")],
            ],
        ),
        step(
            t("看餐廳詳情"),
            t("點任何一家店，就能看到營業時間、電話、評價，並在 Google 地圖開啟位置。"),
        ),
    )


def account():
    lunch = saved.SavedFilter(1, t("平日午餐"), catalog.Filters(budget=120, categories=("麵食", "飯類"), exclude=2))
    return part(
        "account", t("登入後"), t("需要 Google 帳號"),
        step(
            t("登入並取暱稱"),
            t("用 Google 登入，第一次會請你取暱稱。暱稱會公開顯示，不想被認出來就不要用本名。我們不會取得你的姓名和信箱。"),
            span(".primary")[t("用 Google 登入")],
        ),
        step(
            t("留下評價"),
            t("打開餐廳詳情，點星星評分，評論可以不寫。每家店只有一則評價，之後可以修改。"),
            views.star_picker(4),
        ),
        step(
            t("整理群組"),
            t("候選群組放常吃的店，可以只從裡面抽。排除群組放不想吃的店，抽選和列表都會跳過。"),
            div(".groups")[(
                div(".group")[
                    div[h3[views.group_name(g)], p[t("{n} 家，{kind}", n=len(g.items), kind=views.kind_label(g))]],
                    button(".secondary", type="button")[t("編輯")],
                ]
                for g in GROUPS
            )],
        ),
        step(
            t("儲存條件"),
            t("設好條件後按「儲存條件」，取個名字，下次按「套用條件」就能直接用。"),
            div(".groups")[div(".group")[
                div[h3[lunch.name], p[views.describe(lunch.filters, GROUPS)]],
                button(".secondary", type="button")[t("套用")],
            ]],
        ),
    )


def friends():
    room = rooms.Room(1, "demo", 1, t("小明"), "", 1, 0, None, 0, 0)
    people = [
        rooms.Member(i, name, catalog.Filters(), None, frozenset(), ready)
        for i, name, ready in ((1, t("小明"), True), (2, t("阿華"), True), (3, t("小美"), False))
    ]
    return part(
        "friends", t("和朋友一起選"), t("每個人都要登入"),
        step(
            t("加好友"),
            t("在帳號頁按「加好友」，把你的代碼傳給朋友，或輸入朋友的代碼。對方接受後就成為好友。不加好友也能一起選。"),
            div(".friend-codes")[
                h3[t("你的好友代碼")],
                div(".code-row")[strong(".code")["BCD-FGH"], button(".secondary", type="button")[t("複製")]],
            ],
        ),
        step(
            t("創建房間，邀請大家"),
            t("在「一起選」創建房間，把連結傳到群組、讓朋友掃 QR Code，或直接邀請好友。"),
            div(".demo-buttons")[
                (button(".secondary", type="button")[text] for text in (t("複製連結"), "QR Code", t("邀請好友")))
            ],
        ),
        step(
            t("各自選條件，按「確定條件」"),
            t("預算取大家最低的，每個人的排除群組都會跳過，其他條件合併計算。確定後名字會加上紅框，要修改就取消確定。"),
            # 以第三個人的角度顯示，才不會出現房主的操作按鈕
            room_views.member_list(room, 3, people, {1, 2}),
        ),
        step(
            t("房主抽選"),
            t("只有房主可以抽，所有人會看到同一個結果。還有人沒確定時，會先詢問房主要不要等。"),
            room_views.confirm_draw(room, people[2:], False),
        ),
    )


def questions():
    items = (
        (t("為什麼會抽到不符合條件的店？"),
         t("一般抽選會包含放寬候選，讓選擇多一點。只設一項條件時，不符合的店也可能抽中，只是機會較低。想要條件全中，請按「只抽完全符合的」。")),
        (t("從 LINE 打開，為什麼不能登入？"),
         t("Google 不允許在聊天 App 內建的瀏覽器登入。請改用 Safari 或 Chrome 開啟網址。")),
        (t("房間會保留多久？"), t("90 分鐘。時間到了，或房主關閉房間，連結就會失效。")),
        (t("營業時間正確嗎？"), t("營業時間依學校公告整理，臨時異動可能來不及更新，出發前可以先打電話確認。")),
    )
    return section(".guide-part", id="guide-faq")[
        div(".guide-head")[h2[t("常見問題")]],
        fragment[(details[summary[question], p[answer]] for question, answer in items)],
    ]
