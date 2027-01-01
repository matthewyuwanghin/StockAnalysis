"""Paper portfolio: sizing, resting orders, fills, exits, accounting identities."""
from __future__ import annotations

import unittest
from datetime import date, timedelta
from pathlib import Path

from quorum.journal import Journal
from quorum.portfolio import Portfolio, size_position
from tests.util import make_bars

CFG = {"principal_usd": 10000.0, "risk_level": 5, "base_position_pct": 0.20, "base_risk_pct": 0.010,
       "slippage_bps": 5.0, "max_positions": 5, "order_ttl_sessions": 5}
D = date(2026, 12, 30)


class TestSizing(unittest.TestCase):
    def test_min_of_risk_cap_quorum_cash(self):
        sz = size_position(10000, 10000, entry=100, stop=95, quorum_factor=1.0, cfg=CFG)
        self.assertEqual(sz["size_usd"], 2000.0)          # risk budget 100 / 5% == quorum 2000
        self.assertIn(sz["binding"], ("risk budget", "quorum size"))

        sz = size_position(10000, 10000, entry=100, stop=95, quorum_factor=0.6, cfg=CFG)
        self.assertEqual(sz["size_usd"], 1200.0)          # quorum binds

        sz = size_position(10000, 400, entry=100, stop=95, quorum_factor=1.0, cfg=CFG)
        self.assertEqual(sz["size_usd"], 400.0)           # cash binds
        self.assertEqual(sz["binding"], "cash")

    def test_risk_level_scaling(self):
        lo = dict(CFG, risk_level=1)
        hi = dict(CFG, risk_level=10)
        s_lo = size_position(10000, 10000, 100, 95, 1.0, lo)
        s_hi = size_position(10000, 10000, 100, 95, 1.0, hi)
        self.assertEqual(s_lo["size_usd"], 400.0)         # 0.2% risk, 13% cap, 4% quorum
        self.assertEqual(s_hi["size_usd"], 4000.0)        # 2% risk, 40% cap, 40% quorum
        self.assertEqual(s_lo["risk_per_trade_pct"], 0.2)
        self.assertEqual(s_hi["risk_per_trade_pct"], 2.0)

    def test_tight_stop_shrinks_size(self):
        wide = size_position(10000, 10000, 100, 90, 1.0, CFG)   # 10% stop -> 100/0.10 = 1000
        tight = size_position(10000, 10000, 100, 98, 1.0, CFG)  # 2% stop -> risk allows 5000, quorum caps 2000
        self.assertEqual(wide["size_usd"], 1000.0)
        self.assertEqual(wide["binding"], "risk budget")
        self.assertEqual(tight["size_usd"], 2000.0)
        self.assertEqual(tight["binding"], "quorum size")
        wide2 = size_position(10000, 10000, 100, 80, 1.0, CFG)  # 20% stop -> 500
        self.assertEqual(wide2["size_usd"], 500.0)
        self.assertEqual(wide2["binding"], "risk budget")


