"""Paper-trading portfolio: sizing, resting orders, fills, exits, mark-to-market.

Conventions
-----------
* All money is USD.  HKD figures are display-only (config `usd_hkd`).
* Every fill pays `slippage_bps` per side (default 5 bps) - the demo refuses to
  pretend that paper fills are free.
* Orders created after a session's close rest until the NEXT session:
    market    -> filled at next open
    breakout  -> filled when a later session's high trades at/above the trigger
                 (at the trigger, or at the open if it gaps through)
    pullback  -> filled when a later session's low trades at/below the trigger
* Exits are checked before entries each session; if stop and target are both
  touched in one bar the stop wins (pessimistic, gap-aware).
* One position per symbol, no pyramiding, no averaging down.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

MIN_ORDER_USD = 100.0


# --------------------------------------------------------------------------- #
# sizing
# --------------------------------------------------------------------------- #
def risk_multiplier(level: int | float) -> float:
    """Risk level 1..10 -> 0.2x .. 2.0x (5 = balanced = 1.0x)."""
    return float(level) / 5.0


def max_position_pct(level: int | float) -> float:
    """Single-name cap: 13% at level 1 ... 25% at level 5 ... 40% at level 10."""
    return min(0.40, 0.10 + 0.03 * float(level))


def size_position(equity: float, cash: float, entry: float, stop: float,
                  quorum_factor: float, cfg: dict, n_positions: int = 0) -> dict:
    """Position size = min(risk budget, single-name cap, quorum size, cash)."""
    level = cfg["risk_level"]
    mult = risk_multiplier(level)
    risk_per_trade = cfg["base_risk_pct"] * mult
    cap_pct = max_position_pct(level)
    risk_budget = equity * risk_per_trade
    stop_dist = max((entry - stop) / entry, 0.005) if entry > 0 else 0.05
    by_risk = risk_budget / stop_dist
    by_cap = equity * cap_pct
    by_quorum = equity * cfg["base_position_pct"] * quorum_factor * mult
    candidates = {"risk budget": by_risk, "position cap": by_cap,
                  "quorum size": by_quorum, "cash": max(cash, 0.0)}
    binding = min(candidates, key=lambda k: candidates[k])
    size = max(min(candidates.values()), 0.0)
    return {
        "size_usd": round(size, 2), "binding": binding,
        "risk_budget_usd": round(risk_budget, 2), "stop_dist_pct": round(stop_dist * 100, 2),
        "by_risk": round(by_risk, 2), "by_cap": round(by_cap, 2), "by_quorum": round(by_quorum, 2),
        "max_pos_pct": round(cap_pct * 100, 1), "risk_per_trade_pct": round(risk_per_trade * 100, 2),
        "quorum_factor": quorum_factor, "risk_level": level,
    }


# --------------------------------------------------------------------------- #
# portfolio
# --------------------------------------------------------------------------- #
class Portfolio:
    def __init__(self, cfg: dict, state: Optional[dict] = None) -> None:
        self.cfg = dict(cfg)
        if state:
            self.state = state
        else:
            self.reset(cfg)

    # -- lifecycle ---------------------------------------------------------- #
    def reset(self, cfg: Optional[dict] = None) -> dict:
        if cfg:
            self.cfg = dict(cfg)
        self.state = {
            "cash": float(self.cfg["principal_usd"]),
            "start_equity": float(self.cfg["principal_usd"]),
            "realized_pnl": 0.0,
            "slippage_paid": 0.0,
            "positions": {},
            "orders": [],
            "equity_history": [],
            "trades": [],
            "last_session": None,
            "next_order_id": 1,
        }
        return self.state

    @property
    def slip(self) -> float:
        return float(self.cfg.get("slippage_bps", 5.0)) / 10000.0

    # -- valuation ---------------------------------------------------------- #
    def holdings_value(self, prices: dict[str, float]) -> float:
        return sum(p["shares"] * prices.get(sym, p["avg_cost"])
                   for sym, p in self.state["positions"].items())

    def equity(self, prices: dict[str, float]) -> float:
        return self.state["cash"] + self.holdings_value(prices)

    # -- exits -------------------------------------------------------------- #
    def check_exits(self, session: date, bars: dict[str, dict], journal) -> list[dict]:
        closed: list[dict] = []
        for sym in list(self.state["positions"].keys()):
            pos = self.state["positions"][sym]
            bar = bars.get(sym)
            if not bar:
                continue
            exit_px, reason = None, None
            if bar["low"] <= pos["stop_loss"]:
                exit_px, reason = min(bar["open"], pos["stop_loss"]), "stop"
            elif bar["high"] >= pos["target_price"]:
                exit_px, reason = max(bar["open"], pos["target_price"]), "target"
            if exit_px is None:
                continue
            trade = self._close(sym, exit_px, session, reason, journal)
            closed.append(trade)
        return closed

    def _close(self, sym: str, px: float, session: date, reason: str, journal) -> dict:
        pos = self.state["positions"].pop(sym)
        slip = self.slip
        fill = px * (1.0 - slip)
        proceeds = fill * pos["shares"]
        cost = pos["avg_cost"] * pos["shares"]
        pnl = proceeds - cost
        self.state["cash"] += proceeds
        self.state["realized_pnl"] += pnl
        self.state["slippage_paid"] += px * slip * pos["shares"]
        risk_usd = max((pos["avg_cost"] - pos["stop_loss"]) * pos["shares"], 1e-9)
        trade = {
            "symbol": sym, "sector": pos.get("sector"), "shares": pos["shares"],
            "entry_price": round(pos["avg_cost"], 2), "exit_px": round(px, 2),
            "exit_fill": round(fill, 2), "entry_date": pos["opened_session"],
            "exit_date": session.isoformat(), "reason": reason,
            "pnl": round(pnl, 2), "pnl_pct": round((fill / pos["avg_cost"] - 1.0) * 100.0, 2),
            "r_multiple": round(pnl / risk_usd, 2),
            "bars_held": pos.get("bars_held", 0),
        }
        self.state["trades"].append(trade)
        if journal:
            journal.add(session.isoformat(), "exit",
                        f"Exited {sym} {pos['shares']} sh @ {px:.2f} ({reason}) -> "
                        f"P&L {pnl:+.2f} USD ({trade['r_multiple']:+.2f}R)",
                        symbol=sym, price=round(px, 2), pnl=round(pnl, 2), reason=reason)
        return trade

    # -- resting orders ----------------------------------------------------- #
    def process_orders(self, session: date, bars: dict[str, dict], journal) -> list[dict]:
        keep: list[dict] = []
        filled: list[dict] = []
        slip = self.slip
        for o in self.state["orders"]:
            sym = o["symbol"]
            bar = bars.get(sym)
            if bar is None:
                keep.append(o)
                continue
            px: Optional[float] = None
            cancel_reason = None
            if o["kind"] == "market":
                px = bar["open"]
            elif o["kind"] == "breakout":
                if bar["high"] >= o["trigger"]:
                    px = max(bar["open"], o["trigger"])
                elif bar["close"] < o["trigger"] * 0.97:
                    cancel_reason = "price fell 3% below trigger"
            elif o["kind"] == "pullback":
                if bar["low"] <= o["trigger"]:
                    px = min(bar["open"], o["trigger"])
                elif bar["close"] > o["trigger"] * 1.04:
                    cancel_reason = "pullback never came (price ran 4% away)"

            if cancel_reason:
                if journal:
                    journal.add(session.isoformat(), "cancel",
                                f"Cancelled {o['kind']} order {sym} @ {o['trigger']:.2f}: {cancel_reason}",
                                symbol=sym)
                continue
            if px is None:
                if session.isoformat() >= o["expires_session"]:
                    if journal:
                        journal.add(session.isoformat(), "cancel",
                                    f"Cancelled {o['kind']} order {sym} @ {o['trigger']:.2f}: expired",
                                    symbol=sym)
                    continue
                keep.append(o)
                continue

            # --- try to fill -------------------------------------------------
            if sym in self.state["positions"]:
                if journal:
                    journal.add(session.isoformat(), "cancel",
                                f"Cancelled order {sym}: already held", symbol=sym)
                continue
            if len(self.state["positions"]) >= int(self.cfg["max_positions"]):
                if journal:
                    journal.add(session.isoformat(), "cancel",
                                f"Cancelled order {sym}: portfolio full "
                                f"({self.cfg['max_positions']} positions)", symbol=sym)
                continue
            fill = px * (1.0 + slip)
            shares = int(o["size_usd"] // fill)
            cost = shares * fill
            if shares <= 0 or cost > self.state["cash"]:
                if journal:
                    journal.add(session.isoformat(), "cancel",
                                f"Cancelled order {sym}: insufficient cash "
                                f"(need {cost:,.0f}, have {self.state['cash']:,.0f})", symbol=sym)
                continue

            self.state["cash"] -= cost
            self.state["slippage_paid"] += px * slip * shares
            self.state["positions"][sym] = {
                "symbol": sym, "shares": shares, "avg_cost": round(fill, 4),
                "opened_session": session.isoformat(), "entry_date": session.isoformat(),
                "stop_loss": round(o["stop_loss"], 2), "target_price": round(o["target_price"], 2),
                "entry_kind": o["kind"], "trigger": round(o["trigger"], 2),
                "quorum_factor": o.get("quorum_factor"), "debate_headline": o.get("debate_headline"),
                "sector": o.get("sector"), "risk_usd": round((fill - o["stop_loss"]) * shares, 2),
                "bars_held": 0,
            }
            filled.append(self.state["positions"][sym])
            if journal:
                journal.add(session.isoformat(), "fill",
                            f"Bought {sym} {shares} sh @ {fill:.2f} ({o['kind']}, trigger "
                            f"{o['trigger']:.2f}) for ${cost:,.0f} - stop {o['stop_loss']:.2f}, "
                            f"target {o['target_price']:.2f}",
                            symbol=sym, shares=shares, price=round(fill, 2), cost=round(cost, 2))
        self.state["orders"] = keep
        # age open positions
        for pos in self.state["positions"].values():
            pos["bars_held"] = pos.get("bars_held", 0) + 1
        return filled

    def queue_order(self, result: dict, ctx: dict, session: date, expires_session: str,
                    journal) -> Optional[dict]:
        """Turn a debate 'enter' into a resting order sized by the risk engine."""
        sym = result["symbol"]
        if result["final_decision"] != "enter":
            return None
        if sym in self.state["positions"] or any(o["symbol"] == sym for o in self.state["orders"]):
            return None
        if len(self.state["positions"]) + len(self.state["orders"]) >= int(self.cfg["max_positions"]):
            if journal:
                journal.add(session.isoformat(), "note",
                            f"Skipped {sym}: portfolio already full "
                            f"({self.cfg['max_positions']} slots incl. resting orders)", symbol=sym)
            return None
        sz = size_position(ctx["equity"], self.state["cash"], result["entry_trigger"],
                           result["stop_loss"], result["quorum_factor"], self.cfg,
                           len(self.state["positions"]))
        if sz["size_usd"] < MIN_ORDER_USD:
            if journal:
                journal.add(session.isoformat(), "note",
                            f"Skipped {sym}: sized ${sz['size_usd']:.0f} < ${MIN_ORDER_USD:.0f} minimum "
                            f"({sz['binding']} cap)", symbol=sym)
            return None
        order = {
            "id": self.state["next_order_id"], "symbol": sym, "sector": result.get("sector"),
            "kind": result["entry_kind"], "trigger": round(result["entry_trigger"], 2),
            "stop_loss": round(result["stop_loss"], 2), "target_price": round(result["target_price"], 2),
            "size_usd": sz["size_usd"], "binding": sz["binding"],
            "quorum_factor": result["quorum_factor"], "debate_headline": result["headline"],
            "created_session": session.isoformat(), "expires_session": expires_session,
        }
        self.state["next_order_id"] += 1
        self.state["orders"].append(order)
        if journal:
            journal.add(session.isoformat(), "order",
                        f"Order {order['kind']} {sym}: trigger {order['trigger']:.2f}, "
                        f"${order['size_usd']:,.0f} ({sz['binding']} cap, quorum x{result['quorum_factor']}, "
                        f"risk {sz['risk_per_trade_pct']}% of equity), expires {expires_session}",
                        symbol=sym, trigger=order["trigger"], size_usd=order["size_usd"])
        return order

    # -- daily mark --------------------------------------------------------- #
    def mark(self, session: date, prices: dict[str, float], journal=None) -> dict:
        eq = self.equity(prices)
        cash = self.state["cash"]
        row = {
            "date": session.isoformat(), "equity": round(eq, 2), "cash": round(cash, 2),
            "holdings": round(eq - cash, 2), "positions": len(self.state["positions"]),
            "total_return_pct": round((eq / self.state["start_equity"] - 1.0) * 100.0, 2),
        }
        self.state["equity_history"].append(row)
        self.state["last_session"] = session.isoformat()
        if journal:
            journal.add(session.isoformat(), "mark",
                        f"Mark {session.isoformat()}: equity ${eq:,.2f} "
                        f"({row['total_return_pct']:+.2f}%), cash ${cash:,.0f}, "
                        f"{len(self.state['positions'])} position(s)",
                        equity=row["equity"], total_return_pct=row["total_return_pct"])
        return row

    # -- reporting ---------------------------------------------------------- #
    def summary(self, prices: dict[str, float], cfg: dict, as_of: date,
                sessions_done: int, sessions_total: int, next_session: Optional[str]) -> dict:
        eq = self.equity(prices)
        cash = self.state["cash"]
        start = self.state["start_equity"]
        fx = float(cfg.get("usd_hkd", 7.8))
        goal_usd = float(cfg["profit_goal_hkd"]) / fx
        target_usd = start * float(cfg["target_return_pct"]) / 100.0
        total_pnl = eq - start
        positions = []
        for sym, p in self.state["positions"].items():
            px = prices.get(sym, p["avg_cost"])
            value = px * p["shares"]
            pnl = (px - p["avg_cost"]) * p["shares"]
            risk_usd = max((p["avg_cost"] - p["stop_loss"]) * p["shares"], 1e-9)
            positions.append({
                "symbol": sym, "sector": p.get("sector"), "shares": p["shares"],
                "avg_cost": round(p["avg_cost"], 2), "price": round(px, 2),
                "value": round(value, 2), "pnl": round(pnl, 2),
                "pnl_pct": round((px / p["avg_cost"] - 1.0) * 100.0, 2),
                "weight_pct": round(value / eq * 100.0, 1) if eq else 0.0,
                "stop_loss": p["stop_loss"], "target_price": p["target_price"],
                "stop_dist_pct": round((px / p["stop_loss"] - 1.0) * 100.0, 1),
                "target_dist_pct": round((p["target_price"] / px - 1.0) * 100.0, 1),
                "r_multiple": round(pnl / risk_usd, 2),
                "opened_session": p["opened_session"], "entry_kind": p.get("entry_kind"),
                "debate_headline": p.get("debate_headline"), "bars_held": p.get("bars_held", 0),
            })
        orders = [{
            "id": o["id"], "symbol": o["symbol"], "kind": o["kind"], "trigger": o["trigger"],
            "size_usd": o["size_usd"], "binding": o.get("binding"),
            "stop_loss": o["stop_loss"], "target_price": o["target_price"],
            "quorum_factor": o.get("quorum_factor"), "created_session": o["created_session"],
            "expires_session": o["expires_session"], "debate_headline": o.get("debate_headline"),
        } for o in self.state["orders"]]
        trades = self.state["trades"]
        wins = [t for t in trades if t["pnl"] > 0]
        eq_hist = self.state["equity_history"]
        peak, max_dd = start, 0.0
        for h in eq_hist:
            peak = max(peak, h["equity"])
            max_dd = min(max_dd, h["equity"] / peak - 1.0)
        return {
            "as_of": as_of.isoformat(),
            "principal_usd": start, "cash": round(cash, 2),
            "holdings_value": round(eq - cash, 2), "equity": round(eq, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_hkd": round(total_pnl * fx, 2),
            "total_return_pct": round((eq / start - 1.0) * 100.0, 2),
            "realized_pnl": round(self.state["realized_pnl"], 2),
            "unrealized_pnl": round(total_pnl - self.state["realized_pnl"], 2),
            "slippage_paid": round(self.state["slippage_paid"], 2),
            "profit_goal_hkd": float(cfg["profit_goal_hkd"]),
            "profit_goal_usd": round(goal_usd, 2),
            "profit_goal_progress_pct": round(total_pnl / goal_usd * 100.0, 1) if goal_usd else 0.0,
            "profit_goal_remaining_hkd": round(max(float(cfg["profit_goal_hkd"]) - total_pnl * fx, 0.0), 2),
            "target_return_pct": float(cfg["target_return_pct"]),
            "target_profit_usd": round(target_usd, 2),
            "target_progress_pct": round(total_pnl / target_usd * 100.0, 1) if target_usd else 0.0,
            "target_date": cfg.get("target_date"),
            "risk_level": cfg.get("risk_level"), "usd_hkd": fx,
            "sessions_done": sessions_done, "sessions_total": sessions_total,
            "next_session": next_session,
            "positions": positions, "orders": orders, "trades": trades,
            "equity_history": eq_hist,
            "stats": {
                "closed_trades": len(trades), "wins": len(wins),
                "win_rate_pct": round(len(wins) / len(trades) * 100.0, 1) if trades else None,
                "best_trade": max((t["pnl"] for t in trades), default=None),
                "worst_trade": min((t["pnl"] for t in trades), default=None),
                "avg_r": round(sum(t["r_multiple"] for t in trades) / len(trades), 2) if trades else None,
                "max_drawdown_pct": round(max_dd * 100.0, 2),
                "exposure_pct": round((eq - cash) / eq * 100.0, 1) if eq else 0.0,
            },
        }