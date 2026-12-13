"""Request and response shapes of the HTTP API."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

from app.models.agent import BugInfo, StepRecord

RunStatus = Literal["queued", "running", "needs_approval", "passed", "failed", "error", "cancelled"]
SuiteExecutionStatus = Literal["queued", "running", "passed", "failed", "error", "cancelled"]
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


class CreateRunRequest(BaseModel):
    url: HttpUrl | None = None
    goal: str | None = Field(default=None, min_length=10, max_length=500)
    credentials: dict[str, str] | None = None  # used in memory only, never stored
    max_steps: int | None = Field(default=None, ge=1, le=30)
    scenario: str | None = Field(default=None, max_length=40)  # demo mode: a built-in scenario id

    @model_validator(mode="after")
    def need_a_target(self) -> "CreateRunRequest":
        if self.scenario is None and (self.url is None or self.goal is None):
            raise ValueError("Send a url and a goal, or a scenario")
        return self

    @field_validator("credentials")
    @classmethod
    def check_credential_keys(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value:
            bad = [k for k in value if not _KEY.match(k)]
            if bad:
                raise ValueError(f"Invalid credential keys: {bad}. Use lowercase letters, digits, _")
        return value


class CreateRunResponse(BaseModel):
    run_id: str
    status: RunStatus


class RunSummary(BaseModel):
    id: str
    url: str
    goal: str
    status: RunStatus
    created_at: datetime
    finished_at: datetime | None = None
    summary: str | None = None
    duration_seconds: float | None = None


class RunDetail(RunSummary):
    bug: BugInfo | None = None
    metrics: dict[str, float | int | None] | None = None
    steps: list[StepRecord] = Field(default_factory=list)


class PendingApproval(BaseModel):
    """A risky action the agent wants to perform and a human must allow."""

    index: int
    action: str
    element_label: str
    reasoning: str


class ApprovalDecision(BaseModel):
    approved: bool


class ScenarioInfo(BaseModel):
    id: str
    title: str
    description: str
    goal: str


class AppConfig(BaseModel):
    demo_mode: bool
    replay: bool  # True when the AI's answers are recordings, not live calls
    scenarios: list[ScenarioInfo] = Field(default_factory=list)


class SaveTestRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: HttpUrl
    goal: str = Field(min_length=10, max_length=500)


class SavedTest(BaseModel):
    id: str
    name: str
    url: str
    goal: str
    created_at: datetime


class CreateSuiteRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    test_ids: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("test_ids")
    @classmethod
    def unique_test_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("A test can only appear once in a suite")
        if any(not re.fullmatch(r"[a-f0-9]{32}", item) for item in value):
            raise ValueError("Invalid saved test id")
        return value


class TestSuite(BaseModel):
    id: str
    name: str
    test_ids: list[str]
    created_at: datetime


class SuiteExecutionResult(BaseModel):
    test_id: str
    test_name: str
    run_id: str | None = None
    status: Literal["queued", "running", "needs_approval", "passed", "failed", "error", "cancelled"]
    summary: str | None = None


class SuiteExecution(BaseModel):
    id: str
    suite_id: str
    suite_name: str
    status: SuiteExecutionStatus
    results: list[SuiteExecutionResult] = Field(default_factory=list)
    summary: str | None = None
    created_at: datetime
    finished_at: datetime | None = None
