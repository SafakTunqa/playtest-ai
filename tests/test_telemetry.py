import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from import_unity_log import prepare_archive
from playtest.app import create_app


class TelemetryTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"OPENAI_API_KEY": ""}))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        app = create_app(f"sqlite:///{self.folder / 'unity.sqlite3'}", demo=False, embedded_worker=False)
        self.client = self.enterContext(TestClient(app))
        self.event = dict(kind="Exception", message="NullReferenceException: Missing object.",
                          stack_trace="Game.Inventory.Open () (at Assets/Inventory.cs:54)")

    def payload(self, *events, **fields):
        return {**dict(id=str(uuid4()), project="trap-platformer", build="1.0",
                       scenario="inventory-open", source="editor", platform="WindowsEditor", events=events), **fields}

    def upload(self, payload):
        return self.client.post("/api/telemetry/runs", json=payload)

    def first_group(self):
        return self.client.get("/api/telemetry").json()["groups"][0]

    def test_versions_and_completed_clean_run(self):
        first = self.payload(self.event, self.event)
        second_line = {**self.event, "stack_trace": "  at Game.Inventory.Open () [0x022] in Inventory.cs:700"}
        self.assertEqual(self.upload(first).status_code, 201)
        self.assertEqual(self.upload(first).status_code, 200)
        self.assertEqual(self.upload(self.payload(second_line, build="1.1")).status_code, 201)
        self.assertEqual(self.upload(self.payload(build="1.2")).status_code, 201)
        self.upload(self.payload(build="1.3", scenario="menu"))
        self.upload(self.payload(build="1.4", source="player"))
        self.upload(self.payload(build="1.5", capture_kind="archive"))
        group = self.first_group()
        self.assertEqual(group["occurrences"], 3)
        builds = self.client.get(f"/api/telemetry/issues/{group['id']}").json()["builds"]
        self.assertEqual([(b["build"], b["affected"], b["runs"], b["occurrences"]) for b in builds],
                         [("1.0", 1, 1, 2), ("1.1", 1, 1, 1), ("1.2", 0, 1, 0)])
        self.assertEqual(self.upload({**first, "build": "2.0"}).status_code, 409)

    def test_archived_repeat_count_and_privacy(self):
        log = self.folder / "Editor.log"
        row = "NullReferenceException: contact example@example.org, missing 'C:/Private/Game.cs'\n at Game.Inventory.Open () [0x2] in C:/Private/Game.cs:43\n\n"
        log.write_text(row * 312, encoding="utf-8")
        payload = prepare_archive(log, "Game", "archive-unknown", "Windows", "editor", "Game.Inventory.Open")
        self.assertEqual(payload.events[0].repeat_count, 312)
        self.assertNotIn("example@example.org", payload.model_dump_json())
        self.assertNotIn("Private", payload.model_dump_json())
        self.assertEqual(self.upload(payload.model_dump(mode="json")).json()["errors"], 312)
        self.assertEqual(self.first_group()["occurrences"], 312)

    def test_summary_validates_evidence_and_caches_same_log(self):
        self.upload(self.payload(self.event))
        url = f"/api/telemetry/issues/{self.first_group()['id']}/summary"
        self.assertEqual(self.client.post(url).status_code, 503)
        calls = []

        def mock(request):
            message = json.loads(request.content)
            evidence = json.loads(message["input"])
            calls.append(evidence)
            self.assertFalse(message["store"])
            result = dict(observation="Obje eksik.", next_check="Open metodunu incele.",
                          evidence_ids=["invented"] if len(calls) == 1 else [evidence["examples"][0]["id"]])
            return httpx.Response(200, json=dict(status="completed", output=[dict(content=[
                dict(type="output_text", text=json.dumps(result))])]))

        with patch.dict(os.environ, {"OPENAI_API_KEY": "test"}), patch("playtest.telemetry.model_client",
                side_effect=lambda _: httpx.Client(transport=httpx.MockTransport(mock))):
            self.assertEqual(self.client.post(url).status_code, 502)
            self.assertEqual(self.client.post(url).status_code, 200)
            self.upload(self.payload(self.event))
            self.assertEqual(self.client.post(url).status_code, 200)
        self.assertEqual(len(calls), 2)
