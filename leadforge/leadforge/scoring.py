"""Lead scoring (0-100).

Each component degrades gracefully when its data source hasn't run yet —
e.g. before Companies House enrichment exists, `years_trading` just
contributes 0 rather than erroring. Scores will rise as more enrichment
(Companies House, website scraping) is added on top of a Places-only scrape.
"""
from __future__ import annotations

from typing import Any

from .config import ScoringWeights
from .db import Lead

GOOD_RATING = 4.3
OK_RATING = 3.8

REVIEW_SWEET_SPOT_MIN = 3
REVIEW_SWEET_SPOT_MAX = 150
REVIEW_SWEET_SPOT_STRETCH_MAX = 300

YEARS_TRADING_FULL = 3.0
YEARS_TRADING_HALF = 1.0


def _score_no_or_bad_website(lead: Lead, weight: int) -> tuple[int, str]:
    has_reviews = lead.review_count >= 3
    if not has_reviews:
        return 0, "no_established_reviews"
    if not lead.website:
        return weight, "no_website_but_has_reviews"
    if lead.website_quality == "bad":
        return weight, "bad_website_but_has_reviews"
    if lead.website_quality == "good":
        return 0, "has_good_website"
    return weight // 2, "website_present_quality_unscraped"


def _score_employee_sweet_spot(lead: Lead, weight: int) -> tuple[int, str]:
    n = lead.review_count
    if REVIEW_SWEET_SPOT_MIN <= n <= REVIEW_SWEET_SPOT_MAX:
        return weight, "review_volume_suggests_small_team"
    if 0 < n < REVIEW_SWEET_SPOT_MIN or REVIEW_SWEET_SPOT_MAX < n <= REVIEW_SWEET_SPOT_STRETCH_MAX:
        return weight // 2, "review_volume_borderline"
    return 0, "review_volume_outside_sweet_spot_or_unknown"


def _score_checkatrade_mybuilder(lead: Lead, weight: int) -> tuple[int, str]:
    if lead.checkatrade_mentioned or lead.mybuilder_mentioned:
        return weight, "active_on_checkatrade_or_mybuilder"
    return 0, "no_mention_found_or_not_yet_checked"


def _score_phone(lead: Lead, weight: int) -> tuple[int, str]:
    if lead.phone:
        return weight, "phone_present"
    return 0, "no_phone_found"


def _score_years_trading(lead: Lead, weight: int) -> tuple[int, str]:
    age = lead.company_age_years
    if age is None:
        return 0, "company_age_unknown"
    if age >= YEARS_TRADING_FULL:
        return weight, f"trading_{age:.1f}_years"
    if age >= YEARS_TRADING_HALF:
        return weight // 2, f"trading_{age:.1f}_years"
    return 0, f"trading_{age:.1f}_years_too_new"


def _score_review_volume(lead: Lead, weight: int) -> tuple[int, str]:
    n = min(lead.review_count, 50)
    points = round((n / 50) * weight)
    return points, f"{lead.review_count}_reviews"


def _score_rating(lead: Lead, weight: int) -> tuple[int, str]:
    if lead.rating is None:
        return 0, "no_rating"
    if lead.rating >= GOOD_RATING:
        return weight, f"rating_{lead.rating}"
    if lead.rating >= OK_RATING:
        return weight // 2, f"rating_{lead.rating}"
    return 0, f"rating_{lead.rating}_low"


def score_lead(lead: Lead, weights: ScoringWeights) -> tuple[int, dict[str, Any]]:
    breakdown: dict[str, Any] = {}
    total = 0

    for key, fn, weight in (
        ("no_or_bad_website_with_reviews", _score_no_or_bad_website, weights.no_or_bad_website_with_reviews),
        ("employee_sweet_spot", _score_employee_sweet_spot, weights.employee_sweet_spot),
        ("checkatrade_or_mybuilder_mentioned", _score_checkatrade_mybuilder, weights.checkatrade_or_mybuilder_mentioned),
        ("phone_number_present", _score_phone, weights.phone_number_present),
        ("years_trading", _score_years_trading, weights.years_trading),
        ("review_volume", _score_review_volume, weights.review_volume),
        ("rating_quality", _score_rating, weights.rating_quality),
    ):
        points, reason = fn(lead, weight)
        breakdown[key] = {"points": points, "max": weight, "reason": reason}
        total += points

    return min(total, 100), breakdown
