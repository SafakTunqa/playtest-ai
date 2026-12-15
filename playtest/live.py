import argparse
import hashlib
import hmac
import json
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, Header, HTTPException, Path as PathParam, Request, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator
from sqlalchemy import DateTime, Index, Integer, String, create_engine, delete, func, select, text
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from starlette.concurrency import run_in_threadpool

from .reconnect import Build, Code, ReconnectSample, analyze_reconnects
from .releases import release_report
from . import findings, review

SCHEMA_LOCK = 6641301654912795
MAX_BODY = 64 * 1024
MATCH_WINDOW = 50
# An ordinary reconnect contributes a disconnect, a snapshot and at most one receipt.
MAX_MATCH_EVIDENCE = 3 * MATCH_WINDOW
FindingId = Annotated[int, PathParam(ge=1, le=2**63 - 1)]


class LiveBase(DeclarativeBase):
    pass


class MatchEvent(LiveBase):
    __tablename__ = "playtest_match_events"
    __table_args__ = (Index("ix_playtest_match_events_match_time", "project", "match_id", "occurred_at"),
                      Index("ix_playtest_match_events_received", "received_at"))

    project: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    match_id: Mapped[str] = mapped_column(String(36))
    code: Mapped[str] = mapped_column(String(64))
    build: Mapped[str] = mapped_column(String(64))
    round: Mapped[int] = mapped_column(Integer)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    payload_hash: Mapped[str] = mapped_column(String(64))
    reconnect: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))


class EventInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    match_id: UUID
    code: Code
    build: Build
    round: int = Field(strict=True, ge=0, le=1024)
    occurred_at: AwareDatetime
    reconnect: ReconnectSample | None = None

    @model_validator(mode="after")
    def validate_evidence(self):
        if self.code == "match_connection_lost":
            if self.reconnect is not None:
                raise ValueError("Unexpected reconnect evidence")
        elif self.reconnect is None:
            raise ValueError("Missing reconnect evidence")
        else:
            self.reconnect.check_source(self.code)
        return self


class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[EventInput] = Field(min_length=1, max_length=100)


def setting(name):
    value = os.getenv(name, "")
    path = os.getenv(name + "_FILE", "")
    if value and path:
        raise RuntimeError(f"Set one of {name} or {name}_FILE.")
    return Path(path).read_text(encoding="utf-8").strip() if path else value.strip()


def database():
    url = setting("PLAYTEST_DATABASE_URL")
    if not url.startswith("postgresql+psycopg://"):
        raise RuntimeError("The live service requires a PostgreSQL database.")
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5,
                         "options": "-c statement_timeout=5000"}, pool_size=5, max_overflow=5)


def authorize(token, supplied):
    if not supplied or not hmac.compare_digest(supplied.encode(), ("Bearer " + token).encode()):
        raise HTTPException(401, "Yetki gerekli.", headers={"WWW-Authenticate": "Bearer"})


def migrate(engine):
    with engine.begin() as connection:
        connection.execute(text("select pg_advisory_xact_lock(:key)"), {"key": SCHEMA_LOCK})
        LiveBase.metadata.create_all(connection)
        connection.execute(text(review.DDL))
        # create_all does not extend an existing v1 table. Old events remain unchanged.
        connection.execute(text("ALTER TABLE playtest_match_events ADD COLUMN IF NOT EXISTS reconnect JSONB"))
        findings.migrate(connection)
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_playtest_reconnect_build_time "
                                "ON playtest_match_events (project, build, occurred_at DESC) "
                                "WHERE code = 'reconnect_snapshot'"))


def retain(engine, days):
    with engine.begin() as connection:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        # Expire cached decisions but keep the anonymous pilot budget counter.
        connection.execute(text("UPDATE playtest_ai_runs SET result=NULL, state='expired' "
                                "WHERE created_at<:cutoff AND state != 'expired'"), {"cutoff": cutoff})
        connection.execute(delete(findings.Finding).where(findings.Finding.oldest_source < cutoff))
        return connection.execute(delete(MatchEvent).where(MatchEvent.received_at < cutoff)).rowcount


