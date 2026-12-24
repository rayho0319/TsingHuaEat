# 清華吃 Tsing Hua Eat

幫清大學生決定今天吃什麼：依預算、區域、種類篩選校內餐廳，或用轉盤隨機選一家。這是課程專案原型，尚未正式部署。完整功能說明請見 [SPEC.md](SPEC.md)。

## 執行

需要 Python 3.10 以上。

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

開啟 http://127.0.0.1:5000 。第一次啟動會自動建立 `the.db` 並載入餐廳資料。macOS/Linux 請改用 `python3 -m venv .venv` 與 `source .venv/bin/activate`。

## 更新餐廳或價格

編輯 `data/restaurants.csv` 後重新啟動即可，不需要執行其他腳本。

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
| `tsinghua_eat/catalog.py` | 餐廳資料、篩選、排序、排行榜 |
| `tsinghua_eat/wheel.py` | 轉盤抽選 |
| `tsinghua_eat/weights.py` | 抽選權重公式 |
| `tsinghua_eat/places.py` | 建築座標（© OpenStreetMap 貢獻者）與距離計算 |
| `tsinghua_eat/hours.py` | 營業時間與營業中判斷 |
| `tsinghua_eat/members.py` | 帳號、評價、群組 |
| `tsinghua_eat/db.py` | SQLite 連線與資料表 |
| `static/` | 樣式、少量 JavaScript、HTMX |
| `data/restaurants.csv` | 餐廳資料 |

## 開發

```powershell
pip install -r requirements-dev.txt
python -m pytest
python scripts/python_share.py
```

最後一個指令檢查 Python 占比，低於 50% 會失敗。測試、資料檔與第三方程式不列入計算。GitHub Actions 會在每個 PR 自動執行測試與這項檢查。
