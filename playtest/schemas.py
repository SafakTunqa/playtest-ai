from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Build = Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$")]


def version(build):
    return tuple(map(int, build.split(".")))


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class ReportInput(Input):
    title: str = Field(min_length=4, max_length=140)
    description: str = Field(min_length=12, max_length=2400)
    build: Build
    platform: Literal["Windows", "Linux", "macOS", "Android", "iOS", "Diğer"]


class ReviewInput(Input):
    action: Literal["link", "create"]
    issue_id: UUID | None = None

    @model_validator(mode="after")
    def validate_issue(self):
        if (self.action == "link") != (self.issue_id is not None):
            raise ValueError("issue_id yalnızca eşleştirme için gereklidir.")
        return self


class ResolveInput(Input):
    build: Build


ReportStatus = Literal["queued", "processing", "ready", "failed", "reviewed"]
IssueStatus = Literal["open", "resolved", "reopened"]
EventKind = Literal["created", "linked", "resolved", "reopened"]
MatchMode = Literal["openai", "local"]


class Suggestion(BaseModel):
    issue_id: UUID
    reason: str
    report_quote: str | None
    issue_quote: str | None


class ReportView(BaseModel):
    id: UUID
    title: str
    description: str
    build: Build
    platform: str
    status: ReportStatus
    issue_id: UUID | None
    suggestions: list[Suggestion]
    match_mode: MatchMode | None
    created_at: datetime


class IssueView(BaseModel):
    id: UUID
    title: str
    description: str
    status: IssueStatus
    first_build: Build
    fixed_build: Build | None


class HistoryEntry(BaseModel):
    kind: EventKind
    build: Build
    report_id: UUID | None
    created_at: datetime


class IssueDetail(IssueView):
    history: list[HistoryEntry]


class Dashboard(BaseModel):
    reports: list[ReportView]
    issues: list[IssueView]
    report_counts: dict[ReportStatus, int]
    issue_counts: dict[IssueStatus, int]


class ReviewResult(BaseModel):
    report: ReportView
    issue: IssueView
    event: EventKind
