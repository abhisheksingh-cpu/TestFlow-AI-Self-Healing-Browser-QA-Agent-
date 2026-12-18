"""ORM tables. JSON columns keep the schema small and work on SQLite and Postgres."""

from datetime import UTC, datetime
from contextvars import ContextVar

from sqlalchemy import (
    JSON,
    DateTime,
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass

current_workspace_id: ContextVar[str | None] = ContextVar("testflow_workspace_id", default=None)
current_actor_id: ContextVar[str | None] = ContextVar("testflow_actor_id", default=None)

class WorkspaceOwned:
    workspace_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)

class UserRow(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class WorkspaceRow(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class MembershipRow(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(16), default="member")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class SettingsPreferenceRow(Base):
    __tablename__ = "user_workspace_settings"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

class AuthSessionRow(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class InvitationRow(Base):
    __tablename__ = "workspace_invitations"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    role: Mapped[str] = mapped_column(String(16), default="member")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ActivityRow(Base):
    __tablename__ = "workspace_activity"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VerificationContractRow(WorkspaceOwned, Base):
    """Immutable, versioned acceptance contract attached to a run."""

    __tablename__ = "verification_contracts"
    __table_args__ = (UniqueConstraint("run_id", name="uq_verification_contracts_run_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    contract_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    contract_sha256: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContractReviewDraftRow(WorkspaceOwned, Base):
    """Immutable, workspace-owned compiler draft awaiting explicit human review."""

    __tablename__ = "contract_review_drafts"
    __table_args__ = (
        UniqueConstraint("contract_sha256"),
        UniqueConstraint("supersedes_draft_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    contract_sha256: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict] = mapped_column(JSON)
    created_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    supersedes_draft_id: Mapped[str | None] = mapped_column(ForeignKey("contract_review_drafts.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ContractConfirmationRow(WorkspaceOwned, Base):
    """Append-only human attestation for one exact immutable draft hash."""

    __tablename__ = "contract_confirmations"
    __table_args__ = (UniqueConstraint("draft_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    draft_id: Mapped[str] = mapped_column(ForeignKey("contract_review_drafts.id"), index=True)
    contract_sha256: Mapped[str] = mapped_column(String(64), index=True)
    confirmed_by_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunEvidenceRow(WorkspaceOwned, Base):
    """Append-only evidence metadata; binary artifacts remain in their existing stores."""

    __tablename__ = "run_evidence"
    __table_args__ = (
        UniqueConstraint("run_id", "attempt_id", "evidence_id"),
    )

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    attempt_id: Mapped[str] = mapped_column(String(64), index=True)
    contract_sha256: Mapped[str] = mapped_column(String(64), index=True)
    content_sha256: Mapped[str] = mapped_column(String(64))
    complete: Mapped[bool] = mapped_column(Boolean, nullable=False)
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RequirementAssessmentRow(WorkspaceOwned, Base):
    """Append-only verifier assessment scoped to a requirement and execution attempt."""

    __tablename__ = "requirement_assessments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    attempt_id: Mapped[str] = mapped_column(String(64), index=True)
    contract_sha256: Mapped[str] = mapped_column(String(64), index=True)
    requirement_id: Mapped[str] = mapped_column(String(120), index=True)
    verdict: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunSpecRow(WorkspaceOwned, Base):
    """Immutable execution inputs committed atomically with a queued-v1 run."""

    __tablename__ = "run_specs"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    spec_version: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    contract_id: Mapped[str] = mapped_column(String(64), nullable=False)
    contract_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    contract_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    spec_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # Exact canonical bytes are retained because PostgreSQL JSONB does not preserve key order.
    canonical_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunIdempotencyRow(WorkspaceOwned, Base):
    """One idempotency key maps to one immutable request and run per workspace."""

    __tablename__ = "run_idempotency_keys"
    __table_args__ = (UniqueConstraint("workspace_id", "idempotency_key"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunRow(WorkspaceOwned, Base):
    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("id", "workspace_id", name="uq_runs_id_workspace"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    goal: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    bug: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    created_by_membership_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    recovery_claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    recovery_lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    recovery_claim_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recovery_epoch: Mapped[int] = mapped_column(Integer, default=0)
    requires_secrets: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    recovery_attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    verification_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verification_attempt_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    dispatch_mode: Mapped[str] = mapped_column(String(24), default="legacy", nullable=False, index=True)
    execution_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class StepRow(WorkspaceOwned, Base):
    __tablename__ = "steps"
    __table_args__ = (UniqueConstraint("run_id", "step_index"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    step_index: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSON)  # full StepRecord


class EventRow(WorkspaceOwned, Base):
    """Append-only event log. Its id doubles as the SSE event id, enabling replay."""

    __tablename__ = "run_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ActionIntentRow(WorkspaceOwned, Base):
    """Committed, append-only intent before one side-effecting browser dispatch."""

    __tablename__ = "action_intents"
    __table_args__ = (
        CheckConstraint("workspace_id IS NOT NULL", name="ck_action_intent_workspace_required"),
        CheckConstraint("step_ordinal > 0 AND attempt_no = 1", name="ck_action_intent_ordinal_attempt"),
        CheckConstraint("action_kind IN ('click', 'type', 'press_key')", name="ck_action_intent_kind"),
        UniqueConstraint("run_id", "step_ordinal", "attempt_no", name="uq_action_intent_step_attempt"),
        UniqueConstraint("id", "workspace_id", name="uq_action_intent_id_workspace"),
        UniqueConstraint("id", "run_id", "workspace_id", name="uq_action_intent_id_run_workspace"),
        ForeignKeyConstraint(
            ["run_id", "workspace_id"], ["runs.id", "runs.workspace_id"],
            name="fk_action_intent_run_workspace",
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    actor_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    step_ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    attempt_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    action_kind: Mapped[str] = mapped_column(String(24), nullable=False)
    effect_class: Mapped[str] = mapped_column(String(24), nullable=False, default="side_effecting")
    locator_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    value_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    page_origin_path: Mapped[str] = mapped_column(String(512), nullable=False)
    action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    lease_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    worker_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ActionOutcomeRow(WorkspaceOwned, Base):
    """First-writer-wins terminal knowledge for one action intent."""

    __tablename__ = "action_outcomes"
    __table_args__ = (
        CheckConstraint("workspace_id IS NOT NULL", name="ck_action_outcome_workspace_required"),
        CheckConstraint("outcome IN ('not_sent', 'succeeded', 'unknown')", name="ck_action_outcome_value"),
        CheckConstraint("recorded_by IN ('worker', 'reaper', 'finalizer')", name="ck_action_outcome_recorder"),
        ForeignKeyConstraint(
            ["intent_id", "run_id", "workspace_id"],
            ["action_intents.id", "action_intents.run_id", "action_intents.workspace_id"],
            name="fk_action_outcome_intent_run_workspace",
        ),
    )

    intent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_class: Mapped[str | None] = mapped_column(String(80), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(16), nullable=False)
    lease_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunCheckpointRow(WorkspaceOwned, Base):
    """Latest durable safe-boundary snapshot for a run; never stores credential values."""

    __tablename__ = "run_checkpoints"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RunScreenshotRow(WorkspaceOwned, Base):
    """PNG evidence captured for one run step; stored with the durable run record."""

    __tablename__ = "run_screenshots"
    __table_args__ = (UniqueConstraint("run_id", "step_index"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    step_index: Mapped[int] = mapped_column(Integer)
    png: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class VisualBaselineRow(WorkspaceOwned, Base):
    """Workspace-owned visual baseline; survives application instance replacement."""

    __tablename__ = "visual_baselines"
    __table_args__ = (UniqueConstraint("workspace_id", "baseline_key"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    baseline_key: Mapped[str] = mapped_column(String(64))
    png: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SavedTestRow(WorkspaceOwned, Base):
    __tablename__ = "saved_tests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    url: Mapped[str] = mapped_column(Text)
    goal: Mapped[str] = mapped_column(Text)
    folder: Mapped[str] = mapped_column(String(80), default="General", nullable=False)
    tags: Mapped[list] = mapped_column(JSON, default=list, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TestSuiteRow(WorkspaceOwned, Base):
    __tablename__ = "test_suites"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    test_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SuiteExecutionRow(WorkspaceOwned, Base):
    """Durable record of one server-managed sequential suite execution."""

    __tablename__ = "suite_executions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    suite_id: Mapped[str] = mapped_column(String(32), index=True)
    suite_name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    results: Mapped[list] = mapped_column(JSON, default=list)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TestScheduleRow(WorkspaceOwned, Base):
    """Workspace-owned recurring suite schedule, persisted in UTC."""

    __tablename__ = "test_schedules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    suite_id: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(100))
    frequency: Mapped[str] = mapped_column(String(12))
    time_utc: Mapped[str] = mapped_column(String(5))
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_execution_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkflowRow(WorkspaceOwned, Base):
    __tablename__ = "learned_workflows"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    origin: Mapped[str] = mapped_column(Text)
    events: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExplorationRow(WorkspaceOwned, Base):
    """Durable record of one bounded autonomous application exploration."""
    __tablename__ = "application_explorations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), unique=True, index=True)
    url: Mapped[str] = mapped_column(Text)
    proposals: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunCommentRow(WorkspaceOwned, Base):
    __tablename__ = "run_comments"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    author_email: Mapped[str] = mapped_column(String(320))
    body: Mapped[str] = mapped_column(String(4000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReproductionLinkRow(WorkspaceOwned, Base):
    """Workspace-owned link between an original run and a fresh reproduction."""

    __tablename__ = "run_reproductions"
    __table_args__ = (UniqueConstraint("reproduction_run_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    source_run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    reproduction_run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    created_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
