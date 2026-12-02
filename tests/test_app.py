"""Recette sur données synthétiques dans un répertoire temporaire."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import Api, ThreadingHTTPServer
from smarthealth import assistant, consultations, events, imaging, records, store


class SmartHealthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "demo.sqlite3"
        store.init_db(self.db)
        self.token = store.login(self.db, "dr-lina")
        self.doctor = store.session_user(self.db, self.token)
        self.ops = store.session_user(self.db, store.login(self.db, "ops"))
        self.patient = store.session_user(self.db, store.login(self.db, "p01"))

    def test_outage_concurrency_and_restart(self):
        events.set_channel(self.db, self.ops, False)

        def attempt(i):
            try:
                consultations.validate_request(
                    self.db, self.doctor, "c-p01", 1, "Compte rendu de test."
                )
                return 200
            except store.Problem as e:
                return e.status

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(2))), [200, 409])
        self.assertEqual(
            len(records.record(self.db, self.patient, "p01")["history"]), 1
        )
        for t in (0, 10, 30, 100, 200, 400, 800):
            events.tick(self.db, t)
        file = records.record(self.db, self.patient, "p01")
        self.assertEqual(len(file["history"]), 2)
        self.assertEqual(file["history"][0]["note"], "Compte rendu de test.")
        self.assertEqual(file["notifications"], [])
        self.assertIn(
            {"subscriber": "sms", "status": "failed", "n": 1},
            events.operations(self.db, self.ops)["deliveries"],
        )
        store.init_db(self.db)
        events.set_channel(self.db, self.ops, True)
        events.tick(self.db)
        with store.connection(self.db, write=True) as c:
            c.execute("UPDATE deliveries SET status='waiting',retry_at=0")
        events.tick(self.db)
        file = records.record(self.db, self.patient, "p01")
        self.assertEqual((len(file["history"]), len(file["notifications"])), (2, 1))

    def test_scopes_and_change_of_assignment(self):
        for fn in (
            lambda: records.record(self.db, self.patient, "p02"),
            lambda: consultations.validate_request(
                self.db, self.patient, "c-p01", 1, ""
            ),
            lambda: records.record(self.db, self.ops, "p01"),
            lambda: consultations.validate_request(
                self.db, self.doctor, "c-p04", 1, ""
            ),
        ):
            with self.assertRaises(store.Problem) as denied:
                fn()
            self.assertEqual(denied.exception.status, 403)
        with store.connection(self.db, write=True) as c:
            c.execute("UPDATE patients SET doctor='dr-idris' WHERE id='p01'")
        with self.assertRaises(store.Problem):
            assistant.authorized_sources(self.db, self.token, "p01")

    def test_device_retransmission(self):
        payload = {
            "seq": "one",
            "kind": "pulse",
            "value": 77,
            "measured": "2026-12-02T12:00:00Z",
        }

        def send(key="demo-sensor-p01"):
            return records.ingest(self.db, "sensor-p01", key, payload)

        self.assertTrue(send()["created"])
        self.assertFalse(send()["created"])
        payload["value"] = 78
        with self.assertRaises(store.Problem) as conflict:
            send()
        self.assertEqual(conflict.exception.status, 409)
        with self.assertRaises(store.Problem):
            send("incorrect")

    def test_assistant_uses_mcp_sources(self):
        with patch.dict("os.environ", {"SMARTHEALTH_OLLAMA_MODEL": ""}):
            data = assistant.summarize(
                self.db, self.doctor, self.token, "p01", "Dernière glycémie ?"
            )
            self.assertEqual(data["sources"][0]["id"], "D3")
            self.assertIn("[D3]", data["answer"])
            missing = assistant.summarize(
                self.db, self.doctor, self.token, "p01", "Météorites ?"
            )
            self.assertFalse(missing["sources"])

    def test_create_consultation_and_analyze(self):
        created = records.create_visit(
            self.db, self.doctor, "p02", "Suivi annuel", "2026-12-03T12:00:00+01:00"
        )
        agenda = records.workspace(self.db, self.doctor)["agenda"]
        self.assertIn(created["id"], [a["id"] for a in agenda])
        imaging.enqueue(self.db, self.doctor, "p02", [i % 256 for i in range(1024)])
        self.assertTrue(imaging.run_one(self.db))
        self.assertFalse(imaging.run_one(self.db))
        item = records.record(self.db, self.doctor, "p02")["images"][0]
        self.assertEqual(json.loads(item["result"])["mean"], 127.5)

    def test_http_cookie_origin_and_api(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
        server.db = self.db
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        with self.assertRaises(HTTPError) as err:
            urlopen(base + "/api/workspace")
        self.assertEqual(err.exception.code, 401)

        def login(origin):
            return urlopen(
                Request(
                    base + "/api/session",
                    data=b'{"identity":"p01"}',
                    headers={"Origin": origin, "Content-Type": "application/json"},
                )
            )

        with self.assertRaises(HTTPError) as err:
            login("http://elsewhere.invalid")
        self.assertEqual(err.exception.code, 403)
        with login(base) as resp:
            cookie = resp.headers["Set-Cookie"].split(";")[0]
            self.assertIn("HttpOnly", resp.headers["Set-Cookie"])
        with urlopen(
            Request(base + "/api/workspace", headers={"Cookie": cookie})
        ) as resp:
            self.assertEqual([p["id"] for p in json.load(resp)["patients"]], ["p01"])


if __name__ == "__main__":
    unittest.main()
