# 超詳細分析：三張 Quorum 截圖拆解、玩法、數學、陷阱、同「點樣自己寫」

> 對象：`manatee64.chatgpt.site` 上嗰個叫 **Quorum** 嘅 AI 美股研究 + 模擬交易網站（三張手機截圖）。
> 本文分九部分：逐格拆解 UI → 反推資料模型 → 玩法全流程 → 5 個 AI 辯論協議 → 數學細節 →
> 截圖矛盾點逐條解釋 → 本 repo 嘅實作 → 陷阱清單 → 由零自己寫嘅路線圖。
> 配套精確規格見 [`RULES.md`](RULES.md)。

---

## 0. 一句總結

呢個網站唔係券商 App，而係一個 **「AI 投資委員會 + 模擬帳戶」嘅研究產品**：

1. 用程式由 20 隻美股度篩出值得研究嘅幾隻；
2. 每隻派 **5 個 AI 分析員** 辯論兩輪，各自投票；
3. 用 **法定人數（quorum）** 決定買唔買、買幾多；
4. 用 **US$10,000 虛擬資金** 逐日模擬成交，記低每筆點解買、點解走；
5. 一個月後（21 個交易日）檢討：套 AI 流程究竟賺唔賺到錢。

佢賣嘅唔係「買 Visa」，而係 **「篩選 → 辯論 → 投票 → 模擬 → 檢討」呢條可複製嘅研究流水線**。

---

## 1. 三張圖逐格拆解

### 1.1 圖一：Paper trading（模擬交易主頁）

| 位置 | 畫面文字 | 意思 | 背後數據 | 產品意圖 |
|---|---|---|---|---|
| 頂列 | `Paper trading` + `Simulation` 膠囊 | 模式標籤：全程虛擬 | 模式旗標 | 防止用戶當真戶口 |
| 頂列右 | 盾牌 icon、綠色 refresh icon | 盾牌≈規則/說明；refresh≈「跑下一個 session / 更新」 | 動作 | 每日互動入口 |
| 副標 | `Dec 30, 2026 – Jan 29, 2027 · US sessions` | 模擬窗口 + 只計美股交易日 | 交易曆 | 界定「21 日」嘅分母 |
| 格 1 | `Net portfolio $10,000.00` / `US$10,000 at start` | 淨資產 = 現金 + 持倉市值 | portfolio | 錨定本金 |
| 格 2 | `Net P&L HK$0.00` / `0.00% total return` | 以港幣顯示總盈虧 + 百分比 | FX 7.8 | 用戶係香港人，習慣睇港元 |
| 格 3 | `Profit goal HK$1,000` + 進度條 + `HK$1,000.00 remaining` | 每月目標 | goal |  gamification：有一條可見嘅終點線 |
| 格 4 | `Sessions completed 0 / 21` + 21 粒圓點 + `Next · Dec 30, 2026` | 進度 + 下一個交易日 | session calendar | 進度感 + 提醒「聽日先有嘢發生」 |
| 卡標題 | `AI debate` … `Opening debate` | 呢個係「開場辯論」：未開始交易前已經辯論過一次 | debate #0 | 解釋點解 0/21 已經有投票結果 |
| 副標 | `5 LLM reviewers · 2 rounds · 20 screened` | 5 個模型、兩輪、由 20 隻篩出 | panel 設定 | 建立「委員會」嘅儀式感 |
| 磚 1 | VISA `V` `5/5 enter`（綠框高亮） | 全票通過，係贏家 | tally | 視覺焦點 |
| 磚 2 | `a` `AMZN` `1/5 enter` | 只有 1 票贊成 → 唔夠 quorum | tally | 對比：同一份數據唔同結論 |
| 磚 3 | `P` `PLTR` `0/5 enter` | 全票反對 | tally | 對比：追高風險 |
| 敘事段 | `Visa gained 3.31% in five sessions. The last two closes slipped just 0.13% combined. The panel judged that pause acceptable given payment growth and a smaller downside than the other two ideas.` | 一句「AI 點解揀佢」嘅摘要 | 5 日回報、兩日合計、板塊基本面、相對 ATR | 將投票翻譯成人話 |
| 分段掣 | `Opening votes` / `After debate` + `5 of 5 · Enter` | 可以切換睇**第一輪**定**第二輪**票 | rounds[0/1] | 展示「辯論改變咗啲乜」 |
| 底部（裁切） | `Trend … Enter` | 下面仲有逐個 agent 嘅理由卡 | opinions | 可審計：每票有理由 |
| 底部導航 | Paper trial / Research / Screener / Journal | 四個模組 | 路由 | 研究 → 交易 → 檢討 閉環 |

