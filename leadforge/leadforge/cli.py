"""LEADFORGE command-line interface.

    leadforge scrape "carpet fitters" "Ipswich"
    leadforge list --min-score 60
    leadforge status 12 "demo booked" --notes "Booked for Thu 2pm" --callback 2026-07-10
    leadforge note 12 "Left voicemail, try again tomorrow"
    leadforge dashboard
    leadforge export --format csv
"""
from __future__ import annotations

import argparse
import sys
import webbrowser

from . import budget
from . import config as cfg
from .cache import CachedSession
from .db import Lead, VALID_STATUSES, connect, list_leads, update_status, add_note
from .scoring import score_lead
from .scrapers import google_places


def cmd_scrape(args: argparse.Namespace) -> int:
    conf = cfg.load_config()
    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)

    cap = conf.google_places_monthly_cap
    if cap:
        spent = budget.month_spend(conn)
        remaining = cap - spent
        estimated = budget.estimate_scrape_cost(args.max)
        print(
            f"Budget: ${spent:.2f} spent this month of ${cap:.2f} cap "
            f"(${remaining:.2f} remaining). This scrape could cost up to ${estimated:.2f}."
        )
        if estimated > remaining and not args.yes:
            answer = input(
                "This scrape's worst-case cost exceeds your remaining budget. "
                "Actual cost is usually lower, and a hard per-call cap will stop it "
                "early regardless. Continue? [y/N] "
            )
            if answer.strip().lower() != "y":
                print("Aborted.")
                return 1

    guard = budget.BudgetGuard(conn, cap) if cap else None
    session = CachedSession(
        conn=conn,
        source="google_places",
        ttl_days=conf.cache.google_places_ttl_days,
        requests_per_second=conf.rate_limits.google_places_requests_per_second,
        budget_guard=guard,
    )

    print(f"Searching Google Places for '{args.trade}' in '{args.area}'...")
    try:
        details_list, budget_stopped = google_places.find_leads(
            args.trade,
            args.area,
            session,
            conf.google_places_key,
            max_results=args.max,
        )
    except google_places.GooglePlacesError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except budget.BudgetExceededError as exc:
        print(f"Stopped before any results: {exc}", file=sys.stderr)
        return 1

    if not details_list:
        print("No results found.")
        return 0

    new_count = 0
    updated_count = 0
    for details in details_list:
        lead = Lead(
            place_id=details.place_id,
            trade=args.trade,
            search_area=args.area,
            business_name=details.name,
            phone=details.phone,
            website=details.website,
            address=details.formatted_address,
            postcode=details.postcode,
            lat=details.lat,
            lng=details.lng,
            rating=details.rating,
            review_count=details.user_ratings_total,
            google_maps_url=details.google_maps_url,
        )
        lead.score, lead.score_breakdown = score_lead(lead, conf.scoring)

        from .db import upsert_lead

        _, is_new = upsert_lead(conn, lead)
        if is_new:
            new_count += 1
        else:
            updated_count += 1

    print(
        f"Done. {new_count} new leads, {updated_count} already known (refreshed). "
        f"Run 'leadforge list' or 'leadforge dashboard' to view them."
    )
    if budget_stopped:
        print(
            "Note: stopped early because continuing would exceed your monthly "
            "Google Places budget cap. Leads found before that point were saved. "
            "Run 'leadforge usage' to see this month's spend.",
            file=sys.stderr,
        )
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    conf = cfg.load_config()
    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)

    spent = budget.month_spend(conn)
    counts = budget.month_call_counts(conn)
    cap = conf.google_places_monthly_cap

    print(f"Google Places usage this month ({budget.current_year_month()}):")
    print(f"  Text search calls:   {counts.get('text_search', 0)}")
    print(f"  Place details calls: {counts.get('place_details', 0)}")
    print(f"  Estimated spend:     ${spent:.2f}")
    if cap:
        print(f"  Monthly cap:         ${cap:.2f} ({spent / cap * 100:.0f}% used)")
    else:
        print("  Monthly cap:         none set (config.yaml -> budget.google_places_monthly_usd_cap)")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)
    leads = list_leads(
        conn,
        status=args.status,
        trade=args.trade,
        area=args.area,
        min_score=args.min_score,
        limit=args.limit,
    )
    if not leads:
        print("No leads match those filters.")
        return 0

    print(f"{'ID':<5}{'Score':<7}{'Status':<14}{'Business':<32}{'Phone':<16}{'Area':<14}")
    print("-" * 90)
    for lead in leads:
        print(
            f"{lead['id']:<5}{lead['score']:<7}{lead['status']:<14}"
            f"{(lead['business_name'] or '')[:30]:<32}{(lead['phone'] or '')[:14]:<16}"
            f"{lead['search_area']:<14}"
        )
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    if args.new_status not in VALID_STATUSES:
        print(f"Status must be one of {VALID_STATUSES}", file=sys.stderr)
        return 1
    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)
    update_status(conn, args.lead_id, args.new_status, notes=args.notes, callback_date=args.callback)
    print(f"Lead {args.lead_id} -> {args.new_status}")
    return 0


