"""Google Places lookups: text search + place details.

Uses the classic Places API (Text Search / Place Details) endpoints — they're
plain GET requests with an API key, which keeps this simple for a one-person
tool. See the README for how to enable "Places API" in Google Cloud Console.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Optional

from .. import budget
from ..cache import CachedSession

TEXT_SEARCH_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
PLACE_DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

# Matches standard UK postcode formats, e.g. "IP1 2AB", "SW1A 1AA"
UK_POSTCODE_RE = re.compile(
    r"([Gg][Ii][Rr] 0[Aa]{2})|"
    r"((([A-Za-z][0-9]{1,2})|(([A-Za-z][A-Ha-hJ-Yj-y][0-9]{1,2})|(([A-Za-z][0-9][A-Za-z])|"
    r"([A-Za-z][A-Ha-hJ-Yj-y][0-9]?[A-Za-z]))))\s?[0-9][A-Za-z]{2})"
)

DETAILS_FIELDS = ",".join(
    [
        "place_id",
        "name",
        "formatted_address",
        "formatted_phone_number",
        "international_phone_number",
        "website",
        "url",
        "rating",
        "user_ratings_total",
        "business_status",
        "geometry",
    ]
)


class GooglePlacesError(RuntimeError):
    pass


@dataclass
class PlaceSummary:
    place_id: str
    name: str
    formatted_address: Optional[str]
    rating: Optional[float]
    user_ratings_total: int
    business_status: Optional[str]


@dataclass
class PlaceDetails:
    place_id: str
    name: str
    formatted_address: Optional[str]
    postcode: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    google_maps_url: Optional[str]
    rating: Optional[float]
    user_ratings_total: int
    lat: Optional[float]
    lng: Optional[float]
    business_status: Optional[str]


def _extract_postcode(address: Optional[str]) -> Optional[str]:
    if not address:
        return None
    match = UK_POSTCODE_RE.search(address)
    return match.group(0).upper() if match else None


def _check_status(payload: dict, context: str) -> None:
    status = payload.get("status")
    if status in ("OK", "ZERO_RESULTS"):
        return
    error_message = payload.get("error_message", "")
    raise GooglePlacesError(f"{context} failed: {status} {error_message}".strip())


def search_businesses(
    trade: str,
    area: str,
    session: CachedSession,
    api_key: str,
    max_results: int = 60,
) -> tuple[list[PlaceSummary], bool]:
    """Text-search Google Places for `<trade> in <area>, UK`.

    Follows pagination tokens (Google caps at 20 results/page, 3 pages max
    = 60 results). Each page after the first requires a short delay before
    the next_page_token becomes valid, per Google's docs.

    Returns (results, budget_stopped_early). If the monthly budget cap is
    hit partway through pagination, already-fetched results are returned
    with the flag set. If it's hit on the very first page (nothing fetched
    at all), BudgetExceededError propagates instead since there's nothing
    to return.
    """
    if not api_key:
        raise GooglePlacesError(
            "No Google Places API key configured. Add it to config/config.yaml "
            "under api_keys.google_places, or set GOOGLE_PLACES_API_KEY in .env."
        )

    query = f"{trade} in {area}, UK"
    results: list[PlaceSummary] = []
    params = {"query": query, "key": api_key, "region": "uk"}
    next_page_token: Optional[str] = None

    while True:
        if next_page_token:
            params = {"pagetoken": next_page_token, "key": api_key}
            # Google requires a short delay before a page token becomes valid.
            time.sleep(2)

        try:
            payload = session.get_json(
                TEXT_SEARCH_URL,
                params=params,
                cost=budget.TEXT_SEARCH_COST_USD,
                call_type="text_search",
            )
        except budget.BudgetExceededError:
            if results:
                return results, True
            raise

        _check_status(payload, f"Places text search for '{query}'")

        for item in payload.get("results", []):
            results.append(
                PlaceSummary(
                    place_id=item["place_id"],
                    name=item.get("name", ""),
                    formatted_address=item.get("formatted_address"),
                    rating=item.get("rating"),
                    user_ratings_total=item.get("user_ratings_total", 0),
                    business_status=item.get("business_status"),
                )
            )
            if len(results) >= max_results:
                return results, False

        next_page_token = payload.get("next_page_token")
        if not next_page_token:
            break

    return results, False


def get_place_details(
    place_id: str,
    session: CachedSession,
    api_key: str,
) -> PlaceDetails:
    if not api_key:
        raise GooglePlacesError("No Google Places API key configured.")

    params = {"place_id": place_id, "key": api_key, "fields": DETAILS_FIELDS}
    payload = session.get_json(
        PLACE_DETAILS_URL,
        params=params,
        cost=budget.PLACE_DETAILS_COST_USD,
        call_type="place_details",
    )
    _check_status(payload, f"Places details for {place_id}")

    result = payload.get("result", {})
    geometry = result.get("geometry", {}).get("location", {})
    address = result.get("formatted_address")

    return PlaceDetails(
        place_id=result.get("place_id", place_id),
        name=result.get("name", ""),
        formatted_address=address,
        postcode=_extract_postcode(address),
        phone=result.get("formatted_phone_number")
        or result.get("international_phone_number"),
        website=result.get("website"),
        google_maps_url=result.get("url"),
        rating=result.get("rating"),
        user_ratings_total=result.get("user_ratings_total", 0),
        lat=geometry.get("lat"),
        lng=geometry.get("lng"),
        business_status=result.get("business_status"),
    )


def find_leads(
    trade: str,
    area: str,
    session: CachedSession,
    api_key: str,
    max_results: int = 60,
) -> tuple[list[PlaceDetails], bool]:
    """Search + fetch details for every result. This is the main entry point
    other modules (db, scoring) should call.

    Returns (details, budget_stopped_early). If the budget cap is hit while
    fetching details for a later business, results gathered so far are
    still returned with the flag set.
    """
    summaries, search_stopped = search_businesses(
        trade, area, session, api_key, max_results=max_results
    )
    details = []
    details_stopped = False
    for summary in summaries:
        try:
            details.append(get_place_details(summary.place_id, session, api_key))
        except budget.BudgetExceededError:
            details_stopped = True
            break
    return details, search_stopped or details_stopped
