"""Two-round AI debate + quorum aggregation.

Protocol
--------
Round 1  every agent sees only the market snapshot -> independent vote.
Round 2  every agent sees the round-1 table and may revise (with a note saying
         which argument moved them).
Tally    final-round decisions are counted per candidate.
Quorum   5/5 enter -> full size (x1.0)
         4/5 enter -> 60% size
         3/5 enter -> no trade, status "watch" (wait for confirmation)
         <=2/5     -> no trade, status "wait"
Veto     the Risk Manager's tags constrain size even when the panel is bullish:
         hard tags (volatility / drawdown, risk votes reject) block the trade;
         soft tags (event_risk / sizing, risk votes wait) halve the size.
Levels   entry / stop / target are medians across the agents that voted enter
         (all agents if nobody did), then clamped into sane bands.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Callable, Optional

from .agents import Opinion

_SECTOR_PHRASE = {
    "Payments": "payment-volume",
    "Semiconductors": "AI compute",
    "Software": "subscription and AI-backlog",
    "Communication": "advertising and cloud",
    "Consumer Discretionary": "consumer-spending",
    "Consumer Tech": "device and services",
    "Financials": "credit and capital-markets",
    "Healthcare": "pipeline",
    "Consumer Staples": "staple",
    "Industrials": "freight and mobility",
}


@dataclass
class DebateResult:
    symbol: str
    name: str
    sector: str
    composite: float
    rank: int
    snap: dict
    rounds: list[dict[str, dict]]          # [round1, round2], each {agent: opinion dict}
    round1_tally: dict
    tally: dict
    final_decision: str                    # enter | watch | wait
    quorum_factor: float
    entry_trigger: float
    entry_kind: str                        # market | breakout | pullback
    stop_loss: float
    target_price: float
    risk_veto: Optional[str]
    headline: str
    narrative: str

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol, "name": self.name, "sector": self.sector,
            "composite": self.composite, "rank": self.rank,
            "price": self.snap["price"], "change_1d_pct": self.snap["change_1d_pct"],
            "ret_5d_pct": self.snap["ret_5d_pct"], "ret_20d_pct": self.snap["ret_20d_pct"],
            "atr_pct": self.snap["atr_pct"], "rsi14": self.snap["rsi14"],
            "rounds": self.rounds,
            "round1_tally": self.round1_tally, "tally": self.tally,
            "final_decision": self.final_decision, "quorum_factor": self.quorum_factor,
            "entry_trigger": round(self.entry_trigger, 2), "entry_kind": self.entry_kind,
            "stop_loss": round(self.stop_loss, 2), "target_price": round(self.target_price, 2),
            "risk_veto": self.risk_veto, "headline": self.headline, "narrative": self.narrative,
        }


def _tally(round_ops: dict[str, Opinion]) -> dict:
    t = {"enter": 0, "wait": 0, "reject": 0}
    for o in round_ops.values():
        t[o.decision] = t.get(o.decision, 0) + 1
    return t


def _headline(tally: dict, decision: str) -> str:
    word = {"enter": "Enter", "watch": "Watch", "wait": "Wait"}[decision]
    return f"{tally['enter']} of 5 · {word}"


def _narrative(win: "DebateResult", results: list["DebateResult"]) -> str:
    s = win.snap
    r5 = s.get("ret_5d_pct") or 0.0
    l2 = s.get("last_two_close_pct")
    phrase = _SECTOR_PHRASE.get(win.sector, "fundamental")
    bits: list[str] = []
    bits.append(f"{win.name} {'gained' if r5 >= 0 else 'slipped'} {abs(r5):.2f}% in five sessions.")
    if l2 is not None:
        if l2 < 0:
            bits.append(f"The last two closes slipped just {abs(l2):.2f}% combined.")
        else:
            bits.append(f"The last two closes added {l2:.2f}% combined.")

    others = [r for r in results if r.symbol != win.symbol]
    if win.tally["enter"] == 5 and not win.risk_veto:
        cmp_bits = ""
        if others:
            med_atr = statistics.median([o.snap["atr_pct"] or 99.0 for o in others])
            if (s.get("atr_pct") or 99.0) < med_atr:
                cmp_bits = (f" and a smaller downside than the other ideas "
                            f"(ATR {s['atr_pct']:.1f}% vs {med_atr:.1f}%)")
        bits.append(f"The panel judged that pause acceptable given {phrase} growth{cmp_bits}.")
        # acknowledge if the winner was not the momentum leader (only when it matters)
        if others:
            leader = max([win] + others, key=lambda r: r.snap.get("ret_20d_pct") or -99)
            gap = (leader.snap.get("ret_20d_pct") or 0) - (s.get("ret_20d_pct") or 0)
            if leader.symbol != win.symbol and gap >= 3.0 and (leader.snap.get("ret_20d_pct") or 0) > 0:
                bits.append(f"It lagged {leader.name} over 20 sessions "
                            f"({s.get('ret_20d_pct', 0):+.1f}% vs {leader.snap.get('ret_20d_pct', 0):+.1f}%), "
                            f"which the panel preferred to a chase.")
    elif win.tally["enter"] == 4:
        bits.append("Four of five reviewers backed entry; the split keeps size at 60% of normal.")
        if win.risk_veto:
            bits.append(f"Risk manager veto ({win.risk_veto}) caps it further.")
    elif win.risk_veto:
        bits.append(f"Risk manager veto ({win.risk_veto}) blocks full size - no trade today.")
    elif win.tally["enter"] == 3:
        bits.append("Three of five is not a quorum - the idea stays on watch until it confirms.")
    else:
        top_bear = ""
        r2 = win.rounds[-1]
        bears = [o for o in r2.values() if o["decision"] == "reject"]
        if bears:
            top_bear = f" {bears[0]['name']}: \"{bears[0]['bear_case']}\""
        bits.append(f"The panel could not build a majority ({win.tally['enter']}/5 enter).{top_bear}")
    return " ".join(bits)


def run_debate(panel, candidates: list[dict], ctx_for: Callable[[str], dict],
               cfg: dict) -> list[DebateResult]:
    """Run the full 2-round debate over `candidates` (already ranked)."""
    results: list[DebateResult] = []
    for cand in candidates:
        sym = cand["symbol"]
        ctx = ctx_for(sym)
        r1: dict[str, Opinion] = {}
        r2: dict[str, Opinion] = {}
        for spec in panel.specs:
            r1[spec["key"]] = panel.opinion(spec, ctx)
        for spec in panel.specs:
            r2[spec["key"]] = panel.opinion(spec, ctx, r1)

        t1, t2 = _tally(r1), _tally(r2)
        n_enter = t2["enter"]
        if n_enter >= 5:
            factor, decision = 1.0, "enter"
        elif n_enter == 4:
            factor, decision = 0.6, "enter"
        elif n_enter == 3:
            factor, decision = 0.0, "watch"
        else:
            factor, decision = 0.0, "wait"

        risk = r2.get("risk")
        veto = None
        if risk is not None and risk.tags:
            hard = bool(set(risk.tags) & {"volatility", "drawdown"})
            veto = ", ".join(risk.tags)
            if decision == "enter":
                if hard and risk.decision == "reject":
                    factor, decision = 0.0, "watch"   # hard veto blocks the trade
                else:
                    factor *= 0.5                     # soft flag halves the size

        enterers = [o for o in r2.values() if o.decision == "enter"] or list(r2.values())
        price = cand["snap"]["price"]
        entry = statistics.median([o.entry_price for o in enterers])
        stop = statistics.median([o.stop_loss for o in enterers])
        target = statistics.median([o.target_price for o in enterers])
        # keep levels sane relative to the (median) entry
        stop = min(stop, entry * 0.985)
        stop = max(stop, entry * 0.88)
        target = max(target, entry * 1.04)
        if entry > price * 1.005:
            kind = "breakout"
        elif entry < price * 0.995:
            kind = "pullback"
        else:
            kind = "market"

        res = DebateResult(
            symbol=sym, name=cand["name"], sector=cand["sector"],
            composite=cand["composite"], rank=cand["rank"], snap=cand["snap"],
            rounds=[{k: o.to_dict() for k, o in r1.items()},
                    {k: o.to_dict() for k, o in r2.items()}],
            round1_tally=t1, tally=t2, final_decision=decision, quorum_factor=factor,
            entry_trigger=entry, entry_kind=kind, stop_loss=stop, target_price=target,
            risk_veto=veto, headline=_headline(t2, decision), narrative="",
        )
        results.append(res)

    # narrative needs the whole panel for cross-candidate comparisons
    winner = max(results, key=lambda r: (r.tally["enter"], r.composite)) if results else None
    for r in results:
        r.narrative = _narrative(r, results)
        if winner is not None and r.symbol == winner.symbol and r.final_decision == "enter":
            r.narrative = _narrative(r, results)
    return results