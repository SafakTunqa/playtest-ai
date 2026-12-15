"""Network-free checks of the Responses contract and the fixed pilot fixtures."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import httpx

from playtest import review
from tools.model_evaluation import case, CASES, evaluate, sol_cost, sol_model


class ModelContractTest(unittest.TestCase):
    def setUp(self):
        self.packet = case(1, "mismatch", "Döndüğümde eski fiyat görünüyordu.")

    def test_provider_gets_only_the_reduced_packet(self):
        result = {"quote": "eski fiyat", "action": "render", "refs": ["snapshot", "rendered"]}
        body = {"status": "completed", "usage": {"input_tokens": 110, "output_tokens": 24}, "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(result)}]}]}
        with patch("playtest.review.httpx.post", return_value=httpx.Response(
                200, json=body, request=httpx.Request("POST", "https://example.invalid"))) as post:
            value, usage = review.call_model("test-only", self.packet)
        params = post.call_args.kwargs["json"]
        self.assertIs(params["store"], False)
        self.assertIs(params["text"]["format"]["strict"], True)
        self.assertEqual(params["max_output_tokens"], 200)
        self.assertEqual(json.loads(params["input"]), self.packet)
        self.assertEqual(set(self.packet), {"note", "status", "events"})
        self.assertEqual(usage["input_tokens"], 110)
        self.assertEqual(review.validated(value, self.packet)["action"], "render")

    def test_invalid_responses_and_unsupported_evidence_are_not_displayed(self):
        for status, content in (("completed", [{"type": "refusal"}]), ("incomplete", []), ("completed", [])):
            message = {"status": status, "output": [{"type": "message", "content": content}]}
            with patch("playtest.review.httpx.post", return_value=httpx.Response(
                    200, json=message, request=httpx.Request("POST", "https://example.invalid"))):
                with self.assertRaises(ValueError):
                    review.call_model("test-only", self.packet)
        for refs in ([], ["lost"], ["snapshot"], ["snapshot", "snapshot"], ["snapshot", "made-up"]):
            with self.assertRaises(ValueError):
                review.validated({"quote": "eski fiyat", "action": "render", "refs": refs}, self.packet)

    def test_finding_actions_are_bounded_by_kind_and_all_sources(self):
        for kind, action in review.FINDING_CHECKS.items():
            labels = ["e1", "e2", "e3", "e4"][:{
                "match_lost": 1, "bid_regression": 2, "trace_conflict": 4
            }.get(kind, 3)]
            packet = {"finding": kind, "events": dict.fromkeys(labels, {}), "note": "Kayıtlar incelensin."}
            answer = {"quote": "Kayıtlar", "action": action, "refs": labels}
            self.assertEqual(review.validated(answer, packet)["action"], action)
            for change in ({"action": "input"}, {"refs": labels[:-1]}, {"quote": "uydurma"}):
                with self.assertRaises(ValueError):
                    review.validated({**answer, **change}, packet)
            self.assertNotIn("finding", self.packet)
            self.assertNotEqual(review._contract(packet), review._contract(self.packet))

    def test_pilot_has_three_balanced_sets_with_no_expected_labels_in_prompts(self):
        rows = json.loads(CASES.read_text(encoding="utf-8"))
        self.assertEqual(len({note for _, note, _ in rows}), 30)
        for group in ("matched", "mismatch", "incomplete"):
            self.assertEqual(sum(status == group for status, _, _ in rows), 10)
        for index, (status, note, expected) in enumerate(rows, 1):
            self.assertNotIn("expected", case(index, status, note))
            self.assertIn(expected, review.ACTIONS)

    def test_sol_medium_preserves_instructions_and_counts_reasoning_once(self):
        def handler(request):
            data = json.loads(request.content)
            self.assertEqual(data["model"], "gpt-6.2-sol")
            self.assertEqual(data["reasoning"], {"effort": "medium"})
            self.assertEqual(data["instructions"], review.PROMPT)
            self.assertEqual(data["text"]["format"]["schema"], review._SCHEMA)
            self.assertEqual(json.loads(data["input"]), self.packet)
            self.assertNotIn("temperature", data)
            self.assertFalse(data["store"])
            value = {"quote": "eski fiyat", "action": "render", "refs": ["snapshot", "rendered"]}
            return httpx.Response(200, json={"status": "completed", "usage": {"input_tokens": 100},
                "output": [{"type": "reasoning"}, {"type": "message", "content": [
                    {"type": "output_text", "text": json.dumps(value)}]}]})
        with httpx.Client(base_url="https://example.invalid", transport=httpx.MockTransport(handler)) as client:
            result, _, error = sol_model(client, self.packet)
        self.assertIsNone(error)
        self.assertEqual(review.validated(result, self.packet)["action"], "render")
        self.assertAlmostEqual(sol_cost([{"input": 100, "cached_input": 20, "reasoning": 30, "output": 50}]),
                               (80 * 2 + 20 * 0.1 + 50 * 10) / 1e6)

    def test_sol_high_only_changes_effort_and_preserves_evidence_gate(self):
        client = Mock()
        value = {"action": "render", "quote": "eski fiyat", "refs": []}
        response = {"status": "completed", "usage": {"input_tokens": 10, "output_tokens": 24},
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}]}
        client.post.return_value.json.return_value = response
        sol_model(client, self.packet)
        medium = client.post.call_args.kwargs["json"]
        rows = [("mismatch", self.packet["note"], "render")]
        with patch("builtins.print"):
            result = evaluate(rows, "sol", None, client, effort="high")[0]
        high = client.post.call_args.kwargs["json"]
        self.assertEqual(high, {**medium, "reasoning": {"effort": "high"}})
        self.assertEqual((result["raw"], result["accepted"], result["refs"]), ("render", None, []))
        response["reasoning"] = {"effort": "medium"}
        with self.assertRaisesRegex(RuntimeError, "reasoning setting"):
            sol_model(client, self.packet, "high")

    def test_sol_incomplete_is_billed_and_checkpoint_resumes_without_repeating_calls(self):
        client = Mock()
        client.post.return_value.json.return_value = {
            "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
            "usage": {"input_tokens": 30, "output_tokens": 1200, "output_tokens_details": {"reasoning_tokens": 1200}}}
        rows = json.loads(CASES.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as d, patch("builtins.print"):
            checkpoint = Path(d) / "results.partial"
            evaluate(rows[:1], "sol", None, client, checkpoint)
            results = evaluate(rows[:2], "sol", None, client, checkpoint)
        self.assertEqual(client.post.call_count, 2)
        self.assertEqual(results[0]["error"], "max_output_tokens")
        self.assertIsNone(results[0]["accepted"])
        self.assertEqual(results[0]["reasoning"], 1200)
        self.assertAlmostEqual(sol_cost(results), 0.02412)
