"""HTTP API smoke tests against a real ThreadingHTTPServer on an ephemeral port."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from quorum import webapp
from quorum.agents import HeuristicPanel
from quorum.engine import Engine


class TestWebApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        webapp._engine = Engine(state_dir=Path(cls._td.name), panel=HeuristicPanel())
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), webapp.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls._td.cleanup()

    def setUp(self):
        webapp._engine.reset()   # every test starts from the opening debate

    def _req(self, path, method="GET", body=None):
        data = json.dumps(body or {}).encode() if method == "POST" else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def test_index_and_assets(self):
        code, body = self._req("/")
        self.assertEqual(code, 200)
        self.assertIn("Quorum", body)
        self.assertEqual(self._req("/styles.css")[0], 200)
        self.assertEqual(self._req("/app.js")[0], 200)

    def test_state(self):
        code, body = self._req("/api/state")
        self.assertEqual(code, 200)
        snap = json.loads(body)
        self.assertEqual(snap["sessions_done"], 0)
        self.assertEqual(len(snap["screener"]), 20)
        self.assertTrue(snap["debate"]["opening"])

    def test_research(self):
        code, body = self._req("/api/research/V?range=1M")
        self.assertEqual(code, 200)
        r = json.loads(body)
        self.assertEqual(r["symbol"], "V")
        self.assertEqual(len(r["series"]), 22)
        self.assertEqual(self._req("/api/research/NOPE")[0], 404)

    def test_advance_then_state(self):
        code, body = self._req("/api/advance", "POST")
        self.assertEqual(code, 200)
        out = json.loads(body)
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["session"], "2026-12-30")
        self.assertEqual(out["state"]["sessions_done"], 1)

    def test_star_and_config(self):
        code, body = self._req("/api/star", "POST", {"symbol": "PLTR"})
        self.assertEqual(code, 200)
        self.assertIn("PLTR", json.loads(body)["starred"])
        code, body = self._req("/api/config", "POST", {"risk_level": 8})
        self.assertEqual(json.loads(body)["config"]["risk_level"], 8)

    def test_reset_and_unknown(self):
        code, body = self._req("/api/reset", "POST")
        self.assertEqual(json.loads(body)["state"]["sessions_done"], 0)
        self.assertEqual(self._req("/api/nonsense")[0], 404)
        self.assertEqual(self._req("/api/advance")[0], 404)   # wrong method -> 404 from do_GET


if __name__ == "__main__":
    unittest.main()