**敘事段逐句拆**（呢段係全站最有價值嘅 UI，值得逐個字睇）：

- `Visa gained 3.31% in five sessions` → 5 日回報 = +3.31%（動能）。
- `The last two closes slipped just 0.13% combined` → 最近兩日合計 −0.13%（**冷卻、唔係轉勢**）。
- `The panel judged that pause acceptable` → 委員會認為呢個停頓可以接受（**唔追高，等嘅係「強勢中嘅淺回調」**）。
- `given payment growth` → 基本面理由（支付量增長）。
- `and a smaller downside than the other two ideas` → **相對風險比較**：V 嘅 ATR / 回撤細過 AMZN、PLTR。

即係話，佢揀贏家唔係「邊隻升得最多」，而係 **動能 × 基本面 × 相對下行風險** 嘅綜合，再用 5 票去確認。

### 1.2 圖二：Research desk（個股研究頁）

| 位置 | 畫面文字 | 意思 / 觀察 |
|---|---|---|
| 頂列 | Quorum logo · `Market closed` · `GH` 頭像 | 品牌 + 市場狀態 + 用戶 |
| 標題列 | `Research desk` + 滑桿 icon + `Run analysis` | 滑桿=參數；Run analysis=跑分析（同 refresh 同一個動作） |
| 副標 | `US close · Dec 29, 2026 ▾` | **session 選擇器**：可以回看邊一日收市 |
| KPI 條 | Principal `$10,000 USD` / Target return `+5% by Mar 30, 2027` / Monthly goal `HK$1,000 net` / Risk level `Balanced 5/10` + 滑桿 | 四個全域參數；風險等級 1–10 連續 |
| 選股 | `a` `AMZN ▾` + 金星 + 兩個 icon | 20 隻清單、星標、levels / 分享 |
| 價格 | `$273.99` `+$30.20 (+12.39%) 2 months` | 兩個月升幅 → 對應圖表 2M |
| 區間 | `1W 2W 1M 2M`（2M 高亮） | 圖表窗口 |
| 圖表 | 綠色面積線 + 虛線 + 柱狀成交量 + 右邊刻度 + 綠 pill `273.99` + 日期軸 `Oct 29 / Nov 18 / Dec 8 / Dec 29` | 虛線 = 區間起點（前收）；柱 = 每日成交量（紅/綠按升跌）；pill = 最新價 |
| 位 | `Entry trigger $275.61`（綠色 mini bar）/ `Stop level $266.92`（紅色） | 見下文數字關係 |

**由呢兩個價位可以反推佢哋嘅風控邏輯**：

- `275.61 / 273.99 − 1 = +0.59%` → entry trigger 喺現價**之上**，即係**突破確認**：要升穿先買，唔追現價。
- `266.92 / 273.99 − 1 = −2.58%` → 止蝕離現價 2.58%。若果用 2×ATR 做止蝕，隱含 ATR ≈ 1.29%/日，對一隻大盤消費股合理。
- 風險 `275.61 − 266.92 = $8.69`（佔 entry 3.15%）。若果目標係 2.5R → target ≈ `$297.3`（+8.5%）。
- 呢個結構 = **「等突破 → 用波幅定止蝕 → 用 R 倍数定目標」**，同圖一「唔追高、等停頓」嘅敘事一致。

### 1.3 圖三：Stock screener（選股器）

| 位置 | 畫面文字 | 意思 |
|---|---|---|
| 標題 | `Stock screener` + `20 US stocks · Daily closes` | 股票池 20 隻、用日線收市 |
| KPI 條 | 同圖二同一組件 | 全域參數共用 |
| 卡 | `US equities` + `Rank ▾` | 排序方式（排名 / 升跌 / 價格 / 訊號…） |
| 搜尋 | `Search US stocks` | 按代號/名稱 |
| Chips | `All` `Starred` `Consider` `Watch` `Wait` `Held` `Stale` | 7 個**查詢**，每個對應一種狀態（見 §4.4 狀態機） |
| 表頭 | `Stock` `Last close` `1D change` `Signal` | 四欄 |
| 列 1 | AMZN `$273.99 Dec 29` `−0.02%` `Watch` ★ | 已星標 |
| 列 2 | V `$446.89 Dec 29` `−0.04%` `Watch` ★ | 已星標 |
| 列 3 | PLTR `$208.53 Dec 29` `+0.83%` `Watch` ☆ | 未星標 |

