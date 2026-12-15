"""Read-only BiFazla comparison for the two latest observed game server builds."""

from collections import Counter, defaultdict

from sqlalchemy import text

from .reconnect import assess_reconnect

PER_BUILD = 200

# Select entire traces: taking the last N event rows could cut a receipt or disconnect off.
# Match and project stay in the join even though trace IDs are random.
_RECENT = text("""
    WITH builds AS (
        SELECT build, max(occurred_at) AS latest
        FROM playtest_match_events
        WHERE project = :project AND code = 'reconnect_snapshot'
        GROUP BY build
        ORDER BY latest DESC, build
        LIMIT 2
    )
    SELECT b.build AS release, t.match_id, t.trace, e.code, e.build, e.round, e.reconnect
    FROM builds b
    CROSS JOIN LATERAL (
        SELECT match_id, reconnect->>'trace_id' AS trace, max(occurred_at) AS returned_at
        FROM playtest_match_events
        WHERE project = :project AND code = 'reconnect_snapshot' AND build = b.build
        GROUP BY match_id, reconnect->>'trace_id'
        ORDER BY returned_at DESC, match_id, trace
        LIMIT :per_build
    ) t
    JOIN playtest_match_events e
      ON e.project = :project AND e.match_id = t.match_id AND e.reconnect->>'trace_id' = t.trace
    ORDER BY b.latest DESC, b.build, t.returned_at DESC
""")


def release_report(session, project):
    builds = {}
    for row in session.execute(_RECENT, {"project": project, "per_build": PER_BUILD}).mappings():
        traces = builds.setdefault(row["release"], defaultdict(list))
        traces[(row["match_id"], row["trace"])].append(row)
    releases = []
    for build, traces in builds.items():
        counts = Counter()
        clients = defaultdict(Counter)
        for events in traces.values():
            status = assess_reconnect(events)
            counts[status] += 1
            if status in ("matched", "mismatch"):
                client = next(e["reconnect"]["client_build"] for e in events if e["code"] == "bid_rendered")
                clients[client][status] += 1
        releases.append({
            "build": build,
            "returns": len(traces),
            "comparable": counts["matched"] + counts["mismatch"],
            "mismatches": counts["mismatch"],
            "incomplete": counts["incomplete"],
            "conflicts": counts["conflict"],
            "changed": counts["different_round"] + counts["phase_changed"],
            "clients": [{"build": client, "comparable": sum(values.values()), "mismatches": values["mismatch"]}
                        for client, values in sorted(clients.items())],
        })
    return {"limit_per_build": PER_BUILD, "releases": releases}
