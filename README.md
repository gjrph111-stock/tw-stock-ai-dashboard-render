# 台股 AI 技術分析儀表板 Local MVP

這是一個 Windows 本機可執行的台股技術分析、持股風控與交易紀律輔助儀表板。系統使用 CSV 快取管理持股、觀察名單、新聞快訊與交易紀錄，並透過永豐 Shioaji / FinMind / yfinance 抓取或補強台股資料。

本系統不做自動下單，不保證獲利，僅供研究與紀律輔助，不構成投資建議。

## 功能說明

1. 持股管理與損益檢視
2. 永豐券商庫存同步與本機交易紀錄檢討
3. 觀察名單排序：技術分、月營收、籌碼、買點距離、停損距離
4. 個股 K 線、技術策略、籌碼與基本面分頁
5. 買入區間、停損區間、持股曝險與盤中風險提醒
6. 中性新聞快訊：只顯示公開標題與摘要，不判斷利多利空
7. 資料健康中心、備份復原、每日同步紀錄
8. Telegram 預覽 / 推播紀錄：盤前、盤後、盤中風險
9. 個人投資助理：首頁今日摘要、持股風控、明日觀察與交易紀律提醒
10. DCF 估值輔助：顯示價格日期、EPS 更新時間與財報品質，僅供研究輔助，不構成投資建議
11. 全市場資料補齊：可續跑批次補齊價格、財務、月營收、籌碼與個股摘要
12. Netlify 手機版：手機優先、唯讀、PIN 驗證的私人行動儀表板
13. Render 完整線上版：以 Streamlit 長駐 Web Service 提供互動儀表板，預設關閉實盤下單
14. 市場雷達：使用本機個股即時快取、全市場摘要與既有快取產生產業強弱、主題篩選、資料來源比較，並整合大盤走勢與期權市場背景

## Windows 本機使用方式

第一步：安裝套件

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
pip install -r requirements.txt
```

第二步：啟動儀表板

方法 A：雙擊 `run_dashboard.bat`

方法 B：PowerShell 執行

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python -m streamlit run app.py
```

## 每日同步指令

Streamlit 首頁有「盤前同步」「盤後同步」「完整手動同步」按鈕；如果要用 Windows 工作排程器，也可以直接呼叫命令列入口。

盤前同步：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python daily_sync_runner.py pre_open
```

盤後同步：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python daily_sync_runner.py after_close
```

完整手動同步：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python daily_sync_runner.py manual
```

建立 Windows 排程範例：

```powershell
schtasks /Create /TN CodexDashboardPreSync /TR "cmd /c cd /d D:\CODEX\tw_stock_ai_dashboard_local && python daily_sync_runner.py pre_open" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 08:15 /F
schtasks /Create /TN CodexDashboardAfterSync /TR "cmd /c cd /d D:\CODEX\tw_stock_ai_dashboard_local && python daily_sync_runner.py after_close" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 15:45 /F
```

如果某個資料源失敗，系統會顯示「資料不足」或 `partial`，並保留舊快取，不會硬編資料。

完整手動同步會依序更新券商庫存、`portfolio.json`、市場快取、股票主檔、月營收、財務指標、籌碼、新聞事件與觀察排行。首頁、Telegram `/risk`、`/watch` 會讀同一批快取，避免不同頁面顯示不同持股。

## 全市場資料補齊

全市場補齊會讀 `data/stock_master.csv`，用批次、節流、可續跑方式更新約 1,992 檔股票。ETF 與指數型商品保留價格與分類資料，EPS / DCF 會顯示不適用，不硬塞估值。

先看目前覆蓋率：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python scripts\full_market_backfill.py --status
```

先跑 10 檔 smoke test：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python scripts\full_market_backfill.py --limit 10 --batch-size 5 --sleep-seconds 0 --resume
```

完整補齊：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python scripts\full_market_backfill.py --all --batch-size 60 --sleep-seconds 1.5 --resume --refresh-base
```

產出檔案：

