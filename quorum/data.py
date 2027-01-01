"""Data loading: universe, fundamentals, config, OHLCV bars, dataset meta."""
from __future__ import annotations

import csv
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OHLCV_DIR = DATA_DIR / "ohlcv"
STATE_DIR = DATA_DIR / "state"

_cache: dict[str, object] = {}


def _json(path: Path):
    return json.loads(path.read_text())


def clear_cache() -> None:
    _cache.clear()
    load_bars.cache_clear()


# --------------------------------------------------------------------------- #
# static inputs
# --------------------------------------------------------------------------- #
def load_universe() -> list[dict]:
    if "universe" not in _cache:
        _cache["universe"] = _json(DATA_DIR / "universe.json")["tickers"]
    return _cache["universe"]  # type: ignore[return-value]


def universe_by_symbol() -> dict[str, dict]:
    return {t["symbol"]: t for t in load_universe()}


def load_fundamentals() -> dict[str, dict]:
    if "fundamentals" not in _cache:
        _cache["fundamentals"] = _json(DATA_DIR / "fundamentals.json")["fundamentals"]
    return _cache["fundamentals"]  # type: ignore[return-value]


def load_config() -> dict:
    if "config" not in _cache:
        _cache["config"] = _json(DATA_DIR / "config.json")
    return _cache["config"]  # type: ignore[return-value]


def dataset_meta() -> dict:
    p = DATA_DIR / "dataset_meta.json"
    if p.exists():
        return _json(p)
    return {"mode": "unknown", "note": "dataset_meta.json missing"}


# --------------------------------------------------------------------------- #
# bars
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=None)
def load_bars(symbol: str) -> tuple[dict, ...]:
    """Daily bars sorted by date, cached per symbol."""
    path = OHLCV_DIR / f"{symbol}.csv"
    if not path.exists():
        return ()
    bars: list[dict] = []
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            bars.append({
                "date": date.fromisoformat(row["Date"]),
                "open": float(row["Open"]),
                "high": float(row["High"]),
                "low": float(row["Low"]),
                "close": float(row["Close"]),
                "volume": int(float(row["Volume"])),
            })
    bars.sort(key=lambda b: b["date"])
    return tuple(bars)


def load_all_bars(symbols: list[str] | None = None) -> dict[str, list[dict]]:
    syms = symbols or [t["symbol"] for t in load_universe()]
    return {s: list(load_bars(s)) for s in syms}


def bars_up_to(bars: list[dict], as_of: date) -> list[dict]:
    """Only bars with date <= as_of  (the no-lookahead boundary)."""
    return [b for b in bars if b["date"] <= as_of]


def dataset_dates() -> list[date]:
    """Union of all bar dates across the universe (sorted)."""
    dates: set[date] = set()
    for t in load_universe():
        for b in load_bars(t["symbol"]):
            dates.add(b["date"])
    return sorted(dates)


def latest_bar_date() -> date:
    ds = dataset_dates()
    if not ds:
        raise RuntimeError("no OHLCV data found - run scripts/generate_demo_data.py")
    return ds[-1]


def paper_sessions(cfg: dict | None = None) -> list[date]:
    """Trading sessions inside the paper-trading window, from real bar dates."""
    cfg = cfg or load_config()
    start = date.fromisoformat(cfg["paper_start"])
    end = date.fromisoformat(cfg["paper_end"])
    return [d for d in dataset_dates() if start <= d <= end]