**最值得注意嘅一點**：圖一 V 係 `5/5 Enter`，但圖三 V 嘅 Signal 仍然係 `Watch`。呢個唔一定係 bug，有兩種解讀（§5.1 詳談）：
(a) 兩個模組用緊唔同狀態源、未同步；
(b) 設計上 `Watch` = 「panel 話買，但價格條件未滿足（等 trigger）」，`Consider` 先係「而家可以落單」。

### 1.4 由 UI 反推嘅資料模型

要砌出呢三頁，後端最少要有呢啲「表」：

| 實體 | 欄位（最少） | 邊頁用 |
|---|---|---|
| `universe` | symbol, name, sector, logo | 全部 |
| `bars` | date, open, high, low, close, volume（每 symbol 一條日線） | Research 圖、Screener、指標 |
| `indicators` | SMA20/50/200, RSI14, MACD, ATR14, 5/20/60 日回報, 量比, 回撤, 52 周高低 | Research、Screener 評分、辯論輸入 |
| `fundamentals` | 收入/EPS 增長、forward P/E、margin、analyst target、下次業績 | Fundamental agent、Research |
| `debate` | session, symbol, rounds[2], 每 agent 嘅 decision/confidence/levels/bull/bear/invalidation | 圖一、圖二 Panel verdict |
| `orders` | symbol, kind(market/breakout/pullback), trigger, size, stop, target, expiry | Paper trial 掛單 |
| `positions` | symbol, shares, avg_cost, stop, target, opened | Paper trial、Screener `Held` |
| `trades` | 平倉記錄、pnl、R 倍数、原因 | Journal |
| `equity_history` | 每日 equity / cash / holdings | 圖一進度、Journal 曲線 |
| `journal` | session, kind, text | Journal 頁 |
| `config` | 本金、目標、風險等級、滑價、模擬窗口 | KPI 條 |

---

## 2. 玩法全流程（game loop）

### 2.1 時間軸

```
T 日 16:00 ET  美股收市
      ↓
T 日 夜晚      ① 更新 20 隻 OHLCV → ② 計指標/評分/排名 → ③ 揀 3 隻辯論
               → ④ 5 個 AI Round 1 獨立投票 → ⑤ Round 2 互相回應、可修訂
               → ⑥ 統計票數、quorum、風控把關 → ⑦ 對「enter」掛 resting order
      ↓
T+1 日 09:30 ET ⑧ 先判止蝕/止賺（用 T+1 OHLC）→ ⑨ 再處理掛單（開市/觸發/過期）
               → ⑩ 收市 mark-to-market、寫 Journal
```

截圖個站嘅「Opening debate」喺 **0/21** 已經存在，即係佢用 **12/29 收市** 辯論、**12/30** 先執行——
同上面嘅 T/T+1 模型一致。本 repo 就係咁做：`reset()` 會自動跑一次開場辯論（掛單、唔成交），
UI 初始狀態同截圖一樣係 0/21、有辯論結果、有 `Next · Dec 30, 2026`。

### 2.2 21 個 session 點嚟

`2026-12-30 → 2027-01-29` 嘅 NYSE 交易日：

| 月份 | 交易日 | 場數 |
|---|---|---|
| 2026-12 | 30, 31 | 2 |
| 2027-01 | 4–8（5）、11–15（5）、19–22（4，1/18 MLK 休市）、25–29（5） | 19 |
| **合計** | 1/1 元旦休市 | **21** |

所以 `0 / 21` 嘅分母係**交易曆**，唔係自然日。呢個細節好容易做錯（用 `date_range` 會變 23 日）。

### 2.3 目標同限制（以及一個內建矛盾）

| 參數 | 值 | 換算 |
|---|---|---|
| 本金 | US$10,000 | — |
| Profit goal | HK$1,000 / 月 | ≈ US$128（HKD 7.8）= **1.28%** |
| Target return | +5% by 2027-03-30 | US$500 ≈ **HK$3,900** |
| Risk level | Balanced 5/10 | 連續滑桿 |

**矛盾**：HK$1,000 同 +5% 唔係同一件事，差 **3.9 倍**。如果 UI 同時顯示兩個目標而唔解釋，用戶會 confused。
本 repo 嘅做法：兩個都顯示（`profit_goal_progress_pct` 同 `target_progress_pct`），並喺 docs 寫明換算，
等你自己決定邊個先係真目標。

### 2.4 每日 tick 圖

