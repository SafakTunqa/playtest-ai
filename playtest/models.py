from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(String(140))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open")
    first_build: Mapped[str] = mapped_column(String(24))
    fixed_build: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (Index("ix_reports_queue", "status", "next_attempt_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_key: Mapped[str] = mapped_column(String(36), unique=True)
    title: Mapped[str] = mapped_column(String(140))
    description: Mapped[str] = mapped_column(Text)
    build: Mapped[str] = mapped_column(String(24))
    platform: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    issue_id: Mapped[str | None] = mapped_column(ForeignKey("issues.id"), index=True)
    suggestions: Mapped[list] = mapped_column(JSON, default=list)
    match_mode: Mapped[str | None] = mapped_column(String(24))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease: Mapped[str | None] = mapped_column(String(36))
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class IssueEvent(Base):
    __tablename__ = "issue_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    issue_id: Mapped[str] = mapped_column(ForeignKey("issues.id"), index=True)
    report_id: Mapped[str | None] = mapped_column(ForeignKey("reports.id"))
    kind: Mapped[str] = mapped_column(String(20))
    build: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class TelemetryRun(Base):
    __tablename__ = "telemetry_runs"
    __table_args__ = (Index("ix_telemetry_runs_scope", "project", "scenario", "build"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project: Mapped[str] = mapped_column(String(64))
    scenario: Mapped[str] = mapped_column(String(96))
    build: Mapped[str] = mapped_column(String(40))
    platform: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(12))
    capture_kind: Mapped[str] = mapped_column(String(12), default="live")
    dropped_events: Mapped[int] = mapped_column(Integer, default=0)
    payload_digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)


class TelemetryEvent(Base):
    __tablename__ = "telemetry_events"

    run_id: Mapped[str] = mapped_column(ForeignKey("telemetry_runs.id"), primary_key=True)
    slot: Mapped[int] = mapped_column(Integer, primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(96))
    message: Mapped[str] = mapped_column(Text)
    frame: Mapped[str] = mapped_column(String(240))
    repeat_count: Mapped[int] = mapped_column(Integer, default=1)


class TelemetrySummary(Base):
    __tablename__ = "telemetry_summaries"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(12))
    claimed_at: Mapped[datetime] = mapped_column(DateTime)
    result: Mapped[dict | None] = mapped_column(JSON)


def make_database(url=None):
    if url is None:
        url = f"sqlite:///{Path.cwd() / 'playtest.sqlite3'}"
    is_sqlite = url.startswith("sqlite")
    engine = create_engine(url, **({"connect_args": {"timeout": 10}} if is_sqlite else {}))

    if is_sqlite:
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")

    return engine, sessionmaker(engine, expire_on_commit=False)
