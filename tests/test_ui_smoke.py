"""Headless UI smoke test: boots web/app.js in Node with a stub DOM.

Skipped automatically when `node` is not installed.  The Python side dumps the
exact JSON the HTTP API would return (state + research payloads for every
ticker/range) into a temp dir; the Node harness renders all four tabs and
clicks the main controls, failing on exceptions or "undefined"/"NaN" output.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from quorum.engine import Engine  # noqa: E402

RANGES = ["1W", "2W", "1M", "2M", "3M"]


def _dump(out: Path) -> None:
    eng = Engine()
    snap = eng.snapshot()
    (out / "state.json").write_text(json.dumps(snap))
    research = {}
    for t in eng.universe:
        for r in RANGES:
            payload = eng.research(t["symbol"], r)
            if payload:
                research[f"{t['symbol']}|{r}"] = payload
    (out / "research.json").write_text(json.dumps(research))


class UiSmokeTest(unittest.TestCase):
    def _run(self, fixtures: Path, mode: str):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        proc = subprocess.run([node, str(ROOT / "tests" / "js_smoke.mjs"), str(fixtures), mode],
                              capture_output=True, text=True, timeout=180)
        self.assertEqual(proc.returncode, 0, msg=f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}")
        self.assertIn("js smoke OK", proc.stdout)

    def test_app_js_renders_all_tabs_server_mode(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            _dump(out)
            self._run(out, "server")

    def test_app_js_static_replay_bundle(self):
        """The GitHub Pages bundle in docs/static must boot with no api/ at all."""
        static = ROOT / "docs" / "static"
        if not (static / "manifest.json").exists():
            self.skipTest("static bundle not exported (run scripts/export_static.py)")
        self._run(static, "static")


if __name__ == "__main__":
    unittest.main()