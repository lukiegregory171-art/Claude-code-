# BRAINFORGE

Automated pipeline for faceless "AI brainrot build" videos (9:16, ~60s) for
YouTube Shorts and TikTok, with minimal manual input.

End to end: a one-line concept becomes an 8-scene shot list, 8 AI-generated
keyframe images animated into clips, an assembled `final.mp4` with background
music + thumbnail, generated title/description/hashtags, a human approval
step, and a YouTube Shorts upload (TikTok is prepped for manual posting).

## How it works

```
agent.py create "<concept>"
  1. modules/script.py      -> projects/<slug>/script.json   (8-scene shot list, via Claude)
  2. modules/cost_guard.py  -> abort if estimated cost > MAX_CREDITS_PER_VIDEO
  3. modules/higgsfield.py  -> projects/<slug>/images/*.png + clips/*.mp4
  4. modules/assemble.py    -> projects/<slug>/final.mp4 + thumbnail.jpg
  5. modules/script.py      -> projects/<slug>/meta.json      (title/description/hashtags)
  6. modules/queue.py       -> queue/<slug>.json (status: pending)

agent.py review   -> approve/reject queued videos (interactive CLI)
agent.py upload   -> approved videos: upload to YouTube + copy to ready_for_tiktok/
agent.py status   -> show pipeline stage + credits spent per project
```

All state lives on disk under `projects/<slug>/` - no database. Re-running
`agent.py create "<concept>"` resumes from whatever already exists
(`script.json`, per-scene images/clips, `meta.json`).

## Setup

### 1. Python + dependencies

Requires Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. ffmpeg

`modules/assemble.py` shells out to `ffmpeg`/`ffprobe`.

```bash
# Debian/Ubuntu
sudo apt-get install ffmpeg

# macOS
brew install ffmpeg
```

### 3. Environment variables

```bash
cp .env.example .env
```

Then fill in:

- **`ANTHROPIC_API_KEY`** - from https://console.anthropic.com/. Used for
  script + metadata generation.
- **`HIGGSFIELD_API_KEY`** - from your Higgsfield account API settings.
  - ⚠️ `docs.higgsfield.ai` is behind bot-protection and could not be fetched
    while building this module, so the exact endpoint paths and credit costs
    in `modules/higgsfield.py` are best-effort (reverse-engineered from the
    official SDK/CLI sources). **Before a real run**, log into
    higgsfield.ai, open your account's API reference, and check the
    `BASE_URL` / `MODELS` block at the top of `modules/higgsfield.py` -
    update endpoint paths and `credit_cost` values if they differ. If a call
    returns a 422, the error message includes the response body, which
    usually lists the expected field names.
  - Set `HIGGSFIELD_MOCK=true` to run the entire pipeline with local
    placeholder images/clips (no credits spent) - see "Testing with mock
    mode" below.
- **`MAX_CREDITS_PER_VIDEO`** - hard cap. `agent.py create` estimates the
  total cost up front and aborts before any API call if it would exceed
  this.
- **`YOUTUBE_CLIENT_SECRETS_FILE`** / **`YOUTUBE_TOKEN_FILE`** - see step 4.

### 4. YouTube Data API v3 (OAuth)

