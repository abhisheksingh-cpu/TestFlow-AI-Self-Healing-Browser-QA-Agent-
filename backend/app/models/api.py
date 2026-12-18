"""Request and response shapes of the HTTP API."""

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator, model_validator

from app.agent.contracts import VerificationContract
from app.models.agent import BugInfo, StepRecord

GOAL_MAX_LENGTH = 5000

RunStatus = str  # tolerant reader: unknown terminal values must never be mistaken for success
SuiteExecutionStatus = str  # tolerate future terminal values
_KEY = re.compile(r"^[a-z][a-z0-9_]{0,30}$")


class PaginationScopeRequest(BaseModel):
    """Explicit user-owned scope for bounded next-link inventory traversal."""

    entry_url: HttpUrl
    item_selector: str = Field(min_length=1, max_length=256)
    item_key_attribute: str = Field(min_length=1, max_length=64)
    next_selector: str = Field(default="a[rel='next']", min_length=1, max_length=256)
    terminal_selector: str = Field(min_length=1, max_length=256)
    expected_total: int = Field(ge=1, le=10000)
    max_pages: int = Field(default=10, ge=2, le=50)
    max_items: int = Field(default=500, ge=1, le=10000)
    time_budget_seconds: int = Field(default=45, ge=5, le=120)

    @field_validator("item_selector", "next_selector", "terminal_selector")
    @classmethod
    def css_selector_only(cls, value: str) -> str:
        value = value.strip()
        lowered = value.lower()
        if (
            not value
            or lowered.startswith(("//", "xpath=", "text=", "css="))
            or ">>" in value
            or ":has-text(" in lowered
            or ":text(" in lowered
            or any(char in value for char in "{};")
        ):
            raise ValueError("Selectors must be plain CSS selectors; XPath and Playwright selector extensions are not supported")
        return value

    @field_validator("item_key_attribute")
    @classmethod
    def valid_identity_attribute(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z_:][A-Za-z0-9_.:-]*", value.strip()):
            raise ValueError("item_key_attribute must be a valid HTML attribute name")
        return value.strip()

    @model_validator(mode="after")
    def budgets_cover_declared_inventory(self) -> "PaginationScopeRequest":
        if self.max_items < self.expected_total:
            raise ValueError("max_items must be at least expected_total")
        return self


class CreateRunRequest(BaseModel):
    url: HttpUrl | None = None
    goal: str | None = Field(default=None, min_length=10, max_length=GOAL_MAX_LENGTH)
    credentials: dict[str, str] | None = None
    max_steps: int | None = Field(default=None, ge=1, le=30)
    scenario: str | None = Field(default=None, max_length=40)
    pagination_scope: PaginationScopeRequest | None = None

    @model_validator(mode="after")
    def need_a_target(self) -> "CreateRunRequest":
        if self.scenario is None and (self.url is None or self.goal is None):
            raise ValueError("Send a url and a goal, or a scenario")
        if self.pagination_scope is not None:
            if self.scenario is not None or self.url is None:
                raise ValueError("Pagination scope requires a direct URL run")
            if str(self.pagination_scope.entry_url).rstrip("/") != str(self.url).rstrip("/"):
                raise ValueError("Pagination scope entry_url must match the run URL exactly")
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
    reason_code: str | None = None
    verdict_version: int | None = None
    requirement_results: list[dict[str, Any]] = Field(default_factory=list)


class RunDetail(RunSummary):
    bug: BugInfo | None = None
    metrics: dict[str, float | int | None] | None = None
    pagination: dict[str, Any] | None = None
    steps: list[StepRecord] = Field(default_factory=list)


class PendingApproval(BaseModel):
    index: int
    action: str
    element_label: str
    reasoning: str


class ApprovalDecision(BaseModel):
    approved: bool


class CredentialSubmission(BaseModel):
    credentials: dict[str, str] = Field(min_length=1, max_length=8)

    @field_validator("credentials")
    @classmethod
    def validate_transient_credentials(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not _KEY.match(key) for key in value):
            raise ValueError("Credential field names must use lowercase letters, digits, and underscores")
        if any(not secret or len(secret) > 2048 for secret in value.values()):
            raise ValueError("Credential values must be non-empty and at most 2048 characters")
        return value


class ScenarioInfo(BaseModel):
    id: str
    title: str
    description: str
    goal: str


class AppConfig(BaseModel):
    demo_mode: bool
    replay: bool
    scenarios: list[ScenarioInfo] = Field(default_factory=list)


class SaveTestRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    url: HttpUrl
    goal: str = Field(min_length=10, max_length=GOAL_MAX_LENGTH)
    folder: str = Field(default="General", min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=12)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("name", "folder")
    @classmethod
    def trim_test_case_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name and folder cannot be blank")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_test_case_tags(cls, value: list[str]) -> list[str]:
        tags = list(dict.fromkeys(tag.strip().lower()[:32] for tag in value if tag.strip()))
        if len(tags) > 12:
            raise ValueError("A test case can have at most 12 tags")
        return tags


class SavedTest(BaseModel):
    id: str
    name: str
    url: str
    goal: str
    folder: str = "General"
    tags: list[str] = Field(default_factory=list)
    description: str | None = None
    created_at: datetime


