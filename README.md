# StockAnalysis · Quorum-lite

一個 **AI 辯論式美股研究 + Paper Trading 模擬器**，用 Python 標準庫由零寫成，重現截圖入面嗰個
「Quorum」網站嘅核心玩法：

> **20 隻美股 → 程式篩選 → 5 個 AI 分析員兩輪辯論 → 法定人數投票 → 風控把關 → US$10,000 虛擬資金模擬交易 → Journal 檢討**

- 四頁前端（手機優先、深色主題）：**Paper trial / Research / Screener / Journal**
- 21 個交易日嘅模擬期（2026-12-30 → 2027-01-29），可以逐日 replay，亦可以一鍵跑完整個月
- 內建 **demo 數據集**（20 隻美股、418 個交易日、經 NYSE 交易曆生成、錨定喺截圖嘅 2026-12-29 收市價），
  所以唔使 API key、唔使連網都可以行晒全流程；`scripts/fetch_real_data.py` 可以隨時換成真實收市價
- 5 個 AI 預設用 **啟發式（heuristic）鏡頭**（離線、決定性、可測試），亦可以一行環境變數切換去
  **真 LLM**（任何 OpenAI 相容端點），協定完全一樣

> ⚠️ **Demo 數據係模擬價，唔係真實報價，唔構成投資建議。** Paper Trading 嘅結果唔代表真錢會賺。

---

## ▶ Live demo（GitHub Pages，唔使裝任何嘢）

**https://matthewyuwanghin.github.io/StockAnalysis/**

- **靜態 replay 版**：預先算好 22 個 stage（開場辯論 + 21 個 session），`▶` 逐日 step、`↺` 重設；
  Research 圖表、Screener 7 個 filter、Journal 全部可用。星標同風險滑桿喺靜態版只係顯示用（唔會 persist）。
- 想要**真·動態**（即場辯論、真成交、改 config 會影響 sizing、換真 LLM）→ 喺本機行下面嘅 Python server。
- 靜態 bundle 由 `python3 scripts/export_static.py` 生成去 `docs/`（改完 `web/` 或引擎之後要重新 export 再 push）。

---

## 快速開始

```bash
# 1) 行個 web app（只用 Python 3.10+ 標準庫，零安裝）
python3 scripts/quorum_cli.py serve --port 8000
#    → http://localhost:8000

# 2) 或者用 CLI 睇 / 跑
python3 scripts/quorum_cli.py status        # 而家嘅組合、辯論、訂單
python3 scripts/quorum_cli.py screener      # 20 隻排名 + 訊號
python3 scripts/quorum_cli.py advance       # 跑下一個交易日
python3 scripts/quorum_cli.py run-all       # 重設 + replay 全 21 日
python3 scripts/quorum_cli.py research V    # 單一股票研究 payload
python3 scripts/quorum_cli.py reset         # 返去「開場辯論」0/21

# 3) 測試（42 個，含 no-lookahead、前端 DOM stub smoke test）
python3 -m unittest discover -s tests -t . -v
```

第一次啟動會自動做 **開場辯論（Opening debate）**：用 2026-12-29 收市價辯論 3 隻候選股、掛好
resting orders，但 **0/21 未成交**——同截圖嘅初始畫面一致。

---

## 四頁對照截圖

| 頁 | 對應截圖 | 內容 |
|---|---|---|
| **Paper trial** | 圖一 | 淨組合、Net P&L（HKD）、Profit goal 進度、Sessions x/21 圓點、AI debate 卡（3 個候選磚、敘事、Opening votes / After debate 切換、5 個 agent 逐個理由 + 位）、持倉 / 掛單、Journal 預覽 |
| **Research** | 圖二 | 個股研究：KPI 條（本金 / 目標 / 每月目標 / 風險等級滑桿）、選股 + 星標、價格 + 區間升跌、1W/2W/1M/2M/3M SVG 圖（面積 + 成交量 + 前收虛線 + 最新價 pill）、Entry trigger / Stop level、技術指標、基本面、Panel verdict |
| **Screener** | 圖三 | 20 隻排名、搜尋、7 個 filter chips（All / Starred / Consider / Watch / Wait / Held / Stale）、訊號 pill、星標、點列跳去 Research |
| **Journal** | （截圖未展示） | 統計（勝率、avg R、最大回撤、滑價）、權益曲線、按 session 分組嘅完整活動流（session / debate / order / fill / exit / cancel / mark） |

