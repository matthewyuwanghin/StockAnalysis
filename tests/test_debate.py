"""Debate protocol: two rounds, quorum thresholds, risk veto, level aggregation."""
from __future__ import annotations

import unittest

from quorum.agents import AGENT_SPECS, Opinion
from quorum.debate import run_debate


class ScriptedPanel:
    """Panel whose agents vote exactly as scripted (per round)."""

    name = "scripted"

    def __init__(self, decisions, scores=None, risk_tags=None):
        self.specs = AGENT_SPECS
        self.decisions = decisions          # {agent: decision} or {agent: [r1, r2]}
        self.scores = scores or {}
        self.risk_tags = risk_tags or {}
        self.seen_rounds = []

    def opinion(self, spec, ctx, round1=None):
        key = spec["key"]
        d = self.decisions[key]
        if isinstance(d, (list, tuple)):
            d = d[0] if round1 is None else d[1]
        self.seen_rounds.append((key, 1 if round1 is None else 2, bool(round1)))
        s = self.scores.get(key, {"enter": 0.6, "wait": 0.0, "reject": -0.6}[d])
        px = ctx["snap"]["price"]
        return Opinion(agent=key, name=spec["name"], decision=d, confidence=70, score=s,
                       entry_price=px, stop_loss=px * 0.94, target_price=px * 1.2,
                       position_size_pct=20, bull_case=f"{key} bull", bear_case=f"{key} bear",
                       invalidation=f"{key} invalidation", tags=self.risk_tags.get(key, []),
                       response_to="" if round1 is None else f"{key} responds", round=1 if round1 is None else 2)


def _ctx(price=100.0):
    return {"snap": {"price": price, "atr14": 2.0, "atr_pct": 2.0, "sma20": 99.0, "rsi14": 55,
                     "ret_20d_pct": 3.0, "ret_5d_pct": 1.0, "macd_hist": 0.1, "high_20d_prior": 101.0,
                     "vol_ratio": 1.1, "max_drawdown_60d_pct": -8.0, "last_two_close_pct": -0.2},
            "fund": {"fwd_pe": 25, "net_margin": 20, "rev_growth_yoy": 10, "eps_growth_yoy": 12,
                     "analyst_target": 115}, "equity": 10000, "cash": 10000,
            "risk_budget_usd": 100, "max_pos_usd": 2500, "risk_level": 5, "earnings_in_sessions": None}


def _cands(n=1):
    return [{"symbol": f"S{i}", "name": f"Stock {i}", "sector": "Software", "composite": 80 - i,
             "rank": i + 1, "snap": _ctx()["snap"]} for i in range(n)]


ALL_ENTER = {s["key"]: "enter" for s in AGENT_SPECS}


def _run(decisions, scores=None, risk_tags=None):
    return run_debate(ScriptedPanel(decisions, scores, risk_tags), _cands(), lambda sym: _ctx(), {})


class TestDebate(unittest.TestCase):
    def test_quorum_thresholds(self):
        r = _run(ALL_ENTER)[0]
        self.assertEqual((r.final_decision, r.quorum_factor), ("enter", 1.0))
        self.assertEqual(r.tally, {"enter": 5, "wait": 0, "reject": 0})

        four = dict(ALL_ENTER, contrarian="wait")
        r = _run(four)[0]
        self.assertEqual((r.final_decision, r.quorum_factor), ("enter", 0.6))

        three = dict(ALL_ENTER, contrarian="wait", timing="wait")
        r = _run(three)[0]
        self.assertEqual((r.final_decision, r.quorum_factor), ("watch", 0.0))

        two = dict(ALL_ENTER, contrarian="wait", timing="wait", fundamental="wait")
        r = _run(two)[0]
        self.assertEqual((r.final_decision, r.quorum_factor), ("wait", 0.0))

    def test_risk_veto_caps_or_blocks(self):
        # soft flag (event_risk): size is halved, trade still happens
        tags = {"risk": ["event_risk"]}
        r = _run(ALL_ENTER, risk_tags=tags)[0]
        self.assertEqual(r.risk_veto, "event_risk")
        self.assertEqual((r.final_decision, r.quorum_factor), ("enter", 0.5))   # 5/5 -> half size

        four = dict(ALL_ENTER, contrarian="wait")
        r = _run(four, risk_tags=tags)[0]
        self.assertEqual((r.final_decision, r.quorum_factor), ("enter", 0.3))   # 4/5 -> 0.6 * 0.5

        # hard veto (volatility, risk votes reject): the trade is blocked
        hard = dict(four, risk="reject")
        r = _run(hard, risk_tags={"risk": ["volatility"]})[0]
        self.assertEqual(r.risk_veto, "volatility")
        self.assertEqual((r.final_decision, r.quorum_factor), ("watch", 0.0))

        # a reject without a risk tag is just a vote, not a veto
        r = _run(dict(ALL_ENTER, risk="reject"))[0]
        self.assertIsNone(r.risk_veto)
        self.assertEqual((r.final_decision, r.quorum_factor), ("enter", 0.6))

    def test_two_rounds_and_revision_notes(self):
        panel = ScriptedPanel({s["key"]: ["reject", "enter"] for s in AGENT_SPECS})
        res = run_debate(panel, _cands(), lambda sym: _ctx(), {})[0]
        self.assertEqual(res.round1_tally["reject"], 5)
        self.assertEqual(res.tally["enter"], 5)
        self.assertTrue(all(v["response_to"] for v in res.rounds[1].values()))
        self.assertTrue(all(v["response_to"] == "" for v in res.rounds[0].values()))
        self.assertEqual(len(panel.seen_rounds), 10)  # 5 agents x 2 rounds

    def test_entry_kind_and_level_clamping(self):
        # everyone bids far above the market -> breakout
        panel = ScriptedPanel(ALL_ENTER)
        orig = panel.opinion

        def op(spec, ctx, round1=None):
            o = orig(spec, ctx, round1)
            o.entry_price = 110.0
            o.stop_loss = 10.0     # absurdly wide -> clamped to 12% below entry
            o.target_price = 111.0  # too close -> floored at +4%
            return o
        panel.opinion = op
        r = run_debate(panel, _cands(), lambda sym: _ctx(100.0), {})[0]
        self.assertEqual(r.entry_kind, "breakout")
        self.assertAlmostEqual(r.stop_loss, 110.0 * 0.88, places=2)
        self.assertAlmostEqual(r.target_price, 110.0 * 1.04, places=2)

        # everyone bids below the market -> pullback limit
        panel2 = ScriptedPanel(ALL_ENTER)
        orig2 = panel2.opinion

        def op2(spec, ctx, round1=None):
            o = orig2(spec, ctx, round1)
            o.entry_price = 90.0
            return o
        panel2.opinion = op2
        r = run_debate(panel2, _cands(), lambda sym: _ctx(100.0), {})[0]
        self.assertEqual(r.entry_kind, "pullback")

    def test_narrative_mentions_panel_facts(self):
        r = _run(ALL_ENTER)[0]
        self.assertIn("5 of 5", r.headline)
        self.assertIn("panel", r.narrative.lower())
        self.assertTrue(r.narrative.endswith("."))


if __name__ == "__main__":
    unittest.main()