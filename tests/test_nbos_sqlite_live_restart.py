"""Real loopback HTTP proof of opt-in SQLite session restart recovery."""

import os
import sqlite3
from gateway.nbos_sqlite_audit import verify_audit
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest

import httpx


class SQLiteReferenceRestartSmoke(unittest.TestCase):
    @staticmethod
    def _free_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp.name) / "reference.sqlite")
        self.port = self._free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.bearer = "sqlite-live-reference-test-only-bearer-1234567890"
        self.client = httpx.Client(timeout=3, follow_redirects=False)
        self.proc = None
        self._start()

    def tearDown(self):
        self._stop()
        self.client.close()
        self.temp.cleanup()

    def _start(self):
        env = os.environ.copy()
        env["LRS_GATEWAY_API_TOKEN"] = self.bearer
        env["LRS_NBOS_REFERENCE_SQLITE_PATH"] = self.db_path
        env.pop("LRS_ENABLE_EXPERIMENTAL_ROUTES", None)
        self.proc = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "gateway.nbos_reference:app",
                "--host", "127.0.0.1", "--port", str(self.port),
                "--no-access-log",
            ],
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        for _ in range(80):
            if self.proc.poll() is not None:
                self.fail("SQLite reference Uvicorn process exited on startup")
            try:
                response = self.client.get(self.url + "/")
                if response.status_code == 200:
                    return
            except httpx.RequestError:
                pass
            time.sleep(0.1)
        self.fail("SQLite reference Uvicorn process did not become ready")

    def _stop(self):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        self.proc = None

    def _headers(self, token=None):
        headers = {"Authorization": "Bearer " + self.bearer}
        if token is not None:
            headers["X-NBOS-Session-Token"] = token
        return headers

    def test_restart_recovers_session_cas_and_revocation(self):
        caps = self.client.get(
            self.url + "/nbos/v1/capabilities", headers=self._headers()
        )
        self.assertEqual(caps.status_code, 200)
        self.assertEqual(
            caps.json()["reference_sessions"]["storage"],
            "sqlite_wal_local_disk",
        )
        self.assertEqual(
            caps.json()["reference_sessions"]["mutation_audit"],
            "transactional_sqlite_sha256_chain_offline_only",
        )
        created = self.client.post(
            self.url + "/sessions",
            headers=self._headers(), json={"ttl_seconds": 120},
        )
        self.assertEqual(created.status_code, 201)
        session = created.json()
        sid, token = session["session_id"], session["session_token"]
        route = self.url + "/sessions/" + sid
        first = self.client.post(
            route + "/execute", headers=self._headers(token),
            json={"source": "/local.set --name=x --value=4", "expected_version": 0},
        )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["version"], 1)

        self._stop()
        self._start()
        self.assertEqual(Path(self.db_path).stat().st_mode & 0o777, 0o600)
        recovered = self.client.get(route, headers=self._headers(token))
        self.assertEqual(recovered.status_code, 200)
        self.assertEqual(recovered.json()["version"], 1)
        self.assertEqual(recovered.json()["registers"], {"x": 4})
        stale = self.client.post(
            route + "/execute", headers=self._headers(token),
            json={"source": "/local.add --name=x --value=8",
                  "expected_version": 0},
        )
        self.assertEqual(stale.status_code, 409)
        second = self.client.post(
            route + "/execute", headers=self._headers(token),
            json={"source": "/local.add --name=x --value=8",
                  "expected_version": 1},
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["version"], 2)
        self.assertEqual(second.json()["final_locals"], {"x": 12})
        self.assertEqual(
            self.client.delete(route, headers=self._headers(token)).status_code,
            204,
        )

        self._stop()
        self._start()
        unavailable = self.client.get(route, headers=self._headers(token))
        self.assertEqual(unavailable.status_code, 404)
        self.assertNotIn("12", unavailable.text)
        # Audit rows and their hash chain survive the same real TCP Uvicorn
        # restarts as committed bounded register state.
        with sqlite3.connect(self.db_path) as connection:
            summary = verify_audit(connection)
            action_names = [
                row[0] for row in connection.execute(
                    "SELECT action FROM reference_audit ORDER BY seq"
                )
            ]
        self.assertEqual(summary["events"], 4)
        self.assertEqual(
            action_names,
            ["create", "execute", "execute", "revoke"],
        )


if __name__ == "__main__":
    unittest.main()
