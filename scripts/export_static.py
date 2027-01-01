#!/usr/bin/env python3
"""Export a precomputed replay bundle for static hosting (GitHub Pages).

GitHub Pages can only serve files, so the Python engine cannot run there.
This script replays the whole 21-session window once, offline, and writes:

    docs/index.html, docs/styles.css, docs/app.js   (copied from web/)
    docs/static/manifest.json                       {"stages": 22, ...}
    docs/static/state_00.json .. state_21.json      full UI snapshot per stage
    docs/static/research_00.json .. research_21.json  {SYM: compact payload} per stage

Stage 0 = opening debate (0/21). Stage k = after k sessions. The frontend
detects the missing api/ endpoints and switches to "static replay" mode:
advance/reset just move between stages, stars/risk slider are local-only.

Payloads are slimmed so the whole bundle stays a few MB:
  * screener rows keep a summary of their debate (no per-agent rounds)
  * research series are stored as compact [date, open, high, low, close, volume]
    rows for a 3M window; the client slices 1W..3M from them.

Usage:  python3 scripts/export_static.py [--out docs]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from quorum.agents import HeuristicPanel  # noqa: E402
from quorum.engine import Engine  # noqa: E402

KEEP_DEBATE_SUMMARY = ("symbol", "name", "final_decision", "entry_kind", "entry_trigger",
                       "stop_loss", "target_price", "tally", "round1_tally", "headline",
                       "quorum_factor", "risk_veto", "_session", "_age")


def slim_state(snap: dict) -> dict:
    out = dict(snap)
    rows = []
    for r in snap["screener"]:
        r = dict(r)
        d = r.get("debate")
        if d:
            r["debate"] = {k: d[k] for k in KEEP_DEBATE_SUMMARY if k in d}
        rows.append(r)
    out["screener"] = rows
    out["journal"] = snap["journal"][-160:]
    return out


def compact_research(r: dict, max_bars: int = 64) -> dict:
    series = [[b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"]]
              for b in r["series"]][-max_bars:]
    return {
        "symbol": r["symbol"], "name": r["name"], "sector": r["sector"], "story": r["story"],
        "logo": r["logo"], "logo_bg": r["logo_bg"], "logo_fg": r["logo_fg"],
        "as_of": r["as_of"], "price": r["price"], "snap": r["snap"],
        "fundamentals": r["fundamentals"], "levels": r["levels"],
        "debate": r["debate"], "row": r["row"], "series": series,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs", help="output dir (served as the Pages site root)")
    args = ap.parse_args()
    out = (ROOT / args.out).resolve()
    static = out / "static"
    static.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        eng = Engine(state_dir=Path(td), panel=HeuristicPanel())
        stages = eng.snapshot()["sessions_total"] + 1          # opening + 21 sessions
        manifest = {"stages": stages, "generated_by": "scripts/export_static.py",
                    "dataset": eng.snapshot()["dataset"], "as_of": [], "note": "precomputed replay"}
        for stage in range(stages):
            if stage > 0:
                eng.advance()
            snap = eng.snapshot()
            (static / f"state_{stage:02d}.json").write_text(json.dumps(slim_state(snap), separators=(",", ":")))
            bundle = {}
            for t in eng.universe:
                payload = eng.research(t["symbol"], "3M")
                if payload:
                    bundle[t["symbol"]] = compact_research(payload)
            (static / f"research_{stage:02d}.json").write_text(json.dumps(bundle, separators=(",", ":")))
            manifest["as_of"].append(snap["as_of"])
            print(f"  stage {stage:02d}  as_of {snap['as_of']}  "
                  f"equity {snap['portfolio']['equity']:,.2f}  journal {len(snap['journal'])}")
        (static / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    for name in ("index.html", "styles.css", "app.js"):
        shutil.copyfile(ROOT / "web" / name, out / name)
    total = sum(p.stat().st_size for p in static.glob("*.json"))
    print(f"\nwrote {stages} stages -> {out}  (static bundle {total/1e6:.1f} MB, "
          f"{len(list(static.glob('*.json')))} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())