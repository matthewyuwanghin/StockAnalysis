"""Five AI reviewer personas + the two interchangeable panel backends.

Backends
--------
* ``HeuristicPanel`` (default, offline, deterministic): every persona scores the
  same market snapshot through a *different lens* (trend / fundamentals / risk /
  contrarian / timing) and emits a structured opinion with numbers, levels and
  a short natural-language thesis.  This keeps the demo runnable with zero API
  keys while preserving the shape of a real LLM debate.
* ``LLMPanel`` (optional): sends the same snapshot to any OpenAI-compatible
  ``/chat/completions`` endpoint (OpenAI, DeepSeek, Moonshot, Ollama, vLLM ...).
  Configure with QUORUM_LLM_BASE_URL / QUORUM_LLM_API_KEY / QUORUM_LLM_MODEL.
  On any error it falls back to the heuristic opinion for that agent, so a
  flaky endpoint never breaks the daily run.

Both backends return the same ``Opinion`` objects, so the debate / quorum /
portfolio layers do not care which one produced them.
"""
from __future__ import annotations

import json
import math
import os
import re
import statistics
import urllib.error
import urllib.request
from dataclasses import dataclass, field, asdict
from typing import Optional

# --------------------------------------------------------------------------- #
# opinion model
# --------------------------------------------------------------------------- #
@dataclass
class Opinion:
    agent: str
    name: str
    decision: str                 # "enter" | "wait" | "reject"
    confidence: int               # 0..100
    score: float                  # -1..1, internal lens score
    entry_price: float
    stop_loss: float
    target_price: float
    position_size_pct: float      # hint only; the sizing engine has the final say
    bull_case: str
    bear_case: str
    invalidation: str
    tags: list[str] = field(default_factory=list)
    response_to: str = ""         # round-2: which argument moved this agent
    revision_delta: float = 0.0   # round-2: score change vs round 1
    round: int = 1

    def to_dict(self) -> dict:
        return asdict(self)


AGENT_SPECS: list[dict] = [
    {
        "key": "trend", "name": "Trend Analyst",
        "lens": "Trend, moving-average stack, breakouts, MACD momentum",
        "prompt": ("You are a trend-following technical analyst. You care about the moving-average "
                   "stack (20/50/200), 20-day breakouts, MACD histogram and 5-day momentum. "
                   "You want confirmation, not anticipation: you would rather pay up for a "
                   "confirmed breakout than buy a falling knife."),
    },
    {
        "key": "fundamental", "name": "Fundamental Analyst",
        "lens": "Growth, margins, valuation, analyst target, earnings calendar",
        "prompt": ("You are a fundamental analyst. You weigh revenue/EPS growth, net margin, "
                   "forward P/E versus growth, analyst price targets and proximity to earnings. "
                   "You refuse to overpay for multiple expansion and you flag event risk."),
    },
    {
        "key": "risk", "name": "Risk Manager",
        "lens": "Volatility, drawdown, extension, position sizing, event risk",
        "prompt": ("You are the risk manager. You do not predict returns; you size and veto. "
                   "You compute ATR%, 60-day drawdown, extension above the 20-day mean, whether "
                   "the stop distance fits the risk budget, and whether earnings fall inside the "
                   "holding window. You hold a veto over full size."),
    },
    {
        "key": "contrarian", "name": "Contrarian",
        "lens": "Crowding, overextension, valuation, what the market is missing",
        "prompt": ("You are the designated bear / contrarian. You argue against the crowd: "
                   "overextension above the 20-day mean, hot 20-day returns, RSI extremes, "
                   "rich multiples. You like washed-out quality and hate chasing strength."),
    },
    {
        "key": "timing", "name": "Timing Analyst",
        "lens": "Entry location, volume confirmation, room to run, is it too late?",
        "prompt": ("You are the timing specialist. You judge where price sits versus support "
                   "(20-day mean, ATR multiples), whether volume confirms the move, how much "
                   "room remains to the 52-week high / analyst target, and whether entry is "
                   "chasing. You propose pullback limits when price is extended."),
    },
]

