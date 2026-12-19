"""Deterministic, fail-closed compiler for reviewable browser QA contracts.

Only requirements with an exact registered verifier are marked supported. All other
goal text is preserved as unsupported for human review; it is never silently dropped.
This preflight intentionally has no LLM/provider dependency.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

from app.agent.contracts import (
    ContractRequirement,
    ContractScope,
    SourceSpan,
    VerificationContract,
    VerifierCheck,
    calculate_contract_sha256,
)
from app.agent.requirement_extractor import ExtractedRequirement, extract_requirements
from app.agent.verifiers import REGISTRY_VERSION, is_registered_verifier


COMPILER_PROMPT_VERSION = "deterministic-rules-v1"
MAX_GOAL_CHARS = 5000


class ContractCompilationError(ValueError):
    """The goal cannot be represented as a structurally safe draft."""


def _render_check(check: VerifierCheck | None, unsupported_reason: str | None) -> str:
    if check is None:
        return f"Not checked: {unsupported_reason or 'No supported deterministic verifier is available.'}"
    params = json.loads(check.parameters_json)
    expected = json.loads(check.expected_json) if check.expected_json is not None else None
    if check.verifier_id == "page.url":
        return f"Page URL matches {expected!r} ({params.get('match', 'exact')})."
    if check.verifier_id == "page.title":
        return f"Page title {params.get('match', 'contains')} {expected!r}."
    if check.verifier_id == "page.text":
        return f"Visible page text {params.get('match', 'contains')} {expected!r}."
    if check.verifier_id == "page.content":
        return f"Substantive visible page content is present (at least {params.get('min_chars', 80)} characters across {params.get('min_lines', 2)} lines)."
    if check.verifier_id == "action.executed":
        return f"TestFlow recorded a successful {params.get('action', 'action')} on the {params.get('target_label')!r} control."
    if check.verifier_id == "element.text":
        return f"Text for {params.get('role')} named {params.get('accessible_name')!r} {params.get('match', 'contains')} {expected!r}."
    if check.verifier_id == "element.state":
        return f"State {params.get('state_key')} for {params.get('role')} named {params.get('accessible_name')!r} equals {expected!r}."
    return "Not checked: verifier display is unavailable."


def _is_requirement_character(char: str) -> bool:
    """Ignore separator punctuation while preserving words, numbers and meaningful symbols."""
    return char.isalnum() or char in "$€£₹%+-@#"


def _unmapped_gaps(goal: str, mapped: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Return every meaningful unmapped gap around supported source spans."""
    gaps: list[tuple[int, int]] = []
    cursor = 0
    for start, end in mapped:
        if start < cursor or end <= start or end > len(goal):
            raise ContractCompilationError("deterministic requirement spans overlap or are invalid")
        segment = goal[cursor:start]
        occupied = [i for i, char in enumerate(segment) if _is_requirement_character(char)]
        if occupied:
            gaps.append((cursor + occupied[0], cursor + occupied[-1] + 1))
        cursor = end
    segment = goal[cursor:]
    occupied = [i for i, char in enumerate(segment) if _is_requirement_character(char)]
    if occupied:
        gaps.append((cursor + occupied[0], cursor + occupied[-1] + 1))
    return gaps


def _validate_coverage(goal: str, spans: list[tuple[int, int]]) -> None:
    """Require every meaningful goal character to be mapped or explicitly unsupported."""
    coverage = [False] * len(goal)
    for start, end in spans:
        if start < 0 or end <= start or end > len(goal):
            raise ContractCompilationError("source span is outside the goal")
        for index in range(start, end):
            if coverage[index]:
                raise ContractCompilationError("source spans overlap")
            coverage[index] = True
    if any(_is_requirement_character(char) and not coverage[i] for i, char in enumerate(goal)):
        raise ContractCompilationError("goal contains unmapped text")


