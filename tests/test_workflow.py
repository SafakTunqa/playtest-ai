import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import update

from playtest.app import create_app
from playtest.demo import DEMO_ISSUES, DEMO_REPORTS
from playtest.matching import openai_matches
from playtest.models import Report, utc_now
from playtest.worker import process_one


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.app = create_app(f"sqlite:///{Path(directory) / 'test.sqlite3'}", demo=True, embedded_worker=False)
        self.client = self.enterContext(TestClient(self.app))
        self.sessions = self.app.state.sessions
        self.inventory_issue = DEMO_ISSUES[0]["id"]
        title, description, build, platform = DEMO_REPORTS[0]
        self.payload = dict(title=title, description=description, build=build, platform=platform)

    def submit(self, key=None, **overrides):
        return self.client.post("/api/reports", json={**self.payload, **overrides},
                                headers={"Idempotency-Key": key or str(uuid4())})

    def drain(self):
        while process_one(self.sessions):
            pass

    def link(self, report_id):
        return self.client.post(f"/api/reports/{report_id}/review", json={"action": "link", "issue_id": self.inventory_issue})

    def test_idempotent_submission_and_conflict(self):
        key = str(uuid4())
        first = self.submit(key)
        duplicate = self.submit(key)
        self.assertEqual((first.status_code, duplicate.status_code), (201, 200))
        self.assertEqual(first.json()["id"], duplicate.json()["id"])
        self.assertEqual(self.submit(key, build="1.4.0").status_code, 409)

    def test_regression_requires_confirmation_and_records_build(self):
        report_id = self.submit().json()["id"]
        self.assertEqual(self.link(report_id).status_code, 409)
        self.drain()
        report = self.client.get(f"/api/reports/{report_id}").json()
        self.assertEqual(report["suggestions"][0]["issue_id"], self.inventory_issue)
        self.assertEqual(self.client.get(f"/api/issues/{self.inventory_issue}").json()["status"], "resolved")
        result = self.link(report_id).json()
        self.assertEqual(result["event"], "reopened")
        self.assertEqual(self.link(report_id).status_code, 409)
        history = self.client.get(f"/api/issues/{self.inventory_issue}").json()["history"]
        self.assertEqual((history[0]["kind"], history[0]["build"]), ("reopened", "1.3.0"))
        self.assertEqual([entry["kind"] for entry in history].count("reopened"), 1)
        self.assertEqual(self.client.post(f"/api/issues/{self.inventory_issue}/resolve", json={"build": "1.2.0"}).status_code, 422)
        self.assertEqual(self.client.post(f"/api/issues/{self.inventory_issue}/resolve", json={"build": "1.3.1"}).status_code, 200)

    def test_historical_report_does_not_reopen_fixed_issue(self):
        report_id = self.submit(build="1.2.0").json()["id"]
        self.drain()
        result = self.link(report_id).json()
        self.assertEqual(result["event"], "linked")
        self.assertEqual(result["issue"]["status"], "resolved")

    def test_expired_job_lease_is_recovered(self):
        report_id = self.submit().json()["id"]
        with self.sessions.begin() as session:
            session.execute(update(Report).where(Report.id == report_id).values(
                status="processing", lease="abandoned", attempts=1, next_attempt_at=utc_now() - timedelta(seconds=1)))
        self.drain()
        report = self.client.get(f"/api/reports/{report_id}").json()
        self.assertEqual(report["status"], "ready")

    def test_failed_model_job_can_be_retried(self):
        report_id = self.submit().json()["id"]
        now = utc_now()
        with self.sessions.begin() as session:
            session.execute(update(Report).where(Report.id == report_id).values(attempts=2, next_attempt_at=now - timedelta(days=1)))
        with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(503))) as client:
            process_one(self.sessions, client)
        self.assertEqual(self.client.get(f"/api/reports/{report_id}").json()["status"], "failed")
        self.assertEqual(self.client.post(f"/api/reports/{report_id}/retry").json()["status"], "queued")
        self.drain()
        self.assertEqual(self.client.get(f"/api/reports/{report_id}").json()["status"], "ready")

    def test_model_suggestions_require_real_candidate_and_quotes(self):
        issue = DEMO_ISSUES[0]
        valid = {"issue_id": issue["id"], "reason": "Benzer tetikleyici", "report_quote": "ekran kilitleniyor", "issue_quote": "oyun donuyor"}
        response = {"matches": [{**valid, "issue_id": str(uuid4())}, {**valid, "report_quote": "uydurma alıntı"}, valid, valid]}

        def mock(request):
            self.assertEqual(json.loads(request.content)["store"], False)
            return httpx.Response(200, json={"status": "completed", "output": [{"content": [
                {"type": "output_text", "text": json.dumps(response)}]}]})

        with httpx.Client(transport=httpx.MockTransport(mock)) as client:
            self.assertEqual(openai_matches(self.payload, DEMO_ISSUES, client), [valid])