class TestPortfolio(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(CFG)
        self.pf = Portfolio(self.cfg)
        import tempfile
        self._td = tempfile.TemporaryDirectory()
        self.j = Journal(Path(self._td.name) / "journal.jsonl")

    def tearDown(self):
        self._td.cleanup()

    def _bar(self, o, h, l, c, d=D):
        return {"date": d, "open": o, "high": h, "low": l, "close": c, "volume": 1_000_000}

    def _order(self, kind="market", trigger=100.0, size=2000.0, sym="AAA", exp="2027-01-10"):
        self.pf.state["orders"].append({
            "id": self.pf.state["next_order_id"], "symbol": sym, "kind": kind, "trigger": trigger,
            "stop_loss": 94.0, "target_price": 120.0, "size_usd": size, "binding": "test",
            "quorum_factor": 1.0, "created_session": D.isoformat(), "expires_session": exp,
        })
        self.pf.state["next_order_id"] += 1

    def test_market_order_fills_next_open_with_slippage(self):
        self._order("market")
        bar = self._bar(101, 105, 100, 104)
        fills = self.pf.process_orders(D + timedelta(days=1), {"AAA": bar}, self.j)
        self.assertEqual(len(fills), 1)
        pos = self.pf.state["positions"]["AAA"]
        self.assertEqual(pos["avg_cost"], round(101 * 1.0005, 4))     # open + 5 bps
        self.assertEqual(pos["shares"], int(2000 // (101 * 1.0005)))
        self.assertAlmostEqual(self.pf.equity({"AAA": 104}), 10000 + (104 - pos["avg_cost"]) * pos["shares"], places=6)

    def test_breakout_trigger_and_gap_through(self):
        self._order("breakout", trigger=105.0)
        # no trigger: rests
        self.pf.process_orders(D, {"AAA": self._bar(100, 104, 99, 103)}, self.j)
        self.assertEqual(len(self.pf.state["orders"]), 1)
        # trigger touched intraday -> filled at the trigger
        d2 = D + timedelta(days=1)
        self.pf.process_orders(d2, {"AAA": self._bar(100, 106, 99, 105)}, self.j)
        self.assertEqual(self.pf.state["positions"]["AAA"]["avg_cost"], round(105 * 1.0005, 4))

    def test_breakout_gap_fills_at_open(self):
        self._order("breakout", trigger=105.0)
        d2 = D + timedelta(days=1)
        self.pf.process_orders(d2, {"AAA": self._bar(110, 112, 109, 111)}, self.j)
        self.assertEqual(self.pf.state["positions"]["AAA"]["avg_cost"], round(110 * 1.0005, 4))

    def test_pullback_limit_and_cancel(self):
        self._order("pullback", trigger=95.0)
        d2 = D + timedelta(days=1)
        # price runs away -> cancelled
        self.pf.process_orders(d2, {"AAA": self._bar(100, 101, 99, 100.5)}, self.j)
        self.assertEqual(self.pf.state["orders"], [])
        # fresh order that gets filled on a dip
        self._order("pullback", trigger=95.0)
        self.pf.process_orders(d2, {"AAA": self._bar(96, 97, 94, 95)}, self.j)
        self.assertEqual(self.pf.state["positions"]["AAA"]["avg_cost"], round(95 * 1.0005, 4))

    def test_expiry(self):
        self._order("breakout", trigger=999.0, exp=D.isoformat())
        self.pf.process_orders(D, {"AAA": self._bar(100, 101, 99, 100)}, self.j)
        self.assertEqual(self.pf.state["orders"], [])

    def test_stop_and_target_exits(self):
        self._order("market")
        d1 = D + timedelta(days=1)
        self.pf.process_orders(d1, {"AAA": self._bar(100, 101, 99, 100)}, self.j)
        pos = self.pf.state["positions"]["AAA"]
        # stop hit: exit at stop, ~ -1R
        d2 = d1 + timedelta(days=1)
        exits = self.pf.check_exits(d2, {"AAA": self._bar(96, 97, 93, 94)}, self.j)
        self.assertEqual(len(exits), 1)
        self.assertEqual(exits[0]["reason"], "stop")
        self.assertAlmostEqual(exits[0]["r_multiple"], -1.0, delta=0.05)
        self.assertLess(exits[0]["pnl"], 0)

        # target hit on a fresh position
        self._order("market")
        self.pf.process_orders(d2, {"AAA": self._bar(100, 101, 99, 100)}, self.j)
        d3 = d2 + timedelta(days=1)
        exits = self.pf.check_exits(d3, {"AAA": self._bar(100, 125, 99, 121)}, self.j)
        self.assertEqual(exits[0]["reason"], "target")
        self.assertGreater(exits[0]["pnl"], 0)
        self.assertGreater(exits[0]["r_multiple"], 2.0)

    def test_stop_wins_when_both_touched(self):
        self._order("market")
        d1 = D + timedelta(days=1)
        self.pf.process_orders(d1, {"AAA": self._bar(100, 101, 99, 100)}, self.j)
        d2 = d1 + timedelta(days=1)
        exits = self.pf.check_exits(d2, {"AAA": self._bar(100, 130, 90, 120)}, self.j)
        self.assertEqual(exits[0]["reason"], "stop")

    def test_max_positions_and_cash_guard(self):
        for i in range(6):
            self._order("market", sym=f"S{i}")
        bars = {f"S{i}": self._bar(100, 101, 99, 100) for i in range(6)}
        self.pf.process_orders(D, bars, self.j)
        self.assertEqual(len(self.pf.state["positions"]), 5)   # capped
        self.assertTrue(all(o["symbol"] == "S5" for o in self.pf.state["orders"]))

    def test_accounting_identity_after_round_trip(self):
        self._order("market")
        d1 = D + timedelta(days=1)
        self.pf.process_orders(d1, {"AAA": self._bar(100, 101, 99, 100)}, self.j)
        self.pf.mark(d1, {"AAA": 100}, self.j)
        eq = self.pf.state["equity_history"][-1]["equity"]
        cash = self.pf.state["cash"]
        pos = self.pf.state["positions"]["AAA"]
        self.assertAlmostEqual(eq, cash + pos["shares"] * 100, places=6)
        self.assertLess(eq, 10000)   # paid slippage
        # after a stop-out, cash + 0 == equity and realized pnl is booked
        d2 = d1 + timedelta(days=1)
        self.pf.check_exits(d2, {"AAA": self._bar(96, 97, 93, 94)}, self.j)
        self.assertAlmostEqual(self.pf.equity({}), self.pf.state["cash"], places=6)
        self.assertAlmostEqual(self.pf.state["realized_pnl"],
                               self.pf.state["cash"] - 10000, places=6)


if __name__ == "__main__":
    unittest.main()