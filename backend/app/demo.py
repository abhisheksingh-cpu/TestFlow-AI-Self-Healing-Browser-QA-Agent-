"""Built-in scenarios for the public demo. A visitor picks one; they never type a URL or a goal."""

from dataclasses import dataclass

from app.models.api import CreateRunRequest

CHECKOUT_GOAL = (
    "Sign up with email test@example.com and password {{password}}, add a product to the cart "
    "and check out with the address 12 Main Street"
)


class DemoError(Exception):
    """The request is not allowed in demo mode."""


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    description: str
    query: str  # added to the practice shop's address
    goal: str
    max_steps: int


SCENARIOS = [
    Scenario(
        "checkout",
        "Sign up and check out",
        "The agent signs up, adds a product to the cart and places an order.",
        "",
        CHECKOUT_GOAL,
        15,
    ),
    Scenario(
        "healing",
        "Self-healing locators",
        "The shop regenerates its element ids while the agent is thinking. Watch steps get healed.",
        "?v=3",
        CHECKOUT_GOAL,
        18,
    ),
    Scenario(
        "broken",
        "Find a bug",
        "The shop's checkout is broken. The agent should report a bug instead of claiming success.",
        "?bug=1",
        CHECKOUT_GOAL,
        15,
    ),
]
BY_ID = {s.id: s for s in SCENARIOS}


def resolve(body: CreateRunRequest, base_url: str) -> CreateRunRequest:
    """Turn a scenario choice into a full run request. Anything else is refused in demo mode."""
    if body.scenario is None:
        raise DemoError("This is a demo: pick one of the built-in scenarios")
    scenario = BY_ID.get(body.scenario)
    if scenario is None:
        raise DemoError(f"Unknown scenario '{body.scenario}'")
    return CreateRunRequest(
        url=base_url.rstrip("/") + "/" + scenario.query,
        goal=scenario.goal,
        credentials={"password": "Secret123"},  # a dummy password for the practice shop
        max_steps=scenario.max_steps,
    )
