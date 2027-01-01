"""Screener scoring + the signal state machine."""
from __future__ import annotations

import unittest
from datetime import date

from quorum import data
from quorum.screener import screen
from tests.util import make_bars

AS_OF = date(2026, 12, 31)
UNIVERSE = [
    {"symbol": "AAA", "name": "Alpha", "sector": "Software", "logo": "A", "logo_bg": "#111", "logo_fg": "#fff"},
    {"symbol": "BBB", "name": "Beta", "sector": "Software", "logo": "B", "logo_bg": "#111", "logo_fg": "#fff"},
    {"symbol": "CCC", "name": "Gamma", "sector": "Software", "logo": "C", "logo_bg": "#111", "logo_fg": "#fff"},
]
CFG = {"risk_level": 5, "debate_top_n": 3}


def _bars_by_ticker():
    return {
        "AAA": make_bars(260, start=100, drift=0.004, vol=0.010, seed=11, end=AS_OF),   # steady uptrend
        "BBB": make_bars(260, start=100, drift=-0.004, vol=0.012, seed=12, end=AS_OF),  # downtrend
        "CCC": make_bars(258, start=100, drift=0.003, vol=0.010, seed=13, end=date(2026, 12, 29)),  # stale
    }


def _debate(symbol, decision="enter", kind="market", trigger=None, price=100.0):
    trig = trigger if trigger is not None else price
    return {"symbol": symbol, "final_decision": decision, "entry_kind": kind, "entry_trigger": trig,
            "tally": {"enter": 5, "wait": 0, "reject": 0}, "headline": "5 of 5 · Enter",
            "quorum_factor": 1.0, "stop_loss": price * 0.95, "target_price": price * 1.1,
            "risk_veto": None, "_session": AS_OF.isoformat(), "_age": 0}


class TestScreener(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(CFG)
        self.portfolio = {"positions": {}, "orders": []}

    def _rows(self, debates=None, portfolio=None, starred=None):
        return screen(_bars_by_ticker(), AS_OF, self.cfg, portfolio or self.portfolio,
                      debates or {}, starred or [], UNIVERSE, {})

    def test_signals_pre_debate(self):
        rows = {r["symbol"]: r for r in self._rows()}
        self.assertEqual(rows["AAA"]["signal"], "Watch")   # healthy trend, nothing actionable yet
        self.assertEqual(rows["BBB"]["signal"], "Wait")    # broken trend
        self.assertEqual(rows["CCC"]["signal"], "Stale")   # data older than as_of

    def test_consider_requires_quorum_and_trigger(self):
        rows = {r["symbol"]: r for r in self._rows(debates={"AAA": _debate("AAA", "enter", "market")})}
        self.assertEqual(rows["AAA"]["signal"], "Consider")
        # breakout trigger above price -> still Watch until price trades through it
        rows = {r["symbol"]: r for r in self._rows(debates={"AAA": _debate("AAA", "enter", "breakout", trigger=999)})}
        self.assertEqual(rows["AAA"]["signal"], "Watch")
        # pullback trigger below price -> Watch
        rows = {r["symbol"]: r for r in self._rows(debates={"AAA": _debate("AAA", "enter", "pullback", trigger=1)})}
        self.assertEqual(rows["AAA"]["signal"], "Watch")
        # panel said watch / wait -> Watch / Wait even with a great chart
        rows = {r["symbol"]: r for r in self._rows(debates={"AAA": _debate("AAA", "watch")})}
        self.assertEqual(rows["AAA"]["signal"], "Watch")
        rows = {r["symbol"]: r for r in self._rows(debates={"AAA": _debate("AAA", "wait")})}
        self.assertEqual(rows["AAA"]["signal"], "Wait")

    def test_held_and_stale_override_debate(self):
        pf = {"positions": {"AAA": {"shares": 1}}, "orders": []}
        rows = {r["symbol"]: r for r in self._rows(debates={"AAA": _debate("AAA")}, portfolio=pf)}
        self.assertEqual(rows["AAA"]["signal"], "Held")
        rows = {r["symbol"]: r for r in self._rows(debates={"CCC": _debate("CCC")})}
        self.assertEqual(rows["CCC"]["signal"], "Stale")

    def test_rank_and_starred(self):
        rows = self._rows(starred=["BBB"])
        self.assertEqual([r["symbol"] for r in rows], ["AAA", "CCC", "BBB"])  # composite desc
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3])
        self.assertTrue(next(r for r in rows if r["symbol"] == "BBB")["starred"])
        self.assertIn("20d", rows[0]["reason"])


if __name__ == "__main__":
    unittest.main()