1. `data/full_market_coverage.csv`：每檔股票的價格、財務、月營收、籌碼、品質與錯誤狀態。
2. `data/full_market_stock_profiles.csv`：手機版與個人助理可快速讀取的個股摘要。
3. `data/price_cache/*_1mo.csv`、`*_3mo.csv`、`*_6mo.csv`：由 6 個月日 K 切出的多期間快取。

若中斷後重跑，預設 `--resume` 會跳過已完成股票。

## Netlify 手機版

Streamlit 是 Python 長駐伺服器，不適合原封不動部署到 Netlify。手機版改成靜態前端 + Netlify Function API：公開 `public/` 只放畫面，敏感持股快照放在 `mobile_site/private-data/`，由 `/api/dashboard-data` 驗證 PIN 後才回傳。

先產生本機快照：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python scripts\build_mobile_snapshot.py
```

建立 PIN 的 SHA256 雜湊值：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
python -c "import hashlib, getpass; print(hashlib.sha256(getpass.getpass('Mobile PIN: ').encode()).hexdigest())"
```

本機預覽：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
npx netlify-cli dev --dir mobile_site\public --functions mobile_site\netlify\functions
```

部署到 Netlify：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local\mobile_site
npx netlify-cli login
npx netlify-cli env:set MOBILE_DASHBOARD_PIN_HASH "<上一步產生的 sha256>"
npx netlify-cli deploy --build --prod
```

注意：不要上傳 `.env`、token、chat id、憑證、原始 log；`mobile_site/private-data/` 已加入 `.gitignore`，部署時由 Netlify Function 的 `included_files` 讀取快照。

## Netlify 互動選股網頁

`picker_site/` 是獨立的互動式選股網站，適合部署成新的 Netlify project。它只使用公開快照資料與使用者瀏覽器本機儲存，不上傳你的實際持股、成本、股數、損益、券商庫存或交易紀錄。

產生公開快照：

```powershell
python scripts\build_picker_public_snapshot.py
```

本機預覽：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local\picker_site
npx netlify-cli dev
```

部署時建議建立新的 Netlify site，例如 `tw-stock-picker-lab`，不要取代既有 PIN 私人手機快照版。公開資料位於 `picker_site/public/data/market-public.json`，使用者新增的自選股、買進區、停損、目標價與筆記只會存在自己的瀏覽器 `localStorage`。

互動選股站目前採分頁式介面：總覽、個股分析、自選清單、每日推薦、AI 盯盤、Telegram、使用說明。風格參考同類型選股工具的資訊架構，但不複製品牌、Logo、原文案或素材。

## 自動更新流程

三個版本的更新方式不同：

1. 本機 Streamlit：最完整，適合跑券商庫存、全市場補資料、手機快照與公開快照。
2. Netlify 互動站：只更新公開快照並部署，不放私人資料。
3. Render 完整線上版：用受 PIN 保護的環境變數與公開資料排程；實盤下單維持關閉。

先用 dry-run 檢查要跑哪些步驟：

```powershell
python scripts\auto_refresh_pipeline.py --target local --dry-run
python scripts\auto_refresh_pipeline.py --target picker --deploy --dry-run
python scripts\auto_refresh_pipeline.py --target render-public --dry-run
```

本機註冊工作排程：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_dashboard_auto_refresh.ps1
cd D:\CODEX
powershell -ExecutionPolicy Bypass -File scripts\register_telegram_tasks.ps1
```

排程分成三類：

1. 本機資料更新：
   - `CodexStockFullLocalRefresh1500`：週一到週五 15:00，更新本機快取，不主動推播。
   - `CodexDashboardAfterSync`：週一到週五 15:45，執行本機盤後同步、增量補資料、重建私人手機快照與公開快照。
2. Telegram 盤前 / 盤後：
   - `CodexStockPreTelegram`：週一到週五 08:30，送出盤前純文字分段報告。
   - `CodexStockAfterTelegram`：週一到週五 15:30，送出盤後純文字分段報告。
   - `CodexStockIntradayMonitor`：每 5 分鐘檢查，腳本內限制盤中時段。