```
        ┌──────────── screen (20) ────────────┐
        │  composite = .30趨勢+.25動能+.20質素 │
        │              +.15風險+.10成交量       │
        └───────────────┬─────────────────────┘
                        ▼ top 3（未持倉/未stale/無掛單）
        ┌──────────── debate (2 rounds) ──────┐
        │ trend / fundamental / risk /        │
        │ contrarian / timing                 │
        └───────────────┬─────────────────────┘
                        ▼ tally → quorum → veto
        5/5 ×1.0 │ 4/5 ×0.6 │ 3/5 watch │ ≤2 wait
                        ▼
        ┌──────── portfolio ─────────────────┐
        │ exits → resting orders → new orders │
        │ mark-to-market → journal            │
        └────────────────────────────────────┘
```

---

## 3. 五個 AI 分析員 + 辯論協議

### 3.1 角色分工（本 repo 嘅版本）

| Agent | 睇乜 | 主要輸入 | 典型結論 |
|---|---|---|---|
| **Trend Analyst** | 升唔升、有冇突破 | SMA stack、20 日高、MACD、5 日動能、量比 | 突破先買，唔接跌落嘅刀 |
| **Fundamental Analyst** | 值唔值得擁有 | 收入/EPS 增長、margin、forward P/E、analyst target、業績日 | 唔畀 multiple 擴張呃，會標示 event risk |
| **Risk Manager** | 輸得起幾多 | ATR%、60 日回撤、偏離 SMA20、止蝕距離 vs 風險預算、業績 proximity | 唔預測回報，只做 sizing 同否決 |
| **Contrarian** | 市場忽略咗乜 | 偏離 SMA20、20 日升幅、RSI、估值 | 討厭追高，鍾意洗倉後嘅質素 |
| **Timing Analyst** | 而家入係咪太遲 | 價格 vs SMA20（ATR 倍數）、量能、去 52 周高嘅空間 | 太遠就掛 pullback limit |

**點解要 5 個唔同 lens，而唔係同一 prompt 跑 5 次？**
同一模型 + 同一 prompt = 高度相關嘅 5 票，`5/5` 只係「同一個腦諗咗五次」，唔等於 5 個獨立判斷。
本 repo 用兩層方法避免：
1. 每個 lens 用**唔同權重、唔同指標子集**（heuristic 模式）；
2. LLM 模式每個 agent 有**唔同 system prompt + 唔同角色**，建議再配唔同 model / temperature。

### 3.2 兩輪辯論

- **Round 1**：每個 agent 只見市場快照 → 獨立投票。輸出固定結構：
  ```json
  {"agent":"risk","decision":"enter","confidence":81,"entry_price":446.89,
   "stop_loss":427.13,"target_price":490.86,"position_size_pct":19.2,
   "bull_case":"Clean risk profile: ATR 2.2%, drawdown -11% ...",
   "bear_case":"Volatility is contained (ATR 2.2%) but the stop still sits 4.4% away.",
   "invalidation":"Hard stop 427.13; no averaging down, no widening stops.",
   "tags":[],"response_to":"","revision_delta":0.0}
  ```
- **Round 2**：見到 Round 1 全表後可修訂，但要交代 `response_to`（邊個 argument 打動咗自己）。
  Heuristic 模式嘅修訂規則（寫明、可預測）：
  1. 偏離 panel 中位數 > 0.45 → 向中位數拉近 25%；
  2. Risk Manager 帶標籤否決 → 其他人 conviction −0.30；
  3. Contrarian 強烈反對（score ≤ −0.40）且自己 > 0.45 → −0.12；
  4. Risk Manager 放行而自己原本 Bear → +0.12。
  LLM 模式就真係將 Round 1 表放入 prompt，叫佢哋互相回應。

### 3.3 Quorum 同風控把關

| 最終票數（enter） | 動作 | 倉位係數 |
|---|---|---|
| 5 / 5 | Enter | ×1.0 |
| 4 / 5 | Enter（細注） | ×0.6 |
| 3 / 5 | 唔買，轉 **Watch**（等確認） | 0 |
| ≤ 2 / 5 | 唔買，**Wait** | 0 |

Risk Manager 嘅標籤再收窄（**即使 4/5 贊成都要減倉或唔買**）：

| 標籤 | 類型 | 效果 |
|---|---|---|
| `volatility`（ATR% > 5.5）、`drawdown`（60 日回撤 < −35%） | **硬否決**（risk 投 reject） | 直接唔買（watch） |
| `event_risk`（3 個 session 內業績）、`sizing`（止蝕距離 fitting 唔到風險預算） | **軟警告**（risk 投 wait） | 倉位 ×0.5（5/5→0.5，4/5→0.3） |