async def compile_goal_draft(
    *,
    goal: str,
    scope: ContractScope,
) -> VerificationContract:
    """Compile an unconfirmed draft without calling Gemini or any external model."""
    if not isinstance(goal, str) or not goal.strip():
        raise ContractCompilationError("goal must not be empty")
    if len(goal) > MAX_GOAL_CHARS:
        raise ContractCompilationError(f"goal exceeds {MAX_GOAL_CHARS} characters")

    extracted = extract_requirements(goal)
    ignored_spans: list[tuple[int, int]] = []

    # A page-load clause is independently represented by the exact requested
    # entry URL. Title/heading assertions in the same goal then verify that the
    # destination rendered the expected content.
    if scope.start_url:
        for match in re.finditer(
            r"\b(?:verify\s+that\s+)?(?:the\s+)?[^,.;\n]{1,120}?\bpage\s+loads?\s+successfully\b",
            goal,
            re.IGNORECASE,
        ):
            if not any(match.start() < item.end and match.end() > item.start for item in extracted):
                extracted.append(ExtractedRequirement(
                    verifier_id="page.url",
                    verifier_version="1",
                    parameters={"match": "exact"},
                    expected=scope.start_url,
                    start=match.start(),
                    end=match.end(),
                ))

    # Numbered setup steps that open the exact declared start URL are
    # execution instructions, not separate outcome assertions. The URL is
    # already represented by the contract scope and must not become unsupported.
    if scope.start_url:
        escaped_start_url = re.escape(scope.start_url.rstrip("/"))
        for match in re.finditer(
            rf"\bsteps?\s*:\s*\d+\.\s*open\s+{escaped_start_url}/?(?=\s|$|[.!?])",
            goal,
            re.IGNORECASE,
        ):
            ignored_spans.append((match.start(), match.end()))

    # Section labels organize the user's goal but are not application
    # assertions. Exclude the verification heading from requirement coverage.
    for match in re.finditer(r"\bverification\s+requirements\s*:", goal, re.IGNORECASE):
        ignored_spans.append((match.start(), match.end()))

    # Ordered-list indices are formatting, not test requirements. Remove
    # their numeric markers from coverage so a following supported clause
    # does not leave a one-character unsupported fragment (for example "2.").
    for match in re.finditer(r"(?<!\w)\d+\.(?=\s)", goal):
        ignored_spans.append((match.start(), match.end()))

    # Reporting instructions describe the desired response, not an application
    # behavior. Keep them in the verbatim goal without treating them as a
    # product assertion that requires a browser verifier.
    for match in re.finditer(
        r"\breport\s+whether\s+(?:both|all)\s+(?:the\s+)?(?:(?:verification\s+)?requirements?|checks?)\s+pass\b[.!?]?",
        goal,
        re.IGNORECASE,
    ):
        ignored_spans.append((match.start(), match.end()))

    extracted.sort(key=lambda item: item.start)

    # If a goal explicitly specifies a destination path and a click action,
    # its introductory "clicking ... navigates ... to [page]" sentence is a
    # narrative restatement of those same two checks, not a third assertion.
    has_explicit_click = any(item.verifier_id == "action.executed" for item in extracted)
    has_explicit_path = any(
        item.verifier_id == "page.url" and item.parameters.get("match") == "path"
        for item in extracted
    )
    if has_explicit_click and has_explicit_path:
        for match in re.finditer(
            r"\bon\s+.{1,100}?\bnavigates?\s+(?:the\s+user\s+)?successfully\s+to\s+the\s+"
            r"(?:introductory\s+)?(?:documentation|docs?)\s+page\b",
            goal,
            re.IGNORECASE,
        ):
            if not any(match.start() < item.end and match.end() > item.start for item in extracted):
                ignored_spans.append((match.start(), match.end()))

    # A goal may restate the same click in its summary and numbered steps.
    # Keep one check per exact target and treat repeated spans as covered.
    unique_extracted: list[ExtractedRequirement] = []
    action_signatures: set[tuple[str, str]] = set()
    for item in extracted:
        if item.verifier_id == "action.executed":
            signature = (item.verifier_id, str(item.parameters.get("target_label", "")).casefold())
            if signature in action_signatures:
                ignored_spans.append((item.start, item.end))
                continue
            action_signatures.add(signature)
        unique_extracted.append(item)
    extracted = unique_extracted

    expected_destination = next(
        (item.expected for item in extracted if item.verifier_id == "page.url" and item.parameters.get("match") == "path"),
        None,
    )
    if expected_destination:
        for item in extracted:
            if item.verifier_id == "action.executed":
                item.parameters["result_path"] = expected_destination

    requirements: list[ContractRequirement] = []
    mapped: list[tuple[int, int]] = []

    for item in extracted:
        if item.start < 0 or item.end <= item.start or item.end > len(goal):
            raise ContractCompilationError("deterministic extractor returned an invalid source span")
        if mapped and item.start < mapped[-1][1]:
            raise ContractCompilationError("deterministic extractor returned overlapping requirements")
        mapped.append((item.start, item.end))

        check: VerifierCheck | None = None
        support = "supported"
        unsupported_reason = None
        if not is_registered_verifier(item.verifier_id, item.verifier_version):
            support = "unsupported"
            unsupported_reason = "The extracted verifier is not present in the active verifier registry."
        else:
            try:
                check = VerifierCheck(
                    verifier_id=item.verifier_id,
                    verifier_version=item.verifier_version,
                    parameters_json=json.dumps(item.parameters, sort_keys=True, separators=(",", ":")),
                    expected_json=json.dumps(item.expected, ensure_ascii=False),
                )
            except (TypeError, ValueError):
                support = "unsupported"
                unsupported_reason = "The extracted verifier parameters or expected value are invalid."
        if support == "unsupported":
            check = None

        requirements.append(ContractRequirement(
            requirement_id=f"req-{len(requirements) + 1}",
            source_spans=(SourceSpan(start=item.start, end=item.end),),
            source_text=goal[item.start:item.end],
            kind="action" if item.verifier_id == "action.executed" else "outcome",
            origin="explicit",
            check=check,
            support=support,
            unsupported_reason=unsupported_reason,
            display_text=_render_check(check, unsupported_reason),
        ))

    # Ignored formatting/setup spans may overlap an extracted requirement
    # (for example the "2." marker inside "2. Click ..."). Build the union of
    # all coverage intervals before gap detection so overlapping coverage is
    # counted once without weakening the extractor's overlap checks above.
    mapped.extend(ignored_spans)
    mapped.sort()
    merged_mapped: list[tuple[int, int]] = []
    for start, end in mapped:
        if merged_mapped and start <= merged_mapped[-1][1]:
            previous_start, previous_end = merged_mapped[-1]
            merged_mapped[-1] = (previous_start, max(previous_end, end))
        else:
            merged_mapped.append((start, end))
    mapped = merged_mapped
    unmapped = _unmapped_gaps(goal, mapped)
    for start, end in unmapped:
        reason = (
            "No deterministic verifier currently supports this clause. "
            "It is preserved for review and cannot be marked passed."
        )
        requirements.append(ContractRequirement(
            requirement_id=f"req-{len(requirements) + 1}",
            source_spans=(SourceSpan(start=start, end=end),),
            source_text=goal[start:end],
            kind="unmapped",
            origin="explicit",
            check=None,
            support="unsupported",
            unsupported_reason=reason,
            display_text=f"Not checked: {reason}",
        ))

    all_spans = mapped + unmapped
    _validate_coverage(goal, all_spans)
    if not requirements:
        raise ContractCompilationError("goal contains no verifiable or reviewable requirements")

    contract = VerificationContract(
        contract_id=str(uuid.uuid4()),
        version=1,
        schema_version=2 if scope.start_url else 1,
        verbatim_goal=goal,
        goal_sha256=hashlib.sha256(goal.encode("utf-8")).hexdigest(),
        scope=scope,
        requirements=tuple(requirements),
        compiler_model="deterministic-rules-v1",
        compiler_prompt_version=COMPILER_PROMPT_VERSION,
        verifier_registry_version=REGISTRY_VERSION,
        confirmed_by=None,
        confirmed_at=None,
    )
    return contract.model_copy(update={"contract_sha256": calculate_contract_sha256(contract)})
