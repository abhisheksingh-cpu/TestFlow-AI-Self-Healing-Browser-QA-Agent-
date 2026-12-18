
"""A readable report of a finished run, in Markdown."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.api import RunDetail


def _cell(text: object) -> str:
    return " ".join(str(text or "").replace("|", "\\|").split())


def _headline(run: RunDetail) -> str:
    if run.status == "passed":
        return "PASSED"
    if run.status == "failed":
        return "BUG FOUND" if run.bug else "NOT COMPLETED"
    return {"error": "RUN ERROR", "cancelled": "CANCELLED", "inconclusive": "INCONCLUSIVE"}.get(run.status, "UNKNOWN STATUS")


def _verdict(run: RunDetail) -> str:
    pagination = getattr(run, "pagination", None)
    if pagination:
        verdict = pagination.get("verdict", "INCONCLUSIVE")
        if verdict == "PASS":
            return "The deterministic pagination verifier established completeness against the declared scope and expected total."
        if verdict == "FAIL":
            return "The deterministic pagination verifier found contradictory evidence. The inventory was not accepted as complete."
        if verdict == "REJECTED_SCOPE":
            return "The declared pagination scope or a navigation target was rejected before it could be trusted."
        return "The pagination harness could not establish completeness. This run is inconclusive, not a pass."
    if run.status == "passed":
        return "The harness independently supported every required criterion."
    if run.status == "failed" and run.bug:
        return "The agent believes the site has a bug. See the evidence below."
    if run.status == "failed":
        return "The agent could not complete the goal. This does NOT prove the site is broken."
    if run.status == "inconclusive":
        reason = getattr(run, "reason_code", None)
        suffix = f" Reason: {reason.replace(chr(95), chr(32))}." if reason else ""
        return "Could not verify the requested outcome because the available evidence was incomplete or insufficient." + suffix
    if run.status == "error":
        return "The run hit a technical problem. This is not a verdict on the site."
    if run.status == "cancelled":
        return "The run was cancelled before it finished."
    if run.status in {"queued", "running", "needs_approval"}:
        return "The run has not finished yet."
    return "The API returned an unrecognized terminal status. It is not a pass."


def _describe(step) -> str:
    target = f"'{step.element_label}'" if step.element_label else ""
    if step.action == "type":
        return f"Type {step.value_display} into {target}"
    if step.action == "click":
        return f"Click {target}"
    if step.action == "press_key":
        return f"Press {step.value_display}"
    if step.action == "navigate":
        return f"Go to {step.value_display}"
    return step.action


def markdown_report(run: RunDetail) -> str:
    m = run.metrics or {}
    lines = [
        f"# TestFlow report: {_headline(run)}",
        "",
        f"**Goal:** {_cell(run.goal)}  ",
        f"**Site:** {run.url}  ",
        f"**Run id:** `{run.id}`  ",
        f"**Verdict:** {_verdict(run)}",
        "",
    ]
    if run.summary:
        lines += [f"**Agent summary:** {_cell(run.summary)}", ""]

    proof = next(
        (s.evidence for s in run.steps if s.action == "done" and getattr(s, "evidence", None)),
        None,
    )
    if getattr(run, "reason_code", None):
        lines += [f"**Reason code:** \`{_cell(run.reason_code)}\`", ""]
    if getattr(run, "verdict_version", None) is not None:
        lines += [f"**Verdict version:** {run.verdict_version}", ""]
    if getattr(run, "requirement_results", None):
        lines += ["## Requirement verification", "", "| Requirement | Verdict | Reason | Evidence references | Explanation |", "|---|---|---|---|---|"]
        for item in run.requirement_results:
            refs = ", ".join(item.get("evidence_refs") or [])
            lines.append(
                f"| {_cell(item.get('requirement'))} | {_cell(item.get('verdict'))} | "
                f"{_cell(item.get('reason_code'))} | {_cell(refs)} | {_cell(item.get('explanation'))} |"
            )
        lines.append("")
    if proof:
        lines += [f"**Verified on the page:** {_cell(proof)}", ""]

    pagination = getattr(run, "pagination", None)
    if pagination:
        lines += [
            "## Pagination verification",
            "",
            f"- **Verifier verdict:** {pagination.get('verdict', 'INCONCLUSIVE')}",
            f"- **Pages visited:** {pagination.get('page_count', 0)}",
            f"- **Unique item observations:** {pagination.get('item_count', 0)}",
            f"- **Frozen scope SHA-256:** `{pagination.get('scope_hash', 'unavailable')}`",
        ]
        for reason in pagination.get("reasons", []):
            lines.append(f"- **Reason:** {_cell(reason)}")
        pages = pagination.get("pages", [])
        if pages:
            lines += [
                "",
                "| Page | URL | Items | Settled | Fingerprint |",
                "|---:|---|---:|---|---|",
            ]
            for page in pages:
                lines.append(
                    f"| {page.get('ordinal')} | {_cell(page.get('final_url', ''))} | "
                    f"{page.get('item_count', 0)} | {page.get('settled', False)} | "
                    f"`{_cell(page.get('fingerprint', ''))}` |"
                )
        lines += ["", "The full item-level evidence is stored in `pagination-inventory.json` in the evidence bundle.", ""]

    if run.bug:
        lines += [
            "## Bug",
            "",
            f"- **Title:** {_cell(run.bug.title)}",
            f"- **Expected:** {_cell(run.bug.expected)}",
            f"- **Actual:** {_cell(run.bug.actual)}",
        ]
        shots = [s.screenshot_url for s in run.steps if s.screenshot_url]
        if shots:
            lines.append(f"- **Screenshot at the moment it was found:** {shots[-1]}")
        lines.append("")

    issues = list(dict.fromkeys(i for s in run.steps for i in s.issues))
    if issues:
        lines += ["## Browser issues seen during the run", ""] + [f"- {_cell(i)}" for i in issues] + [""]

    repro = [s for s in run.steps if s.status == "ok" and s.action in ("click", "type", "press_key", "navigate")]
    if repro:
        lines += ["## Steps to reproduce", "", f"1. Open {run.url}"]
        lines += [f"{n}. {_cell(_describe(s))}" for n, s in enumerate(repro, start=2)]
        lines.append("")

    lines += ["## Step log", "", "| # | Action | Result | Notes |", "|---|---|---|---|"]
    for s in run.steps:
        notes = "healed" if s.healed else ""
        if s.error:
            notes = f"{notes + ': ' if notes else ''}{s.error}"
        lines.append(f"| {s.index} | {_cell(_describe(s))} | {s.status} | {_cell(notes)} |")

    if m:
        lines += [
            "",
            "## Run metrics",
            "",
            f"- Steps: {m.get('steps', 0)}, healed: {m.get('heals', 0)}",
            f"- Duration: {m.get('duration_seconds', 0)} s "
            f"(LLM wait: {m.get('llm_seconds', 0)} s, {m.get('llm_calls', 0)} calls)",
            f"- Tokens: {m.get('input_tokens', 0)} in / {m.get('output_tokens', 0)} out",
        ]
        if m.get("est_cost_usd") is not None:
            lines.append(f"- Estimated cost: ${m['est_cost_usd']}")

    return "\n".join(lines) + "\n"