_DECISION_BY_SCORE = lambda s: "enter" if s >= 0.22 else ("reject" if s <= -0.22 else "wait")  # noqa: E731

HARD_VETO_TAGS = {"volatility", "drawdown"}   # risk votes reject -> trade blocked
SOFT_VETO_TAGS = {"event_risk", "sizing"}    # risk votes wait   -> size halved


def _risk_decision(score: float, tags: list[str]) -> str:
    if set(tags) & HARD_VETO_TAGS:
        return "reject"
    if set(tags) & SOFT_VETO_TAGS:
        return "wait"
    return _DECISION_BY_SCORE(score)


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _conf(score: float) -> int:
    return int(round(_clamp(50.0 + 55.0 * abs(score), 35.0, 95.0)))


def _f(x: Optional[float], nd: int = 2, default: str = "n/a") -> str:
    return default if x is None else f"{x:.{nd}f}"


# --------------------------------------------------------------------------- #
# heuristic lenses
# --------------------------------------------------------------------------- #
def _lens_trend(c: dict) -> dict:
    s = c["snap"]
    price, atr = s["price"], s["atr14"] or s["price"] * 0.02
    stack = sum([bool(s["above_sma20"]), bool(s["above_sma50"]), bool(s["above_sma200"])])
    s_stack = (stack - 1.5) / 1.5
    hi20 = s["high_20d_prior"] or price
    ratio = price / hi20
    s_break = _clamp((ratio - 0.97) / 0.05)
    s_macd = _clamp((s["macd_hist"] or 0.0) / max(0.35 * atr, 1e-9))
    s_ret5 = _clamp((s["ret_5d_pct"] or 0.0) / 6.0)
    vr = s["vol_ratio"]
    s_vol = 0.6 if (vr is not None and vr >= 0.9) else -0.6
    score = 0.30 * s_stack + 0.25 * s_break + 0.20 * s_macd + 0.15 * s_ret5 + 0.10 * s_vol

    if ratio >= 0.995:
        entry = price * 1.002
    else:
        entry = hi20 * 1.002
    stop = price - 2.0 * atr
    target = entry + 2.5 * (entry - stop)
    bull = (f"Stack {stack}/3 above price; MACD histogram {s['macd_hist']:+.2f} and 5-day "
            f"{s['ret_5d_pct']:+.1f}% confirm the trend is still expanding.")
    bear = (f"Price is {(ratio - 1) * 100:+.1f}% versus the 20-day high; a failed breakout "
            f"here would hand back to {stop:.2f}.")
    return dict(score=score, entry=entry, stop=stop, target=target,
                bull_case=bull, bear_case=bear,
                invalidation=f"Daily close below {stop:.2f} (2 ATR under spot) breaks the trend thesis.")


def _lens_fundamental(c: dict) -> dict:
    s, f = c["snap"], c.get("fund") or {}
    price, atr = s["price"], s["atr14"] or s["price"] * 0.02
    rev, eps = f.get("rev_growth_yoy", 0.0), f.get("eps_growth_yoy", 0.0)
    pe, margin = f.get("fwd_pe", 25.0), f.get("net_margin", 10.0)
    tgt = f.get("analyst_target")
    upside = (tgt / price - 1.0) if tgt else 0.0
    s_growth = _clamp(((rev + eps) / 2.0) / 25.0)
    s_margin = _clamp((margin - 12.0) / 18.0)
    s_value = -_clamp((pe - 30.0) / 16.0)
    s_upside = _clamp(upside / 0.20)
    earn_in = c.get("earnings_in_sessions")
    event = earn_in is not None and earn_in <= 5
    score = (0.30 * s_growth + 0.20 * s_margin + 0.20 * s_value + 0.20 * s_upside
             + 0.10 * (-1.0 if event else 0.3))

    stop = price - 2.0 * atr
    if tgt and tgt > price * 1.02:
        target = min(tgt, price + 3.0 * (price - stop))
    else:
        target = price + 2.0 * (price - stop)
    bull = (f"Revenue {rev:+.0f}% and EPS {eps:+.0f}% y/y with a {margin:.0f}% net margin; "
            f"analyst target {tgt:.0f} implies {upside * 100:+.0f}%.")
    bear = (f"{pe:.0f}x forward earnings leaves little room for disappointment"
            + (f", and earnings land in {earn_in} session(s)." if event else "."))
    return dict(score=score, entry=price, stop=stop, target=target,
                bull_case=bull, bear_case=bear,
                invalidation=f"Thesis broken if price closes below {stop:.2f} or guidance disappoints.")


