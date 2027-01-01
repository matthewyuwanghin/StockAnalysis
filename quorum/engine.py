"""Daily engine: screen -> 2-round debate -> quorum -> orders -> exits -> mark -> journal.

Timeline (matches the reference product's "Opening debate" at 0/21 sessions):

    reset() / first boot
      └─ opening debate on the last close BEFORE the paper window (2026-12-29)
         -> resting orders are queued, nothing is filled yet, UI shows 0/21

    run_session(2026-12-30)   (session 1 of 21)
      ├─ exits (stop / target) on today's OHLC
      ├─ resting orders from the opening debate fill on today's OHLC
      ├─ screen the universe on today's close
      ├─ 2-round debate on the top-N candidates (today's close only - no lookahead)
      ├─ queue new resting orders (they can only fill from the NEXT session)
      └─ mark to market at today's close, append journal
"""
from __future__ import annotations

import json
import statistics
from datetime import date
from pathlib import Path
from typing import Optional

from . import data
from .agents import make_panel
from .debate import run_debate
from .indicators import build_snapshot
from .journal import Journal
from .portfolio import Portfolio
from .screener import DEBATE_TTL_SESSIONS, screen

RANGE_N = {"1W": 5, "2W": 10, "1M": 21, "2M": 42, "3M": 63}


def _tally(t: dict) -> str:
    return f"{t.get('enter', 0)}E/{t.get('wait', 0)}W/{t.get('reject', 0)}R"


