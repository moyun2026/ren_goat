# 山羊青旅訂房後台（backend）

Python（FastAPI）＋ SQLite。包含三個部分：

| 路徑 | 用途 |
|---|---|
| `/b/<權杖>` | 給客人的專屬訂房連結頁（後端產生的 HTML，不需 JavaScript） |
| `/api/admin/*` | 後台 JSON API（網頁後台與之後的 iOS APP 共用） |
| `/admin` | 網頁版後台（APP 完成前先用這個） |

## 本機啟動

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                                  # 視需要修改
.venv/bin/python -m app.cli create-staff amy "Amy"    # 建立後台帳號，會詢問密碼（至少 10 字元）
.venv/bin/python -m app.cli seed-demo                 # 選用：範例房型、範例匯款資訊、範例收款碼
.venv/bin/uvicorn app.main:create_app --factory --port 8000
```

開啟 <http://localhost:8000/admin> 登入。建立訂房後，明細頁會顯示專屬連結；確認訂金後，確認信會印在執行 uvicorn 的終端機（`GOAT_MAIL_BACKEND=console`）。

測試：

```bash
.venv/bin/python -m pytest
```

## 訂單狀態

```
待付款 pending ──客人同意須知並回報──▶ 已回報待對帳 reported ──店家確認──▶ 已確認 confirmed（寄確認信）
   │  ▲                                   │
   │  └────────店家退回（查無款項）────────┘
   ├─ 連結過期 ─▶ 逾期 expired ─┐
   ├─ 管理員關閉／被別人先訂走 ─▶ 已關閉付款 closed ─┤─ 店家重新開啟 ─▶ 待付款
   └─ 任何狀態 ─ 店家取消 ─▶ 已取消 cancelled
```

- **先付先贏**：待付款不佔房。客人送出付款回報的當下，若同房型、日期重疊的「已回報＋已確認」訂單已達該房型的「間數」，這筆改為已關閉；否則這筆成立，其他重疊且放不下的待付款訂單自動關閉。退房日與另一筆的入住日同一天不算重疊。
- **管理員關閉付款**：訂房平台先訂走時，在後台對該筆按「關閉付款」，客人頁面會顯示已被其他旅客下訂並提醒不要匯款。
- 已回報的訂單不會逾期；店家退回後，連結期限至少延長一個預設時數。
- 修改待付款訂單的日期、房型、間數或金額，客人需重新同意須知。
- 訂房須知每次修改都是新版本，訂單記錄客人同意的版本。

## 訂金方式

- **銀行轉帳**：後台「設定」填入銀行、帳號、戶名；客人回報帳號後五碼。
- **LINE Pay 店面收款碼**：把收款碼圖片放到網站（例如官網 `images/` 下），在「設定」填入圖片網址；客人回報付款人名稱與付款時間。
- 兩者都由店家人工對帳後按確認。未設定的方式不會出現在客人頁面。

## 設定（環境變數，見 `.env.example`）

機密一律放 `backend/.env`（已列入 `.gitignore`）或系統服務的環境變數，不進版控。

### 用 Gmail 帳號寄信（Gmail API）

Linode 擋 SMTP 埠，所以走 Gmail API（HTTPS）。需要操作一次：

1. 在 Google Cloud Console 建立專案，啟用 **Gmail API**。
2. 設定 OAuth 同意畫面（使用者類型選「外部」），並把發布狀態改為「正式版」——停在「測試中」的話 refresh token 七天就失效。
3. 建立 OAuth 用戶端 ID，取得 Client ID 與 Client Secret。
4. 用要寄信的 Gmail 帳號授權範圍 `https://www.googleapis.com/auth/gmail.send`，取得 refresh token（例如用 Google OAuth 2.0 Playground，於設定中填入自己的 Client ID／Secret）。
5. 寫入 `.env`：

```
GOAT_MAIL_BACKEND=gmail_api
GOAT_MAIL_FROM=寄信的 Gmail 地址
GMAIL_CLIENT_ID=...
GMAIL_CLIENT_SECRET=...
GMAIL_REFRESH_TOKEN=...
```

寄信採「寄件匣」：確認訂單的交易只寫入 `email_outbox`，交易結束後才呼叫 Gmail API。失敗會記在訂單的信件紀錄，可在後台按「重寄確認信」，或執行 `python -m app.cli send-pending`；服務啟動時也會自動補寄。

## 資料庫

- SQLite，開啟 WAL、外鍵檢查，所有資料表為 STRICT；結構在 `app/schema.sql`。
- 寫入都在 `BEGIN IMMEDIATE` 交易內完成，交易內不呼叫外部 API。
- 查詢只用標準 SQL 與具名參數；日後搬到 PostgreSQL 時需改寫的是 `schema.sql`（STRICT、`INTEGER PRIMARY KEY`）、`db.py` 的連線，以及具名參數的寫法（`:name` → `%(name)s`）。
- 時間存 UTC 的 ISO 8601 文字，顯示時轉台北時間；金額為新台幣整數。

## 安全

- 專屬連結的權杖是 192 位元亂數；頁面回應帶 `Cache-Control: no-store`、`Referrer-Policy: no-referrer`、`noindex`。
- 後台密碼用 scrypt 雜湊；登入權杖只存 SHA-256 雜湊，效期 30 天。APP 用 `Authorization: Bearer`，網頁後台用 HttpOnly、SameSite=Strict 的 cookie，且寫入請求必須帶 `X-Requested-With: goat-admin`。
- 同一帳號 10 分鐘內登入失敗 8 次會暫時鎖定（記在記憶體，重啟後歸零）。
- 系統不處理也不儲存任何卡片資料；客人個資只有姓名、電話、Email。

## 部署到 Linode

```bash
backend/deploy/deploy.sh root@主機
```

可重複執行：上傳程式到 `/opt/ren_goat/backend`、在 `/opt/ren_goat/venv` 安裝套件、安裝並重啟 systemd 服務 `ren_goat-backend`（以 `goat` 身分聽 127.0.0.1:8100，**只開一個行程**）。

- 設定與機密在主機的 `/etc/ren_goat/backend.env`（root:goat 640）；第一次部署時建立，之後不會被覆蓋，修改後執行 `systemctl restart ren_goat-backend`。
- 資料庫在 `/var/lib/ren_goat/goat.db`，已納入每日備份。
- Caddy 由 `deploy/setup-server.sh` 以 `BACKEND_PORT=8100` 把 `/api/*`、`/b/*`、`/admin` 轉給後端。
- 在主機上建立後台帳號（會詢問密碼）：

```bash
ssh -t root@主機 "cd /opt/ren_goat/backend && sudo -u goat env GOAT_DB_PATH=/var/lib/ren_goat/goat.db /opt/ren_goat/venv/bin/python -m app.cli create-staff 帳號 '顯示名稱'"
```

- 看紀錄：`journalctl -u ren_goat-backend -f`

## 尚未做

- iOS APP（SwiftUI、TestFlight）與客人回報時的推播通知。
- Gmail OAuth 實際授權與真實寄信測試（主機目前是 `GOAT_MAIL_BACKEND=console`，確認信不會真的寄出）。
- 後台帳號管理介面（目前用 `app.cli` 指令）、取消訂單時的通知信、LINE Pay 收款碼圖片上傳（目前填網址）。