**位嘅聚合**：entry / stop / target 取「投 enter 嘅 agent」嘅**中位數**（冇人 enter 就取全部），
再 clamp：stop 喺 entry −1.5% ~ −12% 之間、target ≥ entry +4%。
Entry 同現價嘅關係決定掛單類型：`entry > price×1.005` → **breakout**；`entry < price×0.995` → **pullback**；其餘 → **market**（聽日開市填）。

---

## 4. 數學細節

### 4.1 指標（全部因果，只用 ≤ T 嘅 data）

| 指標 | 公式 |
|---|---|
| SMA(n) | 最近 n 日收市平均 |
| EMA(n) | `k = 2/(n+1)`，首值 seed |
| RSI(14) | Wilder 平滑：先 14 日平均 gain/loss，之後 `avg = (avg×13 + 今日)/14`，`RSI = 100 − 100/(1+RS)` |
| MACD(12,26,9) | `DIF = EMA12 − EMA26`，`DEA = EMA9(DIF)`，`hist = DIF − DEA` |
| ATR(14) | `TR = max(H−L, |H−C₋₁|, |L−C₋₁|)`，Wilder 平滑 |
| 已實現波幅 | 20 日 log return 樣本標準差 × √252 |
| 最大回撤 | 窗口內 `min(close /  running peak − 1)` |
| Donchian | 過去 20 日（**唔計今日**）最高 high |

### 4.2 Screener 評分（0–100）

```
composite = 0.30·trend + 0.25·momentum + 0.20·quality + 0.15·risk + 0.10·volume
```

| 子分 | 組成 |
|---|---|
| trend | MA stack（收 > SMA20 > SMA50 > SMA200，每層 20 分）+ 距 20 日高（40 分，線性 0.90→1.10） |
| momentum | `50 + 35·tanh((ret20 − 全場中位)/12) + 15·tanh(ret5/6)` |
| quality | `50 + 25·tanh(增長/25) + 15·tanh((margin−12)/18) − 10·tanh((PE−30)/16)` |
| risk | `0.6·ATR分 + 0.4·回撤分`（ATR 1.8%→100、5.5%→0；回撤 0→100、−35%→0） |
| volume | 量比 0.9–1.8 → 90；>2.6（ blow-off）→ 40；<0.5 → 30 |

**實例（demo 數據、2026-12-29 收市、V）**：

```
trend 94.9 · momentum 80.1 · quality 77.5 · risk 91.0 · volume 60.0
composite = .30×94.9 + .25×80.1 + .20×77.5 + .15×91.0 + .10×60.0 = 83.6  → 全場第 1
```

對比 PLTR：trend 40.0、momentum 39.2、quality 64.8、risk 32.6、volume 60.0 → **45.7**（Wait）。
同一份「AI 熱潮」敘事，喺呢個評分表入面 PLTR 輸在 **risk（ATR 7.6%）同 trend**，唔係輸在故事。

### 4.3 倉位 sizing

```
risk_mult      = risk_level / 5                     # L5 = 1.0×, L10 = 2.0×, L1 = 0.2×
risk_per_trade = base_risk_pct(1.0%) × risk_mult
max_pos_pct    = min(40%, 10% + 3% × risk_level)    # L5 = 25%, L10 = 40%, L1 = 13%
stop_dist      = (entry − stop) / entry
by_risk        = equity × risk_per_trade / stop_dist
by_cap         = equity × max_pos_pct
by_quorum      = equity × 20% × quorum_factor × risk_mult
size           = min(by_risk, by_cap, by_quorum, cash)
shares         = floor(size / (fill × (1 + 5bps)))
```

**Worked example（L5、5/5、entry 100、stop 95）**：風險預算 $100、stop 5% → `by_risk = $2,000`；
`by_cap = $2,500`；`by_quorum = $2,000` → **size $2,000（20% 倉位）**，每筆最多蝕 $100（1%）。
如果係 4/5 → `by_quorum = $1,200` → 細注。如果 stop 闊到 20% → `by_risk = $500`，risk budget 成為瓶頸。
呢個就係「Risk Manager 反對 → 減倉」嘅具體形態。

**R 倍数**：`R = (平倉損益) / (entry − stop) × shares`。止蝕出場 ≈ −1R；2.5R 目標 ≈ +2.5R。
Demo 入面 V 同 MA 都係止蝕出場、各 −1.0R——呢個正正係「止蝕紀律」嘅可見證據。

