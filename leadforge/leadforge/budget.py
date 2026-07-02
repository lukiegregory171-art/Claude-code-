"""Google Places billing safeguard.

Tracks estimated spend per calendar month in SQLite and blocks further live
API calls once your configured monthly cap is hit. Companies House has no
billing at all, so it isn't tracked here.

Prices are Google's published pay-as-you-go rates as of writing (per
request, in USD, after your $200/month free credit is exhausted):
https://developers.google.com/maps/billing-and-pricing/pricing
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Optional

TEXT_SEARCH_COST_USD = 0.032
PLACE_DETAILS_COST_USD = 0.017

# Google returns at most 20 results/page and 3 pages (60 results) per query.
MAX_RESULTS_PER_QUERY = 60
RESULTS_PER_PAGE = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    call_type TEXT NOT NULL,
    cost_usd REAL NOT NULL,
    occurred_at TEXT NOT NULL,
    year_month TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_usage_month ON api_usage(source, year_month);
"""


class BudgetExceededError(RuntimeError):
    pass


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def current_year_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def month_spend(
    conn: sqlite3.Connection, source: str = "google_places", year_month: Optional[str] = None
) -> float:
    ensure_table(conn)
    ym = year_month or current_year_month()
    row = conn.execute(
        "SELECT COALESCE(SUM(cost_usd), 0) FROM api_usage WHERE source = ? AND year_month = ?",
        (source, ym),
    ).fetchone()
    return float(row[0])


def month_call_counts(
    conn: sqlite3.Connection, source: str = "google_places", year_month: Optional[str] = None
) -> dict[str, int]:
    ensure_table(conn)
    ym = year_month or current_year_month()
    rows = conn.execute(
        "SELECT call_type, COUNT(*) FROM api_usage WHERE source = ? AND year_month = ? GROUP BY call_type",
        (source, ym),
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def record_call(conn: sqlite3.Connection, source: str, call_type: str, cost_usd: float) -> None:
    ensure_table(conn)
    now = datetime.now(timezone.utc)
    conn.execute(
        "INSERT INTO api_usage (source, call_type, cost_usd, occurred_at, year_month) "
        "VALUES (?, ?, ?, ?, ?)",
        (source, call_type, cost_usd, now.isoformat(timespec="seconds"), now.strftime("%Y-%m")),
    )
    conn.commit()


def estimate_scrape_cost(max_results: int) -> float:
    """Worst-case estimate assuming the search returns the full max_results
    (actual cost is usually lower if fewer businesses match)."""
    capped = min(max_results, MAX_RESULTS_PER_QUERY)
    pages = max(1, -(-capped // RESULTS_PER_PAGE))  # ceil division
    return pages * TEXT_SEARCH_COST_USD + capped * PLACE_DETAILS_COST_USD


class BudgetGuard:
    """Call `check(cost)` before each live API request; raises
    BudgetExceededError if the call would push this month's spend over cap."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        monthly_cap_usd: Optional[float],
        source: str = "google_places",
    ):
        self.conn = conn
        self.monthly_cap_usd = monthly_cap_usd
        self.source = source

    def check(self, cost: float) -> None:
        if not self.monthly_cap_usd:
            return
        spent = month_spend(self.conn, self.source)
        if spent + cost > self.monthly_cap_usd:
            raise BudgetExceededError(
                f"This call would bring this month's estimated Google Places spend to "
                f"${spent + cost:.2f}, over your ${self.monthly_cap_usd:.2f} cap "
                f"(config.yaml -> budget.google_places_monthly_usd_cap)."
            )

    def record(self, call_type: str, cost: float) -> None:
        record_call(self.conn, self.source, call_type, cost)