def _lens_risk(c: dict) -> dict:
    s = c["snap"]
    price, atr = s["price"], s["atr14"] or s["price"] * 0.02
    atr_pct = s["atr_pct"] or 2.0
    dd = s["max_drawdown_60d_pct"] if s["max_drawdown_60d_pct"] is not None else 0.0
    sma20 = s["sma20"] or price
    ext = price / sma20 - 1.0
    stop_dist = 2.2 * atr / price
    risk_budget = c.get("risk_budget_usd", 100.0)
    max_pos = c.get("max_pos_usd", 2500.0)
    afford = risk_budget / max(stop_dist, 1e-6) <= max_pos
    s_fit = 1.0 if afford else -1.0

    s_atr = _clamp((5.5 - atr_pct) / 3.7)
    s_dd = _clamp((dd + 35.0) / 25.0)
    s_ext = -_clamp(ext / 0.08)
    score = 0.35 * s_atr + 0.25 * s_dd + 0.20 * s_ext + 0.20 * s_fit

    earn_in = c.get("earnings_in_sessions")
    tags: list[str] = []
    if earn_in is not None and earn_in <= 3:
        tags.append("event_risk")
    if atr_pct > 5.5:
        tags.append("volatility")
    if dd < -35.0:
        tags.append("drawdown")
    if not afford:
        tags.append("sizing")

    entry = price
    stop = price - 2.2 * atr
    target = entry + 2.0 * (entry - stop)
    size_hint = _clamp(risk_budget / max(stop_dist, 1e-6) / max(c.get("equity", 10000.0), 1.0), 0.0, 1.0) * 100.0
    if tags:
        decision_note = "veto: " + ", ".join(tags)
        bear = (f"ATR {atr_pct:.1f}%/day and 60-day drawdown {dd:.0f}% leave a stop "
                f"{stop_dist * 100:.1f}% away ({decision_note}).")
        bull = f"Risk budget supports {size_hint:.0f}% of equity at this stop distance."
    else:
        bear = f"Volatility is contained (ATR {atr_pct:.1f}%) but the stop still sits {stop_dist * 100:.1f}% away."
        bull = (f"Clean risk profile: ATR {atr_pct:.1f}%, drawdown {dd:.0f}%, extension {ext * 100:+.1f}% "
                f"vs SMA20; risk budget fits inside the position cap.")
    return dict(score=score, entry=entry, stop=stop, target=target,
                bull_case=bull, bear_case=bear,
                invalidation=f"Hard stop {stop:.2f}; no averaging down, no widening stops.",
                tags=tags, size_hint=size_hint, veto=bool(tags))


def _lens_contrarian(c: dict) -> dict:
    s, f = c["snap"], c.get("fund") or {}
    price, atr = s["price"], s["atr14"] or s["price"] * 0.02
    sma20 = s["sma20"] or price
    ext = price / sma20 - 1.0
    s_ext = _clamp(ext / 0.08)
    s_hot = _clamp((s["ret_20d_pct"] or 0.0) / 20.0)
    s_rsi = _clamp(((s["rsi14"] or 50.0) - 55.0) / 20.0)
    s_val = _clamp((f.get("fwd_pe", 30.0) - 30.0) / 15.0)
    score = -(0.40 * s_ext + 0.25 * s_hot + 0.20 * s_rsi + 0.15 * s_val)

    entry = price
    stop = price - 2.0 * atr
    target = entry + 2.5 * (entry - stop)
    washed = (f"Sentiment is washed out: {s['ret_20d_pct']:+.1f}% over 20 sessions, RSI {s['rsi14']:.0f}, "
              f"price {ext * 100:+.1f}% versus its 20-day mean - no crowding premium to pay.")
    crowded = (f"Price is {ext * 100:+.1f}% above its 20-day mean after a {s['ret_20d_pct']:+.1f}% "
               f"20-day run (RSI {s['rsi14']:.0f}); the crowd is already paid.")
    return dict(score=score, entry=entry, stop=stop, target=target,
                bull_case=washed, bear_case=crowded,
                invalidation=f"Bear case invalidated on a daily close above {s['high_20d_prior'] or price:.2f}.")