### 4.4 訊號狀態機（Screener 嘅 7 個 chip）

```
                 ┌──────────── data 舊過 as_of ────────────→ Stale
                 │
   ┌─ 有持倉 ────┼──────────────────────────────────────→ Held
   │             │
   │   ┌─ 有辯論(≤5 session 前) ─┬─ enter & trigger 已滿足 ─→ Consider
   │   │                       ├─ enter & 等 trigger ────→ Watch
   │   │                       ├─ watch ────────────────→ Watch
   │   │                       └─ wait ─────────────────→ Wait
   │   └─ 冇辯論 ────────────────┬─ composite ≥55 且 above SMA50/200 → Watch
   │                             └─ 其他 → Wait
   └─ Starred = 用戶星標，疊加喺任何狀態之上
```

重點：**未辯論之前，最高只係 `Watch`**。咁樣設計嘅好處：
- 解釋咗截圖「V 5/5 Enter 但 Screener 顯示 Watch」——如果 V 嘅 entry trigger 喺現價之上（突破單），
  Screener 就係 `Watch`（等 trigger）；一旦價格觸發就轉 `Consider`，成交後轉 `Held`。
- 兩個模組共用**同一個狀態來源**，唔會出現「辯論話買、Screener 話唔知」嘅割裂。

---

## 5. 截圖矛盾點逐條解釋

### 5.1 V：辯論 5/5 Enter，但 Screener 仍然 Watch

兩種可能，本 repo 兩者都處理：
1. **語義唔同**：Debate 嘅 `Enter` 係「事件」（panel 批准呢個 idea），Screener 嘅 `Watch` 係「價格狀態」（未觸發）。
   本 repo：`Watch` = panel 批准但等 trigger；`Consider` = trigger 已滿足、可以落單。
2. **模組未同步**：如果個站真係兩個獨立狀態，咁就係 bug。本 repo 用單一 `screen()` 函式同時產出
   debate 摘要同 signal，架構上唔可能唔同步。

### 5.2 HK$1,000 目標 vs +5% 目標

`HK$1,000 ≈ US$128 = 1.28%`；`+5% = US$500 ≈ HK$3,900`。差 3.9 倍。
本 repo 兩個都顯示，並喺 `portfolio.summary` 同時回傳 `profit_goal_progress_pct` 同 `target_progress_pct`。

### 5.3 「日期已經過」

截圖用 2026-12-29 收市，而家係 2027-01-01。呢個唔影響分析——佢本質係一個 **replay 模擬器**：
用歷史收市價逐日 replay 個月。本 repo 內建 demo 數據到 2027-01-29，所以可以完整 replay 21 日；
換真數據後就 replay 真歷史（或者由最新一日開始 live）。

### 5.4 五個 AI 可能係同一個模型

如果 5 個都係同一 model + 相近 prompt，`5/5` 嘅資訊量遠低於表面。
本 repo：heuristic 模式 5 個 lens 權重完全不同；LLM 模式 5 個 system prompt 唔同，並建議用唔同 model。
另外 `response_to` / `revision_delta` 令「邊票改咗、點解改」可審計。

### 5.5 未見交易成本、未見倉位大小

截圖冇顯示佣金/滑價/匯率，亦冇講 Visa 買幾多。
本 repo：每邊 **5 bps 滑價**（可調）、倉位由 sizing 公式決定並喺 UI 顯示 `binding`（邊個上限卡住）、
Journal 記低 `slippage_paid`。Demo 跑完一個月，滑價同止蝕都會反映喺權益曲線度。

### 5.6 「Market closed」但 12/29 係星期二

正常：收市後（16:00 ET 之後）就係 closed。香港時間 12/30 凌晨 5 點。唔算矛盾。

---

## 6. 本 repo 嘅實作

### 6.1 模組 map