class ExplorationRequest(BaseModel):
    url: HttpUrl
    focus: str | None = Field(default=None, max_length=300)
    max_steps: int = Field(default=22, ge=8, le=30)


class ExplorationProposal(BaseModel):
    title: str = Field(min_length=3, max_length=100)
    objective: str = Field(min_length=10, max_length=400)
    steps: list[str] = Field(min_length=2, max_length=10)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=8)
    risks: list[str] = Field(default_factory=list, max_length=6)


class ExplorationProposalsResponse(BaseModel):
    proposals: list[ExplorationProposal] = Field(min_length=1, max_length=5)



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


class CreateScheduleRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    suite_id: str = Field(pattern=r"^[a-f0-9]{32}$")

    @field_validator("name")
    @classmethod
    def trim_schedule_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Schedule name cannot be blank")
        return value
    frequency: Literal["daily", "weekly"]
    time_utc: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    weekday: int | None = Field(default=None, ge=0, le=6)

    @model_validator(mode="after")
    def validate_recurrence(self) -> "CreateScheduleRequest":
        if self.frequency == "weekly" and self.weekday is None:
            raise ValueError("Choose a weekday for weekly schedules")
        if self.frequency == "daily" and self.weekday is not None:
            raise ValueError("Daily schedules must not specify a weekday")
        return self


class TestSchedule(BaseModel):
    id: str
    suite_id: str
    suite_name: str
    name: str
    frequency: Literal["daily", "weekly"]
    time_utc: str
    weekday: int | None = None
    enabled: bool
    next_run_at: datetime
    last_run_at: datetime | None = None
    last_execution_id: str | None = None
    created_at: datetime


class SuiteExecutionResult(BaseModel):
    test_id: str
    test_name: str
    run_id: str | None = None
    status: str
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


class AssistantMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1200)


class AssistantChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1500)
    url: str | None = Field(default=None, max_length=2048)
    goal: str | None = Field(default=None, max_length=GOAL_MAX_LENGTH)
    run_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    history: list[AssistantMessage] = Field(default_factory=list, max_length=8)


class AssistantChatResponse(BaseModel):
    reply: str
    context: str


class ContractDraftRequest(BaseModel):
    """Request a workspace-owned verification contract draft."""

    url: HttpUrl
    goal: str = Field(min_length=10, max_length=GOAL_MAX_LENGTH)

    @field_validator("url")
    @classmethod
    def reject_url_credentials(cls, value: HttpUrl) -> HttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("Target URL must not contain embedded credentials")
        return value


class ContractDraftRevisionRequest(BaseModel):
    """A revision creates a new immutable draft; it never edits the prior draft."""

    goal: str = Field(min_length=10, max_length=GOAL_MAX_LENGTH)
    # Required to migrate historical drafts that lack exact entry-point binding.
    url: HttpUrl | None = None

    @field_validator("url")
    @classmethod
    def reject_revision_url_credentials(cls, value: HttpUrl | None) -> HttpUrl | None:
        if value is not None and (value.username is not None or value.password is not None):
            raise ValueError("Target URL must not contain embedded credentials")
        if value is not None and value.fragment:
            raise ValueError("Target URL must not contain a fragment")
        return value


class QueuedRunRequest(BaseModel):
    """Create a queued-v1 run from one exact, human-confirmed contract."""

    draft_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    contract_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    max_steps: int | None = Field(default=None, ge=1, le=30)


class ContractDraftResponse(BaseModel):
    """Persisted review draft or its confirmed immutable representation."""

    status: Literal["draft", "confirmed", "superseded", "unavailable"]
    draft_id: str | None = None
    supersedes_draft_id: str | None = None
    superseded_by_draft_id: str | None = None
    draft: VerificationContract | None = None
    error_code: str | None = None


class AssistantPlanRequest(BaseModel):
    url: HttpUrl
    goal: str = Field(min_length=10, max_length=GOAL_MAX_LENGTH)


class AssistantTestPlan(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    objective: str = Field(min_length=10, max_length=400)
    steps: list[str] = Field(min_length=2, max_length=10)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=8)
    risks: list[str] = Field(default_factory=list, max_length=6)


class WorkflowEvent(BaseModel):
    kind: Literal["navigate", "click", "submit"]
    url: HttpUrl
    label: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=40)
    timestamp: datetime | None = None

    @field_validator("label")
    @classmethod
    def sanitize_label(cls, value: str) -> str:
        import re
        value = re.sub(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", "[redacted]", value)
        value = re.sub(r"\b(?:\+?\d[\d .()-]{7,}\d)\b", "[redacted]", value)
        value = re.sub(r"[^\w\s\[\].,:()'/-]", "", value)
        return value[:160]


class CreateWorkflowRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    origin: HttpUrl
    events: list[WorkflowEvent] = Field(min_length=1, max_length=100)

    @field_validator("origin")
    @classmethod
    def require_origin_only(cls, value: HttpUrl) -> HttpUrl:
        if value.path not in ("", "/") or value.query or value.fragment:
            raise ValueError("Workflow origin must not contain a path, query, or fragment")
        return value


class LearnedWorkflow(BaseModel):
    id: str
    name: str
    origin: str
    events: list[WorkflowEvent]
    created_at: datetime
