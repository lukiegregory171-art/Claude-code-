"""SQLite storage for leads: schema, dedupe, and pipeline tracking."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

VALID_STATUSES = ("new", "called", "demo booked", "closed", "dead")

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    place_id TEXT UNIQUE NOT NULL,
    trade TEXT NOT NULL,
    search_area TEXT NOT NULL,
    business_name TEXT NOT NULL,
    phone TEXT,
    website TEXT,
    address TEXT,
    postcode TEXT,
    lat REAL,
    lng REAL,
    rating REAL,
    review_count INTEGER DEFAULT 0,
    google_maps_url TEXT,

    company_number TEXT,
    company_status TEXT,
    incorporation_date TEXT,
    company_age_years REAL,
    director_names TEXT,

    email TEXT,
    mobile TEXT,
    social_links TEXT,
    checkatrade_mentioned INTEGER DEFAULT 0,
    mybuilder_mentioned INTEGER DEFAULT 0,
    website_quality TEXT,

    score INTEGER DEFAULT 0,
    score_breakdown TEXT,

    status TEXT NOT NULL DEFAULT 'new',
    notes TEXT,
    callback_date TEXT,

    first_seen TEXT NOT NULL,
    last_updated TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_leads_score ON leads(score DESC);
CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
CREATE INDEX IF NOT EXISTS idx_leads_trade_area ON leads(trade, search_area);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


@dataclass
class Lead:
    place_id: str
    trade: str
    search_area: str
    business_name: str
    phone: Optional[str] = None
    website: Optional[str] = None
    address: Optional[str] = None
    postcode: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    rating: Optional[float] = None
    review_count: int = 0
    google_maps_url: Optional[str] = None

    company_number: Optional[str] = None
    company_status: Optional[str] = None
    incorporation_date: Optional[str] = None
    company_age_years: Optional[float] = None
    director_names: list[str] = field(default_factory=list)

    email: Optional[str] = None
    mobile: Optional[str] = None
    social_links: dict[str, str] = field(default_factory=dict)
    checkatrade_mentioned: bool = False
    mybuilder_mentioned: bool = False
    website_quality: Optional[str] = None

    score: int = 0
    score_breakdown: dict[str, Any] = field(default_factory=dict)


def upsert_lead(conn: sqlite3.Connection, lead: Lead) -> tuple[int, bool]:
    """Insert a lead, or update it if place_id already exists (dedupe key).

    Returns (lead_id, is_new).
    """
    existing = conn.execute(
        "SELECT id FROM leads WHERE place_id = ?", (lead.place_id,)
    ).fetchone()
    now = _now()

    fields = dict(
        place_id=lead.place_id,
        trade=lead.trade,
        search_area=lead.search_area,
        business_name=lead.business_name,
        phone=lead.phone,
        website=lead.website,
        address=lead.address,
        postcode=lead.postcode,
        lat=lead.lat,
        lng=lead.lng,
        rating=lead.rating,
        review_count=lead.review_count,
        google_maps_url=lead.google_maps_url,
        company_number=lead.company_number,
        company_status=lead.company_status,
        incorporation_date=lead.incorporation_date,
        company_age_years=lead.company_age_years,
        director_names=json.dumps(lead.director_names),
        email=lead.email,
        mobile=lead.mobile,
        social_links=json.dumps(lead.social_links),
        checkatrade_mentioned=int(lead.checkatrade_mentioned),
        mybuilder_mentioned=int(lead.mybuilder_mentioned),
        website_quality=lead.website_quality,
        score=lead.score,
        score_breakdown=json.dumps(lead.score_breakdown),
        last_updated=now,
    )

    if existing:
        lead_id = existing["id"]
        set_clause = ", ".join(f"{k} = :{k}" for k in fields)
        conn.execute(
            f"UPDATE leads SET {set_clause} WHERE id = :id",
            {**fields, "id": lead_id},
        )
        conn.commit()
        return lead_id, False

    fields["first_seen"] = now
    columns = ", ".join(fields.keys())
    placeholders = ", ".join(f":{k}" for k in fields)
    cur = conn.execute(
        f"INSERT INTO leads ({columns}) VALUES ({placeholders})", fields
    )
    conn.commit()
    return cur.lastrowid, True


def get_lead(conn: sqlite3.Connection, lead_id: int) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()


def list_leads(
    conn: sqlite3.Connection,
    status: Optional[str] = None,
    trade: Optional[str] = None,
    area: Optional[str] = None,
    min_score: Optional[int] = None,
    order_by_score: bool = True,
    limit: Optional[int] = None,
) -> list[sqlite3.Row]:
    query = "SELECT * FROM leads WHERE 1=1"
    params: list[Any] = []
    if status:
        query += " AND status = ?"
        params.append(status)
    if trade:
        query += " AND trade = ?"
        params.append(trade)
    if area:
        query += " AND search_area = ?"
        params.append(area)
    if min_score is not None:
        query += " AND score >= ?"
        params.append(min_score)
    if order_by_score:
        query += " ORDER BY score DESC, review_count DESC"
    if limit:
        query += " LIMIT ?"
        params.append(limit)
    return conn.execute(query, params).fetchall()


def update_status(
    conn: sqlite3.Connection,
    lead_id: int,
    status: str,
    notes: Optional[str] = None,
    callback_date: Optional[str] = None,
) -> None:
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {VALID_STATUSES}, got {status!r}")

    updates = {"status": status, "last_updated": _now(), "id": lead_id}
    set_parts = ["status = :status", "last_updated = :last_updated"]
    if notes is not None:
        set_parts.append("notes = :notes")
        updates["notes"] = notes
    if callback_date is not None:
        set_parts.append("callback_date = :callback_date")
        updates["callback_date"] = callback_date

    conn.execute(f"UPDATE leads SET {', '.join(set_parts)} WHERE id = :id", updates)
    conn.commit()


def add_note(conn: sqlite3.Connection, lead_id: int, note: str) -> None:
    existing = get_lead(conn, lead_id)
    if existing is None:
        raise ValueError(f"No lead with id {lead_id}")
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    prior = existing["notes"] or ""
    combined = f"{prior}\n[{timestamp}] {note}".strip()
    conn.execute(
        "UPDATE leads SET notes = ?, last_updated = ? WHERE id = ?",
        (combined, _now(), lead_id),
    )
    conn.commit()