1. Go to the [Google Cloud Console](https://console.cloud.google.com/),
   create (or select) a project.
2. **APIs & Services > Library** - enable "YouTube Data API v3".
3. **APIs & Services > Credentials** - create an OAuth client ID of type
   **Desktop app**.
4. Download the JSON and save it as `client_secret.json` in the project
   root (or point `YOUTUBE_CLIENT_SECRETS_FILE` at it).
5. The first time `agent.py upload` (or `python -m modules.youtube <slug>`)
   runs, it opens a browser for you to log in and grant the
   `youtube.upload` scope. The resulting token is cached to
   `YOUTUBE_TOKEN_FILE` (default `youtube_token.json`) and reused after that.

### 5. Recurring character

Edit `config/character.txt` to describe your channel's recurring character
(appearance, materials, rendering style, consistency rules). Its full text is
injected verbatim into every scene's image prompt so the character stays
visually consistent across all 8 clips. A default ("Pego" the wooden
peg-doll) is provided as a starting point.

### 6. Background music

Drop royalty-free `.mp3`/`.wav`/`.m4a`/`.aac` tracks into `assets/audio/`.
`modules/assemble.py` picks one at random for each video. See
`assets/audio/README.md` for sources.

## Usage

```bash
# Generate one full video from a concept (Phase 1+2 pipeline)
python agent.py create "peg man builds a supercar out of a giant watermelon"

# Pick the image-to-video model (default: seedance)
python agent.py create "peg man builds a supercar out of a giant watermelon" --video-model kling

# Review queued videos - approve or reject each one
python agent.py review

# Upload approved videos to YouTube as Shorts + prep TikTok files
python agent.py upload
python agent.py upload --privacy unlisted   # for testing before going public

# Show pipeline status for every project
python agent.py status
```

Output layout per project:

```
projects/<slug>/
  script.json          8-scene shot list (image + motion prompts)
  status.json          pipeline progress / resume state / credits spent
  images/scene_NN.png  generated keyframes
  clips/scene_NN.mp4   animated clips
  final.mp4            assembled 1080x1920 @ 30fps video with music
  thumbnail.jpg        frame 1 of final.mp4
  meta.json            title, description, hashtags, tags

queue/<slug>.json       status: pending -> approved/rejected -> uploaded
ready_for_tiktok/<slug>/final.mp4 + caption.txt   (post manually, ~30s)
costs.csv               credits spent per run
```

## Testing with mock mode

Every module can be exercised without a Higgsfield account or real credits:

```bash
HIGGSFIELD_MOCK=true python agent.py create "peg man builds a supercar out of a giant watermelon"
```

This still calls the real Anthropic API for script/metadata (set
`ANTHROPIC_API_KEY`), but `modules/higgsfield.py` generates local placeholder
images (solid-colour PNGs via Pillow) and clips (solid-colour videos via
ffmpeg) instead of calling the real API - useful for validating assembly,
the cost guard, the queue, and the YouTube/TikTok hand-off.

## Testing modules standalone

```bash
python -m modules.script "a concept here"          # needs ANTHROPIC_API_KEY
HIGGSFIELD_MOCK=true python -m modules.higgsfield   # generates a sample image+clip
python -m modules.cost_guard                        # prints cost estimates
python -m modules.assemble <slug>                   # needs 8 clips already present
python -m modules.queue                             # prints queue contents
python -m modules.youtube <slug>                    # uploads as 'private'
python -m pytest                                    # unit tests for pure logic
```

## Failure handling

If any scene's image or video generation fails 3 times, `agent.py create`
saves progress to `projects/<slug>/status.json`, logs the partial spend to
`costs.csv`, and stops - it will not keep burning credits in a loop.
Re-running the same `create` command resumes from the last successful step
(script, then per-scene images/clips, then assembly/metadata/queue).

## Scheduling (1 video/day)

Default mode is manual `create`. To automate, maintain a `concepts.txt` file
(one concept per line) and pop the next line via cron:

```cron
# crontab -e
0 9 * * * cd /path/to/brainforge && \
  CONCEPT=$(head -n1 concepts.txt) && \
  tail -n +2 concepts.txt > concepts.tmp && mv concepts.tmp concepts.txt && \
  /path/to/.venv/bin/python agent.py create "$CONCEPT" >> logs/brainforge.log 2>&1
```

Run `python agent.py review` and `python agent.py upload` separately (or add
them as their own cron entries) so nothing posts without your approval.

## Project layout

```
agent.py                CLI entrypoint: create, review, upload, status
modules/
  common.py              shared paths, .env loading, status.json helpers
  script.py              Phase 1: 8-scene shot list + metadata (Claude API)
  higgsfield.py          Phase 1: image + image-to-video generation (Higgsfield API)
  cost_guard.py          credit estimation, MAX_CREDITS_PER_VIDEO check, costs.csv
  assemble.py            Phase 2: ffmpeg concat/normalize/audio/thumbnail
  queue.py               Phase 3: approval queue + TikTok prep
  youtube.py             Phase 3: YouTube Shorts upload via OAuth
config/character.txt     recurring character description (edit me)
assets/audio/            background music tracks (royalty-free, you supply)
projects/<slug>/         per-video generated artifacts and state
queue/                    review queue entries
ready_for_tiktok/         manual-posting hand-off
tests/                    unit tests for pure logic (cost guard, slugify, queue)
```
