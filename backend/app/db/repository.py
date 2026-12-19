"""All database reads and writes for runs live here (the rest of the app never writes SQL)."""

import asyncio
import uuid
import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.tables import (
    ActivityRow,
    VerificationContractRow,
    RunSpecRow,
    RunIdempotencyRow,
    ActionIntentRow,
    ActionOutcomeRow,
    ContractReviewDraftRow,
    ContractConfirmationRow,
    RunEvidenceRow,
    RequirementAssessmentRow,
    MembershipRow,
    UserRow,
    WorkspaceRow,
    EventRow,
    current_workspace_id,
    current_actor_id,
    RunRow,
    RunCheckpointRow,
    RunScreenshotRow,
    VisualBaselineRow,
    RunCommentRow,
    SavedTestRow,
    ExplorationRow,
    StepRow,
    SuiteExecutionRow,
    TestSuiteRow,
    WorkflowRow,
    utcnow,
)
from app.models.agent import Outcome, StepRecord
from app.agent.contracts import EvidenceRecord, RequirementEvidenceLink, VerificationContract, verify_contract_hash
from app.models.api import (
    RunDetail,
    RunSummary,
    SavedTest,
    SuiteExecution,
    SuiteExecutionResult,
    TestSuite,
    CreateWorkflowRequest,
    LearnedWorkflow,
    WorkflowEvent,
)
from app.stats import summarize_runs


class StoredEvent(NamedTuple):
    id: int
    type: str
    data: dict


