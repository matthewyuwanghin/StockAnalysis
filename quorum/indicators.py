"""Technical indicators — pure functions over daily bars, no lookahead.

Every function only uses data up to and including the bar it is evaluated at,
so feeding `bars[:k]` and `bars[:k+1]` gives identical values for index k.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

Bar = dict  # {"date": date, "open": float, "high": float, "low": float, "close": float, "volume": int}


# --------------------------------------------------------------------------- #
# moving averages
# --------------------------------------------------------------------------- #
def sma(values: Sequence[float], n: int) -> Optional[float]:
    if n <= 0 or len(values) < n:
        return None
    return sum(values[-n:]) / n


def ema_series(values: Sequence[float], n: int) -> list[float]:
    """EMA seeded with the first observation (standard, simple, causal)."""
    if not values:
        return []
    k = 2.0 / (n + 1.0)
    out = [float(values[0])]
    for v in values[1:]:
        out.append(float(v) * k + out[-1] * (1.0 - k))
    return out


def ema(values: Sequence[float], n: int) -> Optional[float]:
    return ema_series(values, n)[-1] if values else None


# --------------------------------------------------------------------------- #
# RSI / MACD / ATR
# --------------------------------------------------------------------------- #
def rsi_series(closes: Sequence[float], n: int = 14) -> list[Optional[float]]:
    """Wilder RSI, aligned to `closes` (None until n periods available)."""
    out: list[Optional[float]] = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag = sum(gains[:n]) / n
    al = sum(losses[:n]) / n

    def _val(ag: float, al: float) -> float:
        if al == 0:
            return 100.0
        rs = ag / al
        return 100.0 - 100.0 / (1.0 + rs)

    out[n] = _val(ag, al)
    for i in range(n, len(gains)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out[i + 1] = _val(ag, al)
    return out


def macd_series(closes: Sequence[float], fast: int = 12, slow: int = 26,
                signal: int = 9) -> tuple[list[float], list[float], list[float]]:
    line = [a - b for a, b in zip(ema_series(closes, fast), ema_series(closes, slow))]
    sig = ema_series(line, signal)
    hist = [a - b for a, b in zip(line, sig)]
    return line, sig, hist


def atr_series(bars: Sequence[Bar], n: int = 14) -> list[Optional[float]]:
    """Wilder ATR, aligned to bars."""
    out: list[Optional[float]] = [None] * len(bars)
    if len(bars) < n:
        return out
    trs: list[float] = []
    for i, b in enumerate(bars):
        if i == 0:
            tr = b["high"] - b["low"]
        else:
            pc = bars[i - 1]["close"]
            tr = max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc))
        trs.append(tr)
    a = sum(trs[:n]) / n
    out[n - 1] = a
    for i in range(n, len(bars)):
        a = (a * (n - 1) + trs[i]) / n
        out[i] = a
    return out


# --------------------------------------------------------------------------- #
# cross-sectional helpers
# --------------------------------------------------------------------------- #
def pct_change(series: Sequence[float], n: int) -> Optional[float]:
    """Return over the last n bars, in percent."""
    if len(series) <= n:
        return None
    base = series[-1 - n]
    if base == 0:
        return None
    return (series[-1] / base - 1.0) * 100.0


def realized_vol(closes: Sequence[float], n: int = 20) -> Optional[float]:
    """Annualised stdev of daily log returns over the last n bars."""
    if len(closes) <= n:
        return None
    window = closes[-(n + 1):]
    rets = [math.log(window[i] / window[i - 1]) for i in range(1, len(window))]
    mu = sum(rets) / len(rets)
    var = sum((r - mu) ** 2 for r in rets) / max(len(rets) - 1, 1)
    return math.sqrt(var) * math.sqrt(252.0) * 100.0


def max_drawdown(closes: Sequence[float], n: int = 60) -> Optional[float]:
    """Worst peak-to-trough decline over the last n bars, in percent (<= 0)."""
    if len(closes) < 2:
        return None
    window = closes[-n:] if n > 0 else closes
    peak = window[0]
    worst = 0.0
    for c in window:
        peak = max(peak, c)
        worst = min(worst, c / peak - 1.0)
    return worst * 100.0


def prior_high(bars: Sequence[Bar], n: int = 20, exclude_last: int = 1) -> Optional[float]:
    """Highest high over the n bars before the last `exclude_last` bars."""
    end = len(bars) - exclude_last
    if end <= 0:
        return None
    window = bars[max(0, end - n):end]
    if not window:
        return None
    return max(b["high"] for b in window)


def prior_low(bars: Sequence[Bar], n: int = 10, exclude_last: int = 1) -> Optional[float]:
    end = len(bars) - exclude_last
    if end <= 0:
        return None
    window = bars[max(0, end - n):end]
    if not window:
        return None
    return min(b["low"] for b in window)


# --------------------------------------------------------------------------- #
# snapshot
# --------------------------------------------------------------------------- #
def _r(x: Optional[float], nd: int = 2) -> Optional[float]:
    return None if x is None else round(float(x), nd)


def build_snapshot(bars: Sequence[Bar], fundamentals: Optional[dict] = None) -> dict:
    """Flatten everything the agents / screener / UI need for the latest bar."""
    if not bars:
        raise ValueError("build_snapshot needs at least one bar")
    closes = [b["close"] for b in bars]
    vols = [b["volume"] for b in bars]
    last = bars[-1]
    price = last["close"]

    s20, s50, s200 = sma(closes, 20), sma(closes, 50), sma(closes, 200)
    rsi = rsi_series(closes, 14)[-1]
    macd_line, macd_sig, macd_hist = macd_series(closes)
    atr = atr_series(bars, 14)[-1]
    hi20 = prior_high(bars, 20, exclude_last=1)
    lo10 = prior_low(bars, 10, exclude_last=1)
    hi52 = max((b["high"] for b in bars[-252:]), default=None)
    lo52 = min((b["low"] for b in bars[-252:]), default=None)
    vol_avg = sma(vols, 20)

    rng_pos = None
    if hi20 is not None and lo10 is not None and hi20 > lo10:
        rng_pos = (price - lo10) / (hi20 - lo10) * 100.0

    snap = {
        "date": last["date"].isoformat(),
        "price": _r(price),
        "open": _r(last["open"]),
        "high": _r(last["high"]),
        "low": _r(last["low"]),
        "volume": int(last["volume"]),
        "change_1d_pct": _r(pct_change(closes, 1)),
        "ret_5d_pct": _r(pct_change(closes, 5)),
        "ret_20d_pct": _r(pct_change(closes, 20)),
        "ret_60d_pct": _r(pct_change(closes, 60)),
        "sma20": _r(s20), "sma50": _r(s50), "sma200": _r(s200),
        "above_sma20": None if s20 is None else price > s20,
        "above_sma50": None if s50 is None else price > s50,
        "above_sma200": None if s200 is None else price > s200,
        "rsi14": _r(rsi, 1),
        "macd_line": _r(macd_line[-1], 3),
        "macd_signal": _r(macd_sig[-1], 3),
        "macd_hist": _r(macd_hist[-1], 3),
        "atr14": _r(atr),
        "atr_pct": _r(None if not atr else atr / price * 100.0),
        "vol_ratio": _r(None if not vol_avg else vols[-1] / vol_avg),
        "realized_vol_20d_pct": _r(realized_vol(closes, 20), 1),
        "max_drawdown_60d_pct": _r(max_drawdown(closes, 60), 1),
        "dist_52w_high_pct": _r(None if not hi52 else (price / hi52 - 1.0) * 100.0, 1),
        "dist_52w_low_pct": _r(None if not lo52 else (price / lo52 - 1.0) * 100.0, 1),
        "high_20d_prior": _r(hi20),
        "low_10d_prior": _r(lo10),
        "range_position_pct": _r(rng_pos, 1),
        "last_two_close_pct": _r((closes[-1] / closes[-3] - 1.0) * 100.0 if len(closes) >= 3 else None),
        "bars": len(bars),
    }
    if fundamentals:
        snap["fundamentals"] = dict(fundamentals)
    return snap