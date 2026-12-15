"""Paired, synthetic smoke evaluation. Does not read match, support or admin databases."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import time
from uuid import UUID, uuid5

import httpx

from playtest import review
from playtest.reconnect import analyze_reconnects


CASES = Path(__file__).with_name("triage_cases.json")
BASELINE = {"matched": "clarify", "mismatch": "render", "incomplete": "observe"}
LOCAL_MODEL = "Qwen3-1.7B-Q8_0"
SOL_MODEL = "gpt-6.2-sol"
SOL_EFFORT = "medium"
SOL_LIMIT = 1200  # Visible output and reasoning share this limit.
SOL_PILOT_USD = 0.45  # Reserve room for earlier mini and Sol medium runs.


def simple_rule(status, note):
    note = note.lower()
    for action, pattern in (("input", r"düğme|hamlem|bastı|artırma"),
                            ("turn", r"sıra|süre|sayaç"), ("owner", r"kime|kimin|kazan|sahibi")):
        if re.search(pattern, note):
            return action
    return BASELINE[status]


def case(index, status, note):
    trace = uuid5(UUID(int=0), f"fixture-{index}")
    events = []
    for n, code in enumerate(("player_disconnected", "reconnect_snapshot", "bid_rendered")):
        if status == "incomplete" and n == 2:
            continue
        rec = {"seat": "A", "trace_id": str(trace), "revision": 2 if not n else 3,
               "phase": "auction", "bid": [2, 4, 4 if status == "matched" else 2][n]}
        events.append({"id": str(uuid5(trace, code)), "code": code, "round": 1, "build": "test", "reconnect": rec})
    verdicts = analyze_reconnects(events)
    assert verdicts[0]["status"] == status
    data = review.AnalysisRequest(trace_id=trace, note=note, seat="A", round=2, confirmed=True,
                                  evidence=[e["id"] for e in events])
    packet, _ = review.prepare(data, {"events": events, "reconnects": verdicts})
    return packet


def local_model(client, packet):
    response = client.post("/v1/chat/completions", json={
        "model": LOCAL_MODEL, "temperature": 0, "max_tokens": 200, "seed": 7,
        "messages": [{"role": "system", "content": review.PROMPT},
                     {"role": "user", "content": json.dumps(packet, ensure_ascii=False)}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "first_check", "strict": True, "schema": review._SCHEMA}},
        "chat_template_kwargs": {"enable_thinking": False},
    })
    response.raise_for_status()
    body = response.json()
    choice = body["choices"][0]
    if choice["finish_reason"] != "stop":
        raise ValueError("incomplete")
    return json.loads(choice["message"]["content"]), body["usage"]


def sol_model(client, packet, effort=SOL_EFFORT):
    payload = {"model": SOL_MODEL, "store": False, "reasoning": {"effort": effort},
               "max_output_tokens": SOL_LIMIT, "instructions": review.PROMPT,
               "input": json.dumps(packet, ensure_ascii=False),
               "text": {"format": {"type": "json_schema", "name": "first_check",
                                   "strict": True, "schema": review._SCHEMA}}}
    for attempt in range(3):
        response = client.post("/v1/responses", json=payload)
        if response.status_code != 429 or response.json().get("error", {}).get("code") != "rate_limit_exceeded":
            break
        if attempt < 2:
            time.sleep(22)
    response.raise_for_status()
    body = response.json()
    usage = body["usage"]
    returned_effort = (body.get("reasoning") or {}).get("effort")
    if returned_effort is not None and returned_effort != effort:
        raise RuntimeError("Unexpected reasoning setting.")
    parts = [p for item in body.get("output", []) if item.get("type") == "message" for p in item["content"]]
    if body.get("status") != "completed":
        return None, usage, (body.get("incomplete_details") or {}).get("reason", "incomplete")
    if len(parts) != 1 or parts[0].get("type") != "output_text":
        return None, usage, "refusal or missing output"
    try:
        return json.loads(parts[0]["text"]), usage, None
    except (ValueError, TypeError, KeyError):
        return None, usage, "invalid JSON"


def sol_cost(items):
    # The Responses API already includes reasoning tokens in output_tokens.
    return round(sum((i["input"] - i["cached_input"]) * 2 + i["cached_input"] * 0.10
                     + i["output"] * 10 for i in items) / 1e6, 9)


def evaluate(rows, backend, key, client=None, checkpoint=None, *, effort=SOL_EFFORT):
    output = []
    if checkpoint and checkpoint.exists():
        output = json.loads(checkpoint.read_text(encoding="utf-8"))
    for index, (status, note, expected) in enumerate(rows[len(output):], len(output) + 1):
        packet = case(index, status, note)
        started = time.monotonic()
        action, raw, error, usage, value = None, None, None, {}, None
        try:
            if backend == "sol":
                if sol_cost(output) + 0.02 > SOL_PILOT_USD:
                    raise RuntimeError("Pilot spending limit reached.")
                value, usage, error = sol_model(client, packet, effort)
            elif backend == "openai":
                value, usage = review.call_model(key, packet)
            else:
                value, usage = local_model(client, packet)
            if error is None:
                raw = value.get("action")
                action = review.validated(value, packet)["action"]
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            error = str(exc)[:55]
        elapsed = round(time.monotonic() - started, 3)
        item = {"case": index, "technical": status, "expected": expected, "rule": BASELINE[status],
                "keyword": simple_rule(status, note), "raw": raw, "accepted": action,
                "error": error, "seconds": elapsed, "input": usage.get("input_tokens", usage.get("prompt_tokens", 0)),
                "output": usage.get("output_tokens", usage.get("completion_tokens", 0))}
        if backend == "sol":
            item["cached_input"] = (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
            item["reasoning"] = (usage.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
            # Keep only the synthetic event labels for auditing rejected references.
            refs = value.get("refs") if isinstance(value, dict) else None
            if isinstance(refs, list) and all(r in review.ALIASES.values() for r in refs):
                item["refs"] = refs
        output.append(item)
        if checkpoint:
            temporary = checkpoint.with_suffix(".tmp")
            temporary.write_text(json.dumps(output), encoding="utf-8")
            temporary.replace(checkpoint)
        print(index, status, expected, raw, action, elapsed, error or "", flush=True)
    return output


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--backend", choices=["local", "openai", "sol"], required=True)
    p.add_argument("--effort", choices=["medium", "high"], help="Sol only, defaults to medium")
    p.add_argument("--port", type=int)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.effort and args.backend != "sol":
        p.error("--effort is only supported for --backend sol")
    effort = args.effort or SOL_EFFORT
    rows = json.loads(CASES.read_text(encoding="utf-8"))
    if args.output.exists() or len(rows) != 30 or len(set(r[1] for r in rows)) != 30:
        raise SystemExit("Expected 30 unique fixtures and a new result path.")
    for i, (status, note, expected) in enumerate(rows, 1):
        assert expected in review.ACTIONS
        case(i, status, note)
    checkpoint = None
    if args.backend in ("openai", "sol"):
        key = os.environ.get("PLAYTEST_OPENAI_KEY")
        if not key:
            raise SystemExit("Missing dedicated OpenAI key.")
        if args.backend == "sol":
            digest = hashlib.sha256(json.dumps([SOL_MODEL, effort, SOL_LIMIT, review.VERSION, review.PROMPT,
                                                 review._SCHEMA, rows], sort_keys=True).encode()).hexdigest()
            checkpoint = args.output.with_name("." + args.output.name + "." + digest[:16] + ".partial")
            with httpx.Client(base_url="https://api.openai.com", timeout=60, trust_env=False,
                              follow_redirects=False, headers={"Authorization": "Bearer " + key}) as client:
                results = evaluate(rows, "sol", None, client, checkpoint, effort=effort)
        else:
            results = evaluate(rows, "openai", key)
    else:
        if not args.port or not 1024 <= args.port <= 65535:
            raise SystemExit("A loopback port is required.")
        headers = {"Authorization": "Bearer " + os.environ["EVAL_LOCAL_TOKEN"]}
        with httpx.Client(base_url=f"http://127.0.0.1:{args.port}", headers=headers,
                          timeout=75, trust_env=False) as client:
            results = evaluate(rows, "local", None, client)

    def scores(items):
        return {"n": len(items), **{method: sum(i[method] == i["expected"] for i in items)
                                   for method in ("rule", "keyword", "raw", "accepted")},
                "rejected": sum(i["accepted"] is None for i in items)}
    totals = {"synthetic": True, "model": {"openai": review.MODEL, "local": LOCAL_MODEL, "sol": SOL_MODEL}[args.backend],
              "version": review.VERSION, "fixture_hash": hashlib.sha256(CASES.read_bytes()).hexdigest(),
              "overall": scores(results), "groups": {s: scores([i for i in results if i["technical"] == s])
                                                     for s in BASELINE},
              "median_seconds": statistics.median(i["seconds"] for i in results),
              "input_tokens": sum(i["input"] for i in results), "output_tokens": sum(i["output"] for i in results)}
    totals["api_cost_usd"] = ((totals["input_tokens"]*0.4 + totals["output_tokens"]*1.6)/1e6
                              if args.backend == "openai" else 0)
    if args.backend == "sol":
        totals.update(reasoning_effort=effort, max_output_tokens=SOL_LIMIT, temperature="omitted",
                      api_cost_usd=sol_cost(results), reasoning_tokens=sum(i["reasoning"] for i in results),
                      cached_input_tokens=sum(i["cached_input"] for i in results))
    print(json.dumps(totals))
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump({**totals, "results": results}, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    if checkpoint:
        checkpoint.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