def _utc_datetime(value: datetime) -> datetime:
    """Normalize database timestamps; SQLite drops timezone offsets on read."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class RunRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions



    async def begin_action_intent(
        self, grant: dict, *, step_ordinal: int, action_kind: str,
        locator_hash: str | None, value_fingerprint: str | None,
        page_origin_path: str, action_fingerprint: str, attempt_no: int = 1,
    ) -> str:
        """Commit one fenced action intent before a side-effecting browser call."""
        if step_ordinal < 1 or attempt_no != 1:
            raise ValueError("Queued-v1 action ordinals must be positive and single-attempt")
        intent_id = uuid.uuid4().hex
        async with self._sessions() as session:
            # Write-first fencing obtains the run-row lock on PostgreSQL and starts
            # SQLite's write transaction before authority reads.
            fence = await session.execute(
                update(RunRow).where(
                    RunRow.id == grant["run_id"],
                    RunRow.workspace_id == grant["workspace_id"],
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "running",
                    RunRow.execution_started_at.is_not(None),
                    RunRow.created_by_user_id == grant["actor_id"],
                    RunRow.created_by_membership_id == grant.get("membership_id"),
                    RunRow.recovery_epoch == grant["epoch"],
                    RunRow.recovery_claim_token == grant["token"],
                    RunRow.cancel_requested.is_(False),
                ).values(id=RunRow.id).execution_options(synchronize_session=False)
            )
            if fence.rowcount != 1:
                await session.rollback()
                raise PermissionError("Action intent refused: execution fence was lost")
            run = await self._require_execution_lease(session, grant)
            if run.dispatch_mode != "queued_v1" or run.status != "running" or run.cancel_requested:
                raise PermissionError("Action intent refused: queued execution is not authorized")
            row = ActionIntentRow(
                id=intent_id,
                run_id=grant["run_id"],
                workspace_id=grant["workspace_id"],
                actor_id=grant["actor_id"],
                step_ordinal=step_ordinal,
                attempt_no=attempt_no,
                action_kind=action_kind,
                effect_class="side_effecting",
                locator_hash=locator_hash,
                value_fingerprint=value_fingerprint,
                page_origin_path=page_origin_path[:512],
                action_fingerprint=action_fingerprint,
                lease_epoch=grant["epoch"],
                worker_id=hashlib.sha256(grant["token"].encode()).hexdigest()[:16],
            )
            session.add(row)
            await session.commit()
        return intent_id

    async def finish_action_intent(
        self, grant: dict, intent_id: str, *, outcome: str,
        reason_code: str | None = None, error_class: str | None = None,
    ) -> bool:
        """Append the first terminal outcome; a stale worker cannot beat a reaper fence."""
        if outcome not in {"not_sent", "succeeded", "unknown"}:
            raise ValueError("Invalid action journal outcome")
        async with self._sessions() as session:
            fence = await session.execute(
                update(RunRow).where(
                    RunRow.id == grant["run_id"],
                    RunRow.workspace_id == grant["workspace_id"],
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "running",
                    RunRow.created_by_user_id == grant["actor_id"],
                    RunRow.recovery_epoch == grant["epoch"],
                    RunRow.recovery_claim_token == grant["token"],
                ).values(id=RunRow.id).execution_options(synchronize_session=False)
            )
            if fence.rowcount != 1:
                await session.rollback()
                return False
            intent = (await session.execute(
                select(ActionIntentRow).where(
                    ActionIntentRow.id == intent_id,
                    ActionIntentRow.run_id == grant["run_id"],
                    ActionIntentRow.workspace_id == grant["workspace_id"],
                    ActionIntentRow.actor_id == grant["actor_id"],
                    ActionIntentRow.lease_epoch == grant["epoch"],
                )
            )).scalar_one_or_none()
            if intent is None:
                return False
            run = (await session.execute(
                select(RunRow).where(
                    RunRow.id == grant["run_id"],
                    RunRow.workspace_id == grant["workspace_id"],
                    RunRow.recovery_epoch == grant["epoch"],
                    RunRow.recovery_claim_token == grant["token"],
                    RunRow.created_by_user_id == grant["actor_id"],
                )
            )).scalar_one_or_none()
            if run is None:
                return False
            existing = await session.get(ActionOutcomeRow, intent_id)
            if existing is not None:
                return False
            session.add(ActionOutcomeRow(
                intent_id=intent_id,
                run_id=grant["run_id"],
                workspace_id=grant["workspace_id"],
                outcome=outcome,
                reason_code=reason_code,
                error_class=error_class,
                recorded_by="worker",
                lease_epoch=grant["epoch"],
            ))
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                return False
            return True

    async def _close_open_action_intents(
        self, session: AsyncSession, run_id: str, workspace_id: str,
        *, lease_epoch: int, recorded_by: str,
    ) -> int:
        intents = (await session.execute(
            select(ActionIntentRow)
            .outerjoin(ActionOutcomeRow, ActionOutcomeRow.intent_id == ActionIntentRow.id)
            .where(
                ActionIntentRow.run_id == run_id,
                ActionIntentRow.workspace_id == workspace_id,
                ActionOutcomeRow.intent_id.is_(None),
            )
        )).scalars().all()
        for intent in intents:
            session.add(ActionOutcomeRow(
                intent_id=intent.id,
                run_id=run_id,
                workspace_id=workspace_id,
                outcome="unknown",
                reason_code="worker_lost_with_open_intent",
                error_class=None,
                recorded_by=recorded_by,
                lease_epoch=lease_epoch,
            ))
        return len(intents)

    async def create_queued_run_spec(
        self, *, draft_id: str, contract_sha256: str, idempotency_key: str,
        max_steps: int, settings,
    ) -> tuple[str, bool]:
        """Atomically persist a confirmed contract snapshot, run and immutable spec.

        This method only queues work. It deliberately does not call RunManager,
        create a task, or launch a browser.
        """
        workspace_id = current_workspace_id.get()
        actor_id = current_actor_id.get()
        if not workspace_id or workspace_id == "legacy" or not actor_id:
            raise PermissionError("A signed-in workspace actor is required")
        if not idempotency_key or len(idempotency_key) > 128:
            raise ValueError("Idempotency-Key must contain 1 to 128 characters")

        async with self._sessions() as session:
            workspace = (await session.execute(
                select(WorkspaceRow).where(WorkspaceRow.id == workspace_id).with_for_update()
            )).scalar_one_or_none()
            membership = (await session.execute(
                select(MembershipRow).where(
                    MembershipRow.workspace_id == workspace_id,
                    MembershipRow.user_id == actor_id,
                    MembershipRow.role.in_(("owner", "admin", "member")),
                ).with_for_update()
            )).scalar_one_or_none()
            if workspace is None or membership is None:
                raise PermissionError("A current execution-capable workspace membership is required")

            draft = (await session.execute(
                select(ContractReviewDraftRow).where(
                    ContractReviewDraftRow.id == draft_id,
                    ContractReviewDraftRow.workspace_id == workspace_id,
                ).with_for_update()
            )).scalar_one_or_none()
            if draft is None:
                raise LookupError("Confirmed contract draft not found")
            contract = VerificationContract.model_validate(draft.data)
            if (
                draft.contract_sha256 != contract_sha256
                or contract.contract_sha256 != contract_sha256
                or not verify_contract_hash(contract)
            ):
                raise ValueError("Contract hash does not match the stored immutable draft")

            confirmation = (await session.execute(
                select(ContractConfirmationRow).where(
                    ContractConfirmationRow.draft_id == draft_id,
                    ContractConfirmationRow.contract_sha256 == contract_sha256,
                    ContractConfirmationRow.workspace_id == workspace_id,
                )
            )).scalar_one_or_none()
            if confirmation is None:
                raise PermissionError("The exact contract must be explicitly confirmed")
            start_url = contract.scope.start_url
            if not start_url:
                raise ValueError("Confirmed contract has no exact start URL")
            confirmed_contract = contract.model_copy(update={
                "confirmed_by": confirmation.confirmed_by_user_id,
                "confirmed_at": confirmation.confirmed_at.isoformat(),
            })

            request_data = {
                "draft_id": draft_id,
                "contract_sha256": contract_sha256,
                "start_url": start_url,
                "goal": contract.verbatim_goal,
                "max_steps": max_steps,
            }
            request_sha256 = hashlib.sha256(json.dumps(
                request_data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")).hexdigest()
            existing = (await session.execute(
                select(RunIdempotencyRow).where(
                    RunIdempotencyRow.workspace_id == workspace_id,
                    RunIdempotencyRow.idempotency_key == idempotency_key,
                ).with_for_update()
            )).scalar_one_or_none()
            if existing is not None:
                if existing.request_sha256 != request_sha256:
                    raise ValueError("Idempotency-Key was already used with a different request")
                return existing.run_id, True

            successor = (await session.execute(
                select(ContractReviewDraftRow.id).where(
                    ContractReviewDraftRow.supersedes_draft_id == draft_id,
                    ContractReviewDraftRow.workspace_id == workspace_id,
                )
            )).scalar_one_or_none()
            if successor is not None:
                raise PermissionError("A newer contract revision exists; create a new queued request")

            run_id = uuid.uuid4().hex
            attempt_id = uuid.uuid4().hex
            spec = {
                "spec_version": 1,
                "run_id": run_id,
                "draft_id": draft_id,
                "workspace_id": workspace_id,
                "actor_id": actor_id,
                "membership_id": membership.id,
                "contract": confirmed_contract.model_dump(mode="json"),
                "contract_id": contract.contract_id,
                "contract_revision": contract.version,
                "contract_sha256": contract_sha256,
                "start_url": start_url,
                "goal": contract.verbatim_goal,
                "engine": {
                    "llm_provider": settings.llm_provider,
                    "model": settings.active_model,
                    "fallback_model": settings.gemini_fallback_model if settings.llm_provider == "gemini" else "",
                    "use_vision": settings.use_vision,
                    "agent_engine": settings.agent_engine,
                    "require_approval": settings.require_approval,
                    "approval_timeout_seconds": settings.approval_timeout_seconds,
                    "max_steps": max_steps,
                    "max_actions_per_call": settings.max_actions_per_call,
                    "max_heal_attempts": settings.max_heal_attempts,
                    "max_elements": settings.max_elements,
                    "run_timeout_seconds": settings.run_timeout_seconds,
                    "browser_engine": settings.browser_engine,
                    "headless": settings.headless,
                    "page_timeout_ms": settings.page_timeout_ms,
                    "action_timeout_ms": settings.action_timeout_ms,
                },
                "egress_policy": {
                    "allow_private_urls": settings.allow_private_urls,
                    "allowed_domains": sorted(settings.allowed_domain_set),
                },
                "created_at": utcnow().isoformat(),
            }
            canonical_spec = json.dumps(
                spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
            canonical_spec_text = canonical_spec.decode("utf-8")
            spec_sha256 = hashlib.sha256(canonical_spec).hexdigest()
            session.add(RunRow(
                id=run_id, url=start_url, goal=contract.verbatim_goal, status="queued",
                workspace_id=workspace_id, created_by_user_id=actor_id,
                created_by_membership_id=membership.id, verification_required=True,
                verification_attempt_id=attempt_id, dispatch_mode="queued_v1",
            ))
            # Materialize the parent row before inserting children that reference
            # runs.id. Explicit flush avoids relying on ORM mapper ordering for
            # unrelated mapped classes, which PostgreSQL enforces via FKs.
            await session.flush()
            session.add(VerificationContractRow(
                id=uuid.uuid4().hex, run_id=run_id, workspace_id=workspace_id,
                contract_id=contract.contract_id, version=contract.version,
                contract_sha256=contract_sha256, data=confirmed_contract.model_dump(mode="json"),
            ))
            session.add(RunSpecRow(
                run_id=run_id, workspace_id=workspace_id, actor_id=actor_id,
                spec_version=1, contract_id=contract.contract_id,
                contract_revision=contract.version, contract_sha256=contract_sha256,
                spec_sha256=spec_sha256, canonical_json=canonical_spec_text, data=spec,
            ))
            session.add(RunIdempotencyRow(
                id=uuid.uuid4().hex, workspace_id=workspace_id,
                idempotency_key=idempotency_key, request_sha256=request_sha256,
                run_id=run_id,
            ))
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                async with self._sessions() as retry:
                    raced = (await retry.execute(
                        select(RunIdempotencyRow).where(
                            RunIdempotencyRow.workspace_id == workspace_id,
                            RunIdempotencyRow.idempotency_key == idempotency_key,
                        )
                    )).scalar_one_or_none()
                    if raced and raced.request_sha256 == request_sha256:
                        return raced.run_id, True
                    if raced:
                        raise ValueError("Idempotency-Key was already used with a different request") from None
                raise
            return run_id, False

    async def create_run(self, url: str, goal: str, *, requires_secrets: bool = False) -> str:
        run_id = uuid.uuid4().hex
        verification_attempt_id = uuid.uuid4().hex
        workspace_id = current_workspace_id.get() or "legacy"
        actor_id = current_actor_id.get()
        async with self._sessions() as session:
            membership_id = None
            if workspace_id != "legacy":
                membership_id = (await session.execute(
                    select(MembershipRow.id).where(
                        MembershipRow.workspace_id == workspace_id,
                        MembershipRow.user_id == actor_id,
                        MembershipRow.role.in_(("owner", "admin", "member")),
                    )
                )).scalar_one_or_none()
                if membership_id is None:
                    raise PermissionError("A current execution-capable workspace membership is required to create a run")
            session.add(RunRow(
                id=run_id, url=url, goal=goal, status="queued",
                workspace_id=workspace_id,
                created_by_user_id=actor_id,
                created_by_membership_id=membership_id,
                requires_secrets=requires_secrets,
                verification_required=True,
                verification_attempt_id=verification_attempt_id,
            ))
            await session.commit()
        return run_id

    async def request_queued_v1_cancellation(self, run_id: str, *, _retry: bool = True) -> str | None:
        """Persist cancellation for queued-v1 work without relying on local tasks."""
        now = utcnow()
        async with self._sessions() as session:
            row = (await session.execute(
                select(RunRow).where(
                    RunRow.id == run_id,
                    RunRow.dispatch_mode == "queued_v1",
                ).with_for_update()
            )).scalar_one_or_none()
            if row is None:
                return None
            if row.status == "queued" and row.execution_started_at is None:
                result = await session.execute(update(RunRow).where(
                    RunRow.id == run_id, RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued", RunRow.execution_started_at.is_(None),
                    RunRow.cancel_requested.is_(False),
                ).values(
                    status="cancelled", cancel_requested=True,
                    summary="Cancelled before execution started.", finished_at=now,
                    recovery_epoch=RunRow.recovery_epoch + 1,
                    recovery_claim_token=None, recovery_claimed_at=None,
                    recovery_lease_expires_at=None,
                ))
                if result.rowcount != 1:
                    await session.rollback()
                    return await self.request_queued_v1_cancellation(run_id, _retry=False) if _retry else None
                session.add(EventRow(
                    run_id=run_id, workspace_id=row.workspace_id, type="run_finished",
                    data={"status": "cancelled", "summary": "Cancelled before execution started."},
                ))
                await session.commit()
                return "cancelled"
            if row.status == "running" and row.execution_started_at is not None:
                result = await session.execute(update(RunRow).where(
                    RunRow.id == run_id, RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "running", RunRow.execution_started_at.is_not(None),
                    RunRow.cancel_requested.is_(False),
                ).values(cancel_requested=True))
                if result.rowcount != 1:
                    await session.rollback()
                    if _retry:
                        return await self.request_queued_v1_cancellation(run_id, _retry=False)
                    # Rollback expires ORM attributes. Re-read the durable flag
                    # in a fresh async session instead of triggering implicit IO.
                    async with self._sessions() as check_session:
                        cancel_requested = (await check_session.execute(
                            select(RunRow.cancel_requested).where(
                                RunRow.id == run_id,
                                RunRow.dispatch_mode == "queued_v1",
                                RunRow.status == "running",
                            )
                        )).scalar_one_or_none()
                    return "requested" if cancel_requested else None
                session.add(EventRow(
                    run_id=run_id, workspace_id=row.workspace_id, type="cancel_requested",
                    data={"reason": "user_requested", "requested_at": now.isoformat()},
                ))
                await session.commit()
                return "requested"
            if row.cancel_requested:
                return "requested"
            return None

    async def claim_queued_attempt(
        self, run_id: str, *, lease_seconds: int = 900
    ) -> dict | None:
        """Claim one queued-v1 run for a worker without granting browser authority.

        The persisted initiating actor and workspace are authoritative; callers
        cannot supply or override either identity.
        """
        now = utcnow()
        token = uuid.uuid4().hex
        async with self._sessions() as session:
            row = (await session.execute(
                select(RunRow).where(
                    RunRow.id == run_id,
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    RunRow.recovery_attempts < 5,
                    select(RunSpecRow.run_id).where(RunSpecRow.run_id == RunRow.id).exists(),
                    ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
                ).with_for_update()
            )).scalar_one_or_none()
            if row is None:
                return None
            workspace_id = row.workspace_id or "legacy"
            actor_id = row.created_by_user_id
            membership_id = row.created_by_membership_id
            attempt_id = row.verification_attempt_id
            if workspace_id != "legacy":
                membership = (await session.execute(
                    select(MembershipRow.id).where(
                        MembershipRow.workspace_id == workspace_id,
                        MembershipRow.user_id == actor_id,
                        MembershipRow.id == membership_id,
                        MembershipRow.role.in_(("owner", "admin", "member")),
                    )
                )).scalar_one_or_none()
                if membership is None:
                    return None
            # SQLAlchemy may synchronize the loaded ORM row during UPDATE;
            # capture the next epoch before executing it so the grant matches
            # the value written to the database (rather than incrementing twice).
            next_epoch = row.recovery_epoch + 1
            result = await session.execute(
                update(RunRow).where(
                    RunRow.id == run_id,
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    RunRow.recovery_attempts < 5,
                    select(RunSpecRow.run_id).where(RunSpecRow.run_id == RunRow.id).exists(),
                    RunRow.recovery_epoch == row.recovery_epoch,
                    ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
                ).values(
                    recovery_epoch=RunRow.recovery_epoch + 1,
                    recovery_claim_token=token,
                    recovery_claimed_at=now,
                    recovery_lease_expires_at=now + timedelta(seconds=lease_seconds),
                    recovery_attempts=RunRow.recovery_attempts + 1,
                )
            )
            if result.rowcount != 1:
                await session.rollback()
                return None
            await session.commit()
            return {
                "run_id": run_id,
                "workspace_id": workspace_id,
                "actor_id": actor_id,
                "membership_id": membership_id,
                "attempt_id": attempt_id,
                "epoch": next_epoch,
                "token": token,
                "dispatch_mode": "queued_v1",
            }

    async def list_queued_v1_run_ids(self, *, limit: int = 50) -> list[str]:
        """Return discovery hints; claim_queued_attempt remains the atomic authority."""
        now = utcnow()
        has_spec = select(RunSpecRow.run_id).where(RunSpecRow.run_id == RunRow.id).exists()
        async with self._sessions() as session:
            result = await session.execute(
                select(RunRow.id).where(
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    RunRow.cancel_requested.is_(False),
                    RunRow.recovery_attempts < 5,
                    has_spec,
                    ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
                ).order_by(RunRow.created_at).limit(max(1, min(limit, 100)))
            )
            return list(result.scalars())

    async def get_queued_run_spec(self, run_id: str) -> dict:
        """Load and verify canonical queued inputs; never execute the JSON projection alone."""
        async with self._sessions() as session:
            row = (await session.execute(
                select(RunSpecRow).where(
                    RunSpecRow.run_id == run_id,
                    RunSpecRow.workspace_id == RunRow.workspace_id,
                ).join(RunRow, RunRow.id == RunSpecRow.run_id)
            )).scalar_one_or_none()
            if row is None or row.canonical_json is None or row.spec_version != 1:
                raise ValueError("Queued run has no supported immutable execution spec")
            canonical = row.canonical_json.encode("utf-8")
            if hashlib.sha256(canonical).hexdigest() != row.spec_sha256:
                raise ValueError("Queued run spec hash does not match its canonical bytes")
            data = json.loads(row.canonical_json)
            if data != row.data or data.get("run_id") != run_id:
                raise ValueError("Queued run spec projection or identity does not match")
            if (
                data.get("spec_version") != row.spec_version
                or data.get("workspace_id") != row.workspace_id
                or data.get("actor_id") != row.actor_id
                or data.get("contract_id") != row.contract_id
                or data.get("contract_revision") != row.contract_revision
                or data.get("contract_sha256") != row.contract_sha256
            ):
                raise ValueError("Queued run spec columns do not match canonical inputs")
            return data

    async def reject_queued_attempt(
        self, grant: dict, *, reason_code: str, summary: str
    ) -> bool:
        """Fail a queued attempt before the irreversible start under its exact claim."""
        async with self._sessions() as session:
            result = await session.execute(
                update(RunRow).where(
                    RunRow.id == grant["run_id"],
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    RunRow.recovery_epoch == grant["epoch"],
                    RunRow.recovery_claim_token == grant["token"],
                    RunRow.workspace_id == grant["workspace_id"],
                ).values(
                    status="error",
                    summary=summary[:2000],
                    metrics={"reason_code": reason_code},
                    finished_at=utcnow(),
                    recovery_epoch=RunRow.recovery_epoch + 1,
                    recovery_claimed_at=None,
                    recovery_claim_token=None,
                    recovery_lease_expires_at=None,
                )
            )
            if result.rowcount != 1:
                await session.rollback()
                return False
            session.add(EventRow(
                run_id=grant["run_id"],
                workspace_id=grant["workspace_id"],
                type="run_finished",
                data=Outcome(status="error", summary=summary[:2000]).model_dump(),
            ))
            await session.commit()
            return True

    async def reap_expired_queued_v1_runs(self) -> int:
        """Close expired started attempts as unknown; never redispatch or replay them."""
        now = utcnow()
        async with self._sessions() as session:
            candidates = (await session.execute(
                select(RunRow).where(
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "running",
                    RunRow.execution_started_at.is_not(None),
                    RunRow.recovery_lease_expires_at.is_not(None),
                    RunRow.recovery_lease_expires_at <= now,
                ).with_for_update(skip_locked=True)
            )).scalars().all()
            reaped = 0
            for row in candidates:
                cancelled = bool(row.cancel_requested)
                status = "cancelled" if cancelled else "inconclusive"
                summary = (
                    "Queued execution was cancelled after its worker lease expired. The last browser action "
                    "may have been applied; check the target system before starting a new run."
                    if cancelled else
                    "Execution worker lease expired after start. The remote action outcome may be unknown; "
                    "this attempt was not replayed. Check the target system before starting a new run."
                )
                conditions = [
                    RunRow.id == row.id,
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "running",
                    RunRow.execution_started_at.is_not(None),
                    RunRow.recovery_epoch == row.recovery_epoch,
                    RunRow.recovery_claim_token == row.recovery_claim_token,
                    RunRow.recovery_lease_expires_at <= now,
                    RunRow.cancel_requested.is_(cancelled),
                ]
                result = await session.execute(
                    update(RunRow).where(*conditions).values(
                        status=status,
                        summary=summary,
                        metrics={"reason_code": "worker_lease_expired"},
                        finished_at=now,
                        recovery_epoch=RunRow.recovery_epoch + 1,
                        recovery_claimed_at=None,
                        recovery_claim_token=None,
                        recovery_lease_expires_at=None,
                    )
                .execution_options(synchronize_session=False)
                )
                if result.rowcount != 1:
                    continue
                await self._close_open_action_intents(
                    session, row.id, row.workspace_id or "legacy",
                    lease_epoch=row.recovery_epoch, recorded_by="reaper",
                )
                session.add(EventRow(
                    run_id=row.id,
                    workspace_id=row.workspace_id,
                    type="run_finished",
                    data=Outcome(status=status, summary=summary).model_dump(),
                ))
                reaped += 1
            # Never leave a repeatedly unclaimed or ancient queued row pending forever.
            queued_candidates = (await session.execute(
                select(RunRow).where(
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
                    ((RunRow.recovery_attempts >= 5) | (RunRow.created_at <= now - timedelta(hours=24))),
                ).with_for_update(skip_locked=True)
            )).scalars().all()
            for row in queued_candidates:
                cancelled = bool(row.cancel_requested)
                status = "cancelled" if cancelled else "error"
                exhausted = row.recovery_attempts >= 5
                reason = "claim_attempts_exhausted" if exhausted else "expired_before_start"
                summary = (
                    "Queued execution was cancelled before it started."
                    if cancelled else
                    "Queued execution expired before it could start; no browser action was issued."
                    if not exhausted else
                    "Queued execution exhausted its safe claim attempts before start; no browser action was issued."
                )
                result = await session.execute(
                    update(RunRow).where(
                        RunRow.id == row.id,
                        RunRow.dispatch_mode == "queued_v1",
                        RunRow.status == "queued",
                        RunRow.execution_started_at.is_(None),
                        RunRow.recovery_epoch == row.recovery_epoch,
                        RunRow.cancel_requested.is_(cancelled),
                        ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
                        ((RunRow.recovery_attempts >= 5) | (RunRow.created_at <= now - timedelta(hours=24))),
                    ).values(
                        status=status,
                        summary=summary,
                        metrics={"reason_code": reason},
                        finished_at=now,
                        recovery_epoch=RunRow.recovery_epoch + 1,
                        recovery_claimed_at=None,
                        recovery_claim_token=None,
                        recovery_lease_expires_at=None,
                    )
                .execution_options(synchronize_session=False)
                )
                if result.rowcount != 1:
                    continue
                session.add(EventRow(
                    run_id=row.id,
                    workspace_id=row.workspace_id,
                    type="run_finished",
                    data=Outcome(status=status, summary=summary).model_dump(),
                ))
                reaped += 1

            await session.commit()
            return reaped

    async def start_queued_attempt(self, grant: dict) -> bool:
        """Revalidate the immutable request and current authority before the one-way start.

        The first statement is a fenced no-op UPDATE: it obtains the run-row write
        lock on PostgreSQL and starts SQLite's write transaction before any reads.
        No browser may launch unless this method returns after a confirmed commit.
        """
        async with self._sessions() as session:
            dialect = session.bind.dialect.name
            db_now = func.clock_timestamp() if dialect == "postgresql" else func.current_timestamp()

            # Acquire the run fence before reading any mutable authorization state.
            fence = await session.execute(
                update(RunRow).where(
                    RunRow.id == grant["run_id"],
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    RunRow.cancel_requested.is_(False),
                    RunRow.recovery_epoch == grant["epoch"],
                    RunRow.recovery_claim_token == grant["token"],
                    RunRow.recovery_lease_expires_at > db_now,
                    RunRow.created_by_user_id == grant["actor_id"],
                    RunRow.created_by_membership_id == grant.get("membership_id"),
                    RunRow.workspace_id == grant["workspace_id"],
                ).values(recovery_claimed_at=RunRow.recovery_claimed_at)
            )
            if fence.rowcount != 1:
                await session.rollback()
                return False

            workspace_id = grant["workspace_id"]
            if workspace_id != "legacy":
                workspace = (await session.execute(
                    select(WorkspaceRow.id).where(
                        WorkspaceRow.id == workspace_id
                    ).with_for_update(read=True)
                )).scalar_one_or_none()
                membership = (await session.execute(
                    select(MembershipRow).where(
                        MembershipRow.workspace_id == workspace_id,
                        MembershipRow.user_id == grant["actor_id"],
                        MembershipRow.id == grant.get("membership_id"),
                        MembershipRow.role.in_(("owner", "admin", "member")),
                    ).execution_options(populate_existing=True).with_for_update(read=True)
                )).scalar_one_or_none()
                actor = (await session.execute(
                    select(UserRow.id).where(UserRow.id == grant["actor_id"]).with_for_update(read=True)
                )).scalar_one_or_none()
                if workspace is None or membership is None or actor is None:
                    return await self._reject_queued_start(
                        session, grant, "initiating_membership_revoked",
                        "The initiating actor no longer has the confirmed workspace membership."
                    )

            run = (await session.execute(
                select(RunRow).where(RunRow.id == grant["run_id"])
                .execution_options(populate_existing=True).with_for_update()
            )).scalar_one_or_none()
            spec = (await session.execute(
                select(RunSpecRow).where(
                    RunSpecRow.run_id == grant["run_id"],
                    RunSpecRow.workspace_id == workspace_id,
                ).with_for_update()
            )).scalar_one_or_none()
            contract_row = (await session.execute(
                select(VerificationContractRow).where(
                    VerificationContractRow.run_id == grant["run_id"],
                    VerificationContractRow.workspace_id == workspace_id,
                )
            )).scalar_one_or_none()

            reason = None
            try:
                if run is None or spec is None or contract_row is None:
                    raise ValueError("queued run is missing its immutable spec or contract snapshot")
                if spec.canonical_json is None or spec.spec_version != 1:
                    raise ValueError("queued run spec has no supported canonical representation")
                canonical_bytes = spec.canonical_json.encode("utf-8")
                if hashlib.sha256(canonical_bytes).hexdigest() != spec.spec_sha256:
                    raise ValueError("queued run spec hash does not match its canonical bytes")
                spec_data = json.loads(spec.canonical_json)
                if spec_data != spec.data:
                    raise ValueError("queued run spec JSON projection differs from canonical bytes")
                if (
                    spec_data.get("spec_version") != 1
                    or spec_data.get("run_id") != run.id
                    or spec_data.get("workspace_id") != workspace_id
                    or spec_data.get("actor_id") != grant["actor_id"]
                    or spec_data.get("membership_id") != grant.get("membership_id")
                    or spec.actor_id != grant["actor_id"]
                    or spec.workspace_id != workspace_id
                    or spec.contract_id != spec_data.get("contract_id")
                    or spec.contract_revision != spec_data.get("contract_revision")
                    or spec.contract_sha256 != spec_data.get("contract_sha256")
                    or run.url != spec_data.get("start_url")
                    or run.goal != spec_data.get("goal")
                ):
                    raise ValueError("queued run spec identity or run bindings do not match")
                if spec_data.get("draft_id") is None:
                    raise ValueError("queued run spec does not identify its confirmed draft")
                contract = VerificationContract.model_validate(spec_data.get("contract"))
                stored_contract = VerificationContract.model_validate(contract_row.data)
                if (
                    not verify_contract_hash(contract)
                    or not verify_contract_hash(stored_contract)
                    or contract.contract_sha256 != spec.contract_sha256
                    or stored_contract.contract_sha256 != spec.contract_sha256
                    or contract_row.contract_sha256 != spec.contract_sha256
                    or contract_row.contract_id != spec.contract_id
                    or contract_row.version != spec.contract_revision
                    or contract.model_dump(mode="json") != stored_contract.model_dump(mode="json")
                    or contract.scope.start_url != spec_data.get("start_url")
                    or contract.verbatim_goal != spec_data.get("goal")
                ):
                    raise ValueError("confirmed contract snapshot does not match the queued run spec")
                draft = (await session.execute(
                    select(ContractReviewDraftRow).where(
                        ContractReviewDraftRow.id == spec_data["draft_id"],
                        ContractReviewDraftRow.workspace_id == workspace_id,
                    )
                )).scalar_one_or_none()
                confirmation = (await session.execute(
                    select(ContractConfirmationRow).where(
                        ContractConfirmationRow.draft_id == spec_data["draft_id"],
                        ContractConfirmationRow.workspace_id == workspace_id,
                        ContractConfirmationRow.contract_sha256 == spec.contract_sha256,
                    )
                )).scalar_one_or_none()
                draft_contract = (
                    VerificationContract.model_validate(draft.data) if draft is not None else None
                )
                if (
                    draft is None
                    or confirmation is None
                    or draft.contract_sha256 != spec.contract_sha256
                    or draft_contract is None
                    or not verify_contract_hash(draft_contract)
                    or draft_contract.contract_sha256 != contract.contract_sha256
                    or confirmation.confirmed_by_user_id != contract.confirmed_by
                    or _utc_datetime(confirmation.confirmed_at) != _utc_datetime(
                        datetime.fromisoformat(contract.confirmed_at)
                    )
                ):
                    raise ValueError("queued contract no longer matches its exact human confirmation")
            except (ValueError, TypeError, KeyError) as exc:
                reason = str(exc)

            if reason is not None:
                return await self._reject_queued_start(
                    session, grant, "queued_spec_invalid",
                    "Queued execution was rejected because its immutable inputs failed revalidation: " + reason
                )

            started = await session.execute(
                update(RunRow).where(
                    RunRow.id == grant["run_id"],
                    RunRow.workspace_id == workspace_id,
                    RunRow.dispatch_mode == "queued_v1",
                    RunRow.status == "queued",
                    RunRow.execution_started_at.is_(None),
                    RunRow.cancel_requested.is_(False),
                    RunRow.recovery_epoch == grant["epoch"],
                    RunRow.recovery_claim_token == grant["token"],
                    RunRow.recovery_lease_expires_at > db_now,
                    RunRow.created_by_user_id == grant["actor_id"],
                    RunRow.created_by_membership_id == grant.get("membership_id"),
                ).values(status="running", execution_started_at=db_now)
            )
            if started.rowcount != 1:
                await session.rollback()
                return False
            await session.commit()
            return True

    async def _reject_queued_start(
        self, session: AsyncSession, grant: dict, reason_code: str, summary: str
    ) -> bool:
        """Close a definitively invalid queued spec under its exact current fence."""
        result = await session.execute(
            update(RunRow).where(
                RunRow.id == grant["run_id"],
                RunRow.dispatch_mode == "queued_v1",
                RunRow.status == "queued",
                RunRow.execution_started_at.is_(None),
                RunRow.recovery_epoch == grant["epoch"],
                RunRow.recovery_claim_token == grant["token"],
            ).values(
                status="error", summary=summary,
                metrics={"reason_code": reason_code},
                finished_at=utcnow(),
                recovery_claimed_at=None,
                recovery_lease_expires_at=None,
                recovery_claim_token=None,
                recovery_epoch=RunRow.recovery_epoch + 1,
            )
        )
        if result.rowcount != 1:
            await session.rollback()
            return False
        session.add(EventRow(
            run_id=grant["run_id"], workspace_id=grant["workspace_id"],
            type="run_finished",
            data=Outcome(status="error", summary=summary).model_dump(),
        ))
        await session.commit()
        return False

    async def claim_execution_lease(
        self, run_id: str, workspace_id: str, actor_id: str | None, *, lease_seconds: int = 900
    ) -> dict | None:
        """Atomically acquire the single-writer lease under the initiating actor."""
        now = utcnow()
        token = uuid.uuid4().hex
        async with self._sessions() as session:
            membership_id = None
            if workspace_id != "legacy":
                workspace = (await session.execute(
                    select(WorkspaceRow.id).where(WorkspaceRow.id == workspace_id).with_for_update()
                )).scalar_one_or_none()
                if workspace is None or actor_id is None:
                    return None
                membership_id = (await session.execute(
                    select(MembershipRow.id).where(
                        MembershipRow.workspace_id == workspace_id,
                        MembershipRow.user_id == actor_id,
                        MembershipRow.role.in_(("owner", "admin", "member")),
                    ).with_for_update()
                )).scalar_one_or_none()
                if membership_id is None:
                    return None
            conditions = [
                RunRow.id == run_id,
                RunRow.workspace_id == workspace_id,
                RunRow.created_by_user_id == actor_id,
                RunRow.status == "queued",
                ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
            ]
            if workspace_id != "legacy":
                current_membership = select(MembershipRow.id).where(
                    MembershipRow.workspace_id == workspace_id,
                    MembershipRow.user_id == actor_id,
                    MembershipRow.id == membership_id,
                    MembershipRow.role.in_(("owner", "admin", "member")),
                ).exists()
                conditions.extend([
                    RunRow.created_by_membership_id == membership_id,
                    current_membership,
                ])
            result = await session.execute(
                update(RunRow).where(*conditions).values(
                    recovery_epoch=RunRow.recovery_epoch + 1,
                    recovery_claim_token=token,
                    recovery_claimed_at=now,
                    recovery_lease_expires_at=now + timedelta(seconds=lease_seconds),
                )
            )
            if result.rowcount != 1:
                await session.rollback()
                return None
            epoch = (await session.execute(
                select(RunRow.recovery_epoch).where(
                    RunRow.id == run_id, RunRow.recovery_claim_token == token
                )
            )).scalar_one()
            await session.commit()
            return {
                "run_id": run_id, "workspace_id": workspace_id,
                "actor_id": actor_id, "membership_id": membership_id,
                "epoch": epoch, "token": token,
            }

    async def _require_execution_lease(self, session: AsyncSession, grant: dict) -> RunRow:
        """Lock and validate the exact current lease and the actor's live membership."""
        workspace_id = grant["workspace_id"]
        run_id = grant["run_id"]
        if workspace_id != "legacy":
            workspace = (await session.execute(
                select(WorkspaceRow.id).where(WorkspaceRow.id == workspace_id).with_for_update()
            )).scalar_one_or_none()
            if workspace is None:
                raise PermissionError("Workspace no longer exists")
            membership = (await session.execute(
                select(MembershipRow.id).where(
                    MembershipRow.workspace_id == workspace_id,
                    MembershipRow.user_id == grant["actor_id"],
                    MembershipRow.role.in_(("owner", "admin", "member")),
                ).with_for_update()
            )).scalar_one_or_none()
            if membership is None or membership != grant.get("membership_id"):
                raise PermissionError("The initiating actor no longer has permission to execute this run")

        # Lock by primary key, then compare the lease fields in Python. This
        # avoids SQLite's lexical comparison of timezone-aware and naive
        # DateTime values while keeping every fencing check explicit.
        row = (await session.execute(
            select(RunRow).where(RunRow.id == run_id).with_for_update()
        )).scalar_one_or_none()
        if row is None:
            raise PermissionError("The run execution lease is no longer valid")

        row_workspace = row.workspace_id or "legacy"
        lease_expires = row.recovery_lease_expires_at
        now = utcnow()
        if lease_expires is not None and lease_expires.tzinfo is None:
            lease_expires = lease_expires.replace(tzinfo=now.tzinfo)
        if (
            row_workspace != workspace_id
            or row.created_by_user_id != grant["actor_id"]
            or row.created_by_membership_id != grant.get("membership_id")
            or row.recovery_epoch != grant["epoch"]
            or row.recovery_claim_token != grant["token"]
            or lease_expires is None
            or lease_expires <= now
            or row.status not in ("queued", "running", "needs_approval")
        ):
            raise PermissionError("The run execution lease is no longer valid")
        return row

    @staticmethod
    def _saved_test_model(row: SavedTestRow) -> SavedTest:
        return SavedTest(
            id=row.id, name=row.name, url=row.url, goal=row.goal,
            folder=row.folder or "General", tags=row.tags or [], description=row.description,
            created_at=row.created_at,
        )

    async def create_saved_test(
        self, name: str, url: str, goal: str, folder: str = "General",
        tags: list[str] | None = None, description: str | None = None,
    ) -> SavedTest:
        saved = SavedTestRow(
            id=uuid.uuid4().hex, name=name, url=url, goal=goal, folder=folder,
            tags=tags or [], description=description,
        )
        async with self._sessions() as session:
            session.add(saved)
            await session.commit()
            await session.refresh(saved)
            return self._saved_test_model(saved)

    async def update_saved_test(
        self, test_id: str, name: str, url: str, goal: str, folder: str,
        tags: list[str], description: str | None,
    ) -> SavedTest | None:
        async with self._sessions() as session:
            row = (await session.execute(select(SavedTestRow).where(SavedTestRow.id == test_id))).scalar_one_or_none()
            if row is None:
                return None
            row.name, row.url, row.goal = name, url, goal
            row.folder, row.tags, row.description = folder, tags, description
            await session.commit()
            await session.refresh(row)
            return self._saved_test_model(row)

    async def get_saved_test(self, test_id: str) -> SavedTest | None:
        async with self._sessions() as session:
            row = (await session.execute(select(SavedTestRow).where(SavedTestRow.id == test_id))).scalar_one_or_none()
            return self._saved_test_model(row) if row is not None else None

    async def list_saved_tests(self) -> list[SavedTest]:
        async with self._sessions() as session:
            result = await session.execute(select(SavedTestRow).order_by(SavedTestRow.folder.asc(), SavedTestRow.created_at.desc()))
            return [self._saved_test_model(row) for row in result.scalars()]

    async def delete_saved_test(self, test_id: str) -> bool:
        async with self._sessions() as session:
            row = (await session.execute(select(SavedTestRow).where(SavedTestRow.id == test_id))).scalar_one_or_none()
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def create_exploration(self, run_id: str, url: str) -> dict:
        row = ExplorationRow(id=uuid.uuid4().hex, run_id=run_id, url=url, proposals=[])
        async with self._sessions() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return {"id": row.id, "run_id": row.run_id, "url": row.url, "proposals": row.proposals or [], "created_at": row.created_at}

    async def get_exploration(self, exploration_id: str) -> dict | None:
        async with self._sessions() as session:
            row = (await session.execute(select(ExplorationRow).where(ExplorationRow.id == exploration_id))).scalar_one_or_none()
            if row is None:
                return None
            return {"id": row.id, "run_id": row.run_id, "url": row.url, "proposals": row.proposals or [], "created_at": row.created_at}

    async def list_explorations(self) -> list[dict]:
        async with self._sessions() as session:
            rows = (await session.execute(select(ExplorationRow).order_by(ExplorationRow.created_at.desc()).limit(30))).scalars().all()
            return [{"id": row.id, "run_id": row.run_id, "url": row.url, "proposals": row.proposals or [], "created_at": row.created_at} for row in rows]

    async def save_exploration_proposals(self, exploration_id: str, proposals: list[dict]) -> dict | None:
        async with self._sessions() as session:
            row = (await session.execute(select(ExplorationRow).where(ExplorationRow.id == exploration_id))).scalar_one_or_none()
            if row is None:
                return None
            row.proposals = proposals
            await session.commit()
            await session.refresh(row)
            return {"id": row.id, "run_id": row.run_id, "url": row.url, "proposals": row.proposals or [], "created_at": row.created_at}

    async def create_suite(self, name: str, test_ids: list[str]) -> TestSuite:
        row = TestSuiteRow(id=uuid.uuid4().hex, name=name, test_ids=test_ids)
        async with self._sessions() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return TestSuite(id=row.id, name=row.name, test_ids=row.test_ids, created_at=row.created_at)

    async def get_suite(self, suite_id: str) -> TestSuite | None:
        async with self._sessions() as session:
            row = await session.get(TestSuiteRow, suite_id)
            if row is None:
                return None
            return TestSuite(id=row.id, name=row.name, test_ids=row.test_ids or [], created_at=row.created_at)

    async def list_suites(self) -> list[TestSuite]:
        async with self._sessions() as session:
            result = await session.execute(select(TestSuiteRow).order_by(TestSuiteRow.created_at.desc()))
            return [TestSuite(id=r.id, name=r.name, test_ids=r.test_ids or [], created_at=r.created_at) for r in result.scalars()]

    async def delete_suite(self, suite_id: str) -> bool:
        async with self._sessions() as session:
            row = await session.get(TestSuiteRow, suite_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True

    async def get_saved_tests_by_ids(self, test_ids: list[str]) -> list[SavedTest]:
        if not test_ids:
            return []
        async with self._sessions() as session:
            result = await session.execute(select(SavedTestRow).where(SavedTestRow.id.in_(test_ids)))
            by_id = {r.id: r for r in result.scalars()}
            return [SavedTest(id=by_id[i].id, name=by_id[i].name, url=by_id[i].url, goal=by_id[i].goal, created_at=by_id[i].created_at) for i in test_ids if i in by_id]

    async def create_suite_execution(self, suite_id: str, suite_name: str) -> SuiteExecution:
        row = SuiteExecutionRow(
            id=uuid.uuid4().hex,
            suite_id=suite_id,
            suite_name=suite_name,
            status="queued",
            results=[],
        )
        async with self._sessions() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return self._suite_execution(row)

    @staticmethod
    def _suite_execution(row: SuiteExecutionRow) -> SuiteExecution:
        return SuiteExecution(
            id=row.id,
            suite_id=row.suite_id,
            suite_name=row.suite_name,
            status=row.status,
            results=[SuiteExecutionResult.model_validate(item) for item in (row.results or [])],
            summary=row.summary,
            created_at=row.created_at,
            finished_at=row.finished_at,
        )

    async def get_suite_execution(self, execution_id: str) -> SuiteExecution | None:
        async with self._sessions() as session:
            row = await session.get(SuiteExecutionRow, execution_id)
            return self._suite_execution(row) if row else None

    async def list_suite_executions(self, suite_id: str, limit: int = 10) -> list[SuiteExecution]:
        async with self._sessions() as session:
            result = await session.execute(
                select(SuiteExecutionRow)
                .where(SuiteExecutionRow.suite_id == suite_id)
                .order_by(SuiteExecutionRow.created_at.desc())
                .limit(limit)
            )
            return [self._suite_execution(row) for row in result.scalars()]

    async def update_suite_execution(
        self,
        execution_id: str,
        *,
        status: str,
        results: list[dict],
        summary: str | None = None,
        finished: bool = False,
    ) -> None:
        async with self._sessions() as session:
            row = await session.get(SuiteExecutionRow, execution_id)
            if row is None:
                return
            row.status = status
            row.results = results
            row.summary = summary
            if finished:
                row.finished_at = utcnow()
                workspace_id = current_workspace_id.get()
                if workspace_id and workspace_id != "legacy":
                    session.add(ActivityRow(
                        id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=current_actor_id.get(),
                        action="suite_execution_finished",
                        details={"suite_id": row.suite_id, "execution_id": execution_id, "status": status},
                    ))
            await session.commit()

    async def fail_orphaned_suite_executions(self) -> int:
        async with self._sessions() as session:
            result = await session.execute(
                select(SuiteExecutionRow).where(SuiteExecutionRow.status.in_(["queued", "running"]))
            )
            rows = list(result.scalars())
            for row in rows:
                row.status = "error"
                row.summary = "Server restarted before the suite finished"
                row.results = [
                    {
                        **item,
                        "status": "error" if item.get("status") in {"queued", "running", "needs_approval"} else item.get("status"),
                        "summary": "Interrupted because the TestFlow server restarted."
                        if item.get("status") in {"queued", "running", "needs_approval"}
                        else item.get("summary"),
                    }
                    for item in (row.results or [])
                ]
                row.finished_at = utcnow()
            await session.commit()
            return len(rows)

    async def set_status(self, run_id: str, status: str, *, lease_grant: dict | None = None) -> bool:
        """Apply only forward, non-terminal run transitions.

        The conditional UPDATE makes this safe when cancellation, approval and
        execution completion race across async tasks or server workers.
        """
        allowed_sources = {
            "running": ("queued", "running", "needs_approval", "needs_credentials"),
            "needs_approval": ("running",),
            "needs_credentials": ("running",),
        }
        sources = allowed_sources.get(status)
        if sources is None:
            raise ValueError(f"Unsupported active run status: {status}")

        async with self._sessions() as session:
            if lease_grant is not None:
                await self._require_execution_lease(session, lease_grant)


            result = await session.execute(
                update(RunRow)
                .where(RunRow.id == run_id, RunRow.status.in_(sources))
                .values(status=status)
            )
            await session.commit()
            return result.rowcount == 1

    async def save_checkpoint(self, run_id: str, data: dict, *, lease_grant: dict | None = None) -> None:
        """Atomically replace the latest checkpoint. Call only at explicit execution boundaries."""
        async with self._sessions() as session:
            if lease_grant is not None:
                await self._require_execution_lease(session, lease_grant)
            row = await session.get(RunCheckpointRow, run_id)
            if row is None:
                session.add(RunCheckpointRow(run_id=run_id, data=data))
            else:
                row.data = data
                row.updated_at = utcnow()
            await session.commit()

    async def get_checkpoint(self, run_id: str) -> dict | None:
        async with self._sessions() as session:
            row = await session.get(RunCheckpointRow, run_id)
            return dict(row.data) if row else None

    async def list_recoverable_runs(self, *, principal: str) -> list[dict]:
        """Return discovery hints only to the restricted system-recovery principal."""
        if principal != "system-recovery":
            raise PermissionError("Only the system-recovery principal may discover interrupted runs")
        async with self._sessions() as session:
            membership = select(MembershipRow.id).where(
                MembershipRow.workspace_id == RunRow.workspace_id,
                MembershipRow.user_id == RunRow.created_by_user_id,
                MembershipRow.id == RunRow.created_by_membership_id,
                MembershipRow.role.in_(("owner", "admin", "member")),
            ).exists()
            has_steps = select(StepRow.id).where(StepRow.run_id == RunRow.id).exists()
            has_action_intent = select(EventRow.id).where(EventRow.run_id == RunRow.id, EventRow.type == "action_intent").exists()
            result = await session.execute(
                select(RunRow).where(
                    RunRow.status == "queued",
                    RunRow.dispatch_mode == "legacy",
                    RunRow.requires_secrets.is_(False),
                    ~has_steps,
                    ~has_action_intent,
                    ((RunRow.workspace_id == "legacy") | (
                        (RunRow.created_by_user_id.is_not(None)) & membership
                    )),
                )
            )
            return [
                {
                    "id": run.id, "url": run.url, "goal": run.goal,
                    "workspace_id": run.workspace_id or "legacy",
                    "actor_id": run.created_by_user_id,
                }
                for run in result.scalars()
            ]

    async def claim_recovery(
        self, run_id: str, *, principal: str, lease_seconds: int = 900, max_attempts: int = 3
    ) -> dict | None:
        """Claim a never-started run for the restricted system-recovery principal."""
        if principal != "system-recovery":
            raise PermissionError("Only the system-recovery principal may claim interrupted runs")
        now = utcnow()
        token = uuid.uuid4().hex
        async with self._sessions() as session:
            # Read the immutable tenant key, then lock rows in the global order:
            # workspace -> membership -> run. SQLite ignores FOR UPDATE; the
            # conditional UPDATE below still provides a single atomic claimant.
            identity = (await session.execute(
                select(RunRow.workspace_id, RunRow.created_by_user_id).where(RunRow.id == run_id)
            )).one_or_none()
            if identity is None:
                return None
            workspace_id, actor_id = identity
            if workspace_id != "legacy":
                workspace = (await session.execute(
                    select(WorkspaceRow.id).where(WorkspaceRow.id == workspace_id).with_for_update()
                )).scalar_one_or_none()
                if workspace is None or actor_id is None:
                    return None
                membership = (await session.execute(
                    select(MembershipRow.id).where(
                        MembershipRow.workspace_id == workspace_id,
                        MembershipRow.user_id == actor_id,
                        MembershipRow.role.in_(("owner", "admin", "member")),
                    ).with_for_update()
                )).scalar_one_or_none()
                if membership is None:
                    return None
            row = (await session.execute(
                select(RunRow).where(RunRow.id == run_id).with_for_update()
            )).scalar_one_or_none()
            if (
                row is None
                or row.workspace_id != workspace_id
                or row.created_by_user_id != actor_id
                or (workspace_id != "legacy" and row.created_by_membership_id != membership)
            ):
                return None
            has_steps = select(StepRow.id).where(StepRow.run_id == RunRow.id).exists()
            has_action_intent = select(EventRow.id).where(EventRow.run_id == RunRow.id, EventRow.type == "action_intent").exists()
            conditions = [
                RunRow.id == run_id,
                RunRow.workspace_id == workspace_id,
                RunRow.status == "queued",
                RunRow.requires_secrets.is_(False),
                RunRow.recovery_attempts < max_attempts,
                ((RunRow.recovery_lease_expires_at.is_(None)) | (RunRow.recovery_lease_expires_at <= now)),
                ~has_steps,
                ~has_action_intent,
            ]
            if workspace_id != "legacy":
                current_membership = select(MembershipRow.id).where(
                    MembershipRow.workspace_id == workspace_id,
                    MembershipRow.user_id == actor_id,
                    MembershipRow.id == RunRow.created_by_membership_id,
                    MembershipRow.role.in_(("owner", "admin", "member")),
                ).exists()
                conditions.append(current_membership)
            result = await session.execute(
                update(RunRow).where(*conditions).values(
                    recovery_claimed_at=now,
                    recovery_lease_expires_at=now + timedelta(seconds=lease_seconds),
                    recovery_claim_token=token,
                    recovery_epoch=RunRow.recovery_epoch + 1,
                    recovery_attempts=RunRow.recovery_attempts + 1,
                )
            )
            if result.rowcount != 1:
                await session.rollback()
                return None
            claimed = (await session.execute(
                select(RunRow.recovery_epoch).where(
                    RunRow.id == run_id, RunRow.recovery_claim_token == token
                )
            )).scalar_one()
            await session.commit()
            return {
                "run_id": run_id, "workspace_id": workspace_id or "legacy",
                "actor_id": actor_id, "membership_id": row.created_by_membership_id,
                "epoch": claimed, "token": token,
            }

    async def assert_execution_authority(self, grant: dict) -> None:
        """Fence a browser action on lease, membership, and durable cancellation."""
        async with self._sessions() as session:
            row = await self._require_execution_lease(session, grant)
            if row.cancel_requested:
                await session.rollback()
                raise asyncio.CancelledError("Run cancellation was requested")
            await session.rollback()

    async def heartbeat_execution_lease(
        self, run_id: str, workspace_id: str, epoch: int, token: str, *, lease_seconds: int = 900
    ) -> bool:
        now = utcnow()
        async with self._sessions() as session:
            current_membership = select(MembershipRow.id).where(
                MembershipRow.workspace_id == RunRow.workspace_id,
                MembershipRow.user_id == RunRow.created_by_user_id,
                MembershipRow.id == RunRow.created_by_membership_id,
                MembershipRow.role.in_(("owner", "admin", "member")),
            ).exists()
            current_workspace = select(WorkspaceRow.id).where(
                WorkspaceRow.id == RunRow.workspace_id
            ).exists()
            result = await session.execute(
                update(RunRow).where(
                    RunRow.id == run_id,
                    RunRow.workspace_id == workspace_id,
                    RunRow.recovery_epoch == epoch,
                    RunRow.recovery_claim_token == token,
                    RunRow.recovery_lease_expires_at > now,
                    RunRow.status.in_(("queued", "running", "needs_approval", "needs_credentials")),
                    ((RunRow.workspace_id == "legacy") | (current_workspace & current_membership)),
                ).values(
                    recovery_claimed_at=now,
                    recovery_lease_expires_at=now + timedelta(seconds=lease_seconds),
                )
            )
            await session.commit()
            return result.rowcount == 1

    async def release_execution_lease(
        self, run_id: str, workspace_id: str, epoch: int, token: str
    ) -> bool:
        """Release only the exact lease; a stale worker cannot clear a newer claim."""
        async with self._sessions() as session:
            result = await session.execute(
                update(RunRow).where(
                    RunRow.id == run_id,
                    RunRow.workspace_id == workspace_id,
                    RunRow.recovery_epoch == epoch,
                    RunRow.recovery_claim_token == token,
                ).values(
                    recovery_claimed_at=None,
                    recovery_lease_expires_at=None,
                    recovery_claim_token=None,
                )
            )
            await session.commit()
            return result.rowcount == 1

    async def save_screenshot(self, run_id: str, step_index: int, png: bytes, *, lease_grant: dict | None = None) -> None:
        """Persist a bounded PNG only when the run belongs to the active workspace."""
        # Browser adapters and test doubles may provide opaque screenshot bytes.
        if len(png) > 8 * 1024 * 1024:
            raise ValueError("Screenshot must be no larger than 8 MB")
        workspace_id = current_workspace_id.get() or "legacy"
        async with self._sessions() as session:
            if lease_grant is not None:
                await self._require_execution_lease(session, lease_grant)
            run = (await session.execute(
                select(RunRow.id).where(RunRow.id == run_id, RunRow.workspace_id == workspace_id)
            )).scalar_one_or_none()
            if run is None:
                raise ValueError("Run not found in the active workspace")
            row = (await session.execute(
                select(RunScreenshotRow).where(
                    RunScreenshotRow.run_id == run_id,
                    RunScreenshotRow.step_index == step_index,
                    RunScreenshotRow.workspace_id == workspace_id,
                )
            )).scalar_one_or_none()
            if row is None:
                session.add(RunScreenshotRow(
                    id=uuid.uuid4().hex, run_id=run_id, step_index=step_index,
                    workspace_id=workspace_id, png=png,
                ))
            else:
                row.png = png
            await session.commit()

    async def get_screenshot(self, run_id: str, step_index: int) -> bytes | None:
        workspace_id = current_workspace_id.get() or "legacy"
        async with self._sessions() as session:
            result = await session.execute(
                select(RunScreenshotRow.png).where(
                    RunScreenshotRow.run_id == run_id,
                    RunScreenshotRow.step_index == step_index,
                    RunScreenshotRow.workspace_id == workspace_id,
                )
            )
            return result.scalar_one_or_none()

    async def save_visual_baseline(self, baseline_key: str, png: bytes) -> None:
        """Create or replace a baseline within the caller's workspace."""
        if not png.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))) or len(png) > 8 * 1024 * 1024:
            raise ValueError("Baseline must be a PNG no larger than 8 MB")
        workspace_id = current_workspace_id.get() or "legacy"
        async with self._sessions() as session:
            row = (await session.execute(
                select(VisualBaselineRow).where(
                    VisualBaselineRow.workspace_id == workspace_id,
                    VisualBaselineRow.baseline_key == baseline_key,
                )
            )).scalar_one_or_none()
            if row is None:
                session.add(VisualBaselineRow(
                    id=uuid.uuid4().hex, workspace_id=workspace_id,
                    baseline_key=baseline_key, png=png,
                ))
            else:
                row.png = png
                row.updated_at = utcnow()
            await session.commit()

    async def get_visual_baseline(self, baseline_key: str) -> bytes | None:
        workspace_id = current_workspace_id.get() or "legacy"
        async with self._sessions() as session:
            result = await session.execute(
                select(VisualBaselineRow.png).where(
                    VisualBaselineRow.workspace_id == workspace_id,
                    VisualBaselineRow.baseline_key == baseline_key,
                )
            )
            return result.scalar_one_or_none()

    async def list_visual_baselines(self) -> list[str]:
        workspace_id = current_workspace_id.get() or "legacy"
        async with self._sessions() as session:
            result = await session.execute(
                select(VisualBaselineRow.baseline_key)
                .where(VisualBaselineRow.workspace_id == workspace_id)
                .order_by(VisualBaselineRow.baseline_key)
            )
            return list(result.scalars())

    async def get_status(self, run_id: str) -> str | None:
        async with self._sessions() as session:
            row = await session.get(RunRow, run_id)
            return row.status if row else None

    async def add_step(self, run_id: str, step: StepRecord, *, lease_grant: dict | None = None) -> None:
        async with self._sessions() as session:
            if lease_grant is not None:
                await self._require_execution_lease(session, lease_grant)
            session.add(StepRow(run_id=run_id, step_index=step.index, data=step.model_dump()))
            await session.commit()

    async def add_event(self, run_id: str, type_: str, data: dict, *, lease_grant: dict | None = None) -> int:
        async with self._sessions() as session:
            if lease_grant is not None:
                await self._require_execution_lease(session, lease_grant)
            row = EventRow(run_id=run_id, type=type_, data=data)
            session.add(row)
            await session.commit()
            return row.id

    async def get_events_after(self, run_id: str, last_id: int, limit: int = 100) -> list[StoredEvent]:
        async with self._sessions() as session:
            result = await session.execute(
                select(EventRow)
                .where(EventRow.run_id == run_id, EventRow.id > last_id)
                .order_by(EventRow.id)
                .limit(limit)
            )
            return [StoredEvent(r.id, r.type, r.data) for r in result.scalars()]

    async def record_contract_evidence(
        self, run_id: str, evidence, assessments, *, lease_grant: dict
    ) -> None:
        """Append one fenced final snapshot and its verifier assessments."""
        async with self._sessions() as session:
            run = await self._require_execution_lease(session, lease_grant)
            workspace_id = run.workspace_id or "legacy"
            contract_row = (await session.execute(
                select(VerificationContractRow).where(
                    VerificationContractRow.run_id == run_id,
                    VerificationContractRow.workspace_id == workspace_id,
                )
            )).scalar_one_or_none()
            if (
                run.id != run_id
                or not run.verification_required
                or not run.verification_attempt_id
                or contract_row is None
                or evidence.run_id != run_id
                or evidence.attempt_id != run.verification_attempt_id
                or evidence.contract_sha256 != contract_row.contract_sha256
            ):
                raise ValueError("Contract evidence does not match the active run attempt")

            contract = VerificationContract.model_validate(contract_row.data)
            if not verify_contract_hash(contract) or contract.contract_sha256 != evidence.contract_sha256:
                raise ValueError("Contract evidence fingerprint does not match the stored contract")
            requirements = {item.requirement_id: item for item in contract.requirements}
            for assessment in assessments:
                requirement = requirements.get(assessment.requirement_id)
                if (
                    assessment.evidence_id != evidence.evidence_id
                    or requirement is None
                    or requirement.check is None
                    or assessment.verifier_id != requirement.check.verifier_id
                    or assessment.verifier_version != requirement.check.verifier_version
                ):
                    raise ValueError("Verifier assessment does not match the confirmed contract")

            session.add(RunEvidenceRow(
                evidence_id=evidence.evidence_id,
                run_id=run_id,
                workspace_id=workspace_id,
                attempt_id=evidence.attempt_id,
                contract_sha256=evidence.contract_sha256,
                content_sha256=evidence.content_sha256,
                complete=evidence.complete,
                data=evidence.model_dump(mode="json"),
            ))
            for assessment in assessments:
                session.add(RequirementAssessmentRow(
                    id=uuid.uuid4().hex,
                    run_id=run_id,
                    workspace_id=workspace_id,
                    attempt_id=evidence.attempt_id,
                    contract_sha256=evidence.contract_sha256,
                    requirement_id=assessment.requirement_id,
                    verdict=assessment.verdict,
                    data=assessment.model_dump(mode="json"),
                ))
            await session.commit()

    async def finish_run(self, run_id: str, outcome: Outcome, *, lease_grant: dict | None = None) -> None:
        """Set the final status AND append run_finished in ONE transaction,
        so a reader never sees a finished run without its closing event."""
        async with self._sessions() as session:
            if lease_grant is not None:
                await self._require_execution_lease(session, lease_grant)

            run_row = await session.get(RunRow, run_id)
            if run_row is not None and run_row.cancel_requested:
                outcome = outcome.model_copy(update={
                    "status": "cancelled",
                    "summary": "Run cancelled by a durable cancellation request.",
                })
            if run_row is not None and run_row.verification_required:
                contract_row = (await session.execute(
                    select(VerificationContractRow).where(
                        VerificationContractRow.run_id == run_id,
                        VerificationContractRow.workspace_id == run_row.workspace_id,
                    )
                )).scalar_one_or_none()
                contract_hash = contract_row.contract_sha256 if contract_row else None
                evidence_rows = (await session.execute(
                    select(RunEvidenceRow).where(
                        RunEvidenceRow.run_id == run_id,
                        RunEvidenceRow.attempt_id == run_row.verification_attempt_id,
                        RunEvidenceRow.contract_sha256 == contract_hash,
                        RunEvidenceRow.workspace_id == run_row.workspace_id,
                    )
                )).scalars().all() if contract_hash else []
                assessment_rows = (await session.execute(
                    select(RequirementAssessmentRow).where(
                        RequirementAssessmentRow.run_id == run_id,
                        RequirementAssessmentRow.attempt_id == run_row.verification_attempt_id,
                        RequirementAssessmentRow.contract_sha256 == contract_hash,
                        RequirementAssessmentRow.workspace_id == run_row.workspace_id,
                    )
                )).scalars().all() if contract_hash else []

                # Treat the database columns as authoritative provenance. JSON
                # payloads are independently checked against those columns so a
                # copied or mismatched row can never lend evidence to this run.
                evidence_data = []
                for row in evidence_rows:
                    data = row.data if isinstance(row.data, dict) else {}
                    if (
                        data.get("evidence_id") == row.evidence_id
                        and data.get("run_id") == row.run_id
                        and data.get("attempt_id") == row.attempt_id
                        and data.get("contract_sha256") == row.contract_sha256
                        and data.get("content_sha256") == row.content_sha256
                        and data.get("complete") is row.complete
                    ):
                        evidence_data.append(data)

                assessment_data = []
                for row in assessment_rows:
                    data = row.data if isinstance(row.data, dict) else {}
                    if (
                        data.get("requirement_id") == row.requirement_id
                        and data.get("verdict") == row.verdict
                    ):
                        assessment_data.append(data)

                from app.agent.contract_gate import validate_contract_result
                gate_status, gate_reason = validate_contract_result(
                    contract_data=contract_row.data if contract_row else None,
                    stored_contract_sha256=contract_hash,
                    run_id=run_id,
                    run_url=run_row.url,
                    attempt_id=run_row.verification_attempt_id,
                    evidence_data=evidence_data,
                    assessment_data=assessment_data,
                )
                if outcome.status == "cancelled":
                    pass
                elif gate_status == "failed":
                    outcome = outcome.model_copy(update={
                        "status": "failed",
                        "reason_code": gate_reason,
                        "summary": "A confirmed acceptance requirement was contradicted by matching, complete run evidence.",
                    })
                elif outcome.status != "error":
                    outcome = outcome.model_copy(update={
                        "status": gate_status,
                        "reason_code": gate_reason,
                        "summary": (
                            outcome.summary if gate_status == "passed"
                            else "The run did not establish a contract-backed verdict: " + str(gate_reason) + "."
                        ),
                    })

            if lease_grant is not None and run_row is not None and run_row.dispatch_mode == "queued_v1":
                await self._close_open_action_intents(
                    session, run_id, run_row.workspace_id or "legacy",
                    lease_epoch=lease_grant["epoch"], recorded_by="finalizer",
                )
                unknown_actions = (await session.execute(
                    select(func.count(ActionOutcomeRow.intent_id)).where(
                        ActionOutcomeRow.run_id == run_id,
                        ActionOutcomeRow.workspace_id == run_row.workspace_id,
                        ActionOutcomeRow.outcome == "unknown",
                    )
                )).scalar_one()
                if unknown_actions:
                    outcome = outcome.model_copy(update={
                        "status": "cancelled" if outcome.status == "cancelled" else "inconclusive",
                        "reason_code": "ACTION_OUTCOME_UNKNOWN",
                        "summary": (
                            "The run was cancelled while a browser action may have been in flight. "
                            "TestFlow cannot confirm whether the target system applied it and did not retry. "
                            "Check the target system before starting a new run."
                            if outcome.status == "cancelled" else
                            "TestFlow stopped because a browser action may have been applied, "
                            "but its outcome could not be confirmed. No action was retried. "
                            "Check the target system before starting a new run."
                        ),
                    })

            queued_v1_fenced = (
                lease_grant is not None
                and run_row is not None
                and run_row.dispatch_mode == "queued_v1"
            )
            result = await session.execute(
                update(RunRow)
                .where(
                    RunRow.id == run_id,
                    RunRow.status.in_(("queued", "running", "needs_approval")),
                    *([
                        RunRow.recovery_epoch == lease_grant["epoch"],
                        RunRow.recovery_claim_token == lease_grant["token"],
                        RunRow.workspace_id == lease_grant["workspace_id"],
                        RunRow.created_by_user_id == lease_grant["actor_id"],
                        RunRow.created_by_membership_id == lease_grant.get("membership_id"),
                    ] if queued_v1_fenced else []),
                )
                .values(
                    status=outcome.status,
                    recovery_epoch=RunRow.recovery_epoch + (1 if queued_v1_fenced else 0),
                    recovery_claimed_at=None,
                    recovery_claim_token=None if queued_v1_fenced else RunRow.recovery_claim_token,
                    recovery_lease_expires_at=None if queued_v1_fenced else RunRow.recovery_lease_expires_at,
                    summary=outcome.summary,
                    bug=outcome.bug.model_dump() if outcome.bug else None,
                    metrics={
                        key: value
                        for key, value in outcome.model_dump(exclude={"status", "summary", "bug"}).items()
                        if key != "pagination" or value is not None
                    },
                    finished_at=utcnow(),
                )
            )
            # A competing completion already won, or the run no longer exists.
            # Do not append a second terminal event or overwrite its outcome.
            if result.rowcount != 1:
                await session.rollback()
                return

            session.add(EventRow(run_id=run_id, type="run_finished", data=outcome.model_dump()))
            workspace_id = current_workspace_id.get()
            if workspace_id and workspace_id != "legacy":
                session.add(ActivityRow(
                    id=uuid.uuid4().hex, workspace_id=workspace_id, user_id=current_actor_id.get(),
                    action="run_finished", details={"run_id": run_id, "status": outcome.status,
                    "summary_available": bool(outcome.summary)},
                ))
            await session.commit()

    async def get_run(self, run_id: str) -> RunDetail | None:
        async with self._sessions() as session:
            row = await session.get(RunRow, run_id)
            if row is None:
                return None
            result = await session.execute(select(StepRow).where(StepRow.run_id == run_id).order_by(StepRow.step_index))
            steps = [StepRecord.model_validate(r.data) for r in result.scalars()]
            return RunDetail(
                id=row.id,
                url=row.url,
                goal=row.goal,
                status=row.status,
                created_at=row.created_at,
                finished_at=row.finished_at,
                summary=row.summary,
                duration_seconds=(row.metrics or {}).get("duration_seconds"),
                bug=row.bug,
                metrics={
                    key: value
                    for key, value in (row.metrics or {}).items()
                    if key not in {"pagination", "reason_code", "requirement_results", "verdict_version"}
                },
                pagination=(row.metrics or {}).get("pagination"),
                reason_code=(row.metrics or {}).get("reason_code"),
                requirement_results=(row.metrics or {}).get("requirement_results", []),
                verdict_version=(row.metrics or {}).get("verdict_version"),
                steps=steps,
            )

    async def list_runs(self, limit: int = 20) -> list[RunSummary]:
        async with self._sessions() as session:
            result = await session.execute(select(RunRow).order_by(RunRow.created_at.desc()).limit(limit))
            return [
                RunSummary(
                    id=r.id,
                    url=r.url,
                    goal=r.goal,
                    status=r.status,
                    created_at=r.created_at,
                    finished_at=r.finished_at,
                    summary=r.summary,
                    duration_seconds=(r.metrics or {}).get("duration_seconds"),
                    reason_code=(r.metrics or {}).get("reason_code"),
                    requirement_results=(r.metrics or {}).get("requirement_results", []),
                    verdict_version=(r.metrics or {}).get("verdict_version"),
                )
                for r in result.scalars()
            ]

    async def delete_failed_runs(self) -> int:
        """Delete terminal failed/error runs and their dependent records in this workspace."""
        workspace_id = current_workspace_id.get()
        async with self._sessions() as session:
            conditions = [RunRow.status.in_(("failed", "error"))]
            if workspace_id is None or workspace_id == "legacy":
                conditions.append(RunRow.workspace_id.is_(None))
            else:
                conditions.append(RunRow.workspace_id == workspace_id)
            ids = list((await session.execute(select(RunRow.id).where(*conditions))).scalars())
            if not ids:
                return 0
            # Remove dependent rows explicitly; FK cascades are not assumed across DB engines.
            await session.execute(delete(RunCommentRow).where(RunCommentRow.run_id.in_(ids)))
            await session.execute(delete(StepRow).where(StepRow.run_id.in_(ids)))
            await session.execute(delete(EventRow).where(EventRow.run_id.in_(ids)))
            await session.execute(delete(RunCheckpointRow).where(RunCheckpointRow.run_id.in_(ids)))
            await session.execute(delete(RunScreenshotRow).where(RunScreenshotRow.run_id.in_(ids)))
            await session.execute(delete(RunRow).where(RunRow.id.in_(ids)))
            await session.commit()
            return len(ids)

    async def fail_orphaned_runs(self) -> int:
        """After a crash/restart, runs still marked queued/running will never finish. Close them."""
        async with self._sessions() as session:
            result = await session.execute(
                select(RunRow).where(RunRow.status.in_(["queued", "running", "needs_approval", "needs_credentials"]), RunRow.dispatch_mode == "legacy")
            )
            rows = list(result.scalars())
            closed = 0
            for row in rows:
                # Keep active workers untouched. Expired running/approval states
                # have unknown external outcomes and must never be replayed.
                now = utcnow()
                lease_expires = row.recovery_lease_expires_at
                # SQLite returns timezone-aware columns as naive datetimes.
                if lease_expires is not None and lease_expires.tzinfo is None:
                    lease_expires = lease_expires.replace(tzinfo=now.tzinfo)
                if lease_expires is not None and lease_expires > now:
                    continue
                has_steps = (await session.execute(
                    select(StepRow.id).where(StepRow.run_id == row.id).limit(1)
                )).scalar_one_or_none()
                has_action_intent = (await session.execute(
                    select(EventRow.id).where(EventRow.run_id == row.id, EventRow.type == "action_intent").limit(1)
                )).scalar_one_or_none() is not None
                membership_ok = row.workspace_id == "legacy"
                if row.workspace_id != "legacy" and row.created_by_user_id is not None:
                    membership_ok = (await session.execute(
                        select(MembershipRow.id).where(
                            MembershipRow.workspace_id == row.workspace_id,
                            MembershipRow.user_id == row.created_by_user_id,
                            MembershipRow.id == row.created_by_membership_id,
                            MembershipRow.role.in_(("owner", "admin", "member")),
                        )
                    )).scalar_one_or_none() is not None
                if (
                    row.status == "queued"
                    and not row.requires_secrets
                    and has_steps is None
                    and not has_action_intent
                    and row.recovery_attempts < 3
                    and membership_ok
                ):
                    continue
                if not membership_ok:
                    summary = "Run stopped because its initiating actor no longer has the same active workspace membership. Retry under current workspace access."
                elif row.requires_secrets:
                    summary = "Run stopped because its transient credentials are not restored after a restart. Start a new run and provide the required credentials again."
                elif has_action_intent:
                    summary = "A browser action was authorized and may have reached the target before the worker stopped. Its outcome is unknown; inspect the target site before retrying."
                elif row.status != "queued" or has_steps is not None:
                    summary = "Execution was interrupted after browser work may have started. The external outcome is unknown; inspect the target site before retrying."
                elif row.recovery_attempts >= 3:
                    summary = "Automatic restart attempts were exhausted. Review the run and start a new attempt manually."
                else:
                    summary = "Run could not be safely restarted. Review the run and start a new attempt manually."
                result = await session.execute(
                    update(RunRow)
                    .where(
                        RunRow.id == row.id,
                        RunRow.status.in_(("queued", "running", "needs_approval")),
                    )
                    .values(status="error", summary=summary, finished_at=utcnow())
                )
                if result.rowcount != 1:
                    continue
                outcome = Outcome(status="error", summary=summary)
                session.add(EventRow(run_id=row.id, workspace_id=row.workspace_id or "legacy", type="run_finished", data=outcome.model_dump()))
                closed += 1
            await session.commit()
            return closed

    async def stats(self, limit: int = 500) -> dict:
        """Monitoring numbers over the most recent runs (status mix, latency, tokens and cost)."""
        async with self._sessions() as session:
            result = await session.execute(select(RunRow).order_by(RunRow.created_at.desc()).limit(limit))
            rows = [(r.status, r.metrics or {}) for r in result.scalars()]
        return summarize_runs(rows)


    async def create_workflow(self, body: CreateWorkflowRequest) -> LearnedWorkflow:
        from urllib.parse import urlsplit, urlunsplit

        workflow_id = uuid.uuid4().hex
        origin = str(body.origin).rstrip("/")
        events = []
        for event in body.events:
            parts = urlsplit(str(event.url))
            safe_url = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            events.append(WorkflowEvent.model_validate({**event.model_dump(mode="json"), "url": safe_url}).model_dump(mode="json"))
        row = WorkflowRow(id=workflow_id, name=body.name.strip(), origin=origin, events=events)
        async with self._sessions() as session:
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return LearnedWorkflow(
                id=row.id, name=row.name, origin=row.origin,
                events=[WorkflowEvent.model_validate(item) for item in row.events],
                created_at=row.created_at,
            )

    async def list_workflows(self) -> list[LearnedWorkflow]:
        async with self._sessions() as session:
            result = await session.execute(
                select(WorkflowRow).order_by(WorkflowRow.created_at.desc())
            )
            return [
                LearnedWorkflow(
                    id=row.id, name=row.name, origin=row.origin,
                    events=[WorkflowEvent.model_validate(item) for item in row.events],
                    created_at=row.created_at,
                )
                for row in result.scalars()
            ]

    async def get_workflow(self, workflow_id: str) -> LearnedWorkflow | None:
        async with self._sessions() as session:
            row = await session.get(WorkflowRow, workflow_id)
            if row is None:
                return None
            return LearnedWorkflow(
                id=row.id, name=row.name, origin=row.origin,
                events=[WorkflowEvent.model_validate(item) for item in row.events],
                created_at=row.created_at,
            )

    async def delete_workflow(self, workflow_id: str) -> bool:
        async with self._sessions() as session:
            row = await session.get(WorkflowRow, workflow_id)
            if row is None:
                return False
            await session.delete(row)
            await session.commit()
            return True


    async def capture_application_observation(self, run_id: str, payload: dict) -> None:
        """Persist a trusted observation emitted by this run's Playwright agent."""
        from app.knowledge import capture_run_observation

        await capture_run_observation(self._sessions, run_id, payload)


    async def get_application_context(self, page_url: str) -> dict:
        """Return only fresh, same-workspace knowledge for the exact currently observed page."""
        from app.knowledge import (
            ApplicationElementRow, ApplicationPageRow, ApplicationRow,
            ApplicationWorkflowRow, normalize_origin, normalize_page_url,
        )
        try:
            normalized_url = normalize_page_url(page_url)
            origin = normalize_origin(normalized_url)
        except ValueError:
            return {}
        async with self._sessions() as session:
            app = (await session.execute(select(ApplicationRow).where(
                ApplicationRow.origin == origin
            ))).scalar_one_or_none()
            if app is None:
                return {}
            page = (await session.execute(select(ApplicationPageRow).where(
                ApplicationPageRow.application_id == app.id,
                ApplicationPageRow.page_url == normalized_url,
                ApplicationPageRow.stale.is_(False),
            ))).scalar_one_or_none()
            if page is None:
                return {"application": app.name, "page_known": False}
            elements = (await session.execute(select(ApplicationElementRow).where(
                ApplicationElementRow.page_id == page.id,
                ApplicationElementRow.active.is_(True),
            ).limit(100))).scalars().all()
            bindings = (await session.execute(select(ApplicationWorkflowRow).where(
                ApplicationWorkflowRow.application_id == app.id
            ).limit(5))).scalars().all()
            workflow_ids = [item.workflow_id for item in bindings]
            workflows = []
            if workflow_ids:
                workflow_rows = (await session.execute(select(WorkflowRow).where(
                    WorkflowRow.id.in_(workflow_ids)
                ))).scalars().all()
                workflows = [{"name": item.name, "events": item.events[:20]} for item in workflow_rows]
            return {
                "application": app.name,
                "page_known": True,
                "page_title": page.title,
                "headings": page.headings[:30],
                "summary": page.summary[:2000],
                "observed_at": page.last_observed_at.isoformat(),
                "active_controls": [
                    {"role": item.role, "name": item.name, "tag": item.tag,
                     "selector_hint": item.selector_hint, "href": item.href}
                    for item in elements
                ],
                "learned_workflows": workflows,
            }
