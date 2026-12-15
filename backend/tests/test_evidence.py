import asyncio

from app.agent.evidence import (
    catalogue_inventory_evidence, is_catalogue_inventory_goal, normalize_star_rating_class,
    product_report_evidence, safe_page_star_rating, is_read_only_goal, safe_page_text,
    safe_page_title, verified_evidence, verify_catalogue_inventory_report,
    verify_product_report, verify_read_only_report,
)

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


def test_evidence_visible_only_in_final_document_title_is_accepted():
    assert verified_evidence(
        "Machine learning", "Search results", "Wikipedia search", page_title="Machine learning - Wikipedia"
    ) == "Machine learning"


def test_title_evidence_already_present_at_start_is_rejected():
    assert verified_evidence(
        "Wikipedia", "Machine learning article", "", page_title="Machine learning - Wikipedia", start_title="Wikipedia"
    ) is None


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
    assert asyncio.run(safe_page_title(BrokenBrowser())) == ""



def test_product_report_requires_all_four_fields_and_page_grounding():
    page = "It's Only the Himalayas £45.17 In stock (22 available)"
    url = "https://books.toscrape.com/catalogue/its-only-the-himalayas_981/index.html"
    summary = """Title: It's Only the Himalayas
Price: £45.17
Availability and stock status: In stock (22 available)
Product URL: https://books.toscrape.com/catalogue/its-only-the-himalayas_981/index.html"""
    assert verify_product_report(summary, page, url) is None


def test_product_report_rejects_missing_field():
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock"""
    error = verify_product_report(summary, "Example Book £10.00 In stock", "https://shop.test/catalogue/example_1/index.html")
    assert error and "url" in error.lower()


def test_product_report_rejects_values_not_visible_on_page():
    summary = """Title: Invented Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html"""
    error = verify_product_report(summary, "Different Book £9.00 Out of stock", "https://shop.test/catalogue/example_1/index.html")
    assert error and "title" in error.lower()


def test_product_report_rejects_category_page_as_product_detail():
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/category/books/travel_2/index.html"""
    error = verify_product_report(summary, "Example Book £10.00 In stock", "https://shop.test/catalogue/category/books/travel_2/index.html")
    assert error and "product detail page" in error.lower()


def test_product_report_title_can_serve_as_completion_evidence():
    summary = """Title: It's Only the Himalayas
Price: £45.17
Availability and stock status: In stock (22 available)
Product URL: https://books.toscrape.com/catalogue/its-only-the-himalayas_981/index.html"""
    page = "It's Only the Himalayas £45.17 In stock (22 available)"
    assert product_report_evidence(summary, page) == "It's Only the Himalayas"


def test_product_report_evidence_rejects_title_not_on_final_page():
    assert product_report_evidence("Title: Invented Book", "Different Book") is None


def test_extended_product_report_requires_requested_rating_description_and_comparison():
    page = "Immunity: How Elie Metchnikoff Changed the Course of Modern Medicine £57.36 In stock (16 available) A clear account of the history of immunology."
    url = "https://books.toscrape.com/catalogue/immunity_900/index.html"
    summary = """Title: Immunity: How Elie Metchnikoff Changed the Course of Modern Medicine
Price: £57.36
Availability and stock status: In stock (16 available)
Product URL: https://books.toscrape.com/catalogue/immunity_900/index.html
Star rating: Three stars
Product description: A clear account of the history of immunology.
Comparison: £57.36 is the highest price among the books on the first results page."""
    listing = "Book A £12.00 Immunity: How Elie Metchnikoff Changed the Course of Modern Medicine £57.36 Book C £20.00"
    assert verify_product_report(
        summary, page, url,
        goal="Find the highest price and report title, price, availability, URL, star rating and product description.",
        listing_texts=[listing],
        page_star_rating="Three stars",
    ) is None


def test_extended_product_report_rejects_missing_requested_rating():
    page = "Example Book £10.00 In stock"
    url = "https://shop.test/catalogue/example_1/index.html"
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html
Product description: Example description."""
    error = verify_product_report(summary, page, url, goal="Report the star rating and product description.")
    assert error and "star rating" in error.lower()


def test_highest_price_report_requires_listing_evidence_and_correct_maximum():
    page = "Example Book £10.00 In stock"
    url = "https://shop.test/catalogue/example_1/index.html"
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html
Comparison: £10.00 is the highest price."""
    error = verify_product_report(
        summary, page, url, goal="Find the highest priced book.",
        listing_texts=["Example Book £10.00 Other Book £25.00"],
    )
    assert error and "not the highest" in error.lower()


def test_highest_price_report_rejects_missing_comparison_statement():
    page = "Example Book £10.00 In stock"
    url = "https://shop.test/catalogue/example_1/index.html"
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html"""
    error = verify_product_report(
        summary, page, url, goal="Find the highest priced book.",
        listing_texts=["Example Book £10.00 Other Book £8.00"],
    )
    assert error and "comparison" in error.lower()



def test_css_star_rating_class_is_normalized():
    assert normalize_star_rating_class("star-rating Three") == "Three stars"
    assert normalize_star_rating_class("star-rating Five") == "Five stars"
    assert normalize_star_rating_class("star-rating Unknown") is None
    assert normalize_star_rating_class(None) is None


def test_product_report_accepts_rating_verified_from_dom_not_visible_text():
    page = "Example Book £10.00 In stock Example description."
    url = "https://shop.test/catalogue/example_1/index.html"
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html
Star rating: Three stars
Product description: Example description."""
    assert verify_product_report(
        summary, page, url, goal="Report the star rating and product description.",
        page_star_rating="Three stars",
    ) is None


