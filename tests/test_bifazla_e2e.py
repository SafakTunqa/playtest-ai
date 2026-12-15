"""End-to-end checks against the private BiFazla game server. Local only, never published."""

import os
import shutil
import socket
import subprocess
import threading
import time
import unittest
from pathlib import Path

import uvicorn

from playtest.live import create_live_app
from test_live import TEST_URL, LiveBase

GAME_DIR = os.getenv("BIFAZLA_SERVER_DIR")


@unittest.skipUnless(GAME_DIR, "Requires BIFAZLA_SERVER_DIR and its test dependencies")
class BifazlaGameTest(LiveBase):
    def test_bifazla_to_authenticated_admin(self):
        self._check_game("test/playtestReconnect.test.js")

    def test_bifazla_support_review(self):
        self._check_game(str(Path(__file__).resolve().with_name("bifazla_support.cjs")))

    def _check_game(self, script):
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_live_app(), log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started or not thread.is_alive():
                    break
                time.sleep(0.05)
            self.assertTrue(server.started)
            node_env = {k: v for k, v in os.environ.items() if not k.startswith("PLAYTEST_")}
            node_env.update(POSTGRES_TEST_URL=TEST_URL.replace("postgresql+psycopg:", "postgresql:"),
                            PLAYTEST_TEST_ORIGIN=f"http://127.0.0.1:{listener.getsockname()[1]}",
                            PLAYTEST_TEST_WRITER=self.writer, PLAYTEST_TEST_READER=self.reader)
            subprocess.run([shutil.which("node") or "node", "--no-experimental-sqlite", "--test",
                            "--test-timeout=60000", script],
                           cwd=Path(GAME_DIR), env=node_env, check=True, timeout=90)
        finally:
            server.should_exit = True
            thread.join(timeout=10)


if __name__ == "__main__":
    unittest.main()