3. 主題提醒與公開快照：
   - `CodexStockThemeAlerts`：週一到週五 08:45，執行 `python run_analysis.py alerts --telegram`。
   - `CodexPickerPublicDeploy`：週一到週五 20:30，重建公開快照並部署 Netlify 互動站。

持股管理的「後台管理：提醒排程中心」可以檢查這些任務是否存在、下次執行時間與上次結果。排程中心只顯示安全摘要，不顯示 Telegram token、chat id、Shioaji key 或 `.env` 內容。

Render PIN 若要設為 `0000`，請在 Render Environment Variables 將 `DASHBOARD_ACCESS_PIN_HASH` 設為：

```text
9af15b336e6a9619928537df30b2e6a2376569fcf9d7e773eccede65606529a0
```

不要把明碼 PIN 寫進 `.env`、程式碼或 README 以外的可執行設定檔。Render 的 `render.yaml` 也新增了 `tw-stock-public-refresh` cron job，排程為 UTC `12:30`，等於台灣時間 `20:30`，只執行公開資料更新路線。

## Render 完整線上版

Netlify Functions 是事件式 serverless，不適合承載長駐 Streamlit。完整互動版請部署到 Render Web Service，Netlify 繼續保留為手機唯讀快照版。

本專案已加入：

1. `render.yaml`：Render Web Service 建置與啟動設定。
2. `.streamlit/config.toml`：雲端 Streamlit headless 設定。
3. `.env.example`：只列變數名稱與假值，不含任何真實機密。

Render 建議設定：

```text
Build Command:
pip install -r requirements.txt

Start Command:
streamlit run app.py --server.address 0.0.0.0 --server.port $PORT --server.headless true
```

Render 環境變數請在 Render Dashboard 設定，不要寫進 repo：

```env
CLOUD_MODE=true
DASHBOARD_ACCESS_PIN_HASH=sha256_of_your_dashboard_pin
ENABLE_REAL_TRADING=false
SJ_SIMULATION=true
PRICE_DATA_SOURCE=auto
SJ_API_KEY=your_api_key
SJ_SEC_KEY=your_secret_key
SJ_CA_PATH=your_cloud_secret_file_path
SJ_CA_PASSWD=your_ca_password
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
TELEGRAM_CHAT_ID=your_telegram_chat_id
```

線上版第一版規則：

1. `CLOUD_MODE=true` 時必須設定 `DASHBOARD_ACCESS_PIN_HASH`，否則線上版會停止載入，避免資料外洩。
2. `ENABLE_REAL_TRADING=false` 必須保留，不開放實盤下單入口。
3. 初版使用 repo 內現有 CSV 快取與手動同步按鈕。
4. 若要雲端自動同步，下一步再加 Render Cron Job；不要直接複製本機 Telegram 排程，避免重複推播。
5. `.env`、`.streamlit/secrets.toml`、憑證、token、chat id、log 都不可上傳。

產生線上版 PIN hash：

```powershell
python -c "import hashlib, getpass; print(hashlib.sha256(getpass.getpass('Dashboard PIN: ').encode()).hexdigest())"
```

## 永豐 Shioaji 設定方式

第一階段只接行情與 K 線資料，不開放下單。

1. 複製 `.env.example` 成 `.env`
2. 在 `.env` 填入你的永豐 API Key / Secret
3. 保持 `ENABLE_REAL_TRADING=false`

範例：

```env
SJ_API_KEY=your_api_key
SJ_SEC_KEY=your_secret_key
SJ_CA_PATH=C:\path\to\Sinopac.pfx
SJ_CA_PASSWD=your_ca_password
SJ_SIMULATION=true
ENABLE_REAL_TRADING=false
PRICE_DATA_SOURCE=auto
FINMIND_API_TOKEN=your_finmind_api_token_optional
```

說明：

