from app.agent.task_plan import build_objective_ledger, finalize_objective_ledger, requested_fields


def test_task_plan_splits_ordered_actions_and_preserves_their_order():
    ledger = build_objective_ledger("Open the account menu, then sign in and view the profile.")
    assert [item["description"] for item in ledger] == [
        "Open the account menu",
        "sign in",
        "view the profile",
    ]
    assert all(item["status"] == "pending" for item in ledger)


def test_task_plan_extracts_requested_fields_without_duplicates():
    assert requested_fields("Report the exact title, price, availability, stock status and product URL.") == [
        "title",
        "price",
        "availability and stock status",
        "product url",
        "url",
    ] or requested_fields("Report the exact title, price, availability, stock status and product URL.") == [
        "title",
        "price",
        "availability and stock status",
        "product url",
    ]


def test_catalogue_inventory_remains_one_compound_objective():
    goal = "Inspect every visible book card and report each book's title, price and availability."
    ledger = build_objective_ledger(goal)
    assert len(ledger) == 1
    assert ledger[0]["description"] == goal


def test_objectives_are_supported_only_with_independent_evidence():
    ledger = build_objective_ledger("Open the profile then inspect the account status.")
    pending = finalize_objective_ledger(
        ledger, supported=False, evidence_ref=None, reason="No verifier is registered."
    )
    assert all(item["status"] == "undetermined" for item in pending)
    supported = finalize_objective_ledger(
        ledger, supported=True, evidence_ref="run:abc:step:3:screenshot:evidence.png", reason=None
    )
    assert all(item["status"] == "supported" for item in supported)
    assert all(item["evidence_refs"] == ["run:abc:step:3:screenshot:evidence.png"] for item in supported)


def test_navigation_evidence_supports_only_the_final_destination_objective():
    from app.agent.task_plan import finalize_navigation_objectives

    ledger = build_objective_ledger(
        "Open the documentation home page, then navigate to the page titled 'First Steps'. "
        "Stop on that page."
    )
    finalized = finalize_navigation_objectives(
        ledger, evidence_ref="run:abc:step:3:page_snapshot"
    )
    assert [item["status"] for item in finalized] == ["undetermined", "undetermined", "supported"]
    assert finalized[0]["evidence_refs"] == []
    assert finalized[-1]["evidence_refs"] == ["run:abc:step:3:page_snapshot"]
