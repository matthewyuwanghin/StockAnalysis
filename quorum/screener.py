"""Screener: score every stock in the universe and assign a tradable signal.

Signal state machine (this is what keeps the Screener and the Debate page in
sync -- the reference screenshots show V at "5/5 Enter" in the debate but
"Watch" in the screener; here that state is explicit and explained):

    Stale     last bar for the ticker is older than the current as-of session
    Held      an open paper position exists
    Consider  actionable now: a debate within the TTL reached quorum (>=4/5 enter)
              AND the price condition already satisfies the entry trigger
    Watch     debate leaned enter but price has not triggered yet (breakout above
              / pullback below), or a debate said "watch", or -- before any debate
              has covered the name -- the technical composite is decent (>=55)
              with a healthy trend.  Nothing is actionable yet.
    Wait      everything else: weak composite, broken trend, or the panel said no.

`Starred` is a user overlay, not a signal.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

from .indicators import build_snapshot

DEBATE_TTL_SESSIONS = 5


def _clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def _score_ticker(snap: dict, fund: Optional[dict], peers: dict) -> dict:
    price = snap["price"]
    atr_pct = snap["atr_pct"] if snap["atr_pct"] is not None else 3.0

    # trend 0..100 : MA stack (60) + proximity to 20-day high (40)
    stack = sum([bool(snap["above_sma20"]), bool(snap["above_sma50"]), bool(snap["above_sma200"])])
    trend = stack / 3.0 * 60.0
    hi20 = snap["high_20d_prior"]
    if hi20:
        trend += _clamp((price / hi20 - 0.90) / 0.10) * 40.0
    else:
        trend += 20.0

    # momentum 0..100 : 20-day return vs the universe median, plus 5-day
    med20 = peers.get("median_ret20", 0.0)
    ret20 = snap["ret_20d_pct"] or 0.0
    ret5 = snap["ret_5d_pct"] or 0.0
    momentum = 50.0 + 35.0 * math.tanh((ret20 - med20) / 12.0) + 15.0 * math.tanh(ret5 / 6.0)

    # quality 0..100 : growth, margin, valuation (from the fundamentals snapshot)
    if fund:
        g = (fund.get("rev_growth_yoy", 0.0) + fund.get("eps_growth_yoy", 0.0)) / 2.0
        quality = (50.0 + 25.0 * math.tanh(g / 25.0)
                   + 15.0 * math.tanh((fund.get("net_margin", 10.0) - 12.0) / 18.0)
                   - 10.0 * math.tanh((fund.get("fwd_pe", 30.0) - 30.0) / 16.0))
    else:
        quality = 50.0

    # risk 0..100 (higher = safer): ATR% and 60-day drawdown
    dd = snap["max_drawdown_60d_pct"] if snap["max_drawdown_60d_pct"] is not None else 0.0
    atr_score = _clamp((5.5 - atr_pct) / 3.7) * 100.0
    dd_score = _clamp((dd + 35.0) / 25.0) * 100.0
    risk = 0.6 * atr_score + 0.4 * dd_score

    # volume 0..100 : confirmation, penalise both drought and blow-off
    vr = snap["vol_ratio"]
    if vr is None:
        volume = 50.0
    elif vr < 0.5:
        volume = 30.0
    elif vr < 0.9:
        volume = 60.0
    elif vr <= 1.8:
        volume = 90.0
    elif vr <= 2.6:
        volume = 65.0
    else:
        volume = 40.0

    composite = (0.30 * _clamp(trend) + 0.25 * _clamp(momentum) + 0.20 * _clamp(quality)
                 + 0.15 * _clamp(risk) + 0.10 * _clamp(volume))
    return {
        "composite": round(composite, 1),
        "trend": round(_clamp(trend), 1),
        "momentum": round(_clamp(momentum), 1),
        "quality": round(_clamp(quality), 1),
        "risk": round(_clamp(risk), 1),
        "volume": round(_clamp(volume), 1),
    }


def _reason(snap: dict, scores: dict, signal: str, debate: Optional[dict]) -> str:
    bits = [f"trend {scores['trend']:.0f}"]
    if snap["ret_20d_pct"] is not None:
        bits.append(f"20d {snap['ret_20d_pct']:+.1f}%")
    if snap["atr_pct"] is not None:
        bits.append(f"ATR {snap['atr_pct']:.1f}%")
    if snap["rsi14"] is not None:
        bits.append(f"RSI {snap['rsi14']:.0f}")
    if debate:
        d = debate["final_decision"]
        if d == "enter":
            trig = debate["entry_trigger"]
            kind = debate["entry_kind"]
            if kind == "breakout" and snap["price"] < trig:
                bits.append(f"panel {debate['tally']['enter']}/5 enter, waiting for {trig:.2f} breakout")
            elif kind == "pullback" and snap["price"] > trig:
                bits.append(f"panel {debate['tally']['enter']}/5 enter, waiting for {trig:.2f} pullback")
            else:
                bits.append(f"panel {debate['tally']['enter']}/5 enter, trigger met")
        else:
            bits.append(f"panel {debate['tally']['enter']}/5 -> {d}")
    elif signal == "Watch":
        bits.append("no debate yet - watchlist only")
    return " · ".join(bits)


def screen(bars_by_ticker: dict[str, list[dict]], as_of: date, cfg: dict,
           portfolio: dict, latest_debates: dict[str, dict], starred: list[str],
           universe: list[dict], fundamentals: dict[str, dict]) -> list[dict]:
    """Score the whole universe as of `as_of` and return rows sorted by composite."""
    from . import data as _data  # local import avoids a cycle at module load

    # cross-sectional context
    snaps: dict[str, dict] = {}
    for t in universe:
        bars = [b for b in bars_by_ticker.get(t["symbol"], []) if b["date"] <= as_of]
        if bars:
            snaps[t["symbol"]] = build_snapshot(bars, fundamentals.get(t["symbol"]))
    rets = [s["ret_20d_pct"] for s in snaps.values() if s["ret_20d_pct"] is not None]
    rets.sort()
    peers = {"median_ret20": rets[len(rets) // 2] if rets else 0.0}

    positions = portfolio.get("positions", {})
    rows: list[dict] = []
    for t in universe:
        sym = t["symbol"]
        snap = snaps.get(sym)
        if not snap:
            continue
        scores = _score_ticker(snap, fundamentals.get(sym), peers)
        debate = latest_debates.get(sym)
        held = sym in positions
        stale = date.fromisoformat(snap["date"]) < as_of

        if stale:
            signal = "Stale"
        elif held:
            signal = "Held"
        elif debate and debate["final_decision"] == "enter":
            trig = debate["entry_trigger"]
            kind = debate["entry_kind"]
            if (kind == "breakout" and snap["price"] < trig) or (kind == "pullback" and snap["price"] > trig):
                signal = "Watch"
            else:
                signal = "Consider"
        elif debate and debate["final_decision"] == "watch":
            signal = "Watch"
        elif debate and debate["final_decision"] == "wait":
            signal = "Wait"
        else:
            healthy = bool(snap["above_sma50"]) and bool(snap["above_sma200"])
            signal = "Watch" if (scores["composite"] >= 55 and healthy) else "Wait"

        rows.append({
            "symbol": sym, "name": t["name"], "sector": t["sector"],
            "logo": t.get("logo", sym[:1]), "logo_bg": t.get("logo_bg", "#1f2937"),
            "logo_fg": t.get("logo_fg", "#ffffff"),
            "price": snap["price"], "change_1d_pct": snap["change_1d_pct"],
            "bar_date": snap["date"], "signal": signal,
            "starred": sym in starred, "held": held, "stale": stale,
            "composite": scores["composite"], "subscores": scores,
            "reason": _reason(snap, scores, signal, debate),
            "atr_pct": snap["atr_pct"], "ret_20d_pct": snap["ret_20d_pct"],
            "rsi14": snap["rsi14"], "sma20": snap["sma20"], "sma50": snap["sma50"],
            "sma200": snap["sma200"], "above_sma50": snap["above_sma50"],
            "above_sma200": snap["above_sma200"],
            "debate": debate, "snapshot": snap,
        })
    rows.sort(key=lambda r: (-r["composite"], r["symbol"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return rows