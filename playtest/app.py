import os
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event, Thread
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from .demo import seed
from .models import Base, Issue, IssueEvent, Report, make_database, utc_now
from .schemas import Dashboard, IssueDetail, IssueView, ReportInput, ReportView, ResolveInput, ReviewInput, ReviewResult, version
from .telemetry import telemetry_router
from .worker import run

STATIC = Path(__file__).with_name("static")


def serialize_report(report):
    return {"id": report.id, "title": report.title, "description": report.description, "build": report.build,
            "platform": report.platform, "status": report.status, "issue_id": report.issue_id,
            "suggestions": report.suggestions, "match_mode": report.match_mode,
            "created_at": report.created_at.isoformat() + "Z"}


def serialize_issue(issue):
    return {"id": issue.id, "title": issue.title, "description": issue.description, "status": issue.status,
            "first_build": issue.first_build, "fixed_build": issue.fixed_build}


def create_app(database_url=None, *, demo=None, embedded_worker=None):
    engine, sessions = make_database(database_url or os.getenv("DATABASE_URL"))
    if demo is None:
        demo = os.getenv("DEMO_DATA", "1") == "1"
    if embedded_worker is None:
        embedded_worker = os.getenv("EMBEDDED_WORKER", "1") == "1"

    @asynccontextmanager
    async def lifespan(_):
        Base.metadata.create_all(engine)
        if demo:
            with sessions.begin() as session:
                seed(session)
        stop = Event()
        thread = Thread(target=run, args=(sessions, stop), daemon=True) if embedded_worker else None
        if thread:
            thread.start()
        try:
            yield
        finally:
            stop.set()
            if thread:
                thread.join(timeout=25)
            engine.dispose()

    api = FastAPI(title="Playtest Triage", version="0.1.0", lifespan=lifespan)
    api.state.sessions = sessions
    api.mount("/static", StaticFiles(directory=STATIC), name="static")
    api.include_router(telemetry_router(sessions))

    @api.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @api.get("/unity", include_in_schema=False)
    def unity_dashboard():
        return FileResponse(STATIC / "unity.html")

    @api.get("/api/health")
    def health():
        with sessions() as session:
            session.execute(select(1))
        return {"status": "ok", "demo": demo,
                "match_mode": "openai" if os.getenv("REPORT_MATCH_MODE") == "openai" and os.getenv("OPENAI_API_KEY", "").strip() else "local"}

    @api.get("/api/dashboard", response_model=Dashboard)
    def dashboard():
        with sessions() as session:
            counts = dict(session.execute(select(Report.status, func.count()).group_by(Report.status)).tuples().all())
            issue_counts = dict(session.execute(select(Issue.status, func.count()).group_by(Issue.status)).tuples().all())
            reports = session.scalars(select(Report).order_by(Report.created_at.desc(), Report.id).limit(100))
            issues = session.scalars(select(Issue).order_by(Issue.created_at.desc(), Issue.id).limit(200))
            return {"reports": [serialize_report(report) for report in reports],
                    "issues": [serialize_issue(issue) for issue in issues],
                    "report_counts": counts, "issue_counts": issue_counts}

    @api.post("/api/reports", status_code=201, response_model=ReportView)
    def create_report(payload: ReportInput, response: Response, idempotency_key: Annotated[UUID, Header()]):
        data = payload.model_dump()
        key = str(idempotency_key)
        report = Report(id=str(uuid4()), request_key=key, **data)
        try:
            with sessions.begin() as session:
                session.add(report)
        except IntegrityError:
            with sessions() as session:
                existing = session.scalar(select(Report).where(Report.request_key == key))
                if existing is None:
                    raise
                if any(getattr(existing, field) != value for field, value in data.items()):
                    raise HTTPException(409, "Bu gönderim anahtarı başka bir rapor için kullanılmış.")
                response.status_code = 200
                return serialize_report(existing)
        return serialize_report(report)

    @api.get("/api/reports/{report_id}", response_model=ReportView)
    def get_report(report_id: UUID):
        with sessions() as session:
            report = session.get(Report, str(report_id))
            if report is None:
                raise HTTPException(404, "Rapor bulunamadı.")
            return serialize_report(report)

    @api.post("/api/reports/{report_id}/retry", response_model=ReportView)
    def retry_report(report_id: UUID):
        with sessions.begin() as session:
            report = session.scalars(update(Report).where(Report.id == str(report_id), Report.status == "failed")
                                     .values(status="queued", attempts=0, lease=None, next_attempt_at=utc_now())
                                     .returning(Report)).first()
            if report is None:
                raise HTTPException(409, "Yalnızca işlenemeyen raporlar tekrar sıraya alınabilir.")
            return serialize_report(report)

    @api.post("/api/reports/{report_id}/review", response_model=ReviewResult)
    def review(report_id: UUID, payload: ReviewInput):
        with sessions.begin() as session:
            report = session.scalars(update(Report).where(Report.id == str(report_id),
                                                          Report.status.in_(["ready", "failed"]))
                                     .values(status="reviewed").returning(Report)).first()
            if report is None:
                raise HTTPException(409, "Rapor incelemeye hazır değil veya daha önce incelendi.")

            if payload.action == "create":
                issue = Issue(id=str(uuid4()), title=report.title, description=report.description,
                              first_build=report.build, status="open")
                session.add(issue)
                session.flush()
                event_kind = "created"
            else:
                issue = session.get(Issue, str(payload.issue_id), with_for_update=True)
                if issue is None:
                    raise HTTPException(404, "Hata kaydı bulunamadı.")
                event_kind = "linked"
                if issue.status == "resolved" and version(report.build) > version(issue.fixed_build):
                    issue.status = "reopened"
                    event_kind = "reopened"

            report.issue_id = issue.id
            session.add(IssueEvent(issue_id=issue.id, report_id=report.id, kind=event_kind, build=report.build))
            return {"report": serialize_report(report), "issue": serialize_issue(issue), "event": event_kind}

    @api.get("/api/issues/{issue_id}", response_model=IssueDetail)
    def get_issue(issue_id: UUID):
        with sessions() as session:
            issue = session.get(Issue, str(issue_id))
            if issue is None:
                raise HTTPException(404, "Hata kaydı bulunamadı.")
            history = session.scalars(select(IssueEvent).where(IssueEvent.issue_id == issue.id)
                                      .order_by(IssueEvent.created_at.desc(), IssueEvent.id.desc()))
            return {**serialize_issue(issue), "history": [
                {"kind": item.kind, "build": item.build, "report_id": item.report_id,
                 "created_at": item.created_at.isoformat() + "Z"} for item in history]}

    @api.post("/api/issues/{issue_id}/resolve", response_model=IssueView)
    def resolve(issue_id: UUID, payload: ResolveInput):
        with sessions.begin() as session:
            issue = session.scalars(update(Issue).where(Issue.id == str(issue_id), Issue.status != "resolved")
                                    .values(status="resolved", fixed_build=payload.build).returning(Issue)).first()
            if issue is None:
                raise HTTPException(409, "Hata bulunamadı veya zaten kapatılmış.")
            seen_builds = session.scalars(select(IssueEvent.build).where(IssueEvent.issue_id == issue.id))
            if any(version(build) > version(payload.build) for build in seen_builds):
                raise HTTPException(422, "Düzeltme sürümü, hata geçmişindeki son sürümden eski olamaz.")
            session.add(IssueEvent(issue_id=issue.id, kind="resolved", build=payload.build))
            return serialize_issue(issue)

    return api
