"""Engine: opening debate, 21-session replay, no-lookahead, reset, config."""
from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from quorum import data
from quorum.agents import HeuristicPanel
from quorum.engine import Engine


def _engine(tmp: str) -> Engine:
    return Engine(state_dir=Path(tmp), panel=HeuristicPanel())


class TestEngine(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = self._td.name
        self.eng = _engine(self.tmp)

    def tearDown(self):
        self._td.cleanup()

    # -- opening state mirrors the reference screenshots ---------------------- #
    def test_opening_state(self):
        snap = self.eng.snapshot()
        self.assertEqual(snap["as_of"], "2026-12-29")
        self.assertEqual(snap["sessions_done"], 0)
        self.assertEqual(snap["sessions_total"], 21)
        self.assertEqual(snap["next_session"], "2026-12-30")
        self.assertEqual(snap["portfolio"]["equity"], 10000.0)
        self.assertEqual(snap["portfolio"]["total_pnl_hkd"], 0.0)
        self.assertIsNotNone(snap["debate"])
        self.assertTrue(snap["debate"]["opening"])
        self.assertEqual(len(snap["debate"]["results"]), 3)          # 20 screened -> 3 debated
        self.assertEqual(len(snap["screener"]), 20)
        by = {r["symbol"]: r for r in snap["screener"]}
        # prices / 1-day changes match the reference screenshot (2026-12-29 close)
        self.assertEqual(by["AMZN"]["price"], 273.99)
        self.assertEqual(by["AMZN"]["change_1d_pct"], -0.02)
        self.assertEqual(by["V"]["price"], 446.89)
        self.assertEqual(by["V"]["change_1d_pct"], -0.04)
        self.assertEqual(by["PLTR"]["price"], 208.53)
        self.assertEqual(by["PLTR"]["change_1d_pct"], 0.83)
        self.assertEqual(snap["starred"], ["AMZN", "V"])
        # the opening debate already produced resting orders
        self.assertTrue(snap["portfolio"]["orders"])

    def test_opening_debate_narrative_matches_reference_facts(self):
        res = {d["symbol"]: d for d in self.eng.snapshot()["debate"]["results"]}
        v = res.get("V")
        self.assertIsNotNone(v)
        self.assertIn("3.31%", v["narrative"])       # "Visa gained 3.31% in five sessions"
        self.assertIn("0.13%", v["narrative"])       # "last two closes slipped just 0.13% combined"

    def test_full_replay_21_sessions(self):
        results = self.eng.run_all()
        self.assertEqual(len(results), 21)
        self.assertEqual(results[0]["session"], "2026-12-30")
        self.assertEqual(results[-1]["session"], "2027-01-29")
        snap = self.eng.snapshot()
        self.assertEqual(snap["sessions_done"], 21)
        self.assertIsNone(snap["next_session"])
        self.assertEqual(len(snap["portfolio"]["equity_history"]), 21)
        self.assertGreater(len(snap["journal"]), 30)
        with self.assertRaises(RuntimeError):
            self.eng.advance()

    def test_no_lookahead(self):
        a = _engine(self.tmp)
        for _ in range(3):
            a.advance()
        ref = [json.loads((Path(self.tmp) / "sessions" / f"{d}.json").read_text())
               for d in ("2026-12-30", "2026-12-31", "2027-01-04")]

        # engine B sees a tampered future: every bar after 2027-01-05 is halved
        with tempfile.TemporaryDirectory() as tmp2:
            b = _engine(tmp2)

            orig = data.load_all_bars

            def tampered():
                out = {}
                for sym, bars in orig().items():
                    out[sym] = [{**bar, "close": bar["close"] * 0.5, "open": bar["open"] * 0.5,
                                 "high": bar["high"] * 0.5, "low": bar["low"] * 0.5}
                                if bar["date"] > date(2027, 1, 5) else bar for bar in bars]
                return out

            with mock.patch("quorum.engine.data.load_all_bars", side_effect=tampered):
                for _ in range(3):
                    b.advance()
            got = [json.loads((Path(tmp2) / "sessions" / f"{d}.json").read_text())
                   for d in ("2026-12-30", "2026-12-31", "2027-01-04")]
        self.assertEqual(ref, got)

    def test_reset_restores_opening_state(self):
        self.eng.advance()
        self.eng.advance()
        self.eng.reset()
        snap = self.eng.snapshot()
        self.assertEqual(snap["sessions_done"], 0)
        self.assertEqual(snap["portfolio"]["equity"], 10000.0)
        self.assertEqual(snap["portfolio"]["cash"], 10000.0)
        self.assertTrue(snap["debate"]["opening"])
        self.assertTrue(all(e["session"] == "2026-12-29" for e in snap["journal"]))

    def test_star_and_config(self):
        self.eng.toggle_star("PLTR")
        self.assertIn("PLTR", self.eng.starred)
        self.eng.toggle_star("PLTR")
        self.assertNotIn("PLTR", self.eng.starred)
        cfg = self.eng.update_config({"risk_level": 99, "slippage_bps": -5, "nonsense": 1})
        self.assertEqual(cfg["risk_level"], 10)       # clamped
        self.assertEqual(cfg["slippage_bps"], 0.0)   # clamped
        self.assertNotIn("nonsense", cfg)
        self.assertEqual(json.loads((Path(self.tmp) / "meta.json").read_text())["starred"], ["AMZN", "V"])

    def test_research_payload(self):
        r = self.eng.research("V", "2M")
        self.assertEqual(r["symbol"], "V")
        self.assertEqual(r["price"], 446.89)
        self.assertEqual(len(r["series"]), 43)        # 42 sessions + 1 base bar
        self.assertIn("entry_trigger", r["levels"])
        self.assertIsNotNone(r["debate"])            # V was debated at the open
        self.assertIsNone(self.eng.research("NOPE", "2M"))


if __name__ == "__main__":
    unittest.main()