# LEADFORGE

A UK trades lead generation tool for selling Elite Connector CRM into plumbers,
electricians, roofers, builders, carpet fitters, decorators, bricklayers,
landscapers, and similar trade businesses.

**Status: Phase 1** — Google Places scraping, SQLite storage, lead scoring,
pipeline tracking, CSV/HTML export are all working. Companies House
cross-referencing and website scraping (email/mobile/social extraction) are
not wired in yet — scores will improve once those land.

## What it does

1. `leadforge scrape "<trade>" "<town>"` searches Google Places and pulls
   business name, phone, website, rating, review count, and address for every
   matching business, then stores it in a local SQLite database
   (deduped by Google's `place_id`).
2. Each lead gets a 0-100 score based on signals like: has reviews but no
   website, review volume in the small-business sweet spot, phone number
   present, rating quality. (Years-trading and Checkatrade/MyBuilder signals
   activate once Companies House + website scraping are added.)
3. `leadforge list` shows leads in your terminal; `leadforge dashboard` builds
   a clean HTML page you can open in a browser, sorted by score, with
   click-to-call `tel:` links.
4. `leadforge status` / `leadforge note` track your pipeline: new → called →
   demo booked → closed/dead, plus free-text notes and callback dates.
5. `leadforge export` writes a CSV snapshot.

All requests are cached in SQLite and rate-limited, so re-running a scrape
for the same trade/area won't burn API quota — it'll reuse cached responses
until they expire (30 days by default).

## Setup

```bash
cd leadforge
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

cp config/config.example.yaml config/config.yaml
cp .env.example .env
```

Edit `config/config.yaml` (or `.env`) and add your Google Places API key —
see [Getting your API keys](#getting-your-api-keys) below. Also edit the
`trades` and `areas` lists to match what you actually sell into (these are
just defaults for future batch-run tooling; right now you pass trade/area
explicitly on the command line).

## Usage

```bash
# Search Google Places for leads
leadforge scrape "carpet fitters" "Ipswich"
leadforge scrape "electricians" "Colchester" --max 40

# View what you've got
leadforge list
leadforge list --min-score 60
leadforge list --status new

# Build the dashboard (opens in your browser automatically)
leadforge dashboard

# Check this month's estimated Google Places spend
leadforge usage

# Update pipeline status as you work leads
leadforge status 12 "called" --notes "Left voicemail"
leadforge status 12 "demo booked" --callback 2026-07-10
leadforge note 12 "Mentioned they're on Checkatrade, good sign"

# Export
leadforge export --format csv
leadforge export --format html --output ~/Desktop/leads.html
```

If you didn't `pip install -e .`, run everything as
`python -m leadforge.cli <command>` instead of `leadforge <command>`.

## How scoring works right now

With only Google Places data available, the 100 points break down as:

| Signal | Points | Notes |
|---|---|---|
| Reviews but no/bad website | 25 | Full points if no website found; half if website exists but hasn't been quality-checked yet |
| Review volume in sweet spot (3-150) | 20 | Proxy for a small 1-10 person outfit until real employee data exists |
| Checkatrade/MyBuilder mentioned | 15 | 0 until website scraping is added |
| Phone number present | 10 | From Google Places |
| Years trading (Companies House) | 15 | 0 until Companies House lookup is added |
| Review volume (scaled) | 10 | More reviews = more established |
| Rating quality | 5 | 4.3+ full, 3.8+ half |

Weights are configurable in `config/config.yaml` under `scoring:`.

## Budget guard

`config/config.yaml` has a `budget.google_places_monthly_usd_cap` setting
(default $15). Every `scrape` run:

1. Prints your spend so far this month, the cap, and a worst-case cost
   estimate for the scrape you're about to run.
2. If that estimate could exceed your remaining budget, asks you to confirm
   before continuing (skip with `--yes`).
3. Enforces a **hard per-call limit** regardless of what you answer — if a
   scrape is mid-flight and the next live API call would actually push you
   over the cap, it stops immediately and keeps whatever leads it already
   fetched. You'll never get billed past the cap because of a bad estimate.

Cached responses (repeat scrapes of the same trade/area within the TTL
window) never count against the budget, since no real API call happens.

Run `leadforge usage` any time to see this month's call counts and spend.
Set the cap to `0` or remove the `budget:` section to disable the guard
(not recommended unless you're watching billing yourself).

## Project layout

```
leadforge/
  leadforge/
    cli.py            CLI entry point (argparse)
    config.py          Loads config/config.yaml + .env
    db.py               SQLite schema, dedupe, pipeline tracking
    cache.py            HTTP cache + rate limiter shared by all scrapers
    scoring.py          0-100 lead scoring
    export.py           CSV + HTML dashboard
    scrapers/
      google_places.py  Google Places text search + place details
  config/
    config.example.yaml Copy to config.yaml and fill in keys
  data/                 leadforge.db lives here (gitignored)
  exports/              CSV/HTML output lands here (gitignored)
```

## Getting your API keys

### Google Places API (required for Phase 1)

Google requires a billing-enabled Cloud project even for the free tier, but
new accounts get $200/month of free credit which comfortably covers this kind
of usage (a scrape of ~60 businesses costs a few cents).

1. Go to https://console.cloud.google.com/ and sign in.
2. Create a new project (top-left project dropdown → "New Project"). Call it
   something like `leadforge`.
3. Enable billing: **Billing** in the left sidebar → link a card. You get
   $200/month free credit automatically; you won't be charged unless you
   exceed it, and you can also set a budget alert.
4. Enable the API: go to **APIs & Services → Library**, search for
   **"Places API"**, and click **Enable**.
5. Create a key: **APIs & Services → Credentials → Create Credentials →
   API key**.
6. Click into the new key and restrict it (recommended, not required):
   - Under **API restrictions**, choose "Restrict key" and select **Places API**.
   - Under **Application restrictions**, "None" is fine for a CLI tool running
     on your own machine.
7. Copy the key into `config/config.yaml` under `api_keys.google_places`, or
   into `.env` as `GOOGLE_PLACES_API_KEY=...`.

Cost reference (pay-as-you-go after free credit): Text Search is about
$0.032/request, Place Details about $0.017/request. A scrape of one
trade/area pulling 60 results costs roughly $1-1.20 the first time; repeat
runs are free because of the cache.

### Companies House API (free, for a later phase)

This one's genuinely free with no billing required at all.

1. Go to https://developer.company-information.service.gov.uk/
2. Register for an account (just an email + password).
3. Once logged in, go to **"Manage applications"** → **"Add an application"**.
4. Give it a name (e.g. `leadforge`) and create a **live** API key (no OAuth
   needed for read-only company lookups).
5. Copy the key into `config/config.yaml` under `api_keys.companies_house`,
   or into `.env` as `COMPANIES_HOUSE_API_KEY=...`.

There's no request charge and the rate limit is generous (600 requests per
5 minutes), so this needs no special quota management beyond politeness.

I'll wire this in — along with website scraping for emails/mobiles/social
links — in the next phase.