def store_events(sessions, project, batch):
    records = []
    for item in batch.events:
        # Preserve hashes for pre-upgrade match_connection_lost events on replay.
        row = item.model_dump(mode="json", exclude_none=True)
        row["occurred_at"] = item.occurred_at.astimezone(timezone.utc).isoformat()
        if item.occurred_at > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise HTTPException(422, "Olay zamanı geçersiz.")
        payload_hash = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        records.append({**row, "reconnect": row.get("reconnect"), "occurred_at": item.occurred_at,
                        "payload_hash": payload_hash, "project": project})
    unique_records = {record["id"]: record for record in records}
    if any(unique_records[record["id"]] != record for record in records):
        raise HTTPException(409, "Aynı olay kimliği farklı içerikle kullanılmış.")
    with sessions.begin() as session:
        findings.lock_matches(session, project, unique_records.values())
        inserted = session.scalars(insert(MatchEvent).values(list(unique_records.values()))
            .on_conflict_do_nothing(index_elements=[MatchEvent.project, MatchEvent.id]).returning(MatchEvent.id)).all()
        stored = dict(session.execute(select(MatchEvent.id, MatchEvent.payload_hash)
            .where(MatchEvent.project == project, MatchEvent.id.in_(unique_records))).tuples().all())
        if any(stored.get(record["id"]) != record["payload_hash"] for record in unique_records.values()):
            raise HTTPException(409, "Aynı olay kimliği farklı içerikle kullanılmış.")
        if inserted:
            findings.capture(session, project, [unique_records[key] for key in inserted])
    return {"accepted": len(inserted), "duplicates": len(records) - len(inserted)}


def match_report(session, project, match_id, trace_id=None):
    scope = (MatchEvent.project == project, MatchEvent.match_id == str(match_id))
    order = (MatchEvent.occurred_at.desc(), MatchEvent.id)
    trace = MatchEvent.reconnect["trace_id"].astext
    if trace_id is not None:
        query = select(MatchEvent, func.count().over()).where(*scope, trace == str(trace_id))
    else:
        # Use one database snapshot for the count, latest events and their older siblings.
        # Legacy events have no trace and must be selected by their own ID only.
        recent = (select(MatchEvent.id, trace.label("trace"), func.count().over().label("total"))
                  .where(*scope).order_by(*order).limit(MATCH_WINDOW).cte("recent"))
        total = select(recent.c.total).limit(1).scalar_subquery()
        included = MatchEvent.id.in_(select(recent.c.id)) | trace.in_(select(recent.c.trace))
        query = select(MatchEvent, total).where(*scope, included)
    rows = session.execute(query.order_by(*order).limit(MAX_MATCH_EVIDENCE + 1)).all()
    if len(rows) > MAX_MATCH_EVIDENCE:
        # Excess duplicate records must never turn into a verdict based on a partial trace.
        raise HTTPException(409, "Teknik kayıtlar güvenli inceleme sınırını aşıyor.")
    events = [{"id": row.id, "code": row.code, "build": row.build, "round": row.round,
               "occurred_at": row.occurred_at.isoformat(), "reconnect": row.reconnect} for row, _ in rows]
    return {"total": rows[0][1] if rows else 0, "events": events, "reconnects": analyze_reconnects(events)}


