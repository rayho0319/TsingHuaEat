# 清華吃 Tsing Hua Eat

線上版：<https://tsinghua-eat.the-eat.workers.dev>

幫清大學生決定今天吃什麼：依預算、區域、種類篩選校內餐廳，或用轉盤隨機選一家，也能創建房間和朋友一起選。這是課程專案原型。完整功能說明請見 [SPEC.md](SPEC.md)。

## 執行

需要 Python 3.10 以上。

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

開啟 http://127.0.0.1:5000 。第一次啟動會自動建立 `the.db` 並載入餐廳資料。macOS/Linux 請改用 `python3 -m venv .venv` 與 `source .venv/bin/activate`。

## Google 登入

會員功能使用 Google 帳號登入，沒有設定憑證時，其他功能仍可正常使用。

1. 在 [Google Cloud Console](https://console.cloud.google.com/auth/clients) 建立「網頁應用程式」類型的 OAuth 用戶端。
2. 已授權的重新導向 URI 填入：
   - `https://tsinghua-eat.the-eat.workers.dev/auth/google/callback`（線上版）
   - `http://127.0.0.1:5000/auth/google/callback`（本機）
3. 本機執行前設定環境變數：

```powershell
$env:GOOGLE_CLIENT_ID = "用戶端 ID"
$env:GOOGLE_CLIENT_SECRET = "用戶端密鑰"
python app.py
```

用戶端密鑰不可放進版本庫。

## 更新餐廳或價格

編輯 `data/restaurants.csv` 後重新啟動即可，不需要執行其他腳本。

新增或改名餐廳時，在 `tsinghua_eat/translations.py` 的 `SHOPS` 補上英文店名；沒有補的店，英文版會顯示中文店名。賣的菜色可以填在 `tags` 欄位，以「、」分隔，讓使用者用菜名搜尋；同義詞（例如「小七」）加在 `tsinghua_eat/search.py` 的 `SYNONYMS`。搜尋用的注音會自動產生。

營業時間可以從[總務處公告](https://ddfm.site.nthu.edu.tw/p/404-1494-256455.php?Lang=zh-tw)自動更新，只會改 `open_hours` 與 `description`：

```powershell
python scripts/update_hours.py
```

GitHub Actions 每週一早上也會執行一次，有變動時自動開 PR，內容列出更新了哪些店與需要人工確認的公告。使用前要到 GitHub 專案的 Settings → Actions → General，勾選「Allow GitHub Actions to create and approve pull requests」。合併後再把營業時間更新到線上，在 `cloudflare` 資料夾執行：

```powershell
uv run python ../scripts/update_hours.py --sql build/hours.sql
uv run pywrangler d1 execute tsinghua-eat --remote --file=build/hours.sql
```

- 以「店名＋區域」辨識餐廳，更新時會保留評價、群組與抽選次數。
- 不知道價格時，`price_min` 與 `price_max` 留空。
- 改店名或區域會被視為新餐廳；從 CSV 刪除某列，不會刪除資料庫中的餐廳。
- 用 Excel 編輯時，請存成「CSV UTF-8」。

## 專案結構

| 路徑 | 內容 |
|---|---|
| `app.py` | 啟動入口 |
| `tsinghua_eat/routes.py` | 路由 |
| `tsinghua_eat/views.py` | 畫面元件，以 [htpy](https://htpy.dev) 用 Python 產生 HTML |
| `tsinghua_eat/catalog.py` | 餐廳資料、篩選、排序 |
| `tsinghua_eat/ranking.py` | 人氣餐廳的計分 |
| `tsinghua_eat/i18n.py` | 中英文切換 |
| `tsinghua_eat/translations.py` | 英文版的文字與店名 |
| `tsinghua_eat/wheel.py` | 轉盤抽選 |
| `tsinghua_eat/weights.py` | 抽選權重公式 |
| `tsinghua_eat/search.py`、`readings.py` | 搜尋與注音對照表 |
| `tsinghua_eat/places.py` | 建築的 Google 地圖地點與距離計算 |
| `tsinghua_eat/hours.py` | 營業時間與營業中判斷 |
| `tsinghua_eat/members.py` | 帳號、評價、群組 |
| `tsinghua_eat/saved.py` | 儲存的篩選條件 |
| `tsinghua_eat/friends.py` | 好友 |
| `tsinghua_eat/rooms.py`、`room_views.py`、`room_routes.py` | 一起選的房間：疊加條件與同步、畫面、路由 |
| `tsinghua_eat/guide.py` | 使用教學頁 |
| `tsinghua_eat/google.py` | Google 登入 |
| `tsinghua_eat/db.py` | 資料庫連線與資料表 |
| `tsinghua_eat/d1.py` | Cloudflare D1 資料庫連線 |
| `cloudflare/` | Cloudflare Workers 的入口與設定 |
| `static/` | 樣式、少量 JavaScript、HTMX |
| `data/restaurants.csv` | 餐廳資料 |

## 部署到 Cloudflare Workers

同一套 Flask 程式也能在 Cloudflare Workers 執行，資料庫改用 D1。需要 [uv](https://docs.astral.sh/uv/) 與 [Node.js](https://nodejs.org)，以下指令都在 `cloudflare` 資料夾執行。

先在本機試跑，不需要帳號：

```powershell
cd cloudflare
Set-Content .dev.vars 'SECRET_KEY="local-only"'
uv run python ../scripts/build_worker.py
uv run pywrangler d1 execute tsinghua-eat --local --file=build/d1.sql
uv run pywrangler dev
```

第一次部署：

1. 登入：`uv run pywrangler login`
2. 建立資料庫：`uv run pywrangler d1 create tsinghua-eat`，把顯示的 ID 填入 `wrangler.toml` 的 `database_id`
3. 匯入餐廳：`uv run python ../scripts/build_worker.py`，再執行 `uv run pywrangler d1 execute tsinghua-eat --remote --file=build/d1.sql`
4. 設定密鑰：`uv run pywrangler secret put SECRET_KEY`，貼上 `python -c "import secrets; print(secrets.token_hex(32))"` 產生的字串
5. 設定 Google 登入：在 `wrangler.toml` 的 `[vars]` 填入 `GOOGLE_CLIENT_ID`，再執行 `uv run pywrangler secret put GOOGLE_CLIENT_SECRET`
6. 部署：`uv run pywrangler deploy`

之後修改程式只需重做第 6 步；新增資料表或修改 `data/restaurants.csv` 時，先重做第 3 步，會保留評價與抽選次數。

## 開發

```powershell
pip install -r requirements-dev.txt
python -m pytest
python scripts/python_share.py
```

最後一個指令檢查 Python 占比，低於 50% 會失敗。測試、資料檔與第三方程式不列入計算。GitHub Actions 會在每個 PR 自動執行測試與這項檢查。測試會分別以 SQLite 與模擬的 D1 執行。
