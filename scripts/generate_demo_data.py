#!/usr/bin/env python3
"""Generate deterministic DEMO OHLCV data for the 20-stock universe.

*** This is SIMULATED data for UI / pipeline demos. It is NOT real market data. ***

Design goals
------------
* Deterministic: same tickers -> same bytes on every run (seeded by crc32 of
  the symbol, never by Python's salted hash()).
* Anchored: the close on 2026-12-29 equals the `anchor_2026_12_29` value in
  data/universe.json (which mirrors the reference screenshots: AMZN 273.99,
  V 446.89, PLTR 208.53).  The generator works backwards from the anchor, so
  the anchor is hit exactly regardless of the random path.
* Realistic shape: daily log-returns with per-ticker drift/vol, quarterly
  earnings gaps with volume spikes, intraday OHLC around the close path, and a
  real NYSE trading calendar (weekends + holidays).
* Extends past the anchor through 2027-01-29 so the 21-session paper-trading
  window (2026-12-30 .. 2027-01-29) can be replayed end-to-end offline.

Usage:  python3 scripts/generate_demo_data.py [--force]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
import zlib
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from quorum.calendar import trading_days  # noqa: E402

DATA = ROOT / "data"
START = date(2025, 6, 2)
ANCHOR = date(2026, 12, 29)
END = date(2027, 1, 29)


def _r2(x: float) -> float:
    return round(x + 0.0, 2)


def gen_ticker(spec: dict, days: list[date]) -> list[dict]:
    rng = random.Random(zlib.crc32(spec["symbol"].encode()))
    sigma_d = spec["vol_annual"] / math.sqrt(252.0)

    pre = [d for d in days if d <= ANCHOR]
    post = [d for d in days if d > ANCHOR]

    # ---- pre-anchor returns, with quarterly-ish earnings gaps -------------
    n_pre = len(pre) - 1
    r_pre = [rng.gauss(spec["drift_annual"] / 252.0, sigma_d) for _ in range(n_pre)]

    # earnings days: roughly every 63 sessions, jittered by the seed
    earn_idx: set[int] = set()
    i = rng.randint(35, 55)
    while i < n_pre - 2:
        earn_idx.add(i)
        i += rng.randint(58, 68)

    for idx in earn_idx:
        jump = rng.gauss(0.015, 0.035)
        r_pre[idx] += jump
        if idx + 1 < n_pre:  # partial follow-through
            r_pre[idx + 1] += jump * 0.25

    # optional: shape the 20-day return into the anchor (story control)
    target20 = spec.get("ret_20d_to_anchor")
    if target20 is not None and n_pre >= 20:
        want = math.log(1.0 + target20)
        have = sum(r_pre[-20:])
        delta = (want - have) / 20.0
        for j in range(n_pre - 20, n_pre):
            r_pre[j] += delta

    # fidelity to the reference screenshots: force the last few closes first
    tail = spec.get("tail_returns") or []
    for k, val in enumerate(tail):
        pos = n_pre - len(tail) + k
        if 0 <= pos < n_pre:
            r_pre[pos] = val

    # optional: shape the 5-day return into the anchor (e.g. Visa +3.31%),
    # adjusting only the days the tail override did not pin down
    target5 = spec.get("ret_5d_to_anchor")
    if target5 is not None and n_pre >= 5:
        want5 = math.log(1.0 + target5)
        have5 = sum(r_pre[-5:])
        free = 5 - len(tail)
        if free > 0:
            delta5 = (want5 - have5) / free
            for j in range(n_pre - 5, n_pre - len(tail)):
                r_pre[j] += delta5

    # ---- build the path backwards from the anchor --------------------------
    anchor = float(spec["anchor_2026_12_29"])
    log_pre = [0.0]
    for r in r_pre:
        log_pre.append(log_pre[-1] + r)
    total = log_pre[-1]
    start_price = anchor * math.exp(-total)  # guarantees close[anchor] == anchor

    closes_pre = [start_price * math.exp(x) for x in log_pre]
    closes_pre[-1] = anchor  # kill float drift on the anchor bar

    # ---- post-anchor continuation (simulated future of the demo) -----------
    mu_post = spec["drift_annual"] / 252.0 * 0.6
    closes_post: list[float] = []
    prev = anchor
    for _ in post:
        prev = prev * math.exp(rng.gauss(mu_post, sigma_d))
        closes_post.append(prev)

    closes = closes_pre + closes_post
    assert len(closes) == len(days), (len(closes), len(days))

    # ---- intraday OHLC + volume -------------------------------------------
    bars: list[dict] = []
    earn_days = {pre[i + 1] for i in earn_idx if i + 1 < len(pre)}
    tail_boost = spec.get("tail_volume_boost")
    for i, (d, c) in enumerate(zip(days, closes)):
        prev_close = closes[i - 1] if i > 0 else c / math.exp(r_pre[0] if r_pre else 0.0)
        gap = rng.gauss(0.0, sigma_d * 0.22) if i > 0 else 0.0
        o = prev_close * math.exp(gap)
        hi_ext = abs(rng.gauss(0.0, sigma_d * 0.85))
        lo_ext = abs(rng.gauss(0.0, sigma_d * 0.85))
        hi = max(o, c) * math.exp(hi_ext)
        lo = min(o, c) * math.exp(-lo_ext)

        day_ret = abs(c / prev_close - 1.0) if prev_close else 0.0
        vol = spec["base_volume"] * math.exp(rng.gauss(0.0, 0.16))
        vol *= 1.0 + 2.4 * min(day_ret / max(sigma_d, 1e-6), 4.0)
        if d in earn_days:
            vol *= 2.3
        if tail_boost and d >= pre[-5]:
            vol *= tail_boost

        o, h, l, c = _r2(o), _r2(hi), _r2(lo), _r2(c)
        h = max(h, o, c)
        l = min(l, o, c)
        bars.append({"date": d, "open": o, "high": h, "low": l, "close": c,
                     "volume": int(vol)})

    # optional data gap (to exercise the "Stale" state in the screener)
    gap_n = int(spec.get("data_gap_sessions", 0))
    if gap_n > 0:
        bars = bars[:-gap_n]
    return bars


def write_csv(path: Path, bars: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Open", "High", "Low", "Close", "Volume"])
        for b in bars:
            w.writerow([b["date"].isoformat(), f"{b['open']:.2f}", f"{b['high']:.2f}",
                        f"{b['low']:.2f}", f"{b['close']:.2f}", b["volume"]])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="overwrite existing CSVs")
    args = ap.parse_args()

    universe = json.loads((DATA / "universe.json").read_text())["tickers"]
    cfg = json.loads((DATA / "config.json").read_text())
    days = trading_days(START, END)
    sessions = trading_days(date.fromisoformat(cfg["paper_start"]),
                            date.fromisoformat(cfg["paper_end"]))

    out_dir = DATA / "ohlcv"
    written = 0
    for spec in universe:
        path = out_dir / f"{spec['symbol']}.csv"
        if path.exists() and not args.force:
            continue
        bars = gen_ticker(spec, days)
        write_csv(path, bars)
        written += 1

    meta = {
        "mode": "demo",
        "source": "scripts/generate_demo_data.py (simulated, deterministic)",
        "start": START.isoformat(),
        "end": END.isoformat(),
        "anchor_date": ANCHOR.isoformat(),
        "tickers": len(universe),
        "paper_sessions": len(sessions),
        "note": ("SIMULATED prices for demo only - not real market data. "
                 "Run scripts/fetch_real_data.py to replace data/ohlcv/*.csv "
                 "with real daily bars."),
    }
    (DATA / "dataset_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"wrote {written} CSV file(s) to {out_dir}  ({len(days)} sessions each, "
          f"{len(sessions)} paper sessions in window)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())