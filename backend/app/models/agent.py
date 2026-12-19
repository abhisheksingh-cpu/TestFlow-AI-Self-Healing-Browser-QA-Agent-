"""Models that describe what the agent sees, decides and records."""

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

ActionName = Literal["click", "type", "hover", "scroll", "press_key", "navigate", "done", "report_bug"]


class PageElement(BaseModel):
    """One interactive element on the page, numbered so the LLM can refer to it."""

    ref: int
    role: Literal["button", "link", "input", "select"]
    text: str = ""
    input_type: str = ""
    placeholder: str = ""
    href: str = ""  # direct destination for visible links, when available
    locators: list[str] = Field(default_factory=list)  # best first, used for Tier 1 healing
    # Cross-framework semantics: these describe the control without assuming its CSS or site.
    semantic_role: str = ""
    tag_name: str = ""
    component_type: str = ""
    accessible_name: str = ""
    description: str = ""
    state: dict[str, bool | str | None] = Field(default_factory=dict)
    context: str = ""
    options: list[str] = Field(default_factory=list)
    bounding_box: dict[str, float] | None = None
    is_contenteditable: bool = False
    frame_selector: str = ""  # Legacy direct-child frame selector
    frame_path: list[str] = Field(default_factory=list)  # parent-to-child frame selectors
    frame_url: str = ""  # query-free frame URL for grounding


class Observation(BaseModel):
    """INPUT to the LLM: a compact view of the current page."""

    url: str
    title: str
    elements: list[PageElement]
    visible_text: str = ""  # bounded visible page content for information-retrieval tasks
    recent_issues: list[str] = Field(default_factory=list)  # console errors, failed requests
    structures: list[dict[str, Any]] = Field(default_factory=list)  # headings, tables, lists, landmarks and dialogs

    def element(self, ref: int) -> PageElement | None:
        return next((e for e in self.elements if e.ref == ref), None)


class AgentAction(BaseModel):
    """OUTPUT from the LLM: exactly one next step."""

    action: ActionName
    element_ref: int | None = None
    target_label: str | None = None  # exact visible label used to ground click/type targets
    value: str | None = None
    reasoning: str = Field(min_length=1, max_length=300)
    summary: str | None = None  # done
    evidence: str | None = None  # done: text on the page that proves the goal was achieved
    bug_title: str | None = None  # report_bug
    expected: str | None = None  # report_bug
    actual: str | None = None  # report_bug

    @model_validator(mode="after")
    def check_required_fields(self) -> "AgentAction":
        """Cross-field rules: each action type needs its own fields."""
        a = self.action
        if a in ("click", "type", "hover") and self.element_ref is None:
            raise ValueError(f"'{a}' needs element_ref")
        if a in ("type", "scroll", "press_key", "navigate") and not self.value:
            raise ValueError(f"'{a}' needs value")
        if a == "scroll" and self.value == "into_view" and self.element_ref is None:
            raise ValueError("'scroll into_view' needs element_ref")
        if a == "done" and not self.summary:
            raise ValueError("'done' needs summary")
        if a == "report_bug" and not (self.bug_title and self.expected and self.actual):
            raise ValueError("'report_bug' needs bug_title, expected and actual")
        return self


class SemanticPlanStep(BaseModel):
    """Stable intent for one task step; deliberately contains no browser element references."""

    objective_id: str = Field(min_length=1, max_length=80)
    intent: str = Field(min_length=1, max_length=400)
    target: str | None = Field(default=None, max_length=240)
    success_criteria: str = Field(min_length=1, max_length=400)


class AgentPlan(BaseModel):
    """Semantic task plan plus the single action grounded in the current observation."""

    task_plan: list[SemanticPlanStep] = Field(default_factory=list, max_length=16)
    actions: list[AgentAction] = Field(min_length=1)

    @model_validator(mode="after")
    def check_shape(self) -> "AgentPlan":
        """Batching is only safe when later actions still make sense after earlier ones ran."""
        if len(self.actions) > 1 and any(a.action in ("done", "report_bug") for a in self.actions):
            raise ValueError("'done' and 'report_bug' must be the only action in a reply")
        if any(a.action != "type" for a in self.actions[:-1]):
            raise ValueError(
                "only 'type' actions may come before the last action; put hover, scroll, click, press_key or navigate last"
            )
        return self


class StepRecord(BaseModel):
    """One executed (or failed) step, stored in the database and streamed to the UI."""

    index: int
    action: ActionName
    element_ref: int | None = None
    element_label: str = ""
    target_accessible_name: str = ""  # exact semantic label captured for action provenance
    locator_used: str | None = None
    value_display: str | None = None  # the template ("{{password}}"), never the secret
    reasoning: str = ""
    healed: bool = False
    status: Literal["ok", "failed", "inconclusive"]
    error: str | None = None
    url: str = ""
    source_url: str = ""  # URL observed immediately before the action was executed
    screenshot_url: str = ""
    element_role: str = ""  # needed to generate the right Playwright call
    issues: list[str] = Field(default_factory=list)  # console errors / failed requests seen
    llm_ms: int = 0  # time spent waiting for the LLM before this step
    evidence: str | None = None  # done step only: page text that proves the goal, verified by code
    command: str = ""
    target_details: dict[str, Any] = Field(default_factory=dict)
    execution_ms: int = 0
    locator_cache_hit: bool = False
    action_verified: bool | None = None
    verification_summary: str | None = None


class BugInfo(BaseModel):
    title: str
    expected: str
    actual: str


class RequirementAssessment(BaseModel):
    """Independent harness assessment of one immutable run requirement."""

    requirement_id: str
    requirement: str
    verdict: Literal["supported", "contradicted", "undetermined"]
    evidence_refs: list[str] = Field(default_factory=list)
    reason_code: str | None = None
    explanation: str = ""


class Outcome(BaseModel):
    """Final result of a run."""

    status: Literal["passed", "failed", "inconclusive", "error", "cancelled"]
    summary: str
    bug: BugInfo | None = None
    steps: int = 0
    heals: int = 0
    duration_seconds: float = 0.0
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_seconds: float = 0.0
    est_cost_usd: float | None = None
    pagination: dict[str, Any] | None = None
    reason_code: str | None = None
    requirement_results: list[RequirementAssessment] = Field(default_factory=list)
    verdict_version: int | None = None
