"""LLM-as-judge: is the agent's claim actually supported by what the final page shows?

This catches a different mistake from the page_contains check: the agent saying something
that sounds right but the page does not back up.
"""
import json

from app.llm.base import LLMClient

JUDGE_PROMPT = """You are a strict QA reviewer. An automated agent tested a website and made a claim.
Decide whether the claim is SUPPORTED by the text visible on the final page.
Judge only what the page text shows. If the text does not prove the claim, answer false.

Goal given to the agent: {goal}
Agent claim: {claim}

Visible text of the final page:
<page_text>
{page_text}
</page_text>

Reply with ONE JSON object only: {{"supported": true or false, "reason": "<one short sentence>"}}"""


def claim_of(outcome: dict) -> str | None:
    """What did the agent claim? Only passed runs and bug reports make a claim worth checking."""
    if outcome["status"] == "passed":
        return outcome["summary"]
    bug = outcome.get("bug")
    if bug:
        return f"Bug: {bug['title']}. Expected: {bug['expected']}. Actual: {bug['actual']}."
    return None


def parse_verdict(raw: str) -> dict:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        data = json.loads(text)
        return {"supported": bool(data["supported"]), "reason": str(data.get("reason", ""))[:200]}
    except (ValueError, KeyError, TypeError):
        return {"supported": None, "reason": "judge reply was not valid JSON"}


async def judge_case(llm: LLMClient, goal: str, outcome: dict, page_text: str) -> dict | None:
    claim = claim_of(outcome)
    if claim is None:
        return None
    prompt = JUDGE_PROMPT.format(goal=goal, claim=claim, page_text=page_text[:2500])
    return parse_verdict(await llm.complete(prompt, None))
