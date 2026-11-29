"""Verify the student switch through the local demo's API."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from starlette.testclient import TestClient

from config import CASES
from web import create_app


class DemoScopeTests(unittest.TestCase):
    def test_student_switch_keeps_lookup_scoped_and_comparison_reproducible(self):
        with (
            TemporaryDirectory() as folder,
            TestClient(create_app(Path(folder) / "demo.sqlite3"), base_url="http://localhost") as client,
        ):
            initial = client.get("/api/demo")
            self.assertEqual(initial.status_code, 200)
            self.assertEqual(initial.json()["student_id"], "S001")
            invalid = client.post("/api/student", json={"student_id": "S999"})
            self.assertEqual(invalid.status_code, 400)
            advanced = client.post("/api/demo", json={"level": "advanced"})
            self.assertEqual(advanced.status_code, 200)

            question = CASES["anxious"]
            first = client.post("/api/ask", json={"student_id": "S001", "message": question}).json()
            self.assertEqual(first["status"], "awaiting_approval")
            self.assertEqual(first["exercise"]["exercise_id"], "D02")
            self.assertEqual(first["history"]["recent_correct"], 4)

            switch = client.post("/api/student", json={"student_id": "S003"})
            self.assertEqual(switch.status_code, 200)
            self.assertEqual(switch.json()["student_id"], "S003")
            self.assertEqual(switch.json()["history"]["recent_correct"], 1)
            self.assertEqual(client.post("/api/demo", json={"level": "basic"}).status_code, 409)

            foreign = client.post("/api/ask", json={"student_id": "S001", "message": question}).json()
            self.assertEqual(foreign["error_code"], "not_found")
            self.assertIsNone(foreign["profile"])
            self.assertEqual(client.post("/api/review", json={"decision": "approve", "run_id": first["run_id"]}).status_code, 409)

            second = client.post("/api/ask", json={"student_id": "S003", "message": question}).json()
            self.assertEqual(second["status"], "awaiting_approval")
            self.assertEqual(second["exercise"]["exercise_id"], "D01")
            self.assertEqual(second["history"]["recent_correct"], 1)
            self.assertEqual(second["profile"]["grade"], first["profile"]["grade"])
            self.assertEqual(second["profile"]["progress"], first["profile"]["progress"])
            self.assertEqual(second["emotion"], first["emotion"])
            self.assertEqual(second["facts"], first["facts"])
            self.assertEqual(second["sources"], first["sources"])
