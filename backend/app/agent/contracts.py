"""Versioned, immutable verification-contract primitives.

These models define the persisted contract boundary. They do not compile goals or
authorize a verdict; confirmation and evidence validation are enforced by later
workflow integration.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


RequirementKind = Literal["precondition", "action", "outcome", "invariant", "unmapped"]
RequirementOrigin = Literal["explicit", "inferred", "user_added"]
SupportState = Literal["supported", "unsupported"]


class ImmutableModel(BaseModel):
    """Frozen Pydantic model; nested contract data is represented by frozen models/tuples."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class SourceSpan(ImmutableModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def valid_range(self) -> "SourceSpan":
        if self.end <= self.start:
            raise ValueError("source span end must be greater than start")
        return self


class ContractScope(ImmutableModel):
    target_origin: str | None = None
    # Exact browser entry point; absent only on historical schema-v1 drafts.
    start_url: str | None = None
    environment: str | None = None
    account_role: str | None = None
    test_inputs: tuple[tuple[str, str], ...] = ()

    @model_validator(mode="after")
    def validate_start_url(self) -> "ContractScope":
        if self.start_url is None:
            return self
        parsed = urlsplit(self.start_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("start_url must be an absolute HTTP(S) URL")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("start_url must not contain embedded credentials")
        if parsed.fragment:
            raise ValueError("start_url must not contain a fragment")
        expected_origin = f"{parsed.scheme}://{parsed.netloc}"
        if self.target_origin and self.target_origin.rstrip("/") != expected_origin:
            raise ValueError("start_url origin must match target_origin")
        return self


class VerifierCheck(ImmutableModel):
    verifier_id: str = Field(min_length=1, max_length=120)
    verifier_version: str = Field(min_length=1, max_length=64)
    parameters_json: str = "{}"
    expected_json: str | None = None

    @model_validator(mode="after")
    def validate_json_parameters(self) -> "VerifierCheck":
        try:
            parsed = json.loads(self.parameters_json)
            if not isinstance(parsed, dict):
                raise ValueError("verifier parameters must be a JSON object")
            if self.expected_json is not None:
                json.loads(self.expected_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("verifier parameters and expected value must be valid JSON") from exc
        return self
    target_role: str | None = None
    target_accessible_name: str | None = None
    target_container: str | None = None


class ContractRequirement(ImmutableModel):
    requirement_id: str = Field(min_length=1, max_length=120)
    source_spans: tuple[SourceSpan, ...] = ()
    source_text: str = Field(min_length=1, max_length=5000)
    kind: RequirementKind
    origin: RequirementOrigin
    check: VerifierCheck | None = None
    timing_trigger: str | None = None
    trigger_step_sequence: int | None = Field(default=None, ge=0)
    observation_window_ms: int | None = Field(default=None, ge=0)
    support: SupportState
    unsupported_reason: str | None = None
    display_text: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def support_matches_check(self) -> "ContractRequirement":
        if self.support == "supported" and self.check is None:
            raise ValueError("supported requirements must name a verifier check")
        if self.support == "unsupported" and not self.unsupported_reason:
            raise ValueError("unsupported requirements must explain why")
        return self


class VerificationContract(ImmutableModel):
    contract_id: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=1)
    schema_version: int = Field(ge=1)
    verbatim_goal: str = Field(min_length=1, max_length=5000)
    goal_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope: ContractScope
    requirements: tuple[ContractRequirement, ...] = ()
    compiler_model: str | None = None
    compiler_prompt_version: str | None = None
    verifier_registry_version: str = Field(min_length=1, max_length=64)
    confirmed_by: str | None = None
    confirmed_at: str | None = None
    contract_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_confirmation(self) -> "VerificationContract":
        if bool(self.confirmed_by) != bool(self.confirmed_at):
            raise ValueError("confirmation actor and timestamp must be supplied together")
        return self


class EvidenceRecord(ImmutableModel):
    evidence_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    attempt_id: str = Field(min_length=1, max_length=64)
    contract_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    step_sequence: int = Field(ge=0)
    browser_context_id: str = Field(min_length=1, max_length=128)
    origin: str
    captured_at: str
    capture_method: str = Field(min_length=1, max_length=120)
    complete: bool
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class RequirementEvidenceLink(ImmutableModel):
    requirement_id: str = Field(min_length=1, max_length=120)
    evidence_id: str = Field(min_length=1, max_length=64)
    verifier_id: str = Field(min_length=1, max_length=120)
    verifier_version: str = Field(min_length=1, max_length=64)
    verdict: Literal["supported", "contradicted", "undetermined"]
    reason_code: str | None = None
    assessed_at: str


def contract_payload(contract: VerificationContract) -> dict[str, Any]:
    """Return the canonical content covered by the contract hash.

    Confirmation provenance and the hash itself are excluded: confirmation attests
    to this exact content and must not change the content digest.
    """
    payload = contract.model_dump(mode="json", exclude={"confirmed_by", "confirmed_at", "contract_sha256"})
    return payload


def calculate_contract_sha256(contract: VerificationContract) -> str:
    canonical = json.dumps(
        contract_payload(contract),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def verify_contract_hash(contract: VerificationContract) -> bool:
    return contract.contract_sha256 == calculate_contract_sha256(contract)
