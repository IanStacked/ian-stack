"""Runs the canvas-key wake with a fake home folder, a stand-in for bws, and a small server in place of Canvas."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

WAKE = Path(__file__).resolve().parent.parent / "configs/ian/add-ons/canvas-key/canvas-key"
BWS = f"""#!{sys.executable}
import json, sys
from pathlib import Path
store = Path(__file__).with_name("CANVAS")
if "edit" in sys.argv:
    store.write_text(sys.argv[sys.argv.index("--value") + 1])
    print("{{}}")
else:
    print(json.dumps([dict(key="OTHER", id="0", value="x"), dict(key="CANVAS", id="1", value=store.read_text())]))
"""


class Canvas(BaseHTTPRequestHandler):
    works = {"old"}
    asked = 0

    def answer(self):
        Canvas.asked += 1
        key = self.headers["Authorization"].removeprefix("Bearer ")
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200 if key in Canvas.works else 401)
        self.end_headers()
        if self.command == "POST" and key in Canvas.works:
            Canvas.works.add("new")
            self.wfile.write(b'{"visible_token": "new"}')
        else:
            self.wfile.write(b"{}")

    do_GET = do_POST = answer

    def log_message(self, *_):
        pass


class CanvasKeyTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        Canvas.works, Canvas.asked = {"old"}, 0
        server = HTTPServer(("127.0.0.1", 0), Canvas)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        here = f"http://127.0.0.1:{server.server_port}"
        self.wake = self.home / "config/add-ons/canvas-key/canvas-key"
        self.wake.parent.mkdir(parents=True)
        self.wake.write_text(WAKE.read_text().replace("https://camino.instructure.com", here))
        (self.home / ".config/keys").mkdir(parents=True)
        (self.home / ".config/keys/access-token").write_text("t")
        (self.home / "bin").mkdir()
        (self.home / "bin/bws").write_text(BWS)
        (self.home / "bin/bws").chmod(0o755)
        self.key = self.home / "bin/CANVAS"
        self.key.write_text("old")
        self.state = self.home / ".local/state/canvas-key.json"

    def run_wake(self, days_left=None):
        if days_left is not None:
            self.state.parent.mkdir(parents=True, exist_ok=True)
            self.state.write_text(json.dumps({"ends": (datetime.now(UTC) + timedelta(days=days_left)).isoformat()}))
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.home}/bin:{os.environ['PATH']}"}
        done = subprocess.run([sys.executable, self.wake], env=env, capture_output=True, text=True, check=True)
        self.assertNotIn("old", done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_renews_a_key_that_ends_soon_and_then_leaves_it_alone(self):
        self.assertEqual(self.run_wake(days_left=13), [])
        self.assertEqual(self.key.read_text(), "new")
        asked = Canvas.asked
        self.assertEqual(self.run_wake(), [])
        self.assertEqual(Canvas.asked, asked)

    def test_leaves_a_fresh_key_alone(self):
        self.assertEqual(self.run_wake(days_left=20), [])
        self.assertEqual(Canvas.asked, 0)

    def test_a_refused_key_stays_in_bitwarden_and_is_only_reported_near_the_end(self):
        Canvas.works = set()
        self.assertEqual(self.run_wake(days_left=10), [])
        self.assertEqual(self.key.read_text(), "old")
        self.assertIn("401", self.run_wake(days_left=5)[0]["text"])

    def test_a_failure_keeps_being_reported_but_is_tried_once_a_day(self):
        Canvas.works = set()
        self.run_wake(days_left=5)
        asked = Canvas.asked
        self.assertEqual(len(self.run_wake()), 1)
        self.assertEqual(Canvas.asked, asked)


if __name__ == "__main__":
    unittest.main()