| 檔案 | 責任 | 關鍵設計 |
|---|---|---|
| `quorum/calendar.py` | NYSE 交易曆 | 週末 + 10 個假日 + computus 復活節；`paper_sessions()` 由真 bar 日期計出 21 日 |
| `quorum/indicators.py` | 指標 + `build_snapshot` | 純函式、對齊輸入長度、只用 ≤ T 資料 |
| `quorum/data.py` | 讀 CSV / JSON、快取 | CSV 合約 `Date,Open,High,Low,Close,Volume`；`bars_up_to()` 係 no-lookahead 邊界 |
| `quorum/screener.py` | 評分 + 訊號狀態機 | 單一 `screen()` 同時產出 row、signal、debate 摘要 |
| `quorum/agents.py` | 5 lens + 兩個 panel 後端 | `Opinion` dataclass 統一結構；LLM 失敗自動退 heuristic |
| `quorum/debate.py` | 兩輪辯論 + quorum + veto + 敘事 | `DebateResult` 可序列化，UI 直接食 |
| `quorum/portfolio.py` | sizing / orders / fills / exits / mark | 先平倉後開倉；止蝕優先；accounting identity 有測試 |
| `quorum/journal.py` | JSONL append-only | 每個動作一行，UI 按 session 分組 |
| `quorum/engine.py` | 每日編排 + read models | `opening_debate()`、`run_session()`、`snapshot()`、`research()` |
| `quorum/webapp.py` | HTTP API + 靜態 | stdlib `ThreadingHTTPServer`，綁 0.0.0.0，無 host/origin 檢查 |
| `web/app.js` | 四頁 SPA | vanilla JS + SVG chart，無 build；`node --check` + DOM-stub smoke test |

### 6.2 一次 `run_session` 嘅 call sequence

```
run_session(T)
 ├─ portfolio.check_exits(T, today OHLC)        # 止蝕/止賺（保守：stop 優先）
 ├─ portfolio.process_orders(T, today OHLC)     # 之前掛嘅單：開市/觸發/過期
 ├─ prices = 每隻 ≤T 最後收市
 ├─ rows = screen(全部 bars, T, ...)            # 評分 + 訊號（用 TTL 內最新辯論）
 ├─ cands = top3（非 Held/Stale、無掛單）
 ├─ ctx_for(sym) = {snap, fund, equity, cash, risk_budget, max_pos, earnings_in_sessions, high_52w, peers}
 ├─ debates = run_debate(panel, cands, ctx_for) # 2 輪 × 5 agent
 ├─ 每個 enter → portfolio.queue_order(...)     # 掛單，聽日先成交
 ├─ portfolio.mark(T, prices)                   # 記 equity_history
 └─ 寫 debates/T.json、sessions/T.json、portfolio.json、meta.json、journal.jsonl
```

### 6.3 API

| Method | Path | 用途 |
|---|---|---|
| GET | `/api/state` | 四頁所需全部狀態（portfolio、screener、最新辯論、journal、panel、session_history） |
| GET | `/api/research/SYM?range=2M` | 圖表 series、snap、levels、debate、row |
| POST | `/api/advance` | 跑下一個 session |
| POST | `/api/run-all` | reset + replay 21 日 |
| POST | `/api/reset` | 返去開場辯論 |
| POST | `/api/star` | `{symbol}` 切換星標 |
| POST | `/api/config` | `{risk_level, debate_top_n, slippage_bps, max_positions}`（會 clamp） |

### 6.4 點跑 / 點擴展

```bash
python3 scripts/quorum_cli.py serve --port 8000     # web
python3 scripts/quorum_cli.py run-all               # CLI replay
python3 -m unittest discover -s tests -t .          # 42 tests
python3 scripts/fetch_real_data.py                  # 換真數據
QUORUM_LLM_BASE_URL=... QUORUM_LLM_MODEL=... python3 scripts/quorum_cli.py serve
```

想加嘢嘅入口：
- **新指標** → `indicators.build_snapshot` 加一個 key，agent/screener/UI 即刻用到。
- **新 agent** → `agents.AGENT_SPECS` 加一條 + `_LENSES` 加一個函式（LLM 模式自動有 prompt）。
- **新規則** → 改 `screener._score_ticker` 權重 / `debate.run_debate` quorum 表 / `portfolio.size_position`。
- **新資料源** → 寫個 script 輸出同一 CSV 合約即可，其餘唔使改。

---

## 7. 陷阱清單（附本 repo 點處理）

