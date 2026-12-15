"""BiFazla observations materialized on ingest. No scheduler or model on this path."""
from collections import defaultdict
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import BigInteger, DateTime, Index, String, UniqueConstraint, delete, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .reconnect import assess_reconnect

REPEAT_LIMIT = 3
PAGE_SIZE = 20


class Base(DeclarativeBase):
    pass


class Finding(Base):
    __tablename__ = "playtest_findings"
    __table_args__ = (
        UniqueConstraint("project", "match_id", "scope", "kind"),
        Index("ix_findings_feed", "project", "id"),
        Index("ix_findings_unread", "project", "id", postgresql_where=text("read_at IS NULL")),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project: Mapped[str] = mapped_column(String(64))
    match_id: Mapped[str] = mapped_column(String(36))
    scope: Mapped[str] = mapped_column(String(36))
    kind: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    oldest_source: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence: Mapped[list] = mapped_column(JSONB)


def migrate(connection):
    Base.metadata.create_all(connection)
    connection.execute(text("""CREATE INDEX IF NOT EXISTS ix_playtest_match_trace
        ON playtest_match_events (project, match_id, (reconnect->>'trace_id'))"""))


def lock_matches(session, project, records):
    # Serialize split deliveries of one match. The next statement sees the previous
    # writer's commit under PostgreSQL READ COMMITTED. Consistent order for batches.
    keys = sorted({project + "/" + r["match_id"] for r in records})
    session.execute(text("""SELECT pg_advisory_xact_lock(k) FROM (
        SELECT DISTINCT hashtextextended(v, 23) k FROM unnest(CAST(:keys AS text[])) v ORDER BY k
    ) ordered"""), {"keys": keys}).all()


def trace_findings(rows):
    verdict = assess_reconnect(rows)
    if verdict == "conflict":
        yield "trace_conflict", rows
        return
    # Prices may rise while a player is away. A new round or an automatic
    # allocation can reset a bid, so compare only TWO active same-round states.
    if verdict not in {"matched", "mismatch", "incomplete"}:
        return
    sources = {r["code"]: r for r in rows}
    before, after = sources.get("player_disconnected"), sources.get("reconnect_snapshot")
    if not before or not after:
        return
    if after["reconnect"]["bid"] < before["reconnect"]["bid"]:
        yield "bid_regression", [before, after]
    if verdict == "mismatch":
        yield "bid_mismatch", [before, after, sources["bid_rendered"]]


# Three sources complete a trace. A fourth already proves a conflict.
_TRACES = text("""
    WITH targets AS (
        SELECT * FROM unnest(CAST(:matches AS text[]), CAST(:traces AS text[])) t(m, trace)
    )
    SELECT t.trace, e.* FROM targets t
    CROSS JOIN LATERAL (
        SELECT id, match_id, code, occurred_at, received_at, build, round, reconnect
        FROM playtest_match_events
        WHERE project=:project AND match_id=t.m AND reconnect->>'trace_id'=t.trace
        ORDER BY occurred_at, id LIMIT 4
    ) e
""")

# Count distinct interruptions for the same seat, not individual packets.
_DROPS = text("""
    WITH targets AS (
        SELECT * FROM unnest(CAST(:matches AS text[]), CAST(:seats AS text[])) t(m, seat)
    )
    SELECT t.seat, e.* FROM targets t
    CROSS JOIN LATERAL (
        SELECT DISTINCT ON (reconnect->>'trace_id')
               id, match_id, code, occurred_at, received_at, build, round, reconnect
        FROM playtest_match_events
        WHERE project=:project AND match_id=t.m AND code='player_disconnected'
          AND reconnect->>'seat'=t.seat
        ORDER BY reconnect->>'trace_id', occurred_at, id LIMIT :threshold
    ) e
""")


def _groups(session, project, keys, query, column):
    groups = defaultdict(list)
    if keys:
        matches, values = zip(*sorted(keys))
        args = {"project": project, "matches": list(matches), column + "s": list(values),
                "threshold": REPEAT_LIMIT}
        for row in session.execute(query, args).mappings():
            groups[(row["match_id"], row[column])].append(row)
    return groups


def _finding(project, match, scope, kind, rows):
    # Snapshot only validated, allowlisted fields. Expire with the first source.
    evidence = [{"id": r["id"], "code": r["code"], "at": r["occurred_at"].isoformat(),
                 "build": r["build"], "round": r["round"] + 1, "sample": r["reconnect"]} for r in rows]
    return dict(project=project, match_id=match, scope=scope, kind=kind, evidence=evidence,
                occurred_at=max(r["occurred_at"] for r in rows),
                oldest_source=min(r["received_at"] for r in rows))


def capture(session, project, new_rows):
    traces, seats, losses = set(), set(), set()
    for r in new_rows:
        match, sample = r["match_id"], r["reconnect"]
        if r["code"] == "match_connection_lost":
            losses.add(match)
        elif sample:
            traces.add((match, sample["trace_id"]))
            if r["code"] == "player_disconnected":
                seats.add((match, sample["seat"]))

    findings = []
    for (match, trace), rows in _groups(session, project, traces, _TRACES, "trace").items():
        for kind, sources in trace_findings(rows):
            if kind == "trace_conflict":
                # A late contradictory receipt invalidates earlier price findings.
                session.execute(delete(Finding).where(
                    Finding.project == project, Finding.match_id == match, Finding.scope == trace,
                    Finding.kind.in_(["bid_mismatch", "bid_regression"])))
            findings.append(_finding(project, match, trace, kind, sources))

    for (match, seat), rows in _groups(session, project, seats, _DROPS, "seat").items():
        if len(rows) == REPEAT_LIMIT:
            findings.append(_finding(project, match, seat, "repeated_disconnect",
                                     sorted(rows, key=lambda r: (r["occurred_at"], r["id"]))))
    if losses:
        rows = session.execute(text("""
            SELECT DISTINCT ON (match_id) id, match_id, code, occurred_at, received_at, build, round, reconnect
            FROM playtest_match_events WHERE project=:project AND code='match_connection_lost'
              AND match_id=ANY(CAST(:matches AS text[])) ORDER BY match_id, occurred_at, id
        """), {"project": project, "matches": sorted(losses)}).mappings()
        for r in rows:
            findings.append(_finding(project, r["match_id"], "match", "match_lost", [r]))
    if findings:
        session.execute(insert(Finding).values(findings).on_conflict_do_nothing(
            index_elements=["project", "match_id", "scope", "kind"]))


def summary(session, project):
    # A bounded badge query even with a large unread backlog.
    ids = session.scalars(select(Finding.id).where(
        Finding.project == project, Finding.read_at.is_(None)
    ).order_by(Finding.id.desc()).limit(100)).all()
    return {"unread": len(ids), "latest": str(ids[0]) if ids else None}


def page(session, project, unread, before):
    statement = select(Finding).where(Finding.project == project)
    if unread:
        statement = statement.where(Finding.read_at.is_(None))
    if before:
        statement = statement.where(Finding.id < before)
    rows = session.scalars(statement.order_by(Finding.id.desc()).limit(PAGE_SIZE + 1)).all()
    return {"items": [{"id": str(f.id), "match_id": f.match_id, "kind": f.kind, "at": f.occurred_at,
                       "read": f.read_at is not None, "evidence": f.evidence} for f in rows[:PAGE_SIZE]],
            "before": str(rows[PAGE_SIZE - 1].id) if len(rows) > PAGE_SIZE else None}


def get(session, project, finding_id):
    row = session.scalar(select(Finding).where(Finding.project == project, Finding.id == finding_id))
    if not row:
        raise HTTPException(404, "Bulgu bulunamadı veya süresi doldu.")
    return row
