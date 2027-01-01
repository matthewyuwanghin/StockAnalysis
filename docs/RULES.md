# RULES.md — 精確規則規格

呢份係本 repo 嘅「合約」：所有數字、門檻、公式、狀態轉移、檔案格式。
改任何一條規則，請同步改呢份文件 + 對應測試。

---

## 1. 全域設定（`data/config.json`，可被 `state/config.json` 覆蓋）

| key | 預設 | 意思 |
|---|---|---|
| `principal_usd` | 10000 | 起始虛擬本金（USD） |
| `paper_start` / `paper_end` | 2026-12-30 / 2027-01-29 | 模擬窗口；session = 窗口內真 bar 日期（demo = 21 日） |
| `profit_goal_hkd` | 1000 | 每月目標（HKD，顯示用） |
| `usd_hkd` | 7.8 | 顯示匯率（固定 demo 值） |
| `target_return_pct` / `target_date` | 5.0 / 2027-03-30 | 總目標（另一條終點線） |
| `risk_level` | 5 | 1–10；`risk_mult = level/5` |
| `debate_top_n` | 3 | 每日辯論候選數目 |
| `slippage_bps` | 5.0 | 每邊滑價（基點） |
| `max_positions` | 5 | 最多同時持倉（含掛單） |
| `base_position_pct` | 0.20 | 基準倉位（5/5、L5 時 = 20%） |
| `base_risk_pct` | 0.010 | 基準每筆風險（L5 = 1.0% 權益） |
| `order_ttl_sessions` | 5 | 掛單有效期（session 數） |
| `initial_starred` | ["AMZN","V"] | reset 後嘅星標 |

`POST /api/config` 只接受 `risk_level / debate_top_n / slippage_bps / max_positions`，並會 clamp
（risk 1–10、debate_top_n / max_positions 1–10、slippage 0–200）。

## 2. 數據合約

- `data/universe.json` → `{"tickers":[{symbol,name,sector,logo,logo_bg,logo_fg,anchor_2026_12_29,vol_annual,drift_annual,base_volume,story,ret_20d_to_anchor?,ret_5d_to_anchor?,tail_returns?,tail_volume_boost?,data_gap_sessions?}]}`
  （`anchor_*` 等只係 demo 生成器用；真數據唔需要。）
- `data/fundamentals.json` → `{"fundamentals":{SYM:{rev_growth_yoy,eps_growth_yoy,fwd_pe,net_margin,analyst_target,next_earnings,market_cap_bn}}}`
- `data/ohlcv/{SYM}.csv` → `Date,Open,High,Low,Close,Volume`（日線、升序、demo 由 `scripts/generate_demo_data.py` 生成）
- `data/dataset_meta.json` → `{mode: "demo"|"real", source, ...}`；UI 用 `mode !== "real"` 決定係咪顯示 demo banner。

**No-lookahead 邊界**：任何「截至 session T」嘅計算只可以用 `bar.date <= T`。`data.bars_up_to()` 係唯一入口。

## 3. 指標（`quorum/indicators.py`）

全部係因果函式（只用 ≤ 當前 bar）：

| 指標 | 定義 |
|---|---|
| `sma(n)` | 最近 n 個收市平均；不足 n → `None` |
| `ema_series(n)` | `k=2/(n+1)`，以首值 seed |
| `rsi14` | Wilder：首 14 日平均 gain/loss，之後 `(prev×13 + x)/14`；`100 − 100/(1+RS)`，loss=0 → 100 |
| `macd` | `DIF=EMA12−EMA26`，`DEA=EMA9(DIF)`，`hist=DIF−DEA` |
| `atr14` | `TR=max(H−L,|H−C₋₁|,|L−C₋₁|)`，Wilder 平滑 |
| `ret_Nd_pct` | `(close[-1]/close[-1-N] − 1)×100` |
| `realized_vol_20d_pct` | 20 日 log return 樣本 stdev × √252 × 100 |
| `max_drawdown_60d_pct` | 60 日內 `min(close/running_peak − 1)×100`（≤0） |
| `high_20d_prior` / `low_10d_prior` | 過去 20 / 10 支 bar（**唔計最後一支**）嘅最高 high / 最低 low |
| `dist_52w_high_pct` | 近 252 支 bar 最高 high 嘅距離 |
| `vol_ratio` | 今日 volume / 20 日平均 volume |
| `range_position_pct` | `(price − low10)/(high20 − low10) × 100` |
| `last_two_close_pct` | `(close[-1]/close[-3] − 1)×100` |

`build_snapshot(bars, fundamentals?)` 輸出全部 flatten 成 dict（數值 round 到 2dp，RSI 1dp）。

## 4. Screener（`quorum/screener.py`）

### 4.1 子分（0–100）

