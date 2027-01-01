#!/usr/bin/env python3
"""Replace the bundled DEMO OHLCV with real daily bars (no API key needed).

Sources
-------
yahoo (default): https://query1.finance.yahoo.com/v8/finance/chart/{SYMBOL}?range=2y&interval=1d
stooq:           https://stooq.com/q/d/l/?s={symbol}.us&i=d   (CSV, full history)

Both are public endpoints intended for light personal use; be gentle (the
script sleeps between requests) and respect each provider's terms.  If Yahoo
starts demanding a crumb/cookie, switch to --source stooq or plug your own
provider into quorum/data.py (the CSV contract is just Date,Open,High,Low,
Close,Volume).

Usage:
    python3 scripts/fetch_real_data.py                     # all 20 tickers, Yahoo, 2y
    python3 scripts/fetch_real_data.py --source stooq
    python3 scripts/fetch_real_data.py --tickers V,AMZN --range 1y
    python3 scripts/fetch_real_data.py --restore-demo      # put the demo set back

After a successful run, data/dataset_meta.json flips to mode="real" and the UI
banner disappears.  The paper window in data/config.json still decides which
sessions are replayed - if real data does not cover 2026-12-30..2027-01-29 yet,
edit paper_start / paper_end to a window your data covers.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from quorum import data  # noqa: E402

UA = "Mozilla/5.0 (compatible; QuorumLite/0.1; +personal research)"


def _get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_yahoo(symbol: str, rng: str = "2y") -> list[dict]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           f"?range={rng}&interval=1d&includePrePost=false")
    body = json.loads(_get(url).decode("utf-8"))
    result = body["chart"]["result"][0]
    ts = result.get("timestamp") or []
    q = result["indicators"]["quote"][0]
    bars: list[dict] = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        v = q["volume"][i]
        if None in (o, h, l, c):
            continue
        d = datetime.fromtimestamp(t, tz=timezone.utc).date()
        bars.append({"date": d, "open": float(o), "high": float(h), "low": float(l),
                     "close": float(c), "volume": int(v or 0)})
    return bars


def fetch_stooq(symbol: str, rng: str = "2y") -> list[dict]:
    url = f"https://stooq.com/q/d/l/?s={symbol.lower()}.us&i=d"
    text = _get(url).decode("utf-8", "replace")
    if text.startswith("No data") or "<" in text[:200]:
        raise RuntimeError(f"stooq: no data for {symbol}")
    bars: list[dict] = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            bars.append({"date": date.fromisoformat(row["Date"]), "open": float(row["Open"]),
                         "high": float(row["High"]), "low": float(row["Low"]),
                         "close": float(row["Close"]), "volume": int(float(row["Volume"]))})
        except (ValueError, KeyError):
            continue
    if rng.endswith("y"):
        cutoff = date(date.today().year - int(rng[:-1]), 1, 1)
        bars = [b for b in bars if b["date"] >= cutoff]
    return bars


def write_csv(path: Path, bars: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Date", "Open", "High", "Low", "Close", "Volume"])
        for b in bars:
            w.writerow([b["date"].isoformat(), f"{b['open']:.2f}", f"{b['high']:.2f}",
                        f"{b['low']:.2f}", f"{b['close']:.2f}", b["volume"]])


def restore_demo() -> int:
    import subprocess
    return subprocess.call([sys.executable, str(ROOT / "scripts" / "generate_demo_data.py"), "--force"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["yahoo", "stooq"], default="yahoo")
    ap.add_argument("--range", default="2y", help="yahoo range (1y/2y/5y) - ignored by stooq")
    ap.add_argument("--tickers", default="", help="comma list; default = whole universe")
    ap.add_argument("--sleep", type=float, default=1.2, help="seconds between requests")
    ap.add_argument("--restore-demo", action="store_true", help="regenerate the bundled demo CSVs")
    args = ap.parse_args()

    if args.restore_demo:
        return restore_demo()

    universe = data.load_universe()
    syms = [s.strip().upper() for s in args.tickers.split(",") if s.strip()] or [t["symbol"] for t in universe]
    fetcher = fetch_yahoo if args.source == "yahoo" else fetch_stooq
    ok, failed = [], []
    for i, sym in enumerate(syms):
        try:
            bars = fetcher(sym, args.range)
            if len(bars) < 60:
                raise RuntimeError(f"only {len(bars)} bars")
            write_csv(data.OHLCV_DIR / f"{sym}.csv", bars)
            data.clear_cache()
            ok.append((sym, len(bars), bars[0]["date"], bars[-1]["date"]))
            print(f"  {sym:6s} {len(bars):4d} bars  {bars[0]['date']} .. {bars[-1]['date']}")
        except Exception as exc:  # noqa: BLE001
            failed.append((sym, str(exc)))
            print(f"  {sym:6s} FAILED: {type(exc).__name__}: {exc}")
        time.sleep(args.sleep)

    if ok:
        meta = {
            "mode": "real",
            "source": f"{args.source} public chart API (scripts/fetch_real_data.py)",
            "fetched_at": datetime.now(timezone.utc).date().isoformat(),
            "tickers": len(ok),
            "note": ("Real daily bars fetched from a public endpoint. Verify against your broker "
                     "before trusting any number; paper results are not investment advice."),
        }
        (data.DATA_DIR / "dataset_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
        print(f"\nupdated {len(ok)} ticker(s); dataset_meta.json -> mode=real")
    if failed:
        print(f"{len(failed)} ticker(s) failed - existing CSVs left untouched.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())