import asyncio

from app.agent.evidence import safe_page_text, verified_evidence

START = "Demo Shop Cart (0) Create your account Email Password Sign up"
END = "Demo Shop Cart (0)\nOrder confirmed\nThank you for your purchase."


def test_evidence_that_appears_only_after_the_agent_acted_is_accepted():
    assert verified_evidence("Order confirmed", END, START) == "Order confirmed"


def test_the_page_own_spelling_is_returned_so_the_assertion_matches_exactly():
    assert verified_evidence("order  CONFIRMED", END, START) == "Order confirmed"


def test_evidence_that_was_already_on_the_start_page_proves_nothing():
    assert verified_evidence("Demo Shop", END, START) is None


def test_made_up_evidence_is_rejected():
    assert verified_evidence("Payment received", END, START) is None


def test_missing_too_short_or_too_long_evidence_is_rejected():
    assert verified_evidence(None, END, START) is None
    assert verified_evidence("", END, START) is None
    assert verified_evidence("Or", END, START) is None
    assert verified_evidence("x" * 121, END + "x" * 121, START) is None


class BrokenBrowser:
    async def page_text(self) -> str:
        raise RuntimeError("page crashed")


def test_an_unreadable_page_never_breaks_a_run():
    assert asyncio.run(safe_page_text(BrokenBrowser())) == ""