---

## 目錄結構

```
quorum/                 核心套件（stdlib only）
  calendar.py           NYSE 交易曆（週末 + 假日，含 computus 復活節）
  indicators.py         SMA/EMA/RSI/MACD/ATR/波幅/回撤/Donchian + build_snapshot（因果、無未來函數）
  data.py               讀 universe / fundamentals / config / OHLCV CSV / dataset meta
  screener.py           評分（趨勢/動能/質素/風險/成交量）+ 訊號狀態機（Consider/Watch/Wait/Held/Stale）
  agents.py             5 個 AI 人設 + HeuristicPanel（離線）+ LLMPanel（OpenAI 相容端點）
  debate.py             兩輪辯論、票數統計、quorum 門檻、風否決、entry/stop/target 聚合、敘事生成
  portfolio.py          倉位 sizing、resting orders（market/breakout/pullback）、成交、止蝕/止賺、mark-to-market
  journal.py            JSONL append-only 日記
  engine.py             每日編排：開場辯論 → 逐日 screen→debate→orders→exits→mark→journal；UI read models
  webapp.py             http.server JSON API + 靜態前端（綁 0.0.0.0）
web/                    index.html / styles.css / app.js（vanilla JS + SVG，無 build）
scripts/
  generate_demo_data.py 生成 demo OHLCV（決定性、錨定截圖價）
  fetch_real_data.py    用 Yahoo / Stooq 公開端點換成真實日線
  export_static.py      預計算 22 個 stage → docs/static（GitHub Pages 靜態 replay）
  quorum_cli.py         CLI + serve
data/
  universe.json         20 隻股票（demo 錨位、波幅、drift、logo）
  fundamentals.json     demo 基本面快照
  config.json           本金 / 目標 / 風險 / 滑價 / 模擬窗口
  ohlcv/*.csv           20 條日線（demo）
  state/                執行期狀態（portfolio.json、journal.jsonl、debates/、sessions/、meta.json）
tests/                  42 個 unittest + Node DOM-stub 前端 smoke test
docs/ANALYSIS.md        超詳細截圖拆解 + 玩法 + 數學 + 陷阱 + 由零實作指南
docs/RULES.md           精確規則規格（公式、門檻、狀態機、API、檔案格式）
docs/index.html等       GitHub Pages 靜態站（由 web/ + scripts/export_static.py 生成）
.github/workflows/ci.yml  push / PR 自動跑 43 個測試
```

---

## 玩法規則（摘要，完整版見 `docs/RULES.md`）

**每日流程（T = 今日收市）**

1. 用 **T 收市或之前** 嘅 bars 計指標、評分、排名（嚴格無未來函數，有測試）。
2. 揀 composite 最高嘅 **3 隻**（未持倉、未 stale、冇掛緊單）做辯論候選。
3. **Round 1**：5 個 agent 各自獨立投票（enter / wait / reject + 信心 + entry/stop/target + bull/bear/invalidation）。
4. **Round 2**：睇到 Round 1 全體意見後可以修訂，要寫低邊個 argument 打動咗自己。
5. **Quorum**：`5/5 → 全倉 ×1.0`、`4/5 → ×0.6`、`3/5 → 唔買，轉 Watch`、`≤2/5 → Wait`。
   Risk Manager 帶標籤嘅反對會再收窄：硬否決（volatility / drawdown）直接唔買；軟警告（event_risk / sizing）倉位減半。
