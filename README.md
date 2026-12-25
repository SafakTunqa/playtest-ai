# Playtest AI

[![Tests](https://github.com/SafakTunqa/playtest-ai/actions/workflows/tests.yml/badge.svg)](https://github.com/SafakTunqa/playtest-ai/actions/workflows/tests.yml)

**Evidence-first QA triage for a real-time multiplayer game.** Playtest AI reads the technical events of every match of **BiFazla**, a real-time two-player mobile auction game being prepared for release on Google Play, and flags price, reconnect and connection problems before a player opens a support ticket. Automatic findings come from deterministic Python rules at zero model cost. An LLM review is optional, owner-approved and only shown when its cited evidence checks out.

## The problem

In BiFazla two players bid against each other in short live auctions. Players on mobile networks drop out and come back in the middle of an auction. When they return, a complaint like "I saw the old price" is hard to judge:

- the price may have **legitimately** risen while they were away,
- the server may have sent a stale state,
- or the server was right and the **app drew** something else.

Support needs to know which of these happened, from evidence rather than a guess. Playtest AI is the separate service that answers that question. The game itself (Node.js and Socket.IO server, Expo and React Native app) is closed source and is not part of this repository.

## Results

### In production

Playtest's API, its own PostgreSQL database and a retention job run on Google Cloud next to the BiFazla game server, which sends reconnect events to it. The automatic findings release went live on 16 Dec 2026, with no new app build needed.

Three test matches were played on the production server. Two automated guest clients played the first two over WebSocket, 10 cards each. The third was played by hand, with the web build on one side and the installed Android app on the other:

| Date | What was checked | Result |
|---|---|---|
| 14 Dec 2026 | Two reconnects in the middle of an auction, before Playtest events were enabled | Both consistent. The bid before the drop, the opponent's view, the bid on return, the sale and the archived record agree. In round 2 the opponent raised from 2 to 3 while the player was away and the returning player correctly saw 3. No model calls. [Report](docs/evidence/2026-12-14-private-match.json) |
| 15 Dec 2026 | The same flow with Playtest events enabled, plus a support ticket opened from the match | 4 events delivered (2 disconnects, 2 return snapshots), 0 rejected, empty queue. Both reconnects were classified as *incomplete* because automated clients send no screen receipt, so no false alarm was raised. The ticket was linked to the round 2 reconnect with 2 evidence rows. The other player got 404 for it and the chat never entered the event report. Afterwards the server was ready with 0 active rooms and 0 pending writes. [Report](docs/evidence/2026-12-15-live-support.json) |
| 16 Dec 2026 | Web 1.0.4 against Android 1.0.4 with automatic findings live, dropping the connection on both sides | 6 events delivered (2 disconnects, 2 return snapshots, 2 screen receipts). Both reconnects were classified as *matched*: the bid each app reported drawing equals the bid the server sent. 0 findings, as expected. One more drop, between two auctions, was not recorded because only drops that start during an auction are traced. |

The price check now runs on receipts from real clients in production. In this match it found no mismatch, so it raised nothing. A receipt shows what the app drew, not what the player saw, and the bid did not change during either drop.

### Automated tests, 15 Dec 2026

- **37 Python tests** in this repository pass against PostgreSQL: unit and database tests, the [eight-scenario test](#scenario-test) and two end-to-end tests that run the real BiFazla server code and admin panel against this service.
- **BiFazla's own server test suite (51 tests)** passed in the same acceptance run.

### Unity capture check, 16 Dec 2026

The capture component from the earlier Unity prototype ([`PlaytestCapture.cs`](unity/PlaytestCapture.cs)) was run with its [smoke test](unity/check/PlaytestTriageUnityCheck.cs) in a real Unity 6 editor (6000.6.3f1, batch mode). It compiled with no errors or warnings, captured three controlled exceptions in one run and none in a clean run, and exported both runs as JSON. Sent through this service's telemetry API, they formed one issue group with 3 occurrences in build `smoke-a` and 0 in `smoke-b`, and sending the same file again did not create a duplicate. This ran in the editor, not in a player build on a device. [Report](docs/evidence/2026-12-16-unity-capture-smoke.json)

## What it detects

| Finding | Raised when | Why it matters |
|---|---|---|
| **Price mismatch** | For the same match, reconnect, seat, auction and state revision, the bid the server sent differs from the bid the app reported drawing. | This suggests a possible display issue. The app’s receipt alone cannot confirm what the player saw. |
| **Bid went backwards** | Disconnect and return happen in the same active auction, the state moved forward, but the server's bid dropped. | Accepted raises may have been lost. |
| **Conflicting records** | Records of one reconnect contradict each other (a duplicate source with a new ID, or mismatched seat, build, round or revision). | The event data itself is unreliable. Any earlier price finding for that reconnect is withdrawn. |
| **Repeated disconnects** | The same seat drops at least three separate times in one match. | Points to device or network trouble worth a look. |
| **Match lost to connection** | The game server reports that it closed the match because of connection loss. | A player lost a game for a non-gameplay reason. |

Equally important is what does **not** raise a finding: a price that rose while the player was away, a return into the next auction, or a missing screen receipt. Missing evidence is reported as incomplete, never as a bug.

## In the admin panel

The screenshots below come from a local test run on 15 Dec 2026: this service, the BiFazla game server and its admin panel, all running on one machine with throwaway databases. Two findings come from a private match played by two automated guests through the real game server. The other three come from test matches sent straight to the ingest API. The panel is in Turkish.

<p align="center">
  <img src="docs/images/panel-findings.png" width="560" alt="BiFazla admin panel, Game findings tab: five unread findings. Repeated disconnects, price mismatch, match lost to connection, conflicting records and bid went backwards, each with match, seat, auction and build.">
</p>

Opening a finding shows the exact events behind it. Here the server sent a bid of 2 after the reconnect, but the app reported drawing 0 for the same state revision (r10). The owner then wrote a short anonymous note and asked for an optional review. This was a real GPT-4.1 mini call that cost $0.00021. Its suggested first check was to reproduce how the return price reaches the bid component at the same state revision. The panel shows it only because the quote appears in the note and every cited evidence label belongs to this finding.

<p align="center">
  <img src="docs/images/panel-ai-review.png" width="640" alt="An opened price mismatch finding: an evidence table with disconnect, return and app receipt rows, an owner note, the personal data confirmation, and the AI's first check suggestion with its quote, evidence IDs, model name and cost.">
</p>

## How it works

```mermaid
flowchart LR
  subgraph Game["BiFazla (closed source)"]
    App["Mobile app"]
    Server["Game server"]
    Panel["Admin panel"]
  end
  subgraph Playtest["Playtest AI (this repository)"]
    Ingest["FastAPI ingest<br/>validate, dedupe"]
    Rules["Python rules<br/>reconnect verdicts"]
    Store[("PostgreSQL<br/>events + findings<br/>one transaction")]
    API["Findings API"]
    LLM["Optional LLM review<br/>evidence-checked"]
  end
  App -- "one-time render receipt" --> Server
  Server -- "disconnect, return snapshot,<br/>render receipt, match lost" --> Ingest
  Ingest --> Rules --> Store --> API
  API --> Panel
  Panel -. "owner approves" .-> LLM
```

1. The game server sends four anonymous event types: `player_disconnected`, `reconnect_snapshot`, `bid_rendered` (a one-time receipt from the app, accepted for 30 seconds on the same connection) and `match_connection_lost`.
2. [`live.py`](playtest/live.py) validates each batch, rejects reused IDs that carry different content and stores the events.
3. In the **same PostgreSQL transaction**, [`findings.py`](playtest/findings.py) re-reads only the affected reconnects and seats, runs the verdicts in [`reconnect.py`](playtest/reconnect.py) and stores any findings. A per-match advisory lock serializes split or concurrent deliveries.
4. The BiFazla admin panel polls a bounded unread counter and pages through findings. Marking one as read changes nothing for players or match results.
5. If the owner writes a short anonymous note and confirms it contains no personal data, [`review.py`](playtest/review.py) can ask a model which check to run first.

## Design decisions

- **Rules first, model second.** The automatic path is deterministic. It runs on every event with no model call, no scheduler and no background scan.
- **Compare like with like.** Prices are only compared within the same match, reconnect trace, seat, auction and state revision. Rising prices during an absence are normal.
- **Missing evidence is not a bug.** Without the app's render receipt, nothing is claimed about the screen.
- **Idempotent and atomic.** Retries, duplicates, out-of-order and concurrent deliveries cannot create duplicate alerts. If storing a finding fails, the whole batch rolls back and the sender retries it later.
- **Private by construction.** Events carry no player names, account IDs, chat or free text. The model receives an approved note, the finding type and selected measurements under local labels. Match IDs, conversations, usernames and build names are never sent. Notes containing emails, phone numbers or key-like strings are rejected.
- **The model must show its work.** Every cited evidence label must exist and every quote must appear in the note, or the suggestion is not shown. Identical requests are cached. Tokens, latency and estimated cost are recorded per call.
- **Hardened deployment.** Separate write and read tokens, Docker secrets, read-only containers with dropped capabilities, a private database network and a retention job ([`compose.live.yaml`](compose.live.yaml)).

## Does the LLM help? A measured answer

Task: given a short Turkish player note and the technical state of a reconnect, pick the **first check** a support engineer should run. A model answer only counts as usable if its cited evidence passes the same validator the admin panel uses. All 30 cases are synthetic ([cases](tools/triage_cases.json), [harness](tools/model_evaluation.py), [full write-up in Turkish](docs/model-pilot.md)).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/model-chart-dark.png">
  <img src="docs/images/model-chart-light.png" width="800" alt="Bar chart of first checks out of 30. Rules plus keywords: 28 usable. GPT-6.2 Sol medium: 24 usable of 29 correct. Sol high: 20 usable of 30 correct. GPT-4.1 mini: 17 usable of 20 correct. Price rule: 17 usable. Qwen3 1.7B: 4 usable.">
</picture>

Two numbers matter for every model: how often it picked the right check, and how many of those answers the panel could actually show. They are not the same. GPT-6.2 Sol at high effort picked the right check in all 30 cases, but 10 of those answers cited no evidence at all, so the validator rejected them and only 20 were usable. The usable count is the one that matters, because the panel never shows a suggestion without valid evidence.

The chart is drawn from the four result files in [`docs/evidence`](docs/evidence). The same numbers in full:

| Method | Correct first check | Correct, but rejected | Usable in the panel | Wrong answers also blocked | Median latency | API cost, 30 cases |
|---|---:|---:|---:|---:|---:|---:|
| Rules + keywords | 28/30 | — | **28/30** | — | — | $0 |
| GPT-6.2 Sol, medium effort | 29/30 | 5 | 24/30 | 0 | 1.97 s | $0.039 |
| GPT-6.2 Sol, high effort | 30/30 | 10 | 20/30 | 0 | 2.92 s | $0.085 |
| GPT-4.1 mini | 20/30 | 3 | 17/30 | 4 | 0.84 s | $0.006 |
| Price rule only | 17/30 | — | 17/30 | — | — | $0 |
| Qwen3 1.7B, local | 4/30 | 0 | 4/30 | 6 | 9.45 s | $0 |

Usable = correct − correct but rejected. The last count column is the other side of the same check: wrong answers it stopped before they reached the panel.

**What this showed.** The strongest model picked the right check most often, but higher reasoning effort returned more answers with no valid evidence, so fewer of its suggestions could be shown. A transparent keyword baseline was the most useful method on this set. That is why the LLM stays optional, owner-triggered and evidence-gated rather than part of the automatic path.

**Limits.** 30 synthetic cases, one run per setting, and the cases are not independent of development. The next step is an independent labelled set (10 normal, 10 verified issues, 10 with missing evidence) with targets of at most 1 false alarm, 0 confident diagnoses without evidence and at least 8/10 correct first checks.

## Scenario test

[`tests/test_findings_scenarios.py`](tests/test_findings_scenarios.py) sends eight synthetic matches through the real ingest API into a fresh PostgreSQL database and checks the findings feed. No support ticket is opened and no model may be called.

| Scenario | Bids: at the drop, from the server, on the screen | Expected |
|---|---|---|
| Opponent raised while the player was away | 2, 3, 3 | No finding |
| Auction ended while the player was away | returned in the next auction | No finding |
| Screen receipt never arrived | 2, 2, unknown | No finding |
| Screen kept a stale bid | 3, 5, 3 | Price mismatch |
| Bid fell inside the same auction | 4, 2, 2 | Bid went backwards |
| Same player dropped three times | three returns, prices consistent | Repeated disconnects |
| Match ended by connection loss | server closed the match | Match lost to connection |
| Records contradict each other | return snapshot not newer than the drop | Conflicting records |

## Run it

Python 3.12+ and PostgreSQL 16+:

```sh
pip install -r requirements.txt
export PLAYTEST_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@127.0.0.1:5432/playtest
export PLAYTEST_INGEST_TOKEN=...   # at least 32 characters, used by the game server
export PLAYTEST_ADMIN_TOKEN=...    # at least 32 characters, different, used by the admin panel
python -m playtest.live migrate
uvicorn playtest.live:create_live_app --factory --port 8000
```

For a production setup with Docker secrets and a retention job, see [`compose.live.yaml`](compose.live.yaml).

## Tests

```sh
python -m unittest discover -s tests -v
```

Database tests need `PLAYTEST_TEST_DATABASE_URL` pointing at the `postgres` database of a disposable local PostgreSQL instance. Each test class creates and drops its own database. The two BiFazla end-to-end tests ([`test_bifazla_e2e.py`](tests/test_bifazla_e2e.py), [`bifazla_support.cjs`](tests/bifazla_support.cjs)) also need the closed-source game server through `BIFAZLA_SERVER_DIR` and are skipped without it.

[GitHub Actions](.github/workflows/tests.yml) runs the same command on every push and pull request with Python 3.12 and a fresh PostgreSQL 18 service, the major version used in production. The two BiFazla end-to-end tests are skipped there for the reason above.

## Repository map

| Path | Purpose |
|---|---|
| [`playtest/live.py`](playtest/live.py) | Ingest and admin API, authentication, migrations, retention |
| [`playtest/reconnect.py`](playtest/reconnect.py) | Event schema and reconnect verdicts |
| [`playtest/findings.py`](playtest/findings.py) | Automatic findings, written together with the events |
| [`playtest/review.py`](playtest/review.py) | Optional LLM review: minimization, PII filter, evidence validation, cache, cost |
| [`playtest/releases.py`](playtest/releases.py) | Release-to-release reconnect comparison |
| [`tests`](tests) | Unit, database, scenario and BiFazla end-to-end tests |
| [`tools/model_evaluation.py`](tools/model_evaluation.py) | Model evaluation harness |
| [`docs/evidence`](docs/evidence) | Production test reports, the Unity check and model evaluation results |
| [`docs`](docs) | [Review design](docs/hata-inceleme.md), [findings reference](docs/oyun-bulgulari.md) and [model evaluation write-up](docs/model-pilot.md) |
| [`unity`](unity), [`playtest/app.py`](playtest/app.py) | Earlier prototype: Unity crash capture, [checked in Unity 6](#unity-capture-check-16-dec-2026), and report-to-issue matching ([notes](docs/unity-ve-rapor.md)) |

Code and this README are in English. The write-ups under [`docs`](docs) are in Turkish.

## Roadmap

- End-of-match events for the next checks: wrong amount charged, card awarded to the wrong player, wrong match result, a move processed twice, a raise that never reached the server.
- The independent evaluation set described above, plus measuring whether support engineers find the suggestions useful.

## License

[MIT](LICENSE). The license covers this repository only. The BiFazla game is not included.
