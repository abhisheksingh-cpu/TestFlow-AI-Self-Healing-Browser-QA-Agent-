"""A concise, human-readable report for a finished browser run."""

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
    return {"error": "RUN ERROR", "cancelled": "CANCELLED"}.get(run.status, run.status.upper())


def _verdict(run: RunDetail) -> str:
    if run.status == "passed":
        return "Flow completed the requested task."
    if run.status == "failed" and run.bug:
        return "Flow identified a site issue. Review the expected and actual behaviour below."
    if run.status == "failed":
        return "Flow could not complete the task. This does not by itself prove the site is broken."
    if run.status == "error":
        return "The run encountered a technical problem; this is not a verdict on the site."
    if run.status == "cancelled":
        return "The run was cancelled before completion."
    return "The run has not finished yet."


def _describe(step) -> str:
    target = f"'{step.element_label}'" if step.element_label else ""
    if step.action == "type":
        return f"Type {step.value_display} into {target}"
    if step.action == "click":
        return f"Click {target}"
    if step.action == "press_key":
        return f"Press {step.value_display}"
    if step.action == "navigate":
        return f"Open {step.value_display}"
    return step.action.replace("_", " ").capitalize()


def markdown_report(run: RunDetail) -> str:
    metrics = run.metrics or {}
    duration = metrics.get("duration_seconds", run.duration_seconds or 0)
    lines = [
        f"# Run report · {_headline(run)}",
        "",
        _verdict(run),
        "",
        f"**Goal**  {_cell(run.goal)}",
        f"**Website**  {run.url}",
        f"**Duration**  {duration} seconds",
    ]
    if run.summary:
        lines += ["", "## What Flow found", "", run.summary.strip()]
    proof = next((step.evidence for step in run.steps if step.action == "done" and step.evidence), None)
    if proof:
        lines += ["", "## Verification", "", f"> {proof}"]
    if run.bug:
        lines += ["", "## Issue identified", "", f"- **{_cell(run.bug.title)}**", f"- **Expected:** {_cell(run.bug.expected)}", f"- **Observed:** {_cell(run.bug.actual)}"]
    if run.steps:
        lines += ["", "## Activity", "", "| Step | Action | Outcome |", "|---:|---|---|"]
        for step in run.steps:
            outcome = "Failed" if step.status == "failed" else ("Self-healed" if step.healed else "Completed")
            action = _cell(_describe(step))
            if step.error:
                action += f" · {_cell(step.error)}"
            lines.append(f"| {step.index} | {action} | {outcome} |")
    issues = list(dict.fromkeys(issue for step in run.steps for issue in step.issues))
    if issues:
        lines += ["", "## Browser signals", ""] + [f"- {_cell(issue)}" for issue in issues]
    if metrics:
        lines += ["", "## Run metrics", "", f"- **Steps:** {metrics.get('steps', len(run.steps))}", f"- **Self-healed:** {metrics.get('heals', 0)}", f"- **AI calls:** {metrics.get('llm_calls', 0)}", f"- **AI wait:** {metrics.get('llm_seconds', 0)} seconds"]
        if metrics.get("est_cost_usd") is not None:
            lines.append(f"- **Estimated AI cost:** ${metrics['est_cost_usd']}")
    lines += ["", f"Run reference: `{run.id[:8]}`"]
    return "\n".join(lines) + "\n"
