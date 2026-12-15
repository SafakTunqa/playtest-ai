import logging
import os
from datetime import timedelta
from threading import Event
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from .matching import MatchError, local_matches, model_client, openai_matches
from .models import Issue, Report, make_database, utc_now

MAX_ATTEMPTS = 3
LEASE_SECONDS = 60
logger = logging.getLogger(__name__)


def process_one(sessions, client=None):
    now = utc_now()
    lease = str(uuid4())
    eligible = Report.status.in_(["queued", "processing"]) & (Report.next_attempt_at <= now)
    with sessions.begin() as session:
        session.execute(update(Report).where(eligible, Report.attempts >= MAX_ATTEMPTS)
                        .values(status="failed", lease=None))
        next_report = (select(Report.id).where(eligible, Report.attempts < MAX_ATTEMPTS)
                       .order_by(Report.next_attempt_at, Report.id).limit(1).scalar_subquery())
        job = session.scalars(update(Report).where(eligible, Report.id == next_report)
                              .values(status="processing", lease=lease, attempts=Report.attempts + 1,
                                      next_attempt_at=now + timedelta(seconds=LEASE_SECONDS))
                              .returning(Report)).first()
        if job is None:
            return False
        report = {field: getattr(job, field) for field in ("title", "description", "build", "platform")}
        issues = [{field: getattr(issue, field) for field in ("id", "title", "description", "first_build", "fixed_build")}
                  for issue in session.scalars(select(Issue).order_by(Issue.created_at.desc(), Issue.id).limit(200))]

    try:
        matches = openai_matches(report, issues, client) if client else local_matches(report, issues)
        result = {"status": "ready", "suggestions": matches, "match_mode": "openai" if client else "local"}
    except MatchError:
        logger.warning("Matching attempt %s failed for report %s", job.attempts, job.id)
        result = {"status": "failed" if job.attempts == MAX_ATTEMPTS else "queued",
                  "next_attempt_at": utc_now() + timedelta(seconds=2 ** job.attempts)}

    with sessions.begin() as session:
        session.execute(update(Report).where(Report.id == job.id, Report.lease == lease).values(**result, lease=None))
    return True


def run(sessions, stop):
    token = os.getenv("OPENAI_API_KEY", "").strip() if os.getenv("REPORT_MATCH_MODE") == "openai" else ""
    client = model_client(token) if token else None
    try:
        while not stop.is_set():
            try:
                if process_one(sessions, client):
                    continue
            except SQLAlchemyError:
                logger.exception("Database unavailable while processing a report")
            stop.wait(0.75)
    finally:
        if client:
            client.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _, sessions = make_database(os.getenv("DATABASE_URL"))
    try:
        run(sessions, Event())
    except KeyboardInterrupt:
        pass