6. **掛單**（唔係即刻成交）：`market` 聽日開市填、`breakout` 等升穿 trigger、`pullback` 等回落去 trigger；
   5 個 session 內唔成交就過期；每邊 5 bps 滑價。
7. **先平倉後開倉**：止蝕 / 止賺用今日 OHLC 判斷（同一支 bar 同時觸及 → 止蝕優先，保守）。
8. **Mark-to-market** 記權益、寫 Journal。

**訊號狀態機**：`Stale`（數據舊過 as_of）> `Held`（有持倉）> `Consider`（辯論達 quorum 且 trigger 已滿足）>
`Watch`（有辯論但等 trigger，或技術面健康但未辯論）> `Wait`。`Starred` 係用戶疊加層。

---

## 換成真實數據

```bash
python3 scripts/fetch_real_data.py                # Yahoo chart API，20 隻，2 年
python3 scripts/fetch_real_data.py --source stooq # Stooq CSV
python3 scripts/fetch_real_data.py --tickers V,AMZN
python3 scripts/fetch_real_data.py --restore-demo # 還原 demo 數據
```

成功後 `data/dataset_meta.json` 會變 `mode: "real"`，前端黃色 demo banner 自動消失。
CSV 合約只有 `Date,Open,High,Low,Close,Volume`，你可以塞任何來源（yfinance、Polygon、券商 export…）。
如果真數據未覆蓋 `2026-12-30..2027-01-29`，改 `data/config.json` 嘅 `paper_start` / `paper_end`。

## 換成真 LLM 辯論

```bash
export QUORUM_LLM_BASE_URL="https://api.openai.com/v1"   # 或 DeepSeek / Moonshot / Ollama / vLLM
export QUORUM_LLM_API_KEY="sk-..."
export QUORUM_LLM_MODEL="gpt-4o-mini"
python3 scripts/quorum_cli.py serve --port 8000
```

`make_panel("auto")` 偵測到環境變數就用 `LLMPanel`，每個 agent 有自己嘅 system prompt
（Trend / Fundamental / Risk / Contrarian / Timing），要求輸出固定 JSON；任何錯誤會退回 heuristic 意見，
唔會搞爛當日流程。前端 debate 卡右上角會顯示 `LLM panel` 或 `heuristic panel`。

## 測試覆蓋

- `test_indicators`：RSI/MACD/ATR 方向與邊界、snapshot 因果性
- `test_screener`：訊號狀態機全部轉移（含 stale / held / 未辯論 / trigger 未觸發）
- `test_debate`：quorum 門檻、硬/軟否決、兩輪修訂、entry kind、stop/target clamp
- `test_portfolio`：sizing 四個上限、三種掛單、止蝕/止賺優先序、滑價、 accounting identity
- `test_engine`：開場狀態對齊截圖價、21 日 replay、**no-lookahead（改寫未來 bars 結果不變）**、reset
- `test_webapi`：真 HTTP server 打 API
- `test_ui_smoke`：Node + DOM stub 實際 render 四頁 + 模擬點擊，檢查無 `undefined` / `NaN`

## 與參考網站嘅差異（老實講）

- 參考站嘅篩選公式、5 個 AI 嘅 prompt / 模型、倉位公式都係黑盒，我哋只可以從 UI 反推；
  本 repo 嘅權重同門檻係**自己訂、寫明、可改**嘅版本。
- 截圖 V 係 5/5 Enter 但 Screener 顯示 Watch；本 repo 用**統一狀態機**解釋呢個狀態（見 `docs/ANALYSIS.md` §5）。
- Demo 數據係模擬價；真數據要自己 fetch，且 paper 結果唔等於真錢結果。

詳細分析、數學推導、陷阱清單同「由零自己寫」路線圖 → [`docs/ANALYSIS.md`](docs/ANALYSIS.md)；
精確規格 → [`docs/RULES.md`](docs/RULES.md)。