def test_product_report_rejects_rating_that_disagrees_with_dom_class():
    page = "Example Book £10.00 In stock Example description."
    url = "https://shop.test/catalogue/example_1/index.html"
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html
Star rating: Five stars
Product description: Example description."""
    error = verify_product_report(
        summary, page, url, goal="Report the star rating and product description.",
        page_star_rating="Three stars",
    )
    assert error and "does not match" in error.lower()


def test_product_report_requires_unavailable_when_dom_rating_cannot_be_read():
    page = "Example Book £10.00 In stock Example description."
    url = "https://shop.test/catalogue/example_1/index.html"
    summary = """Title: Example Book
Price: £10.00
Availability and stock status: In stock
Product URL: https://shop.test/catalogue/example_1/index.html
Star rating: Three stars
Product description: Example description."""
    error = verify_product_report(
        summary, page, url, goal="Report the star rating and product description.",
        page_star_rating=None,
    )
    assert error and "could not be verified" in error.lower()


class RatingBrowser:
    async def page_rating_class(self):
        return "star-rating Four"


def test_safe_page_star_rating_reads_and_normalizes_dom_class():
    assert asyncio.run(safe_page_star_rating(RatingBrowser())) == "Four stars"


def test_read_only_evidence_can_reference_content_already_visible_at_start():
    assert verified_evidence(
        "Swag Labs", "Swag Labs Username Password Login", "Swag Labs Username Password Login",
        allow_existing=True,
    ) == "Swag Labs"


def test_state_changing_evidence_still_requires_a_new_page_signal():
    assert verified_evidence(
        "Swag Labs", "Swag Labs Username Password Login", "Swag Labs Username Password Login"
    ) is None


def test_read_only_goal_classifier_distinguishes_observation_from_mutation():
    assert is_read_only_goal("Inspect every visible input and button and report each label and type. Do not enter credentials or submit the form.")
    assert is_read_only_goal("Compare the prices and identify the most expensive product.")
    assert not is_read_only_goal("Open the category and select the first product.")
    assert not is_read_only_goal("Enter credentials and submit the login form.")


def test_control_inventory_verifier_requires_every_visible_requested_control():
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="https://example.test/login", title="Login",
        elements=[
            PageElement(ref=1, role="input", text="Username", input_type="text", accessible_name="Username"),
            PageElement(ref=2, role="input", text="Password", input_type="password", accessible_name="Password"),
            PageElement(ref=3, role="button", text="Login", input_type="submit", accessible_name="Login"),
        ],
    )
    complete = "Username — input (text); Password — input (password); Login — button (submit)."
    assert verify_read_only_report(complete, observation, "Inspect every input and button.") is None
    error = verify_read_only_report("Username — input (text); Login — button (submit).", observation, "Inspect every input and button.")
    assert error and "Password" in error


def test_control_inventory_verifier_rejects_missing_input_type():
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="https://example.test", title="Search",
        elements=[PageElement(ref=1, role="input", text="Search", input_type="search")],
    )
    error = verify_read_only_report("Search field is visible.", observation, "Inspect every input.")
    assert error and "type" in error


def test_control_label_cannot_substitute_for_its_reported_type():
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="https://example.test/login", title="Login",
        elements=[PageElement(ref=1, role="input", text="Password", input_type="password")],
    )
    error = verify_read_only_report("Password — input (text).", observation, "Inspect every input.")
    assert error and "type password missing" in error


def test_read_only_classifier_ignores_negative_constraints_and_type_noun():
    assert is_read_only_goal(
        "Inspect every visible input and button, report each label and type. "
        "Do not enter credentials or submit the form."
    )

def test_read_only_classifier_preserves_objectives_before_inline_prohibition():
    goal = (
        "nspect the login form. Identify every visible input and button, "
        "report each element's label and type, and do not enter credentials "
        "or submit the form."
    )
    assert is_read_only_goal(goal)
    assert is_read_only_goal("Inspect the login form and report its visible controls.")
    assert not is_read_only_goal("Log in to the account and inspect the dashboard.")


def test_read_only_classifier_does_not_hide_affirmative_mutations():
    assert not is_read_only_goal(
        "Inspect the form and click Login. Do not submit the form."
    )


def test_read_only_classifier_handles_without_constraints():
    assert is_read_only_goal("Identify the visible fields without entering any values.")


def test_control_type_must_be_in_the_same_report_entry_as_its_label():
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="https://example.test", title="Login",
        elements=[
            PageElement(ref=1, role="input", text="Password", input_type="password"),
            PageElement(ref=2, role="input", text="Username", input_type="text"),
        ],
    )
    error = verify_read_only_report(
        "Password — input (text); Username — input (password).",
        observation, "Inspect every input and report its type."
    )
    assert error is not None
    assert "Password" in error and "Username" in error


def test_control_inventory_includes_custom_semantic_checkbox_and_select_controls():
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="https://example.test", title="Preferences",
        elements=[
            PageElement(ref=1, role="button", text="Remember me", component_type="checkbox", semantic_role="checkbox", accessible_name="Remember me"),
            PageElement(ref=2, role="select", text="Country", component_type="select", accessible_name="Country"),
        ],
    )
    report = "Remember me — input (checkbox); Country — input (select)."
    assert verify_read_only_report(report, observation, "Inspect every visible input.") is None


def test_search_label_does_not_count_as_search_input_type():
    from app.models.agent import Observation, PageElement
    observation = Observation(
        url="https://example.test", title="Search",
        elements=[PageElement(ref=1, role="input", text="Search", input_type="search")],
    )
    error = verify_read_only_report("Search field is visible.", observation, "Inspect every input.")
    assert error and "type search missing" in error



def _catalogue_observation():
    from app.models.agent import Observation
    cards = [
        {"kind": "card", "label": "A Light in the Attic", "text": "A Light in the Attic £51.77 In stock (22 available)", "links": [{"text": "A Light in the Attic", "href": "https://shop.test/book-1"}]},
        {"kind": "card", "label": "Tipping the Velvet", "text": "Tipping the Velvet £53.74 In stock (20 available)", "links": [{"text": "Tipping the Velvet", "href": "https://shop.test/book-2"}]},
    ]
    return Observation(url="https://shop.test/catalogue/", title="Books", elements=[], visible_text="A Light in the Attic £51.77 In stock Tipping the Velvet £53.74 In stock", structures=cards)


def test_catalogue_inventory_goal_is_detected_without_misclassifying_single_product():
    assert is_catalogue_inventory_goal("Inspect every visible book card. Report each exact title, displayed price, and availability status.")
    assert not is_catalogue_inventory_goal("Open the first book and report its title, price, and availability.")


def test_catalogue_inventory_requires_every_card_and_exact_fields():
    observation = _catalogue_observation()
    complete = "1. A Light in the Attic — £51.77 — In stock (22 available)\n2. Tipping the Velvet — £53.74 — In stock (20 available)"
    assert verify_catalogue_inventory_report(complete, observation) is None
    assert catalogue_inventory_evidence(observation) == "A Light in the Attic"


def test_catalogue_inventory_rejects_missing_card():
    error = verify_catalogue_inventory_report("1. A Light in the Attic — £51.77 — In stock (22 available)", _catalogue_observation())
    assert error and "2 visible cards" in error and "1 complete" in error


def test_catalogue_inventory_rejects_incorrect_price_and_availability():
    observation = _catalogue_observation()
    wrong_price = "1. A Light in the Attic — £15.77 — In stock (22 available)\n2. Tipping the Velvet — £53.74 — In stock (20 available)"
    error = verify_catalogue_inventory_report(wrong_price, observation)
    assert error and "price does not match" in error
    wrong_status = "1. A Light in the Attic — £51.77 — Out of stock\n2. Tipping the Velvet — £53.74 — In stock (20 available)"
    error = verify_catalogue_inventory_report(wrong_status, observation)
    assert error and "availability does not match" in error


def test_catalogue_inventory_prefers_full_title_metadata_over_truncated_visible_text():
    observation = _catalogue_observation()
    observation.structures[0]["label"] = "A Light in the ..."
    observation.structures[0]["links"] = [
        {"text": "A Light in the ...", "title": "A Light in the Attic", "href": "https://shop.test/book-1"}
    ]
    report = (
        "1. A Light in the Attic — £51.77 — In stock (22 available)\\n"
        "2. Tipping the Velvet — £53.74 — In stock (20 available)"
    )
    assert verify_catalogue_inventory_report(report, observation) is None
    assert catalogue_inventory_evidence(observation) == "A Light in the Attic"


def test_catalogue_inventory_rejects_ellipsized_report_even_when_card_has_full_title():
    observation = _catalogue_observation()
    observation.structures[0]["title_candidates"] = ["A Light in the Attic"]
    report = (
        "1. A Light in the ... — £51.77 — In stock (22 available)\\n"
        "2. Tipping the Velvet — £53.74 — In stock (20 available)"
    )
    error = verify_catalogue_inventory_report(report, observation)
    assert error and "truncated" in error.lower()


def test_catalogue_inventory_does_not_accept_truncated_dom_title_without_full_metadata():
    observation = _catalogue_observation()
    observation.structures[0]["label"] = "A Light in the ..."
    observation.structures[0]["links"] = [
        {"text": "A Light in the ...", "href": "https://shop.test/book-1"}
    ]
    error = verify_catalogue_inventory_report(
        "1. A Light in the ... — £51.77 — In stock (22 available)\\n"
        "2. Tipping the Velvet — £53.74 — In stock (20 available)",
        observation,
    )
    assert error and "untruncated title" in error.lower()
