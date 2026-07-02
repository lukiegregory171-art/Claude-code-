"""CSV export and a self-contained HTML dashboard, sorted by lead score."""
from __future__ import annotations

import csv
import html
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Optional

from .config import EXPORTS_DIR
from .db import list_leads

CSV_COLUMNS = [
    "id", "score", "status", "business_name", "trade", "search_area",
    "phone", "mobile", "email", "website", "address", "postcode",
    "rating", "review_count", "company_number", "company_status",
    "incorporation_date", "company_age_years", "checkatrade_mentioned",
    "mybuilder_mentioned", "notes", "callback_date", "first_seen", "last_updated",
]


def write_csv(conn: sqlite3.Connection, output_path: Optional[str] = None) -> Path:
    leads = list_leads(conn, limit=None)
    path = Path(output_path) if output_path else EXPORTS_DIR / _timestamped_name("csv")
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            writer.writerow({col: lead[col] for col in CSV_COLUMNS})

    return path


def _timestamped_name(ext: str) -> str:
    return f"leadforge_{datetime.now().strftime('%Y%m%d_%H%M')}.{ext}"


def _score_color(score: int) -> str:
    if score >= 70:
        return "#1a7f37"
    if score >= 40:
        return "#9a6700"
    return "#6e7781"


def _status_badge(status: str) -> str:
    colors = {
        "new": "#0969da",
        "called": "#9a6700",
        "demo booked": "#8250df",
        "closed": "#1a7f37",
        "dead": "#6e7781",
    }
    color = colors.get(status, "#6e7781")
    return f'<span class="badge" style="background:{color}">{html.escape(status)}</span>'


def _row_html(lead: sqlite3.Row) -> str:
    name = html.escape(lead["business_name"] or "")
    phone = lead["phone"] or ""
    website = lead["website"] or ""
    address = html.escape(lead["address"] or "")
    score = lead["score"] or 0
    tel_href = re.sub(r"[^\d+]", "", phone) if phone else ""
    tel_link = (
        f'<a class="call" href="tel:{html.escape(tel_href)}">{html.escape(phone)}</a>'
        if phone
        else '<span class="muted">no phone</span>'
    )
    site_link = (
        f'<a href="{html.escape(website)}" target="_blank" rel="noopener">website</a>'
        if website
        else '<span class="muted">no website</span>'
    )

    return f"""
    <tr>
      <td class="score" style="color:{_score_color(score)}">{score}</td>
      <td>{_status_badge(lead['status'])}</td>
      <td>
        <div class="biz-name">{name}</div>
        <div class="muted small">{address}</div>
      </td>
      <td>{html.escape(lead['trade'])}<br><span class="muted small">{html.escape(lead['search_area'])}</span></td>
      <td>{tel_link}</td>
      <td>{site_link}</td>
      <td>{lead['rating'] or '-'} <span class="muted small">({lead['review_count'] or 0})</span></td>
      <td><a href="#" class="details-link" data-id="{lead['id']}">id {lead['id']}</a></td>
    </tr>
    """


DASHBOARD_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>LEADFORGE Dashboard</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: #f6f8fa; margin: 0; padding: 24px; color: #1f2328;
  }}
  h1 {{ font-size: 22px; margin: 0 0 4px; }}
  .subtitle {{ color: #57606a; margin-bottom: 20px; font-size: 14px; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 8px;
           overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
  th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #eaeef2; vertical-align: top; }}
  th {{ background: #f6f8fa; font-size: 12px; text-transform: uppercase; letter-spacing: .03em; color: #57606a; }}
  tr:last-child td {{ border-bottom: none; }}
  tr:hover {{ background: #f6f8fa; }}
  .score {{ font-weight: 700; font-size: 16px; }}
  .biz-name {{ font-weight: 600; }}
  .muted {{ color: #6e7781; }}
  .small {{ font-size: 12px; }}
  .badge {{ color: #fff; padding: 2px 8px; border-radius: 12px; font-size: 11px; text-transform: capitalize; }}
  a.call {{ color: #1a7f37; font-weight: 600; text-decoration: none; }}
  a.call:hover {{ text-decoration: underline; }}
  .toolbar {{ margin-bottom: 16px; display: flex; gap: 8px; flex-wrap: wrap; }}
  .toolbar input, .toolbar select {{
    padding: 6px 10px; border: 1px solid #d0d7de; border-radius: 6px; font-size: 13px;
  }}
  .count {{ margin-left: auto; color: #57606a; font-size: 13px; align-self: center; }}
</style>
</head>
<body>
  <h1>LEADFORGE</h1>
  <div class="subtitle">Generated {generated_at} &middot; {total} leads</div>
  <div class="toolbar">
    <input id="search" type="text" placeholder="Filter by name, trade, area...">
    <select id="statusFilter">
      <option value="">All statuses</option>
      <option>new</option>
      <option>called</option>
      <option>demo booked</option>
      <option>closed</option>
      <option>dead</option>
    </select>
    <span class="count"><span id="visibleCount">{total}</span> shown</span>
  </div>
  <table id="leadsTable">
    <thead>
      <tr>
        <th>Score</th><th>Status</th><th>Business</th><th>Trade / Area</th>
        <th>Phone</th><th>Website</th><th>Rating</th><th>Ref</th>
      </tr>
    </thead>
    <tbody>
      {rows}
    </tbody>
  </table>
<script>
  const search = document.getElementById('search');
  const statusFilter = document.getElementById('statusFilter');
  const rows = Array.from(document.querySelectorAll('#leadsTable tbody tr'));
  const visibleCount = document.getElementById('visibleCount');

  function applyFilters() {{
    const q = search.value.toLowerCase();
    const status = statusFilter.value;
    let shown = 0;
    rows.forEach(row => {{
      const text = row.textContent.toLowerCase();
      const matchesText = !q || text.includes(q);
      const matchesStatus = !status || row.querySelector('.badge').textContent.trim() === status;
      const visible = matchesText && matchesStatus;
      row.style.display = visible ? '' : 'none';
      if (visible) shown++;
    }});
    visibleCount.textContent = shown;
  }}

  search.addEventListener('input', applyFilters);
  statusFilter.addEventListener('change', applyFilters);
</script>
</body>
</html>
"""


def write_dashboard(conn: sqlite3.Connection, output_path: Optional[str] = None) -> Path:
    leads = list_leads(conn, limit=None)
    rows_html = "\n".join(_row_html(lead) for lead in leads) or (
        '<tr><td colspan="8" class="muted">No leads yet — run "leadforge scrape" first.</td></tr>'
    )
    html_out = DASHBOARD_TEMPLATE.format(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        total=len(leads),
        rows=rows_html,
    )

    path = Path(output_path) if output_path else EXPORTS_DIR / "dashboard.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_out, encoding="utf-8")
    return path