def cmd_note(args: argparse.Namespace) -> int:
    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)
    add_note(conn, args.lead_id, args.text)
    print(f"Note added to lead {args.lead_id}")
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    from .export import write_dashboard

    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)
    path = write_dashboard(conn)
    print(f"Dashboard written to {path}")
    if not args.no_open:
        webbrowser.open(f"file://{path}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from .export import write_csv, write_dashboard

    cfg.ensure_dirs()
    conn = connect(cfg.DB_PATH)
    if args.format == "csv":
        path = write_csv(conn, output_path=args.output)
    else:
        path = write_dashboard(conn, output_path=args.output)
    print(f"Exported to {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leadforge", description="UK trades lead generation tool")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scrape = sub.add_parser("scrape", help="Search Google Places for leads")
    p_scrape.add_argument("trade", help='e.g. "carpet fitters"')
    p_scrape.add_argument("area", help='UK town or postcode, e.g. "Ipswich"')
    p_scrape.add_argument("--max", type=int, default=60, help="Max results (default 60)")
    p_scrape.add_argument(
        "--yes", action="store_true", help="Skip the budget confirmation prompt"
    )
    p_scrape.set_defaults(func=cmd_scrape)

    p_usage = sub.add_parser("usage", help="Show this month's Google Places spend")
    p_usage.set_defaults(func=cmd_usage)

    p_list = sub.add_parser("list", help="List stored leads")
    p_list.add_argument("--status", choices=VALID_STATUSES)
    p_list.add_argument("--trade")
    p_list.add_argument("--area")
    p_list.add_argument("--min-score", type=int, dest="min_score")
    p_list.add_argument("--limit", type=int, default=50)
    p_list.set_defaults(func=cmd_list)

    p_status = sub.add_parser("status", help="Update a lead's pipeline status")
    p_status.add_argument("lead_id", type=int)
    p_status.add_argument("new_status", help=f"One of {VALID_STATUSES}")
    p_status.add_argument("--notes")
    p_status.add_argument("--callback", help="Callback date, e.g. 2026-07-10")
    p_status.set_defaults(func=cmd_status)

    p_note = sub.add_parser("note", help="Append a timestamped note to a lead")
    p_note.add_argument("lead_id", type=int)
    p_note.add_argument("text")
    p_note.set_defaults(func=cmd_note)

    p_dashboard = sub.add_parser("dashboard", help="Build and open the HTML dashboard")
    p_dashboard.add_argument("--no-open", action="store_true", help="Don't auto-open in browser")
    p_dashboard.set_defaults(func=cmd_dashboard)

    p_export = sub.add_parser("export", help="Export leads to CSV or HTML")
    p_export.add_argument("--format", choices=["csv", "html"], default="csv")
    p_export.add_argument("--output", help="Output file path (default: exports/)")
    p_export.set_defaults(func=cmd_export)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except cfg.ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
