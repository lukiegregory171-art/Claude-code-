"""Config loading for LEADFORGE.

Reads config/config.yaml (falling back to sensible defaults), and allows
API keys to be overridden by environment variables / a .env file so keys
never have to live in the YAML if you'd rather keep them in .env.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "config"
CONFIG_PATH = CONFIG_DIR / "config.yaml"
CONFIG_EXAMPLE_PATH = CONFIG_DIR / "config.example.yaml"
DATA_DIR = PROJECT_ROOT / "data"
EXPORTS_DIR = PROJECT_ROOT / "exports"
DB_PATH = DATA_DIR / "leadforge.db"

load_dotenv(PROJECT_ROOT / ".env")


class ConfigError(RuntimeError):
    pass


@dataclass
class RateLimits:
    google_places_requests_per_second: float = 2.0
    companies_house_requests_per_second: float = 2.0
    website_scrape_delay_seconds: float = 1.5
    website_timeout_seconds: float = 8.0


@dataclass
class CacheTTL:
    google_places_ttl_days: int = 30
    companies_house_ttl_days: int = 30
    website_ttl_days: int = 14


@dataclass
class ScoringWeights:
    no_or_bad_website_with_reviews: int = 25
    employee_sweet_spot: int = 20
    checkatrade_or_mybuilder_mentioned: int = 15
    phone_number_present: int = 10
    years_trading: int = 15
    review_volume: int = 10
    rating_quality: int = 5


@dataclass
class Config:
    google_places_key: str = ""
    companies_house_key: str = ""
    trades: list[str] = field(default_factory=list)
    areas: list[str] = field(default_factory=list)
    rate_limits: RateLimits = field(default_factory=RateLimits)
    cache: CacheTTL = field(default_factory=CacheTTL)
    scoring: ScoringWeights = field(default_factory=ScoringWeights)
    google_places_monthly_cap: Optional[float] = None


def _ensure_config_file_exists() -> None:
    if CONFIG_PATH.exists():
        return
    if CONFIG_EXAMPLE_PATH.exists():
        raise ConfigError(
            f"No config found at {CONFIG_PATH}.\n"
            f"Copy the template first:\n\n"
            f"    cp {CONFIG_EXAMPLE_PATH} {CONFIG_PATH}\n\n"
            f"Then add your API keys and edit trades/areas to taste."
        )
    raise ConfigError(f"No config found at {CONFIG_PATH} and no example to copy from.")


def load_config() -> Config:
    _ensure_config_file_exists()

    with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
        raw: dict[str, Any] = yaml.safe_load(fh) or {}

    api_keys = raw.get("api_keys", {}) or {}
    google_key = os.environ.get("GOOGLE_PLACES_API_KEY") or api_keys.get("google_places", "")
    ch_key = os.environ.get("COMPANIES_HOUSE_API_KEY") or api_keys.get("companies_house", "")

    rl_raw = raw.get("rate_limits", {}) or {}
    rate_limits = RateLimits(
        google_places_requests_per_second=float(
            rl_raw.get("google_places_requests_per_second", 2.0)
        ),
        companies_house_requests_per_second=float(
            rl_raw.get("companies_house_requests_per_second", 2.0)
        ),
        website_scrape_delay_seconds=float(
            rl_raw.get("website_scrape_delay_seconds", 1.5)
        ),
        website_timeout_seconds=float(rl_raw.get("website_timeout_seconds", 8.0)),
    )

    cache_raw = raw.get("cache", {}) or {}
    cache = CacheTTL(
        google_places_ttl_days=int(cache_raw.get("google_places_ttl_days", 30)),
        companies_house_ttl_days=int(cache_raw.get("companies_house_ttl_days", 30)),
        website_ttl_days=int(cache_raw.get("website_ttl_days", 14)),
    )

    scoring_raw = raw.get("scoring", {}) or {}
    scoring = ScoringWeights(
        no_or_bad_website_with_reviews=int(
            scoring_raw.get("no_or_bad_website_with_reviews", 25)
        ),
        employee_sweet_spot=int(scoring_raw.get("employee_sweet_spot", 20)),
        checkatrade_or_mybuilder_mentioned=int(
            scoring_raw.get("checkatrade_or_mybuilder_mentioned", 15)
        ),
        phone_number_present=int(scoring_raw.get("phone_number_present", 10)),
        years_trading=int(scoring_raw.get("years_trading", 15)),
        review_volume=int(scoring_raw.get("review_volume", 10)),
        rating_quality=int(scoring_raw.get("rating_quality", 5)),
    )

    budget_raw = raw.get("budget", {}) or {}
    monthly_cap = budget_raw.get("google_places_monthly_usd_cap")
    google_places_monthly_cap = float(monthly_cap) if monthly_cap else None

    return Config(
        google_places_key=google_key,
        companies_house_key=ch_key,
        trades=list(raw.get("trades", []) or []),
        areas=list(raw.get("areas", []) or []),
        rate_limits=rate_limits,
        cache=cache,
        scoring=scoring,
        google_places_monthly_cap=google_places_monthly_cap,
    )


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