| # | 陷阱 | 點解危險 | 本 repo 處理 |
|---|---|---|---|
| 1 | **未來函數（lookahead）** | 用 T+1 之後嘅價去「預測」T，回測靚到假 | `bars_up_to()` 硬邊界；`test_no_lookahead` 將 2027-01-05 之後所有 bar 砍半，前三日結果必須一模一樣 |
| 2 | **五個 AI 同一個腦** | 5/5 假共識 | 5 個唔同 lens / prompt；`revision_delta` 可審計 |
| 3 | **只睇升幅唔睇風險** | 追高 PLTR 類 | composite 有 risk 15% + Risk Manager 否決權 |
| 4 | **冇成本** | 頻繁交易被佣金/滑價食晒 | 每邊 5 bps，`slippage_paid` 入 Journal |
| 5 | **Paper ≠ 真錢** | 無心理壓力、成交價理想 | UI 恆常顯示 `Simulation` + demo banner；README 免責 |
| 6 | **倉位唔對** | 單一股票 50% 倉位，一次止蝕重創 | sizing 四上限（risk/cap/quorum/cash），UI 顯示 binding |
| 7 | **倖存者偏差** | 只用而家仍上市嘅 20 隻 | universe 固定 20 隻、寫明係 demo 池；換真池要自己記錄 |
| 8 | **過度fit** | 改權重改到回測完美 | 權重寫死喺 `screener.py` 並有文件；改動要跑測試 |
| 9 | **事件風險** | 業績前夜入場，gap 穿止蝕 | `earnings_in_sessions` 入 ctx；≤3 日 → `event_risk` 軟否決 |
| 10 | **數據過期** | 用舊 bar 做決定 | `Stale` 狀態（UBER demo 尾部缺 4 日即示範） |
| 11 | **止蝕/止賺同一 bar 觸及** | 假設先中止賺會高估 | 保守：stop 優先 |
| 12 | **目標不一致** | HK$1,000 vs +5% | 兩個都顯示 + 文件換算 |

---

## 8. 如果你想自己由零寫（MVP 路線圖）

**Tech 建議**：後端 Python（FastAPI 或 stdlib `http.server`）+ SQLite/JSON；前端要唔要 React 隨你，
SVG 圖表用內建就夠。資料先用 CSV，唔好一開始就接 10 個 API。

| Milestone | 做乜 | 驗收標準 |
|---|---|---|
| **M1 數據 + 指標** | 20 隻 universe、日線 CSV（demo 生成器或免費源）、SMA/RSI/MACD/ATR、`build_snapshot` | 同一份 bars 截斷前後，指標對 earlier date 完全一致（寫個 test） |
| **M2 Screener** | composite 評分 + 訊號狀態機 + 排序/篩選 UI | 7 個 chip 全部有 count；`Consider` 只喺 quorum+trigger 後出現 |
| **M3 辯論** | 5 個 agent（先 heuristic，後 LLM）、兩輪、quorum、veto、敘事 | 固定輸入 → 固定輸出（決定性）；每票有 bull/bear/invalidation |
| **M4 Paper + Journal** | sizing、三種掛單、止蝕/止賺、mark、JSONL journal、權益曲線 | `cash + holdings == equity` 恆成立；止蝕出場 ≈ −1R；滑價入帳 |
| **M5 驗證** | no-lookahead 測試、21 日 replay、UI smoke | `test_no_lookahead` 通過；四頁 render 無 undefined/NaN |

**兩個星期節奏**：W1 M1–M3（數據、評分、辯論），W2 M4–M5（模擬、Journal、測試、UI）。
**最應該慳嘅**：靚 chart 動畫、用戶系統、多市場。**最唔應該慳嘅**：no-lookahead 測試、成本模型、倉位公式。

---

## 9. 與參考網站嘅差異（老實表）

| 項目 | 參考站（截圖可見） | 本 repo |
|---|---|---|
| 篩選公式 | 黑盒 | 明文權重（§4.2），可改 |
| 5 個 AI | 「5 LLM reviewers」，prompt 未知 | 5 個明文 lens；可切真 LLM |
| 初始辯論 | 0/21 已有 Opening debate | 一樣（`opening_debate()`） |
| V 嘅票 | 5/5 Enter | Demo 數據下 4/5 Enter（×0.6 倉位）；敘事同樣引用「+3.31% / −0.13%」 |
| V 喺 Screener | Watch | Consider（trigger 已滿足、單已掛）或 Watch（等 trigger），由狀態機決定 |
| 成本 | 未見 | 5 bps/邊，可調，入 Journal |
| 倉位 | 未見 | 四上限公式，UI 顯示邊個卡住 |
| 數據 | 真（2026-12-29 收市） | Demo 模擬（可一鍵換真） |
| Journal 頁 | 截圖未展示 | 完整實作 |

**結論**：呢個玩法值得學嘅係「**可審計嘅集體判斷 + 模擬驗證 + 日記檢討**」呢三件事；
唔值得照抄嘅係任何單一結論（例如「買 Visa」）。用呢個 repo，你可以由 demo 出發，
換真數據、換真 LLM、改權重，然後睇下你自己套 AI 委員會喺 21 日（或者 3 個月）入面究竟賺唔賺到錢。