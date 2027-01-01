"""Shared test helpers: synthetic OHLCV series on the real trading calendar."""
from __future__ import annotations

import math
import random
from datetime import date, timedelta

from quorum.calendar import trading_days


def _dates(n: int, end: date) -> list[date]:
    days = trading_days(end - timedelta(days=int(n * 1.9) + 15), end)
    return days[-n:]


def make_bars(n: int = 260, start: float = 100.0, drift: float = 0.002, vol: float = 0.015,
              seed: int = 1, end: date = date(2026, 12, 31)) -> list[dict]:
    rng = random.Random(seed)
    out: list[dict] = []
    px = start
    for d in _dates(n, end):
        close = px * math.exp(rng.gauss(drift, vol))
        o = px * (1 + rng.gauss(0, vol * 0.3))
        hi = max(o, close) * (1 + abs(rng.gauss(0, vol * 0.6)))
        lo = min(o, close) * (1 - abs(rng.gauss(0, vol * 0.6)))
        out.append({"date": d, "open": round(o, 2), "high": round(hi, 2), "low": round(lo, 2),
                    "close": round(close, 2), "volume": int(1e6 * (1 + rng.random()))})
        px = close
    return out


def flat_bars(prices: list[float], start: date = date(2026, 1, 1)) -> list[dict]:
    days = trading_days(start, start + timedelta(days=len(prices) * 2))
    return [{"date": d, "open": p, "high": p, "low": p, "close": p, "volume": 1_000_000}
            for d, p in zip(days, prices)]