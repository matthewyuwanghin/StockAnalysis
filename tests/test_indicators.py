"""Indicator maths: known-value checks, bounds, and causality."""
from __future__ import annotations

import unittest

from quorum import indicators as ind
from tests.util import flat_bars, make_bars


class TestIndicators(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(ind.sma([1, 2, 3, 4, 5], 3), 4.0)
        self.assertIsNone(ind.sma([1, 2], 3))

    def test_rsi_bounds_and_direction(self):
        up = ind.rsi_series([100 + i for i in range(60)], 14)[-1]
        down = ind.rsi_series([200 - i for i in range(60)], 14)[-1]
        self.assertGreater(up, 95)
        self.assertLess(down, 5)
        mixed = ind.rsi_series([100, 101, 99, 100, 102, 98, 101, 100, 103, 97, 100, 101, 99, 102, 100], 14)[-1]
        self.assertTrue(0 <= mixed <= 100)

    def test_macd_sign(self):
        up = [100 + i * 1.5 for i in range(80)]
        line, sig, hist = ind.macd_series(up)
        self.assertGreater(hist[-1], 0)
        self.assertGreater(line[-1], sig[-1])
        down = [300 - i * 1.5 for i in range(80)]
        self.assertLess(ind.macd_series(down)[2][-1], 0)

    def test_atr_positive_and_scales_with_range(self):
        calm = [{"date": b["date"], "open": b["open"], "high": b["high"] * 1.001, "low": b["low"] * 0.999,
                 "close": b["close"], "volume": b["volume"]} for b in flat_bars([100 + i * 0.1 for i in range(30)])]
        wild = [{"date": b["date"], "open": b["open"], "high": b["high"] * 1.08, "low": b["low"] * 0.92,
                 "close": b["close"], "volume": b["volume"]} for b in flat_bars([100 + i * 0.1 for i in range(30)])]
        a_calm, a_wild = ind.atr_series(calm, 14)[-1], ind.atr_series(wild, 14)[-1]
        self.assertGreater(a_calm, 0)
        self.assertGreater(a_wild, a_calm * 10)

    def test_pct_change_and_drawdown(self):
        closes = [100 + i for i in range(30)]
        self.assertAlmostEqual(ind.pct_change(closes, 5), (129 / 124 - 1) * 100, places=6)
        self.assertIsNone(ind.pct_change(closes, 100))
        self.assertAlmostEqual(ind.max_drawdown([100, 120, 90, 110], 10), -25.0, places=6)

    def test_snapshot_fields_and_causality(self):
        bars = make_bars(120, seed=7)
        snap = ind.build_snapshot(bars)
        self.assertEqual(snap["date"], bars[-1]["date"].isoformat())
        self.assertEqual(snap["price"], bars[-1]["close"])
        self.assertAlmostEqual(snap["sma20"], ind.sma([b["close"] for b in bars], 20), places=2)
        self.assertEqual(snap["sma20"], round(ind.sma([b["close"] for b in bars], 20), 2))
        self.assertTrue(0 <= snap["rsi14"] <= 100)
        self.assertGreater(snap["atr14"], 0)
        # causality: truncating the series must not change earlier values
        short = ind.build_snapshot(bars[:-1])
        self.assertEqual(short["sma20"], round(ind.sma([b["close"] for b in bars[:-1]], 20), 2))
        self.assertNotEqual(short["date"], snap["date"])

    def test_snapshot_with_fundamentals(self):
        bars = make_bars(60, seed=3)
        snap = ind.build_snapshot(bars, {"fwd_pe": 20})
        self.assertEqual(snap["fundamentals"]["fwd_pe"], 20)


if __name__ == "__main__":
    unittest.main()