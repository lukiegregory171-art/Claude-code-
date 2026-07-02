"""SQLite-backed HTTP response cache + a simple polite rate limiter.

Every external API/website call goes through `CachedSession.get_json` or
`get_text` so repeated scrapes of the same trade/area don't burn API quota
and don't hammer small business websites.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

import requests


def _cache_key(source: str, url: str, params: Optional[dict] = None) -> str:
    payload = json.dumps({"url": url, "params": params or {}}, sort_keys=True)
    return f"{source}:{hashlib.sha256(payload.encode()).hexdigest()}"


class RateLimiter:
    """Blocks just long enough to keep calls under `requests_per_second`."""

    def __init__(self, requests_per_second: float):
        self.min_interval = 1.0 / requests_per_second if requests_per_second > 0 else 0.0
        self._last_call = 0.0

    def wait(self) -> None:
        if self.min_interval <= 0:
            return
        elapsed = time.monotonic() - self._last_call
        remaining = self.min_interval - elapsed
        if remaining > 0:
            time.sleep(remaining)
        self._last_call = time.monotonic()


@dataclass
class CachedSession:
    """Wraps `requests` with a SQLite cache and a rate limiter.

    Pass a distinct `source` per API (e.g. "google_places", "companies_house",
    "website") so caches and TTLs don't collide across modules.
    """

    conn: sqlite3.Connection
    source: str
    ttl_days: float
    requests_per_second: float = 2.0
    user_agent: str = "LeadForge/0.1 (+personal lead-gen tool)"
    timeout: float = 10.0
    budget_guard: Optional[Any] = None

    def __post_init__(self) -> None:
        self._limiter = RateLimiter(self.requests_per_second)
        self._ensure_table()

    def _ensure_table(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS api_cache (
                cache_key TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                url TEXT NOT NULL,
                response TEXT NOT NULL,
                fetched_at REAL NOT NULL
            )
            """
        )
        self.conn.commit()

    def _get_cached(self, key: str) -> Optional[str]:
        row = self.conn.execute(
            "SELECT response, fetched_at FROM api_cache WHERE cache_key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        response, fetched_at = row
        age_days = (time.time() - fetched_at) / 86400.0
        if age_days > self.ttl_days:
            return None
        return response

    def _store(self, key: str, url: str, response_text: str) -> None:
        self.conn.execute(
            """
            INSERT INTO api_cache (cache_key, source, url, response, fetched_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                response=excluded.response, fetched_at=excluded.fetched_at
            """,
            (key, self.source, url, response_text, time.time()),
        )
        self.conn.commit()

    def get_json(
        self,
        url: str,
        params: Optional[dict] = None,
        force_refresh: bool = False,
        cost: float = 0.0,
        call_type: str = "",
    ) -> Any:
        key = _cache_key(self.source, url, params)
        if not force_refresh:
            cached = self._get_cached(key)
            if cached is not None:
                return json.loads(cached)

        if self.budget_guard is not None and cost > 0:
            self.budget_guard.check(cost)

        self._limiter.wait()
        resp = requests.get(
            url,
            params=params,
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        self._store(key, resp.url, json.dumps(data))

        if self.budget_guard is not None and cost > 0:
            self.budget_guard.record(call_type or self.source, cost)

        return data

    def get_json_with_auth(
        self,
        url: str,
        auth: Optional[tuple] = None,
        params: Optional[dict] = None,
        force_refresh: bool = False,
    ) -> Any:
        """Same as get_json but supports HTTP basic auth (used by Companies House)."""
        key = _cache_key(self.source, url, params)
        if not force_refresh:
            cached = self._get_cached(key)
            if cached is not None:
                return json.loads(cached)

        self._limiter.wait()
        resp = requests.get(
            url,
            params=params,
            auth=auth,
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        self._store(key, resp.url, json.dumps(data))
        return data

    def get_text(self, url: str, force_refresh: bool = False) -> str:
        key = _cache_key(self.source, url, None)
        if not force_refresh:
            cached = self._get_cached(key)
            if cached is not None:
                return json.loads(cached)["text"]

        self._limiter.wait()
        resp = requests.get(
            url,
            headers={"User-Agent": self.user_agent},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        text = resp.text
        self._store(key, url, json.dumps({"text": text}))
        return text