class Engine:
    def __init__(self, state_dir: Optional[Path] = None, panel=None, cfg: Optional[dict] = None):
        self.state_dir = Path(state_dir or data.STATE_DIR)
        # data/config.json holds the defaults; per-state overrides live in state/config.json
        # so tests / parallel runs never rewrite the repo's seed config.
        self.cfg = dict(cfg or self._load_config())
        (self.state_dir / "debates").mkdir(parents=True, exist_ok=True)
        (self.state_dir / "sessions").mkdir(parents=True, exist_ok=True)
        self.panel = panel or make_panel("auto")
        self.journal = Journal(self.state_dir / "journal.jsonl")
        self.universe = data.load_universe()
        self.fundamentals = data.load_fundamentals()
        self.meta = self._load_meta()
        self.portfolio = Portfolio(self.cfg, self._load_portfolio())
        if not self.meta.get("opening_done"):
            self.opening_debate()

    # ------------------------------------------------------------------ #
    # persistence
    # ------------------------------------------------------------------ #
    def _load_config(self) -> dict:
        cfg = dict(data.load_config())
        p = self.state_dir / "config.json"
        if p.exists():
            cfg.update(json.loads(p.read_text()))
        return cfg

    def _load_meta(self) -> dict:
        p = self.state_dir / "meta.json"
        if p.exists():
            return json.loads(p.read_text())
        return {
            "last_session": None,
            "opening_session": None,
            "opening_done": False,
            "sessions_total": len(self.sessions()),
            "starred": list(self.cfg.get("initial_starred", [])),
            "panel": getattr(self.panel, "name", "heuristic"),
        }

    def _load_portfolio(self) -> Optional[dict]:
        p = self.state_dir / "portfolio.json"
        if p.exists():
            return json.loads(p.read_text())
        return None

    def save(self) -> None:
        (self.state_dir / "portfolio.json").write_text(json.dumps(self.portfolio.state, indent=2) + "\n")
        (self.state_dir / "meta.json").write_text(json.dumps(self.meta, indent=2) + "\n")

    @property
    def starred(self) -> list[str]:
        return list(self.meta.get("starred", []))

    def toggle_star(self, symbol: str) -> list[str]:
        s = self.starred
        if symbol in s:
            s.remove(symbol)
        else:
            s.append(symbol)
        self.meta["starred"] = s
        self.save()
        return s

    def update_config(self, patch: dict) -> dict:
        """Only a safe subset is hot-reloadable from the UI."""
        allowed = {"risk_level", "debate_top_n", "slippage_bps", "max_positions"}
        for k, v in patch.items():
            if k not in allowed:
                continue
            if k == "risk_level":
                v = max(1, min(10, int(v)))
            elif k in ("debate_top_n", "max_positions"):
                v = max(1, min(10, int(v)))
            elif k == "slippage_bps":
                v = max(0.0, min(200.0, float(v)))
            self.cfg[k] = v
            self.portfolio.cfg[k] = v
        (self.state_dir / "config.json").write_text(json.dumps(self.cfg, indent=2) + "\n")
        self.save()
        return self.cfg

    # ------------------------------------------------------------------ #
    # calendar helpers
    # ------------------------------------------------------------------ #
    def sessions(self) -> list[date]:
        return data.paper_sessions(self.cfg)

    def opening_date(self) -> Optional[date]:
        """Last session before the paper window (the 'opening debate' date)."""
        sess = self.sessions()
        if not sess:
            return None
        prior = [d for d in data.dataset_dates() if d < sess[0]]
        return prior[-1] if prior else None

    def as_of(self) -> date:
        last = self.meta.get("last_session")
        if last:
            return date.fromisoformat(last)
        od = self.opening_date()
        if od:
            return od
        return data.latest_bar_date()

    def sessions_done(self) -> int:
        sess = self.sessions()
        last = self.meta.get("last_session")
        if not last:
            return 0
        d = date.fromisoformat(last)
        return sess.index(d) + 1 if d in sess else 0

    def next_session(self) -> Optional[date]:
        sess = self.sessions()
        i = self.sessions_done()
        return sess[i] if i < len(sess) else None

    def debate_dates(self) -> list[date]:
        """All dates that carry a debate: opening + every completed session."""
        out: list[date] = []
        od = self.meta.get("opening_session")
        if od:
            out.append(date.fromisoformat(od))
        sess = self.sessions()
        out.extend(sess[: self.sessions_done()])
        return out

    # ------------------------------------------------------------------ #
    # debates
    # ------------------------------------------------------------------ #
    def _debate_path(self, session: date) -> Path:
        return self.state_dir / "debates" / f"{session.isoformat()}.json"

    def load_debates(self, session: date) -> list[dict]:
        p = self._debate_path(session)
        if p.exists():
            return json.loads(p.read_text())
        return []

    def latest_debates(self) -> dict[str, dict]:
        """Most recent debate per symbol within the TTL, annotated with age."""
        dates = self.debate_dates()
        if not dates:
            return {}
        out: dict[str, dict] = {}
        for age, d in enumerate(reversed(dates)):
            if age >= DEBATE_TTL_SESSIONS:
                break
            for res in self.load_debates(d):
                if res["symbol"] not in out:
                    out[res["symbol"]] = {**res, "_session": d.isoformat(), "_age": age}
        return out

    def debate_for(self, symbol: str) -> Optional[dict]:
        """Latest debate for a symbol, any age (used by the Research page)."""
        dates = self.debate_dates()
        for age, d in enumerate(reversed(dates)):
            for res in self.load_debates(d):
                if res["symbol"] == symbol:
                    return {**res, "_session": d.isoformat(), "_age": age}
        return None

    def current_debate_session(self) -> Optional[str]:
        dates = self.debate_dates()
        return dates[-1].isoformat() if dates else None

    # ------------------------------------------------------------------ #
    # shared debate block
    # ------------------------------------------------------------------ #
    def _ctx_factory(self, session: date, bars_all: dict, snaps: dict, prices: dict,
                     eq: float, cash: float):
        sess = self.sessions()
        rets = [s["ret_20d_pct"] for s in snaps.values() if s["ret_20d_pct"] is not None]
        atrs = [s["atr_pct"] for s in snaps.values() if s["atr_pct"] is not None]
        peers = {"median_ret20": statistics.median(rets) if rets else 0.0,
                 "median_atr_pct": statistics.median(atrs) if atrs else 2.5}
        level = int(self.cfg["risk_level"])
        risk_budget = eq * float(self.cfg["base_risk_pct"]) * level / 5.0
        max_pos = eq * min(0.40, 0.10 + 0.03 * level)

        def ctx_for(sym: str) -> dict:
            snap = snaps[sym]
            fund = self.fundamentals.get(sym)
            earn_in = None
            if fund and fund.get("next_earnings"):
                ed = date.fromisoformat(fund["next_earnings"])
                if ed > session:
                    earn_in = len([d for d in sess if session < d <= ed])
            bars = [b for b in bars_all[sym] if b["date"] <= session]
            hi52 = max((b["high"] for b in bars[-252:]), default=snap["price"])
            meta = next((t for t in self.universe if t["symbol"] == sym), {})
            return {"symbol": sym, "name": meta.get("name", sym), "sector": meta.get("sector", ""),
                    "snap": snap, "fund": fund, "equity": eq, "cash": cash,
                    "risk_budget_usd": risk_budget, "max_pos_usd": max_pos,
                    "risk_level": level, "earnings_in_sessions": earn_in, "high_52w": hi52,
                    "peers": peers}
        return ctx_for

    def _debate_and_queue(self, session: date, bars_all: dict, prices: dict, rows: list[dict],
                          journal_session: str, expiry: str) -> tuple[list, list]:
        snaps = {r["symbol"]: r["snapshot"] for r in rows}
        pending = {o["symbol"] for o in self.portfolio.state["orders"]}
        held = set(self.portfolio.state["positions"])
        cands = [r for r in rows if r["signal"] not in ("Held", "Stale")
                 and r["symbol"] not in pending and r["symbol"] not in held]
        cands.sort(key=lambda r: -r["composite"])
        cands = [{"symbol": r["symbol"], "name": r["name"], "sector": r["sector"],
                  "composite": r["composite"], "rank": r["rank"], "snap": r["snapshot"]}
                 for r in cands[: int(self.cfg.get("debate_top_n", 3))]]
        eq = self.portfolio.equity(prices)
        cash = self.portfolio.state["cash"]
        ctx_for = self._ctx_factory(session, bars_all, snaps, prices, eq, cash)
        debates = run_debate(self.panel, cands, ctx_for, self.cfg)
        orders = []
        for d in debates:
            dd = d.to_dict()
            self.journal.add(journal_session, "debate",
                             f"{d.name} ({d.symbol}): round1 {_tally(d.round1_tally)} -> round2 {_tally(d.tally)}; "
                             f"{d.headline}. {d.narrative}",
                             symbol=d.symbol, tally=d.tally, round1_tally=d.round1_tally,
                             decision=d.final_decision, quorum_factor=d.quorum_factor,
                             risk_veto=d.risk_veto)
            if d.final_decision == "enter":
                o = self.portfolio.queue_order(dd, ctx_for(d.symbol), session, expiry, self.journal)
                if o:
                    orders.append(o)
        self._debate_path(session).write_text(json.dumps([d.to_dict() for d in debates], indent=2) + "\n")
        return debates, orders

    # ------------------------------------------------------------------ #
    # opening debate (before session 1)
    # ------------------------------------------------------------------ #
    def opening_debate(self) -> Optional[dict]:
        od = self.opening_date()
        if od is None:
            return None
        sess = self.sessions()
        bars_all = data.load_all_bars()
        prices: dict[str, float] = {}
        for sym, bars in bars_all.items():
            upto = [b for b in bars if b["date"] <= od]
            if upto:
                prices[sym] = upto[-1]["close"]
        rows = screen(bars_all, od, self.cfg, self.portfolio.state, {}, self.starred,
                      self.universe, self.fundamentals)
        ttl = int(self.cfg.get("order_ttl_sessions", 5))
        expiry = sess[min(ttl - 1, len(sess) - 1)].isoformat()
        self.journal.add(od.isoformat(), "session",
                         f"Opening debate - {od.isoformat()} close - {len(sess)} sessions ahead")
        debates, orders = self._debate_and_queue(od, bars_all, prices, rows, od.isoformat(), expiry)
        self.meta["opening_session"] = od.isoformat()
        self.meta["opening_done"] = True
        self.save()
        return {"session": od.isoformat(), "debates": [d.to_dict() for d in debates], "orders": orders}

    # ------------------------------------------------------------------ #
    # one session
    # ------------------------------------------------------------------ #
    def run_session(self, session: Optional[date] = None) -> dict:
        sess = self.sessions()
        if not sess:
            raise RuntimeError("paper window is empty - check data/config.json dates")
        expected = self.next_session()
        if expected is None:
            raise RuntimeError("paper window complete - call reset() to replay")
        if session is None:
            session = expected
        elif session != expected:
            raise ValueError(f"expected next session {expected}, got {session}")
        idx = sess.index(session)
        iso = session.isoformat()
        bars_all = data.load_all_bars()
        today = {sym: next((b for b in reversed(bars) if b["date"] == session), None)
                 for sym, bars in bars_all.items()}
        today = {k: v for k, v in today.items() if v}

        self.journal.add(iso, "session", f"Session {idx + 1}/{len(sess)} - {iso} - US close")

        # 1) exits first (pessimistic: stop checked before target)
        exits = self.portfolio.check_exits(session, today, self.journal)
        # 2) resting orders from earlier debates (incl. the opening debate)
        fills = self.portfolio.process_orders(session, today, self.journal)

        # 3) marks for sizing / screening
        prices: dict[str, float] = {}
        for sym, bars in bars_all.items():
            upto = [b for b in bars if b["date"] <= session]
            if upto:
                prices[sym] = upto[-1]["close"]

        # 4) screen as of this close (pre-debate signals)
        rows = screen(bars_all, session, self.cfg, self.portfolio.state,
                      self.latest_debates(), self.starred, self.universe, self.fundamentals)

        # 5) debate + queue
        ttl = int(self.cfg.get("order_ttl_sessions", 5))
        expiry = sess[min(idx + ttl, len(sess) - 1)].isoformat()
        debates, orders = self._debate_and_queue(session, bars_all, prices, rows, iso, expiry)

        # 6) mark to market at this close
        mark = self.portfolio.mark(session, prices, self.journal)

        # 7) persist session summary
        summary = {
            "session": iso, "index": idx + 1, "total": len(sess),
            "equity": mark["equity"], "cash": mark["cash"],
            "total_return_pct": mark["total_return_pct"],
            "signals": {r["symbol"]: r["signal"] for r in rows},
            "debated": [d.symbol for d in debates],
            "exits": [t["symbol"] for t in exits], "fills": [p["symbol"] for p in fills],
            "orders": [o["symbol"] for o in orders],
        }
        (self.state_dir / "sessions" / f"{iso}.json").write_text(json.dumps(summary, indent=2) + "\n")
        self.meta["last_session"] = iso
        self.save()
        return {"session": iso, "index": idx + 1, "total": len(sess),
                "debates": [d.to_dict() for d in debates], "exits": exits, "fills": fills,
                "orders": orders, "mark": mark, "summary": summary}

    def advance(self) -> dict:
        return self.run_session(None)

    def run_all(self) -> list[dict]:
        out = []
        while self.next_session() is not None:
            out.append(self.run_session(None))
        return out

    def reset(self) -> None:
        self.portfolio.reset(self.cfg)
        self.journal.clear()
        for p in (self.state_dir / "debates").glob("*.json"):
            p.unlink()
        for p in (self.state_dir / "sessions").glob("*.json"):
            p.unlink()
        self.meta = {"last_session": None, "opening_session": None, "opening_done": False,
                     "sessions_total": len(self.sessions()),
                     "starred": list(self.cfg.get("initial_starred", [])),
                     "panel": getattr(self.panel, "name", "heuristic")}
        self.save()
        self.opening_debate()

    # ------------------------------------------------------------------ #
    # read models for the UI
    # ------------------------------------------------------------------ #
    def _prices_at(self, as_of: date) -> dict[str, float]:
        prices: dict[str, float] = {}
        for t in self.universe:
            bars = [b for b in data.load_bars(t["symbol"]) if b["date"] <= as_of]
            if bars:
                prices[t["symbol"]] = bars[-1]["close"]
        return prices

    def snapshot(self) -> dict:
        as_of = self.as_of()
        sess = self.sessions()
        done = self.sessions_done()
        nxt = self.next_session()
        bars_all = data.load_all_bars()
        prices = self._prices_at(as_of)
        rows = screen(bars_all, as_of, self.cfg, self.portfolio.state,
                      self.latest_debates(), self.starred, self.universe, self.fundamentals)
        slim = [{k: r[k] for k in ("symbol", "name", "sector", "logo", "logo_bg", "logo_fg",
                                   "price", "change_1d_pct", "bar_date", "signal", "starred",
                                   "held", "stale", "composite", "subscores", "reason",
                                   "atr_pct", "ret_20d_pct", "rsi14", "rank", "debate")}
                for r in rows]
        cur = self.current_debate_session()
        debate_payload = None
        if cur:
            ds = self.load_debates(date.fromisoformat(cur))
            if ds:
                winner = max(ds, key=lambda d: (d["tally"]["enter"], d["composite"]))
                debate_payload = {"session": cur, "results": ds, "winner": winner["symbol"],
                                  "opening": cur == self.meta.get("opening_session")}
        history = []
        for d in sess[:done]:
            p = self.state_dir / "sessions" / f"{d.isoformat()}.json"
            if p.exists():
                history.append(json.loads(p.read_text()))
        return {
            "dataset": data.dataset_meta(),
            "config": self.cfg,
            "as_of": as_of.isoformat(),
            "sessions_total": len(sess),
            "sessions_done": done,
            "next_session": nxt.isoformat() if nxt else None,
            "portfolio": self.portfolio.summary(prices, self.cfg, as_of, done, len(sess),
                                                nxt.isoformat() if nxt else None),
            "screener": slim,
            "debate": debate_payload,
            "starred": self.starred,
            "journal": self.journal.entries[-300:],
            "panel": {
                "mode": getattr(self.panel, "name", "heuristic"),
                "agents": [{"key": s["key"], "name": s["name"], "lens": s["lens"]} for s in self.panel.specs],
                "llm_errors": list(getattr(self.panel, "errors", []))[-5:],
            },
            "session_history": history,
        }

    def research(self, symbol: str, range_key: str = "2M") -> Optional[dict]:
        as_of = self.as_of()
        bars = [b for b in data.load_bars(symbol) if b["date"] <= as_of]
        if not bars:
            return None
        meta = next((t for t in self.universe if t["symbol"] == symbol), {})
        snap = build_snapshot(bars, self.fundamentals.get(symbol))
        n = RANGE_N.get(range_key, 42)
        window = bars[-(n + 1):] if len(bars) > n else bars
        base = window[0]["close"]
        last = bars[-1]["close"]
        debate = self.debate_for(symbol)
        price = snap["price"]
        atr = snap["atr14"] or price * 0.02
        if debate and debate["final_decision"] == "enter":
            levels = {"entry_trigger": debate["entry_trigger"], "stop_loss": debate["stop_loss"],
                      "target_price": debate["target_price"], "kind": debate["entry_kind"],
                      "source": "panel", "session": debate.get("_session")}
        else:
            entry = round((snap["high_20d_prior"] or price) * 1.002, 2)
            stop = round(price - 2.0 * atr, 2)
            levels = {"entry_trigger": entry, "stop_loss": stop,
                      "target_price": round(entry + 2.5 * (entry - stop), 2),
                      "kind": "breakout" if entry > price * 1.005 else "market",
                      "source": "model", "session": None}
        rows = screen(data.load_all_bars(), as_of, self.cfg, self.portfolio.state,
                      self.latest_debates(), self.starred, self.universe, self.fundamentals)
        row = next((r for r in rows if r["symbol"] == symbol), None)
        return {
            "symbol": symbol, "name": meta.get("name", symbol), "sector": meta.get("sector", ""),
            "story": meta.get("story", ""), "logo": meta.get("logo", symbol[:1]),
            "logo_bg": meta.get("logo_bg", "#1f2937"), "logo_fg": meta.get("logo_fg", "#ffffff"),
            "range": range_key, "price": round(last, 2),
            "change_abs": round(last - base, 2), "change_pct": round((last / base - 1.0) * 100.0, 2),
            "base_date": window[0]["date"].isoformat(), "as_of": as_of.isoformat(),
            "series": [{"date": b["date"].isoformat(), "open": b["open"], "high": b["high"],
                        "low": b["low"], "close": b["close"], "volume": b["volume"]} for b in window],
            "prev_close": window[0]["close"], "snap": snap,
            "fundamentals": self.fundamentals.get(symbol), "levels": levels, "debate": debate,
            "row": {k: row[k] for k in ("signal", "composite", "reason", "rank", "starred", "held", "stale")} if row else None,
        }