def _lens_timing(c: dict) -> dict:
    s = c["snap"]
    price, atr = s["price"], s["atr14"] or s["price"] * 0.02
    sma20 = s["sma20"] or price
    d_atr = (price - sma20) / max(atr, 1e-9)
    s_entry = _clamp(1.0 - abs(d_atr - 0.5) / 2.0)
    vr = s["vol_ratio"]
    if vr is None:
        s_vol = 0.0
    elif 0.9 <= vr <= 1.8:
        s_vol = 1.0
    elif vr > 2.5 or vr < 0.6:
        s_vol = -0.5
    else:
        s_vol = 0.2
    ret5 = s["ret_5d_pct"] or 0.0
    s_fresh = _clamp(ret5 / 5.0) - (0.5 if ret5 > 8.0 else 0.0)
    room = ((c.get("high_52w") or price * 1.05) / price - 1.0)
    s_room = _clamp(room / 0.15)

    score = 0.35 * s_entry + 0.25 * s_vol + 0.20 * s_fresh + 0.20 * s_room

    if d_atr > 3.0:
        entry = sma20 * 1.005           # buy the pullback, not the chase
    else:
        entry = price
    stop = entry - 1.8 * atr
    target = entry + 2.5 * (entry - stop)
    near = (f"Price sits {d_atr:.1f} ATR above the 20-day mean with volume at "
            f"{_f(vr, 2, '1.0')}x average - a normal, buyable location.")
    far = (f"Price is {d_atr:.1f} ATR above the 20-day mean; entry here is chasing. "
           f"Preferred pullback level {entry:.2f}.")
    return dict(score=score, entry=entry, stop=stop, target=target,
                bull_case=near, bear_case=far,
                invalidation=f"Setup void if price closes back below {min(stop, sma20):.2f}.")


_LENSES = {
    "trend": _lens_trend,
    "fundamental": _lens_fundamental,
    "risk": _lens_risk,
    "contrarian": _lens_contrarian,
    "timing": _lens_timing,
}


class HeuristicPanel:
    """Deterministic offline stand-in for an LLM panel."""

    name = "heuristic"

    def __init__(self) -> None:
        self.specs = AGENT_SPECS

    def opinion(self, spec: dict, ctx: dict, round1: Optional[dict[str, Opinion]] = None) -> Opinion:
        lens = _LENSES[spec["key"]]
        out = lens(ctx)
        score = float(out["score"])
        tags = list(out.get("tags", []))
        decision = _risk_decision(score, tags) if spec["key"] == "risk" else _DECISION_BY_SCORE(score)

        response_to = ""
        delta = 0.0
        if round1:
            scores = [o.score for o in round1.values()]
            med = statistics.median(scores)
            risk = round1.get("risk")
            contra = round1.get("contrarian")
            # 1) strong outliers drift toward the panel median
            if abs(score - med) > 0.45:
                delta += 0.25 * (med - score)
            # 2) the Risk Manager's tagged veto trims conviction across the panel
            if risk and risk.decision == "reject" and risk.tags and score > 0 and spec["key"] != "risk":
                delta -= 0.30
                response_to = f"Risk Manager veto ({', '.join(risk.tags)}) - trimming conviction."
            # 3) a strongly-argued contrarian case takes a little off the top
            elif contra and contra.decision == "reject" and contra.score <= -0.40 and score > 0.45 and spec["key"] != "contrarian":
                delta -= 0.12
                response_to = "Contrarian crowding argument partly accepted."
            # 4) a clean risk sign-off can rescue a borderline bear
            elif risk and risk.decision == "enter" and score < 0 and spec["key"] != "risk":
                delta += 0.12
                response_to = "Risk Manager cleared the setup; upgrading from reject."
            if not response_to:
                other = max(round1.values(), key=lambda o: abs(o.score - score))
                if other.agent != spec["key"]:
                    quote = other.bear_case if other.decision == "reject" else other.bull_case
                    response_to = f"Engaged with {other.name}: \"{quote}\""
            score = _clamp(score + delta)
            decision = _risk_decision(score, tags) if spec["key"] == "risk" else _DECISION_BY_SCORE(score)

        return Opinion(
            agent=spec["key"], name=spec["name"], decision=decision, confidence=_conf(score),
            score=round(score, 4),
            entry_price=round(out["entry"], 2), stop_loss=round(out["stop"], 2),
            target_price=round(out["target"], 2),
            position_size_pct=round(out.get("size_hint", 0.0), 1),
            bull_case=out["bull_case"], bear_case=out["bear_case"],
            invalidation=out["invalidation"].strip(), tags=tags,
            response_to=response_to, revision_delta=round(delta, 4), round=1 if not round1 else 2,
        )