```
trend     = 20×(# of close>SMA20, SMA20>SMA50, SMA50>SMA200) + 40×clamp((price/high20 − 0.90)/0.10)
momentum  = 50 + 35·tanh((ret20 − median_ret20_universe)/12) + 15·tanh(ret5/6)
quality   = 50 + 25·tanh(((rev+eps)/2)/25) + 15·tanh((net_margin−12)/18) − 10·tanh((fwd_pe−30)/16)
risk      = 0.6×clamp((5.5−atr_pct)/3.7)×100 + 0.4×clamp((max_dd+35)/25)×100
volume    = 30 (vr<0.5) | 60 (0.5–0.9) | 90 (0.9–1.8) | 65 (1.8–2.6) | 40 (>2.6) | 50 (vr=None)
composite = 0.30·trend + 0.25·momentum + 0.20·quality + 0.15·risk + 0.10·volume
```

### 4.2 訊號狀態機（優先序由上至下）

1. `Stale`：`snap.date < as_of`
2. `Held`：symbol 喺 `portfolio.positions`
3. 有辯論（TTL ≤ 5 個 debate 場次內）：
   - `final_decision == "enter"` 且 `entry_kind == "breakout"` 且 `price < entry_trigger` → `Watch`
   - `final_decision == "enter"` 且 `entry_kind == "pullback"` 且 `price > entry_trigger` → `Watch`
   - `final_decision == "enter"`（其餘）→ `Consider`
   - `"watch"` → `Watch`；`"wait"` → `Wait`
4. 冇辯論：`composite ≥ 55` 且 `above_sma50` 且 `above_sma200` → `Watch`，否則 `Wait`

`Starred` 係獨立 boolean，唔影響 signal。列按 `composite` 降序，`rank` 由 1 起。

## 5. 辯論（`quorum/debate.py` + `quorum/agents.py`）

### 5.1 Agent 評分 → 決定

每個 lens 輸出 `score ∈ [−1, 1]`：

```
decision = enter  if score ≥ +0.22
           reject if score ≤ −0.22
           wait    otherwise
confidence = clamp(50 + 55×|score|, 35, 95)   （整數）
```

Risk Manager 例外：帶 `volatility`/`drawdown` 標籤 → `reject`；帶 `event_risk`/`sizing` → `wait`。

各 lens 嘅權重（heuristic 模式）：

| lens | score 組成 |
|---|---|
| trend | `.30·stack + .25·breakout + .20·macd + .15·ret5 + .10·volume` |
| fundamental | `.30·growth + .20·margin + .20·value + .20·upside + .10·(event? −1 : +0.3)` |
| risk | `.35·atr + .25·dd + .20·extension + .20·sizing_fit`；標籤：`event_risk`(≤3 session 內業績)、`volatility`(ATR%>5.5)、`drawdown`(dd<−35%)、`sizing`(止蝕距離 fitting 唔到預算) |
| contrarian | `−(.40·ext + .25·hot + .20·rsi + .15·value)` |
| timing | `.35·entry + .25·volume + .20·fresh + .20·room` |

（各項都係 `tanh` / 線性 clamp 到 [−1,1]，詳見 `agents.py`。）

### 5.2 兩輪

- Round 1：5 個 agent 各自睇同一份 ctx（snap、fundamentals、equity、cash、risk_budget、max_pos、earnings_in_sessions、high_52w、peers）。
- Round 2：加 `round1` 表；heuristic 修訂規則：
  1. `|score − median(r1)| > 0.45` → `score += 0.25×(median − score)`
  2. risk 帶標籤 reject 且自己 `score > 0` → `−0.30`
  3. contrarian reject 且 `score ≤ −0.40` 且自己 `> 0.45` → `−0.12`
  4. risk enter 且自己 `< 0` → `+0.12`
  5. 冇觸發以上 → 記低同「最遠嗰個 peer」嘅 `response_to` 引用
- LLM 模式：同一 ctx + Round 1 表 → 要求 JSON；失敗/超时 → 該 agent 退回 heuristic。

### 5.3 Quorum + 否決

| 最終 enter 票 | decision | factor |
|---|---|---|
| 5 | enter | 1.0 |
| 4 | enter | 0.6 |
| 3 | watch | 0.0 |
| ≤2 | wait | 0.0 |

Risk 標籤（`risk.tags` 非空）：
- 硬標籤（`volatility` / `drawdown`）且 risk `reject` → `decision = watch, factor = 0`
- 其他（`event_risk` / `sizing`）→ `factor ×= 0.5`（5/5→0.5、4/5→0.3）

### 5.4 位嘅聚合

```
pool    = 投 enter 嘅 agent（冇就全部）
entry   = median(pool.entry_price)
stop    = median(pool.stop_loss)   → clamp 到 [entry×0.88, entry×0.985]
target  = median(pool.target_price)→ clamp ≥ entry×1.04
kind    = breakout  if entry > price×1.005
          pullback  if entry < price×0.995
          market    otherwise
```

### 5.5 敘事模板（`_narrative`）

- 5/5 無否決：`"{Name} gained/slipped X% in five sessions."` + 兩日合計句 + `"The panel judged that pause acceptable given {sector} growth[ and a smaller downside than the other ideas (ATR a% vs b%)]."`（若贏家 20 日跑輸另一候選 ≥3pp 且對方為正 → 加一句「prefer to a chase」）
- 4/5：`"Four of five reviewers backed entry; the split keeps size at 60% of normal."`（+ 否決句）
- 3/5：`"Three of five is not a quorum - the idea stays on watch until it confirms."`
- 其他：`"The panel could not build a majority (n/5 enter)."` + 最強 bear 一句。

