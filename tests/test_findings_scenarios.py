"""Eight synthetic matches replayed through the real ingest API.

Five matches must raise exactly one finding each. The other three are normal play or missing
evidence and must stay quiet. No support ticket is involved and no model may be called.
"""

import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from test_live import LiveBase

SERVER_BUILD = "server-1.0.4"
CLIENT_BUILD = "android-1.0.4"


class FindingScenarioTest(LiveBase):
    def setUp(self):
        super().setUp()
        self.finding_client()
        self.clock = datetime.now(timezone.utc) - timedelta(minutes=10)

    def event(self, match, code, round_, reconnect=None):
        self.clock += timedelta(seconds=2)
        event = dict(id=str(uuid4()), match_id=match, code=code, build=SERVER_BUILD, round=round_,
                     occurred_at=self.clock.isoformat())
        if reconnect:
            event["reconnect"] = reconnect
        return event

    def reconnect(self, match, *, away, back, screen=None, seat="A", round_=0, back_round=None,
                  revision=6, back_revision=None):
        """Bids at the drop, in the server's return snapshot and in the app's render receipt."""
        back_round = round_ if back_round is None else back_round
        back_revision = revision + 1 if back_revision is None else back_revision
        state = dict(trace_id=str(uuid4()), seat=seat, phase="auction")
        events = [
            self.event(match, "player_disconnected", round_, dict(state, revision=revision, bid=away, connected=1)),
            self.event(match, "reconnect_snapshot", back_round,
                       dict(state, revision=back_revision, bid=back, connected=2)),
        ]
        if screen is not None:
            events.append(self.event(match, "bid_rendered", back_round,
                                     dict(state, revision=back_revision, bid=screen, client_build=CLIENT_BUILD)))
        return events

    def test_eight_matches_five_findings_three_quiet(self):
        def three_drops(match):
            return [e for r in range(3) for e in self.reconnect(match, away=2, back=2, screen=2, seat="B", round_=r)]

        scenarios = [
            ("opponent raised while the player was away",
             lambda m: self.reconnect(m, away=2, back=3, screen=3), []),
            ("auction ended while the player was away",
             lambda m: self.reconnect(m, away=2, back=1, screen=1, back_round=1), []),
            ("screen receipt never arrived",
             lambda m: self.reconnect(m, away=2, back=2), []),
            ("screen kept a stale bid",
             lambda m: self.reconnect(m, away=3, back=5, screen=3), ["bid_mismatch"]),
            ("bid fell inside the same auction",
             lambda m: self.reconnect(m, away=4, back=2, screen=2), ["bid_regression"]),
            ("same player dropped three times", three_drops, ["repeated_disconnect"]),
            ("match ended by connection loss",
             lambda m: [self.event(m, "match_connection_lost", 4)], ["match_lost"]),
            ("records contradict each other",
             lambda m: self.reconnect(m, away=2, back=2, screen=2, back_revision=6), ["trace_conflict"]),
        ]
        matches = {}
        with patch("playtest.review.call_model", side_effect=AssertionError("unrequested model call")):
            for name, build, expected in scenarios:
                match = str(uuid4())
                matches[match] = (name, expected)
                response = self.post(*build(match))
                self.assertEqual(response.status_code, 200, response.text)
            feed = self.feed()["items"]
        for match, (name, expected) in matches.items():
            with self.subTest(name):
                self.assertEqual(sorted(item["kind"] for item in feed if item["match_id"] == match), expected)
        self.assertEqual(len(feed), 5)
        summary = self.client.get("/v1/findings/summary", headers=self.read).json()
        self.assertEqual(summary["unread"], 5)


if __name__ == "__main__":
    unittest.main()