# --------------------------------------------------------------------------- #
# optional real-LLM backend (OpenAI-compatible /chat/completions)
# --------------------------------------------------------------------------- #
class LLMPanel:
    """Calls an OpenAI-compatible chat endpoint; falls back to heuristic per agent."""

    name = "llm"

    def __init__(self, base_url: Optional[str] = None, api_key: Optional[str] = None,
                 model: Optional[str] = None, timeout: float = 40.0) -> None:
        self.base_url = (base_url or os.environ.get("QUORUM_LLM_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("QUORUM_LLM_API_KEY", "")
        self.model = model or os.environ.get("QUORUM_LLM_MODEL", "")
        self.timeout = timeout
        self.specs = AGENT_SPECS
        self._fallback = HeuristicPanel()
        self.errors: list[str] = []

    @property
    def available(self) -> bool:
        return bool(self.base_url and self.model)

    # -- transport ---------------------------------------------------------- #
    def _chat(self, system: str, user: str) -> Optional[dict]:
        if not self.available:
            return None
        payload = {
            "model": self.model,
            "temperature": 0.3,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode())
            content = body["choices"][0]["message"]["content"]
            return _extract_json(content)
        except Exception as exc:  # noqa: BLE001 - never break the daily run
            self.errors.append(f"{type(exc).__name__}: {exc}")
            return None

    # -- prompts ------------------------------------------------------------ #
    @staticmethod
    def _user_prompt(spec: dict, ctx: dict, round1: Optional[dict[str, Opinion]]) -> str:
        s = ctx["snap"]
        f = ctx.get("fund") or {}
        lines = [
            f"Ticker: {ctx['symbol']} ({ctx.get('name', '')}) [{ctx.get('sector', '')}]",
            f"As of {s['date']} close. Price {s['price']}, 1D {s['change_1d_pct']:+.2f}%, "
            f"5D {s['ret_5d_pct']:+.2f}%, 20D {s['ret_20d_pct']:+.2f}%, 60D {s['ret_60d_pct']:+.2f}%",
            f"SMA20 {s['sma20']} / SMA50 {s['sma50']} / SMA200 {s['sma200']}; "
            f"RSI14 {s['rsi14']}; MACD hist {s['macd_hist']}; ATR14 {s['atr14']} ({s['atr_pct']}%)",
            f"20d prior high {s['high_20d_prior']}; 10d prior low {s['low_10d_prior']}; "
            f"52w high {c.get('high_52w')}; 60d max drawdown {s['max_drawdown_60d_pct']}%",
            f"Volume {s['vol_ratio']}x 20d avg; 20d realized vol {s['realized_vol_20d_pct']}%",
            f"Fundamentals: rev growth {f.get('rev_growth_yoy')}% y/y, EPS growth {f.get('eps_growth_yoy')}%, "
            f"fwd P/E {f.get('fwd_pe')}, net margin {f.get('net_margin')}%, analyst target {f.get('analyst_target')}, "
            f"next earnings in {ctx.get('earnings_in_sessions')} session(s)",
            f"Portfolio: equity ${ctx.get('equity', 0):,.0f}, cash ${ctx.get('cash', 0):,.0f}, "
            f"risk budget/trade ${ctx.get('risk_budget_usd', 0):,.0f}, max position ${ctx.get('max_pos_usd', 0):,.0f}, "
            f"risk level {ctx.get('risk_level')}/10",
        ]
        if round1:
            lines.append("Round-1 panel (you may revise, but say which argument moved you):")
            for o in round1.values():
                lines.append(f"- {o.name}: {o.decision.upper()} conf {o.confidence} | bull: {o.bull_case} | bear: {o.bear_case}")
        lines.append(
            'Reply with ONE JSON object only: {"decision":"enter|wait","confidence":0-100,'
            '"entry_price":number,"stop_loss":number,"target_price":number,"position_size_pct":number,'
            '"bull_case":"...","bear_case":"...","invalidation":"...","response_to":"..." }'
        )
        return "\n".join(lines)

    _SYSTEM_TMPL = (
        "You are one reviewer on a five-person AI investment panel that debates US stocks "
        "before a simulated portfolio trades them. Be specific and numeric, cite the data above, "
        "never invent prices, and keep each text field under 30 words. Decide: enter (actionable now), "
        "wait (no edge yet), or reject (do not own). You may not use hindsight: only the data given exists.\n"
    )

    def opinion(self, spec: dict, ctx: dict, round1: Optional[dict[str, Opinion]] = None) -> Opinion:
        system = self._SYSTEM_TMPL + spec["prompt"]
        data = self._chat(system, self._user_prompt(spec, ctx, round1))
        fb = self._fallback.opinion(spec, ctx, round1)
        if not data:
            fb.response_to = fb.response_to or "(LLM unavailable - heuristic opinion)"
            return fb
        try:
            decision = str(data.get("decision", "")).lower()
            if decision not in ("enter", "wait", "reject"):
                raise ValueError("bad decision")
            score = {"enter": 0.6, "wait": 0.0, "reject": -0.6}[decision]
            if round1:
                prev = next((o for o in round1.values() if o.agent == spec["key"]), None)
                delta = 0.0 if prev is None else round(score - prev.score, 4)
            else:
                delta = 0.0
            return Opinion(
                agent=spec["key"], name=spec["name"], decision=decision,
                confidence=int(_clamp(float(data.get("confidence", 60)), 0, 100)),
                score=score,
                entry_price=float(data.get("entry_price") or ctx["snap"]["price"]),
                stop_loss=float(data.get("stop_loss") or ctx["snap"]["price"] * 0.95),
                target_price=float(data.get("target_price") or ctx["snap"]["price"] * 1.1),
                position_size_pct=float(data.get("position_size_pct") or 0),
                bull_case=str(data.get("bull_case", ""))[:300],
                bear_case=str(data.get("bear_case", ""))[:300],
                invalidation=str(data.get("invalidation", ""))[:200],
                tags=list(data.get("tags", [])),
                response_to=str(data.get("response_to", ""))[:240],
                revision_delta=delta, round=1 if not round1 else 2,
            )
        except Exception as exc:  # noqa: BLE001
            self.errors.append(f"{spec['key']}: {type(exc).__name__}: {exc}")
            fb.response_to = fb.response_to or "(LLM output unusable - heuristic opinion)"
            return fb


def _extract_json(text: str) -> Optional[dict]:
    """Pull the first JSON object out of an LLM reply (handles code fences)."""
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def make_panel(mode: str = "auto"):
    """Build a panel: 'heuristic', 'llm' or 'auto' (llm if env configured)."""
    if mode == "heuristic":
        return HeuristicPanel()
    llm = LLMPanel()
    if mode == "llm" or (mode == "auto" and llm.available):
        return llm
    return HeuristicPanel()