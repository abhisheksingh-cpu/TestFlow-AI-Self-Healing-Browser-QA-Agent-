"""Production orchestration for explicitly scoped pagination inventories.

This path is deliberately LLM-free. User-owned scope is preflighted and frozen,
then a bounded Playwright traversal writes evidence for the pure verifier.
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable

from app.agent.pagination import FAIL, INCONCLUSIVE, PASS, verify_pagination_ledger
from app.agent.pagination_preflight import (
    PaginationPreflightInconclusive,
    PaginationScopeRejected,
    preflight_pagination_scope,
)
from app.agent.pagination_traversal import traverse_next_link_pages
from app.security import UrlNotAllowedError, validate_url


async def execute_pagination_scope(
    page: Any,
    scope: dict[str, Any],
    *,
    allow_private_urls: bool = False,
) -> dict[str, Any]:
    """Execute one frozen, bounded inventory crawl and return a structured report.

    URL policy is re-applied to every discovered next target before navigation.
    The outer timeout covers preflight, traversal, and the first-page bookend.
    """
    budget = int(scope["time_budget_seconds"])
    try:
        async with asyncio.timeout(budget):
            frozen = await preflight_pagination_scope(page, scope)
            provenance = frozen.to_dict()
            normalized = provenance["scope"]

            async def validate_target(url: str) -> None:
                await validate_url(url, allow_private=allow_private_urls)

            await validate_target(normalized["entry_url"])
            ledger, bookend = await traverse_next_link_pages(
                page,
                {
                    **normalized,
                    "settle_timeout_ms": min(5000, max(500, budget * 1000 // 3)),
                    "url_validator": validate_target,
                },
            )
            verification = verify_pagination_ledger(
                {
                    "entry_url": normalized["entry_url"],
                    "max_pages": normalized["max_pages"],
                    "max_items": normalized["max_items"],
                    "expected_total": normalized["expected_total"],
                    "require_bookend": True,
                },
                ledger,
                final_observation=bookend,
            )
            inventory = [
                {
                    "item_key": key,
                    "page_ordinal": record["ordinal"],
                    "page_url": record["final_url"],
                }
                for record in ledger
                for key in record.get("item_keys", [])
            ]
            return {
                "verdict": verification.verdict,
                "reasons": list(verification.reasons),
                "scope_hash": provenance["scope_hash"],
                "scope_source": provenance["scope_source"],
                "provenance": provenance["preflight"],
                "page_count": len(ledger),
                "item_count": len(inventory),
                "pages": [
                    {
                        "ordinal": record["ordinal"],
                        "requested_url": record["requested_url"],
                        "final_url": record["final_url"],
                        "item_count": len(record.get("item_keys", [])),
                        "fingerprint": record["fingerprint"],
                        "settled": record["settled"],
                        "terminal_witness": record.get("terminal_witness"),
                    }
                    for record in ledger
                ],
                "inventory": inventory,
            }
    except (PaginationScopeRejected, UrlNotAllowedError) as exc:
        return {"verdict": "REJECTED_SCOPE", "reasons": [str(exc)], "page_count": 0, "item_count": 0}
    except PaginationPreflightInconclusive as exc:
        return {"verdict": INCONCLUSIVE, "reasons": [str(exc)], "page_count": 0, "item_count": 0}
    except TimeoutError:
        return {
            "verdict": INCONCLUSIVE,
            "reasons": [f"Pagination exceeded its {budget}-second time budget."],
            "page_count": 0,
            "item_count": 0,
        }
    except Exception as exc:
        # Browser/navigation/security uncertainty must never be converted to PASS.
        return {
            "verdict": INCONCLUSIVE,
            "reasons": [f"Pagination execution could not establish completeness ({type(exc).__name__})."],
            "page_count": 0,
            "item_count": 0,
        }