def create_live_app():
    project_id = TypeAdapter(Build).validate_python(os.getenv("PLAYTEST_PROJECT", "ihale-arena"))
    writer, reader = setting("PLAYTEST_INGEST_TOKEN"), setting("PLAYTEST_ADMIN_TOKEN")
    model_key = setting("PLAYTEST_OPENAI_KEY")
    if min(len(writer), len(reader)) < 32 or writer == reader:
        raise RuntimeError("Configure two distinct service tokens of at least 32 characters.")
    engine = database()
    sessions = sessionmaker(engine)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Playtest Triage", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def ingest_access(authorization: Annotated[str | None, Header()] = None):
        authorize(writer, authorization)

    def admin_access(authorization: Annotated[str | None, Header()] = None):
        authorize(reader, authorization)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        try:
            with sessions() as session:
                session.execute(select(MatchEvent.id, MatchEvent.reconnect).limit(1))
                session.execute(select(findings.Finding.id).limit(1))
        except SQLAlchemyError:
            raise HTTPException(503, "Olay deposu hazır değil.") from None
        return {"status": "ready"}

    @app.post("/v1/events", dependencies=[Depends(ingest_access)])
    async def ingest(request: Request):
        if request.headers.get("content-type", "").split(";", 1)[0].strip() != "application/json":
            raise HTTPException(415, "JSON gerekli.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                raise HTTPException(413, "Olay paketi çok büyük.")
            body.extend(chunk)
        try:
            batch = EventBatch.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Olay paketi geçersiz.") from None
        try:
            return await run_in_threadpool(store_events, sessions, project_id, batch)
        except SQLAlchemyError:
            raise HTTPException(503, "Olay deposuna ulaşılamıyor.") from None

    @app.get("/v1/findings/summary", dependencies=[Depends(admin_access)])
    def finding_counts():
        with sessions() as session:
            return findings.summary(session, project_id)

    @app.get("/v1/findings", dependencies=[Depends(admin_access)])
    def finding_page(unread: bool = False, before: int | None = Query(None, ge=1, le=2**63 - 1)):
        with sessions() as session:
            return {**findings.page(session, project_id, unread, before), "ai_enabled": bool(model_key)}

    @app.post("/v1/findings/{finding_id}/read", dependencies=[Depends(admin_access)])
    def mark_finding(finding_id: FindingId):
        with sessions.begin() as session:
            item = findings.get(session, project_id, finding_id)
            if item.read_at is None:
                item.read_at = datetime.now(timezone.utc)
        return {"status": "ok"}

    @app.post("/v1/findings/{finding_id}/analysis", dependencies=[Depends(admin_access)])
    def analyze_finding(finding_id: FindingId, data: review.FindingRequest):
        with sessions() as session:
            item = findings.get(session, project_id, finding_id)
            packet, labels = review.prepare_finding(data, item)
        return review.analyze(sessions, project_id, model_key, packet, labels)

    @app.get("/v1/reconnects/releases", dependencies=[Depends(admin_access)])
    def releases():
        try:
            with sessions() as session:
                return release_report(session, project_id)
        except SQLAlchemyError:
            raise HTTPException(503, "Sürüm karşılaştırması alınamadı.") from None

    @app.get("/v1/matches/{match_id}/reconnects", dependencies=[Depends(admin_access)])
    def reconnect_choices(match_id: UUID, seat: Literal["A", "B"], round: int | None = Query(None, ge=1, le=10)):
        # A compact index for long matches. The selected trace is always re-read and checked.
        statement = text("""
            WITH choices AS (
                SELECT DISTINCT ON (reconnect->>'trace_id') reconnect->>'trace_id' AS id,
                       round+1 AS round, occurred_at AS at
                FROM playtest_match_events
                WHERE project=:project AND match_id=:match AND reconnect->>'seat'=:seat
                  AND (CAST(:round AS integer) IS NULL OR round+1=:round)
                ORDER BY reconnect->>'trace_id', (code='player_disconnected') DESC, occurred_at, id
            ) SELECT * FROM choices ORDER BY at DESC,id LIMIT 101
        """)
        try:
            with sessions() as session:
                rows = session.execute(statement, {"project": project_id, "match": str(match_id),
                                                   "seat": seat, "round": round}).mappings().all()
                return {"choices": [dict(row) for row in rows[:100]], "truncated": len(rows) > 100}
        except SQLAlchemyError:
            raise HTTPException(503, "Dönüş listesi alınamadı.") from None

    @app.post("/v1/matches/{match_id}/analysis", dependencies=[Depends(admin_access)])
    def analyze_match(match_id: UUID, data: review.AnalysisRequest):
        try:
            with sessions() as session:
                report = match_report(session, project_id, match_id, data.trace_id)
            packet, labels = review.prepare(data, report)
            return review.analyze(sessions, project_id, model_key, packet, labels)
        except SQLAlchemyError:
            raise HTTPException(503, "İnceleme kaydedilemedi.") from None

    @app.get("/v1/matches/{match_id}/events", dependencies=[Depends(admin_access)])
    def match_events(match_id: UUID, trace_id: UUID | None = None):
        try:
            with sessions() as session:
                return match_report(session, project_id, match_id, trace_id)
        except SQLAlchemyError:
            raise HTTPException(503, "Olay deposuna ulaşılamıyor.") from None

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["migrate", "prune", "retention"])
    args = parser.parse_args()
    engine = database()
    try:
        if args.operation == "migrate":
            migrate(engine)
        else:
            days = int(os.getenv("PLAYTEST_RETENTION_DAYS", "30"))
            if not 1 <= days <= 365:
                raise SystemExit("PLAYTEST_RETENTION_DAYS must be between 1 and 365.")
            while True:
                print(f"Removed events past retention: {retain(engine, days)}")
                if args.operation == "prune":
                    break
                time.sleep(3600)
    finally:
        engine.dispose()