1. `PRICE_DATA_SOURCE=auto`：優先使用 Shioaji，失敗時依序改用 FinMind、yfinance 與本機快取。
2. `SJ_CA_PATH` / `SJ_CA_PASSWD`：第一階段行情不一定需要，未來帳務或下單才會用到。
3. `FINMIND_API_TOKEN`：選填。設定後可補強台股價格、月營收、籌碼與 PER/PBR；沒有設定也不會讓系統崩潰。
4. `.env`、憑證檔與 log 已加入 `.gitignore`，不要上傳到 GitHub。

## FinMind 備援資料源

FinMind 只作為台股資料補強與備援，不取代券商帳務或本機交易紀錄。

1. 價格資料：Shioaji 無資料時，先嘗試 FinMind `TaiwanStockPrice`，再退回 yfinance 與本機快取。
2. 月營收：TWSE / TPEX 月營收快取沒有該股時，嘗試用 FinMind `TaiwanStockMonthRevenue` 補單股資料。
3. 籌碼：TWSE / TPEX 籌碼快取沒有該股時，嘗試用 FinMind 法人買賣超與融資融券補單股資料。
4. 相對估值：FinMind `TaiwanStockPER` 會補 PER、PBR 與殖利率；DCF 仍需 EPS、營益率與現金流品質足夠才會顯示情境估值。
5. 如果 FinMind 回傳配額限制，系統會保留既有快取並顯示資料提醒，不會硬編資料。
6. 市場雷達：`pages/6_市場雷達.py` 使用本機個股即時快取、全市場摘要與既有快取；不可用的 sponsor-only 即時快照功能已移出主流程，並寫入 `data/market_radar_snapshot.csv`。
7. 衍生性商品必要版：`modules/finmind_derivatives.py` 支援期貨、選擇權、三大法人、VIX 與商品總覽摘要，寫入 `data/finmind_derivatives_summary.csv`；未設定 token 或權限不足時只顯示資料不可用，不硬編資料。

## 下一輪升級路線

1. 資料來源儀表板：集中顯示 Shioaji、FinMind、yfinance、cache 的最新日期、可用性與缺口。
2. 主題式看盤：市場雷達加入半導體、AI、PCB、記憶體、金融、ETF、持股與觀察名單快捷篩選。
3. 助理任務中心：`/today` 整合大盤、美股半導體、市場雷達、持股風控、觀察名單與資料缺口。
4. 自動化穩定化：盤後同步後自動重建市場雷達、手機快照與公開選股快照，並保存每步成功 / 失敗摘要。
5. 線上版精簡互動：Netlify 公開站只放公開資料與瀏覽器本機自選股；Render 保留受 PIN 保護的完整互動版。

## 永豐帳務同步

持股管理頁提供「永豐帳務」區塊，用來只讀同步券商庫存與本機交易紀錄。

目前規則：

1. 只讀取帳戶摘要、庫存、損益、交割款與目前 API session 的委託成交。
2. 不呼叫下單、改單或刪單功能。
3. 實際持股權威順序為：永豐庫存快取、`D:\CODEX\portfolio.json`、本機交易紀錄。
4. `data/holdings.csv` 可作為本機快取，但首頁與 Telegram 風控不再只信任這個檔案。
5. `data/trades.csv` 仍是交易檢討、成本回推與紀律分析主資料。
6. 券商資料會寫入快取：
   - `data/broker_positions_cache.csv`
   - `data/broker_account_cache.csv`
7. 快取不保存完整帳號，只保留「已遮蔽帳戶」狀態。
8. 若顯示「Token 尚未開通帳務權限或目前為模擬模式」，代表該帳務項目目前不可讀，系統會保留可用資料並顯示資料缺口。

## 估值輔助規則

個股分析頁的 DCF 估值輔助只作研究排序，不是買賣建議。

1. DCF 會顯示價格日期、價格來源、EPS 更新時間、EPS 來源與財報狀態。
2. 若 EPS 缺失、EPS 小於等於 0、營益率為負或自由現金流為負，系統會標示「DCF 不適用 / 僅能觀察」，不會把單一合理價當成主要結論。
3. 財報品質足夠時，才顯示保守、基準、樂觀三種情境；首頁與 Telegram 不會因 DCF 數字直接產生買進指令。
4. 週末或休市日若價格停在上一個交易日，畫面會以「最新可用交易日」理解，不會硬寫成今日收盤。

