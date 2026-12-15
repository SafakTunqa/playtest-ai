import unittest
from copy import deepcopy
from uuid import uuid4

from pydantic import ValidationError

from playtest.live import EventInput
from playtest.reconnect import analyze_reconnects


def sample_chain():
    match, trace = str(uuid4()), str(uuid4())

    def event(code, revision, bid, **source):
        return {"id": str(uuid4()), "match_id": match, "occurred_at": "2026-01-01T00:00:00Z",
                "build": "server-1", "round": 0, "code": code,
                "reconnect": {"trace_id": trace, "seat": "A", "revision": revision,
                              "phase": "auction", "bid": bid, **source}}
    return [event("player_disconnected", 4, 1, connected=1),
            event("reconnect_snapshot", 6, 2, connected=2),
            event("bid_rendered", 6, 2, client_build="android-1.0.3-4")]


class ReconnectTest(unittest.TestCase):
    def setUp(self):
        self.events = sample_chain()
        self.lost, self.sent, self.shown = self.events

    def status(self, *events):
        result, = analyze_reconnects(events or self.events)
        return result["status"]

    def test_price_can_change_during_disconnect_and_delivery_can_be_reversed(self):
        for event in self.events:
            EventInput.model_validate(event)
        result, = analyze_reconnects(reversed(self.events))
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["evidence"], [e["id"] for e in self.events])

    def test_zero_price_is_evidence_not_missing_data(self):
        self.shown["reconnect"]["bid"] = 0
        self.assertEqual(self.status(), "mismatch")

    def test_incomplete_traces_never_confirm_a_defect(self):
        self.assertEqual(self.status(self.lost), "no_return")
        self.assertEqual(self.status(self.lost, self.sent), "incomplete")
        self.assertEqual(self.status(self.sent, self.shown), "incomplete")
        self.assertEqual(self.status(self.lost, self.shown), "incomplete")
        self.shown["reconnect"]["trace_id"] = str(uuid4())
        self.assertEqual([item["status"] for item in analyze_reconnects(self.events)], ["incomplete"] * 2)

    def test_phase_or_auction_change_is_not_a_price_loss(self):
        self.sent["reconnect"]["phase"] = "round_result"
        self.assertEqual(self.status(self.lost, self.sent), "phase_changed")
        self.sent["round"] = 1
        self.assertEqual(self.status(self.lost, self.sent), "different_round")

    def test_ambiguous_evidence_is_never_a_match(self):
        for patch in ({"revision": 7}, {"seat": "B"}):
            changed = deepcopy(self.shown)
            changed["reconnect"].update(patch)
            self.assertEqual(self.status(self.lost, self.sent, changed), "conflict")
        for patch in ({"build": "other"}, {"round": 1}):
            self.assertEqual(self.status(self.lost, self.sent, {**self.shown, **patch}), "conflict")
        self.assertEqual(self.status(*self.events, dict(self.shown, id=str(uuid4()))), "conflict")
        self.lost["reconnect"]["revision"] = 6
        self.assertEqual(self.status(), "conflict")

    def test_strict_payloads_reject_untrusted_identifiers_and_invalid_values(self):
        for patch in ({"bid": True}, {"bid": -1}, {"bid": 21}, {"seat": "C"},
                      {"revision": 0}, {"player_id": "private"}, {"token": "private"},
                      {"client_build": "name@example.org"}, {"client_build": None}, {"connected": 1}):
            invalid = deepcopy(self.shown)
            invalid["reconnect"].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                EventInput.model_validate(invalid)
        for event in (dict(self.sent, reconnect=None), dict(self.lost, code="match_connection_lost"),
                      dict(self.shown, code="reconnect_snapshot"), dict(self.lost, message="raw log")):
            with self.assertRaises(ValidationError):
                EventInput.model_validate(event)
