#!/usr/bin/env python3
"""Command line driver for the Quorum-lite engine.

    python3 scripts/quorum_cli.py status
    python3 scripts/quorum_cli.py advance          # run the next session
    python3 scripts/quorum_cli.py run-all        # replay the whole 21-session window
    python3 scripts/quorum_cli.py reset
    python3 scripts/quorum_cli.py research V --range 2M
    python3 scripts/quorum_cli.py serve --port 8000
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from quorum import data  # noqa: E402
from quorum.engine import Engine  # noqa: E402


def _fmt_session(res: dict) -> str:
    lines = [f"== session {res['index']}/{res['total']}  {res['session']} =="]
    for d in res["debates"]:
        r1, r2 = d["round1_tally"], d["tally"]
        lines.append(f"  {d['symbol']:6s} {d['name'][:18]:18s} r1 {r1['enter']}/{r1['wait']}/{r1['reject']}"
                     f" -> r2 {r2['enter']}/{r2['wait']}/{r2['reject']}  {d['headline']}"
                     f"  [x{d['quorum_factor']}] {d['entry_kind']}@{d['entry_trigger']:.2f}"
                     f" stop {d['stop_loss']:.2f} tgt {d['target_price']:.2f}"
                     + (f"  VETO({d['risk_veto']})" if d["risk_veto"] else ""))
        lines.append(f"      {d['narrative']}")
    for t in res["exits"]:
        lines.append(f"  EXIT {t['symbol']} @ {t['exit_px']:.2f} ({t['reason']}) pnl {t['pnl']:+.2f} ({t['r_multiple']:+.2f}R)")
    for p in res["fills"]:
        lines.append(f"  FILL {p['symbol']} {p['shares']} sh @ {p['avg_cost']:.2f} stop {p['stop_loss']:.2f} target {p['target_price']:.2f}")
    for o in res["orders"]:
        lines.append(f"  ORDER {o['kind']} {o['symbol']} trigger {o['trigger']:.2f} size ${o['size_usd']:,.0f} ({o['binding']}) exp {o['expires_session']}")
    m = res["mark"]
    lines.append(f"  equity ${m['equity']:,.2f} ({m['total_return_pct']:+.2f}%) cash ${m['cash']:,.0f} positions {m['positions']}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("advance"); p.add_argument("--n", type=int, default=1)
    sub.add_parser("run-all")
    sub.add_parser("reset")
    p = sub.add_parser("research"); p.add_argument("symbol"); p.add_argument("--range", default="2M")
    p = sub.add_parser("serve"); p.add_argument("--port", type=int, default=8000)
    p = sub.add_parser("screener"); p.add_argument("--limit", type=int, default=20)
    args = ap.parse_args()

    eng = Engine()

    if args.cmd == "status":
        snap = eng.snapshot()
        pf = snap["portfolio"]
        print(f"dataset: {snap['dataset']['mode']}  as_of {snap['as_of']}  "
              f"sessions {snap['sessions_done']}/{snap['sessions_total']}  next {snap['next_session']}")
        print(f"equity ${pf['equity']:,.2f} ({pf['total_return_pct']:+.2f}%)  cash ${pf['cash']:,.0f}  "
              f"P&L HK${pf['total_pnl_hkd']:,.0f}  goal {pf['profit_goal_progress_pct']}%")
        for pos in pf["positions"]:
            print(f"  {pos['symbol']:6s} {pos['shares']:5d} sh avg {pos['avg_cost']:.2f} px {pos['price']:.2f} "
                  f"pnl {pos['pnl']:+8.2f} ({pos['r_multiple']:+.2f}R) stop {pos['stop_loss']:.2f} tgt {pos['target_price']:.2f}")
        for o in pf["orders"]:
            print(f"  order {o['kind']} {o['symbol']} trigger {o['trigger']:.2f} size ${o['size_usd']:,.0f} exp {o['expires_session']}")
        if snap["debate"]:
            print(f"latest debate {snap['debate']['session']}: winner {snap['debate']['winner']}")
            for d in snap["debate"]["results"]:
                print(f"  {d['symbol']:6s} {d['headline']}  {d['narrative'][:110]}")
        print(f"journal entries: {len(snap['journal'])}")

    elif args.cmd == "advance":
        for _ in range(args.n):
            try:
                print(_fmt_session(eng.advance()))
            except RuntimeError as exc:
                print(exc)
                break

    elif args.cmd == "run-all":
        eng.reset()
        n = 0
        while eng.next_session() is not None:
            res = eng.run_session(None)
            print(_fmt_session(res))
            n += 1
        print(f"\nreplayed {n} sessions")

    elif args.cmd == "reset":
        eng.reset()
        print("state reset")

    elif args.cmd == "research":
        r = eng.research(args.symbol.upper(), args.range)
        if not r:
            print("no data")
            return 1
        print(json.dumps({k: r[k] for k in ("symbol", "price", "change_abs", "change_pct", "range",
                                            "levels", "row")}, indent=2))
        if r["debate"]:
            print("debate:", r["debate"]["headline"], "|", r["debate"]["narrative"])

    elif args.cmd == "screener":
        snap = eng.snapshot()
        print(f"{'#':>2} {'sym':6s} {'px':>8} {'1d%':>6} {'comp':>5} {'signal':8s} reason")
        for r in snap["screener"][: args.limit]:
            print(f"{r['rank']:>2} {r['symbol']:6s} {r['price']:>8.2f} {r['change_1d_pct']:>+6.2f} "
                  f"{r['composite']:>5.1f} {r['signal']:8s} {r['reason']}")

    elif args.cmd == "serve":
        from quorum.webapp import serve
        serve(port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())