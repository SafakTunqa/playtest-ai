"""Opt-in integration checks. Only fresh, generated localhost databases are used."""

import os
import secrets
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import make_url

from playtest.live import create_live_app, database, migrate, retain

TEST_URL = os.getenv("PLAYTEST_TEST_DATABASE_URL")


@unittest.skipUnless(TEST_URL, "Requires a local PLAYTEST_TEST_DATABASE_URL")
class LiveBase(unittest.TestCase):
    """A fresh database, two service tokens and request helpers. No tests of its own."""

    @classmethod
    def setUpClass(cls):
        url = make_url(TEST_URL)
        if (url.drivername != "postgresql+psycopg" or url.host not in ("127.0.0.1", "::1")
                or url.database != "postgres" or url.query):
            raise ValueError("Use a dedicated local PostgreSQL test instance and its postgres database")
        control = psycopg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False),
                                  autocommit=True)
        cls.addClassCleanup(control.close)
        name = "playtest_check_" + uuid4().hex
        control.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        cls.addClassCleanup(control.execute, sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        cls.writer = secrets.token_hex(32)
        cls.reader = secrets.token_hex(32)
        values = {"PLAYTEST_DATABASE_URL": url.set(database=name).render_as_string(hide_password=False),
                  "PLAYTEST_INGEST_TOKEN": cls.writer, "PLAYTEST_ADMIN_TOKEN": cls.reader,
                  "PLAYTEST_PROJECT": "test-game", "PLAYTEST_OPENAI_KEY": ""}
        cls.enterClassContext(patch.dict(os.environ, values))
        for key in values:
            os.environ.pop(key + "_FILE", None)
        cls.engine = database()
        cls.addClassCleanup(cls.engine.dispose)
        # Exercise the actual v1 upgrade on a populated table before starting the service.
        with cls.engine.begin() as connection:
            connection.execute(text("""CREATE TABLE playtest_match_events (
                project VARCHAR(64), id VARCHAR(36), match_id VARCHAR(36) NOT NULL,
                code VARCHAR(64) NOT NULL, build VARCHAR(64) NOT NULL, round INTEGER NOT NULL,
                occurred_at TIMESTAMPTZ NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                payload_hash VARCHAR(64) NOT NULL, PRIMARY KEY (project, id))"""))
            connection.execute(text("""INSERT INTO playtest_match_events
                (project,id,match_id,code,build,round,occurred_at,payload_hash)
                VALUES ('legacy','old','old','match_connection_lost','v1',0,now(),'v1')"""))
        migrate(cls.engine)
        migrate(cls.engine)

    def setUp(self):
        self.client = self.enterContext(TestClient(create_live_app()))
        self.read = {"Authorization": "Bearer " + self.reader}
        self.write = {"Authorization": "Bearer " + self.writer}
        self.match = str(uuid4())
        self.path = "/v1/matches/" + self.match + "/events"
        self.base = {"id": str(uuid4()), "match_id": self.match, "build": "beta-1", "round": 0,
                     "code": "match_connection_lost", "occurred_at": "2026-01-01T00:00:00Z"}

    def post(self, *events):
        return self.client.post("/v1/events", headers=self.write, json={"events": events})

    def report(self):
        response = self.client.get(self.path, headers=self.read)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def finding_client(self, **options):
        project = "find-" + uuid4().hex
        self.enterContext(patch.dict(os.environ, PLAYTEST_PROJECT=project, **options))
        self.client = self.enterContext(TestClient(create_live_app()))
        return project

    def interruption(self, *, before=2, after=3, shown=3, seat="A"):
        trace = str(uuid4())
        events = []
        for i, code in enumerate(("player_disconnected", "reconnect_snapshot", "bid_rendered")):
            sample = dict(trace_id=trace, seat=seat, phase="auction", revision=6 if not i else 7,
                          bid=[before, after, shown][i])
            sample.update({"client_build": "android-1.0.4"} if i == 2 else {"connected": i + 1})
            events.append(dict(self.base, id=str(uuid4()), code=code, reconnect=sample,
                               occurred_at=f"2026-01-02T00:00:0{i}Z"))
        return events

    def feed(self, **params):
        r = self.client.get("/v1/findings", headers=self.read, params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()


class LiveTest(LiveBase):
    def test_findings_automatic_no_ticket_concurrent_delivery_and_correction(self):
        from concurrent.futures import ThreadPoolExecutor
        project = self.finding_client(PLAYTEST_OPENAI_KEY="not-a-real-key")
        a, b, c = self.interruption(shown=1)
        with patch("playtest.review.call_model", side_effect=AssertionError("unrequested model call")):
            self.assertEqual(self.post(c).status_code, 200)
            self.assertEqual(self.feed()["items"], [])
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(self.post, [a, b]))
            self.assertEqual([r.status_code for r in results], [200, 200])
            # Materialized already, before the first read of the completed trace.
            with self.engine.connect() as conn:
                self.assertEqual(conn.execute(text(
                    "SELECT kind FROM playtest_findings WHERE project=:p"), {"p": project}
                ).scalars().all(), ["bid_mismatch"])
            self.assertEqual(self.post(a, b, c).json(), {"accepted": 0, "duplicates": 3})
            item, = self.feed()["items"]
            self.assertEqual([e["id"] for e in item["evidence"]], [r["id"] for r in (a, b, c)])
            self.assertEqual(self.client.get("/v1/findings/summary", headers=self.read).json(),
                             {"unread": 1, "latest": item["id"]})
            uri = "/v1/findings/" + item["id"] + "/read"
            self.assertEqual(self.client.post(uri, headers=self.write).status_code, 401)
            self.assertEqual(self.client.post(uri, headers=self.read).status_code, 200)
            self.post(c)
            self.assertFalse(self.feed(unread=True)["items"])
            self.assertTrue(self.feed()["items"][0]["read"])
            # A contradictory late record supersedes the earlier comparison.
            self.post(dict(c, id=str(uuid4())))
            conflict, = self.feed()["items"]
            self.assertEqual(conflict["kind"], "trace_conflict")
            self.assertFalse(conflict["read"])
            self.assertEqual(self.client.post(uri, headers=self.read).status_code, 404)

    def test_findings_ignore_missing_receipts_and_changed_rounds(self):
        self.finding_client()
        self.post(*self.interruption())
        a, b, _ = self.interruption()
        self.post(a, b)
        a, b, c = self.interruption(before=5, after=1, shown=0, seat="B")
        self.post(a, dict(b, round=1), dict(c, round=1))
        a, b, _ = self.interruption(before=5, after=0, seat="B")
        self.post(a, dict(b, reconnect={**b["reconnect"], "phase": "round_result"}))
        self.assertEqual(self.feed()["items"], [])
        a, b, _ = self.interruption(before=4, after=2)
        self.post(a, b)
        items = self.feed()["items"]
        self.assertCountEqual([i["kind"] for i in items], ["repeated_disconnect", "bid_regression"])
        self.assertEqual(self.post(a, b).json()["duplicates"], 2)
        self.assertEqual(len(self.feed()["items"]), 2)
        # Isolate a malformed revision and a connection-loss termination.
        af, bf, _ = self.interruption(seat="B")
        self.post(dict(bf, reconnect={**bf["reconnect"], "revision": 6}), af, self.base)
        self.assertCountEqual([f["kind"] for f in self.feed()["items"]],
                              ["bid_regression", "repeated_disconnect", "trace_conflict",
                               "repeated_disconnect", "match_lost"])

    def test_findings_access_paging_expiration_and_project_isolation(self):
        project = self.finding_client()
        for route in ["/v1/findings", "/v1/findings/summary"]:
            self.assertEqual(self.client.get(route, headers=self.write).status_code, 401)
        self.assertEqual(self.client.get("/v1/findings?before=0", headers=self.read).status_code, 422)
        events = [dict(self.base, match_id=str(uuid4()), id=str(uuid4())) for _ in range(21)]
        self.post(*events)
        page = self.feed()
        self.assertFalse(page["ai_enabled"])
        self.assertEqual(len(page["items"]), 20)
        tail = self.feed(before=page["before"])
        self.assertIsNone(tail["before"])
        self.assertEqual(len({f["match_id"] for f in page["items"] + tail["items"]}), 21)
        item = tail["items"][0]
        with patch.dict(os.environ, PLAYTEST_PROJECT="other-" + project), TestClient(create_live_app()) as other:
            self.assertEqual(other.get("/v1/findings", headers=self.read).json()["items"], [])
            self.assertEqual(other.post("/v1/findings/"+item["id"]+"/read", headers=self.read).status_code, 404)
        with self.engine.begin() as conn:
            conn.execute(text("UPDATE playtest_findings SET oldest_source=now()-interval '31 days' "
                              "WHERE project=:p"), {"p": project})
            conn.execute(text("UPDATE playtest_match_events SET received_at=now()-interval '31 days' "
                              "WHERE project=:p"), {"p": project})
        self.assertEqual(retain(self.engine, 30), 21)
        self.assertFalse(self.feed()["items"])

    def test_finding_and_events_are_atomic_and_retriable(self):
        self.finding_client()
        a, b, c = self.interruption(shown=0)
        self.post(a)
        self.assertEqual(self.post(b, c, dict(a, build="reused-id")).status_code, 409)
        self.assertFalse(self.feed()["items"])
        self.assertEqual(self.report()["total"], 1)
        from sqlalchemy.exc import SQLAlchemyError
        with patch("playtest.findings.capture", side_effect=SQLAlchemyError("unavailable")):
            self.assertEqual(self.post(b, c).status_code, 503)
        self.assertFalse(self.feed()["items"])
        self.assertEqual(self.report()["total"], 1)
        self.assertEqual(self.post(b, c).json()["accepted"], 2)
        self.assertEqual([f["kind"] for f in self.feed()["items"]], ["bid_mismatch"])

    def test_finding_model_requires_exact_approval_minimizes_and_caches(self):
        self.finding_client(PLAYTEST_OPENAI_KEY="offline-only")
        note = "Dönüşte fiyat geride kaldı."
        def fake(key, packet):
            self.assertEqual(set(packet), {"finding", "events", "note"})
            self.assertEqual(packet["finding"], "bid_mismatch")
            for event in packet["events"].values():
                self.assertEqual(set(event), {"code", "round", "phase", "revision", "bid"})
            return ({"refs": ["e1", "e2", "e3"], "quote": "fiyat", "action": "render"},
                    {"input_tokens": 230, "output_tokens": 37})
        with patch("playtest.review.call_model", side_effect=fake) as model:
            self.post(*self.interruption(shown=1))
            item, = self.feed()["items"]
            path = "/v1/findings/" + item["id"] + "/analysis"
            data = dict(confirmed=True, evidence=[r["id"] for r in item["evidence"]], note=note)
            def send(headers=None, **kw):
                return self.client.post(path, headers=headers or self.read, json={**data, **kw})
            self.assertEqual(send(headers=self.write).status_code, 401)
            self.assertEqual(send(confirmed=False).status_code, 409)
            self.assertEqual(send(confirmed=1).status_code, 422)
            self.assertEqual(send(evidence=[str(uuid4())]).status_code, 409)
            self.assertEqual(send(note="İletişim a@example.com").status_code, 422)
            model.assert_not_called()
            result = send().json()
            self.assertEqual(result["status"], "ok")
            self.assertFalse(result["cached"])
            self.assertEqual(result["evidence"], data["evidence"])
            self.assertTrue(send().json()["cached"])
            model.assert_called_once()

    def test_access_boundaries_and_input_size(self):
        self.assertEqual(self.client.get("/readyz").status_code, 200)
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.assertEqual(self.client.get(self.path, headers=self.write).status_code, 401)
        self.assertEqual(self.client.post("/v1/events", headers=self.read).status_code, 401)
        self.assertEqual(self.client.post("/v1/events", headers=self.write, content="no").status_code, 415)
        self.assertEqual(self.client.post("/v1/events", headers={**self.write, "Content-Type": "application/json"},
                                          content=b" " * 65537).status_code, 413)
        self.assertEqual(self.post(dict(self.base, extra="raw log")).status_code, 422)
        future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        self.assertEqual(self.post(dict(self.base, occurred_at=future)).status_code, 422)
        self.assertEqual(self.report()["total"], 0)

    def test_upgrade_legacy_replay_and_project_isolation(self):
        with self.engine.begin() as connection:
            self.assertEqual(connection.execute(text("SELECT count(*) FROM playtest_match_events "
                                                      "WHERE project='legacy' AND reconnect IS NULL")).scalar(), 1)
        self.assertEqual(self.post(self.base).json(), {"accepted": 1, "duplicates": 0})
        self.assertEqual(self.post(self.base).json(), {"accepted": 0, "duplicates": 1})
        self.assertEqual(self.report()["reconnects"], [])
        with patch.dict(os.environ, PLAYTEST_PROJECT="different-game"), TestClient(create_live_app()) as other:
            self.assertEqual(other.get(self.path, headers=self.read).json()["total"], 0)

    def test_release_denominators_and_isolation(self):
        route = "/v1/reconnects/releases"
        self.assertEqual(self.client.get(route, headers=self.write).status_code, 401)
        with patch.dict(os.environ, PLAYTEST_PROJECT="comparison"), TestClient(create_live_app()) as client:
            def releases():
                response = client.get(route, headers=self.read)
                self.assertEqual(response.status_code, 200, response.text)
                return response.json()["releases"]

            def submit(build, mode, day):
                trace = str(uuid4())
                events = []
                for index, code in enumerate(("player_disconnected", "reconnect_snapshot", "bid_rendered")):
                    if index == 2 and mode in ("incomplete", "changed"):
                        break
                    data = {"trace_id": trace, "seat": "A", "revision": 1 if index == 0 else 3,
                            "bid": 0 if mode == "mismatch" and index == 2 else 2, "phase": "auction"}
                    if index == 2:
                        data["client_build"] = "web-1.0.3"
                    else:
                        data["connected"] = index + 1
                    events.append(dict(self.base, code=code, build=build, id=str(uuid4()), reconnect=data,
                                       round=1 if mode == "changed" and index else 0,
                                       occurred_at=f"2026-01-{day:02d}T12:00:00Z"))
                response = client.post("/v1/events", headers=self.write, json={"events": events})
                self.assertEqual(response.status_code, 200, response.text)

            self.assertEqual(releases(), [])
            submit("old", "matched", 1)
            self.assertEqual(len(releases()), 1)
            submit("previous", "incomplete", 2)
            submit("current", "matched", 3)
            submit("current", "mismatch", 4)
            submit("current", "incomplete", 5)
            submit("current", "changed", 6)
            current, previous = releases()
            self.assertEqual((current["build"], previous["build"]), ("current", "previous"))
            self.assertEqual(previous["comparable"], 0)
            self.assertEqual((current["returns"], current["comparable"], current["mismatches"],
                              current["incomplete"], current["changed"]), (4, 2, 1, 1, 1))
            self.assertEqual(current["clients"], [{"build": "web-1.0.3", "comparable": 2, "mismatches": 1}])
            with patch("playtest.releases.PER_BUILD", 2):
                limited = releases()[0]
                self.assertEqual((limited["returns"], limited["comparable"]), (2, 0))

    def test_full_evidence_across_match_window(self):
        trace = str(uuid4())
        events = []
        for i, code in enumerate(("player_disconnected", "reconnect_snapshot", "bid_rendered")):
            data = {"trace_id": trace, "seat": "A", "phase": "auction", "bid": 2 if i < 2 else 0,
                    "revision": 1 if i == 0 else 2}
            data.update({"connected": i + 1} if i < 2 else {"client_build": "web-1.0.4"})
            events.append(dict(self.base, id=str(uuid4()), code=code, reconnect=data,
                               occurred_at=f"2026-01-01T00:00:0{i}Z"))
        # Only the receipt is among the latest 50. Never join a same-trace event from another match.
        newer = [dict(self.base, id=str(uuid4()), occurred_at="2026-01-02T00:00:00Z") for _ in range(49)]
        unrelated = dict(events[0], id=str(uuid4()), match_id=str(uuid4()))
        self.assertEqual(self.post(*events, *newer, unrelated).status_code, 200)
        expected = [{"status": "mismatch", "trace_id": trace, "evidence": [e["id"] for e in events]}]
        result = self.report()
        self.assertEqual(result["reconnects"], expected)
        self.assertEqual(result["total"], 52)
        self.assertEqual({e["id"] for e in result["events"]}, {e["id"] for e in events + newer})

        # One more recent event removes the whole trace from the default page.
        self.assertEqual(self.post(dict(newer[0], id=str(uuid4()))).status_code, 200)
        page = self.report()
        self.assertEqual((page["total"], len(page["events"]), page["reconnects"]), (53, 50, []))
        choices = self.path.replace("/events", "/reconnects")
        self.assertEqual(self.client.get(choices, headers=self.write, params={"seat": "A"}).status_code, 401)
        for seat, number, expected_ids in (("A", 1, [trace]), ("B", 1, []), ("A", 2, []), ("A", None, [trace])):
            params = {"seat": seat}
            if number:
                params["round"] = number
            response = self.client.get(choices, headers=self.read, params=params)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual([c["id"] for c in response.json()["choices"]], expected_ids)
        query = {"trace_id": trace}
        self.assertEqual(self.client.get(self.path, headers=self.write, params=query).status_code, 401)
        result = self.client.get(self.path, headers=self.read, params=query).json()
        self.assertEqual(result["reconnects"], expected)
        self.assertEqual(result["total"], 3)
        self.assertEqual({e["id"] for e in result["events"]}, {e["id"] for e in events})
        with patch.dict(os.environ, PLAYTEST_PROJECT="another-game"), TestClient(create_live_app()) as other:
            self.assertEqual(other.get(self.path, headers=self.read, params=query).json()["events"], [])

    def test_review_requires_owner_and_current_evidence_and_caches(self):
        trace = str(uuid4())
        event = dict(self.base, code="reconnect_snapshot", reconnect={
            "trace_id": trace, "seat": "A", "revision": 7, "phase": "auction", "bid": 4, "connected": 2})
        self.assertEqual(self.post(event).status_code, 200)
        route = self.path.replace("/events", "/analysis")
        data = {"note": "Dönünce fiyat gerideydi.", "confirmed": True, "trace_id": trace, "seat": "A",
                "evidence": [event["id"]], "round": 1}
        self.assertEqual(self.client.post(route, headers=self.write, json=data).status_code, 401)
        self.assertEqual(self.client.post(route, headers=self.read, json=data).status_code, 503)
        with patch.dict(os.environ, PLAYTEST_OPENAI_KEY="unit-test-only"), TestClient(create_live_app()) as client, \
                patch("playtest.review.call_model") as model:
            def call(**kw):
                return client.post(route, headers=self.read, json=dict(data, **kw))
            for changes in ({"confirmed": False}, {"seat": "B"}, {"round": 2}, {"evidence": [str(uuid4())]}):
                self.assertEqual(call(**changes).status_code, 409)
            for note in ("Önemli test abc@ornek.test", "Tel 0555 111 11 11", "sk-secret-test-abcdef"):
                self.assertEqual(call(note=note).status_code, 422)
            self.assertEqual(call(messages=["raw"]).status_code, 422)
            model.assert_not_called()
            model.return_value = ({"action": "observe", "quote": "fiyat", "refs": ["snapshot"]},
                                  {"input_tokens": 110, "output_tokens": 35})
            result = call().json()
            self.assertEqual((result["action"],result["quote"],result["evidence"]),("observe","fiyat",data["evidence"]))
            self.assertFalse(result["cached"])
            self.assertTrue(call().json()["cached"])
            model.assert_called_once()
            packet = str(model.call_args.args[1])
            for private in (self.match, trace, event["id"]):
                self.assertNotIn(private, packet)
            for index, invalid in enumerate(({"action": "render"}, {"quote": "uydurma"}, {"refs": ["lost"]})):
                model.return_value = (dict({"action": "observe", "quote": "fiyat", "refs": ["snapshot"]}, **invalid),
                                      {"input_tokens": 101, "output_tokens": 21})
                self.assertEqual(call(note=f"Dönünce fiyat {index} gösterdi.").json()["status"], "rejected")
            with patch("playtest.review.MAX_ATTEMPTS", 1):
                self.assertEqual(call(note="Dönüşteki fiyat hatalı.").status_code, 429)

    def test_oversized_trace_is_never_partially_classified(self):
        trace = str(uuid4())
        sample = {"trace_id": trace, "seat": "A", "revision": 1, "phase": "auction", "bid": 2,
                  "connected": 1}
        for size in (80, 71):
            batch = [dict(self.base, id=str(uuid4()), code="player_disconnected", reconnect=sample)
                     for _ in range(size)]
            self.assertEqual(self.post(*batch).status_code, 200)
        for params in ({}, {"trace_id": trace}):
            response = self.client.get(self.path, headers=self.read, params=params)
            self.assertEqual(response.status_code, 409)
            self.assertNotIn("reconnects", response.json())

    def test_retry_out_of_order_and_conflict_rollback(self):
        trace = str(uuid4())

        def event(code, revision, **extra):
            return dict(self.base, id=str(uuid4()), code=code, reconnect={
                "trace_id": trace, "seat": "B", "revision": revision, "phase": "auction", "bid": 3, **extra})

        lost = event("player_disconnected", 3, connected=1)
        returned = event("reconnect_snapshot", 4, connected=2)
        rendered = event("bid_rendered", 4, client_build="android-1.0.3-4")
        self.assertEqual(self.post(rendered, self.base, rendered).json(), {"accepted": 2, "duplicates": 1})
        self.assertEqual(self.report()["reconnects"][0]["status"], "incomplete")
        self.assertEqual(self.post(lost, dict(rendered, build="different")).status_code, 409)
        self.assertEqual(self.report()["total"], 2)
        self.assertEqual(self.post(lost, dict(lost, build="different")).status_code, 409)
        self.assertEqual(self.post(lost, returned, rendered).json(), {"accepted": 2, "duplicates": 1})
        self.assertEqual(self.report()["reconnects"], [{
            "status": "matched", "trace_id": trace, "evidence": [e["id"] for e in (lost, returned, rendered)]}])
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE playtest_match_events SET received_at=now()-interval '31 days' "
                                    "WHERE id=:event"), {"event": rendered["id"]})
        self.assertEqual(retain(self.engine, 30), 1)
        self.assertEqual(self.report()["reconnects"][0]["status"], "incomplete")