## Telegram 推播治理

首頁提供 Telegram 預覽與推播紀錄：

1. 預覽盤前內容：只產生內容，不發送。
2. 預覽盤後內容：只產生內容，不發送。
3. 預覽盤中事件：檢查主動持股停損與觀察股買入確認訊號；ETF / 金融股與新聞題材不納入。
4. 盤中排程於交易日 09:00 到 13:30 每 5 分鐘檢查；只有新事件才送出 Telegram。
5. 推播紀錄只保存摘要，不保存 token、chat id 或完整錯誤堆疊。

### 個人投資助理指令

Telegram bot 與 CLI 都支援以下短指令：

```text
/status      今日投資助理摘要
/risk        目前需要注意的持股風險
/watch       明日觀察名單
/coverage    全市場資料覆蓋率
/syncstatus  補資料進度與待補股票
/market      全市場候選摘要
/discipline  交易紀律提醒
```

CLI 測試：

```powershell
cd D:\CODEX
python run_analysis.py status
python run_analysis.py risk
python run_analysis.py watch
python run_analysis.py coverage
python run_analysis.py syncstatus
python run_analysis.py market
python run_analysis.py discipline
```

這些指令都讀取同一個儀表板助理決策引擎，並採用券商 / `portfolio.json` 優先的實際持股來源，避免首頁、Telegram 與報告內容互相矛盾。

如果要確認真實庫存，請先確認 `.env`：

```env
SJ_SIMULATION=false
ENABLE_REAL_TRADING=false
```

即使切到正式帳務，本專案仍不提供下單按鈕。

## 資料夾結構

```text
tw_stock_ai_dashboard_local/
├─ app.py
├─ requirements.txt
├─ README.md
├─ run_dashboard.bat
├─ data/
├─ mobile_site/
├─ modules/
├─ scripts/
└─ pages/
```

## 常見錯誤排除

### 找不到 streamlit

請先安裝套件：

```powershell
pip install -r requirements.txt
python -m streamlit run app.py
```

### 找不到資料夾

請確認目前位置在 `tw_stock_ai_dashboard_local`：

```powershell
cd D:\CODEX\tw_stock_ai_dashboard_local
```

### Shioaji、FinMind 或 yfinance 抓不到資料

可能原因：

1. 網路連線不穩
2. 股票代號輸入錯誤
3. Shioaji API Key / Secret 未設定或登入失敗
4. FinMind token 未設定或 API 配額已達上限
5. Yahoo Finance 暫時沒有資料
6. 該股票需要用 `.TWO` 上櫃格式，系統會自動嘗試 fallback

## 核心投資規則

1. 新聞快訊只提供背景，不參與分數、買進、停損或風險判斷。
2. 技術分數低於 55 時，只能列為觀察。
3. 跌破停損條件時，停損風險必須優先顯示，不得被新聞熱度覆蓋。
4. 本系統不提供自動下單。
5. 本系統僅供研究與紀律輔助，不構成投資建議。
6. 技術分析是過濾器，停損才是安全帶。

## 免責聲明

本專案內容僅供個人研究、學習與投資紀律輔助使用，不構成任何投資建議、買賣建議或獲利保證。投資有風險，請自行判斷並承擔決策結果。

## 後續擴充方向

- 資料健康中心：持續監控 Shioaji、FinMind、月營收、籌碼、交易紀錄、Telegram 排程。
- 持股風控引擎：擴充單檔集中度、產業集中度、停損距離與最大可能損失。
- 交易紀律回測：累積更多成交明細後，檢查哪些交易條件真的提升勝率。
- AI 日報 v2：只整理系統已有資料，AI 不可用時使用本機規則版。
- GitHub + Streamlit Cloud：若未來要上雲，需重新規劃 secrets 與資料保存方式。