## 6. Portfolio（`quorum/portfolio.py`）

### 6.1 Sizing

```
risk_mult      = level / 5
risk_per_trade = base_risk_pct × risk_mult
max_pos_pct    = min(0.40, 0.10 + 0.03×level)
stop_dist      = max((entry − stop)/entry, 0.005)
by_risk        = equity × risk_per_trade / stop_dist
by_cap         = equity × max_pos_pct
by_quorum      = equity × base_position_pct × quorum_factor × risk_mult
size           = min(by_risk, by_cap, by_quorum, cash)      # 記錄邊個 binding
shares         = floor(size / (fill × (1 + slip)))
```

| level | risk/trade | max pos | 5/5 quorum size |
|---|---|---|---|
| 1 | 0.2% | 13% | 4% |
| 5 | 1.0% | 25% | 20% |
| 10 | 2.0% | 40% | 40% |

`MIN_ORDER_USD = 100`；低過就 skip 並寫 journal note。`len(positions)+len(orders) ≥ max_positions` → skip。

### 6.2 每日執行次序（同一 session 內）

1. **Exits**：每個持倉，`low ≤ stop` → 平倉 @ `min(open, stop)`（reason `stop`）；否則 `high ≥ target` → 平倉 @ `max(open, target)`（reason `target`）。同一 bar 兩者都觸及 → **stop 優先**。
2. **Resting orders**（上一日或之前掛）：
   - `market`：fill @ `open`
   - `breakout`：`high ≥ trigger` → fill @ `max(open, trigger)`；`close < trigger×0.97` → cancel「price fell away」
   - `pullback`：`low ≤ trigger` → fill @ `min(open, trigger)`；`close > trigger×1.04` → cancel「pullback never came」
   - `date ≥ expires_session` 未成交 → cancel「expired」
   - 成交前檢查：已持倉 / 組合已滿 / `shares ≤ 0` / `cost > cash` → cancel 並記 journal
   - 成交：`fill = px×(1+slip)`，`avg_cost = fill`，`cash −= shares×fill`，`slippage_paid += px×slip×shares`
3. **Debate + 新掛單**：`enter` → `queue_order`（聽日先可以成交）。
4. **Mark**：`equity = cash + Σ shares×close`，寫入 `equity_history`。

### 6.3 平倉

```
fill = px × (1 − slip)
pnl  = fill×shares − avg_cost×shares
r_multiple = pnl / ((avg_cost − stop) × shares)
```

### 6.4 恆等式（有測試）

`equity == cash + holdings_value`；`realized_pnl == cash − start_equity + Σ(open cost basis)…`
（測試直接驗：平倉後 `equity == cash` 且 `realized_pnl == cash − 10000`。）

## 7. Journal（`state/journal.jsonl`）

每行一個 JSON：`{session, kind, text, ...data}`。`kind ∈ session | debate | order | fill | exit | cancel | mark | note`。

## 8. 狀態檔（`data/state/`）

| 檔案 | 內容 |
|---|---|
| `meta.json` | `last_session, opening_session, opening_done, sessions_total, starred, panel` |
| `config.json` | UI 改過嘅 config 覆蓋（冇就代表用 `data/config.json`） |
| `portfolio.json` | `cash, start_equity, realized_pnl, slippage_paid, positions, orders, equity_history, trades, last_session, next_order_id` |
| `debates/{date}.json` | 嗰日 3 個 `DebateResult.to_dict()` |
| `sessions/{date}.json` | `{session,index,total,equity,cash,total_return_pct,signals,debated,exits,fills,orders}` |
| `journal.jsonl` | append-only |

## 9. HTTP API（`quorum/webapp.py`）

| Method | Path | Body | 回應 |
|---|---|---|---|
| GET | `/api/state` | — | `snapshot()` |
| GET | `/api/research/{SYM}?range=1W\|2W\|1M\|2M\|3M` | — | research payload（404 若無 data） |
| POST | `/api/advance` | `{}` | `{ok, result, state}`；窗口完 → 409 |
| POST | `/api/run-all` | `{}` | `{ok, state}` |
| POST | `/api/reset` | `{}` | `{ok, state}` |
| POST | `/api/star` | `{symbol}` | `{ok, starred}` |
| POST | `/api/config` | `{risk_level?,...}` | `{ok, config}` |

`range → N`：`1W=5, 2W=10, 1M=21, 2M=42, 3M=63`（回傳 N+1 支 bar，第一支做 base）。

## 10. 不變量（測試守護）

1. **決定性**：同一份 data + 同一 panel → 同一串 session 結果（heuristic 無隨機）。
2. **No-lookahead**：改寫 `date > T` 嘅 bars，唔可以改變 `≤ T` 任何 session 嘅 summary。
3. **會計恆等**：任何時刻 `equity == cash + holdings`。
4. **成本入帳**：每筆成交/平倉都會增加 `slippage_paid`。
5. **UI 完整性**：四頁 render 唔可以出現 `undefined` / `NaN`（Node DOM-stub smoke test）。