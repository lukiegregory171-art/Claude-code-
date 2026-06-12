"""Shared paths, environment helpers, and per-project state for BRAINFORGE.

Every module imports from here so that project layout, .env loading, and
status-file handling stay consistent across the pipeline.
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
PROJECTS_DIR = ROOT_DIR / "projects"
QUEUE_DIR = ROOT_DIR / "queue"
READY_FOR_TIKTOK_DIR = ROOT_DIR / "ready_for_tiktok"
CONFIG_DIR = ROOT_DIR / "config"
ASSETS_DIR = ROOT_DIR / "assets"
AUDIO_DIR = ASSETS_DIR / "audio"
COSTS_CSV = ROOT_DIR / "costs.csv"
CHARACTER_FILE = CONFIG_DIR / "character.txt"

STATUS_FILENAME = "status.json"

NUM_SCENES = 8
SCENE_DURATION_SECONDS = 8

_env_loaded = False


def load_env() -> None:
    """Load variables from .env into the process environment (once)."""
    global _env_loaded
    if not _env_loaded:
        load_dotenv(ROOT_DIR / ".env")
        _env_loaded = True


def require_env(name: str) -> str:
    """Return the value of a required environment variable or fail loudly."""
    load_env()
    import os

    value = os.environ.get(name)
    if not value:
        raise EnvironmentError(
            f"Missing required environment variable: {name}\n"
            f"Set it in your .env file (copy .env.example -> .env and fill it in)."
        )
    return value


def get_env(name: str, default=None):
    """Return an optional environment variable, or `default` if unset/empty."""
    load_env()
    import os

    value = os.environ.get(name)
    return value if value not in (None, "") else default


def slugify(text: str) -> str:
    """Turn a concept string into a filesystem-safe project slug."""
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")[:60] or "untitled"


def project_dir(slug: str) -> Path:
    return PROJECTS_DIR / slug


def get_character_description() -> str:
    """Read the recurring-character description injected into every image prompt."""
    if not CHARACTER_FILE.exists():
        raise FileNotFoundError(
            f"Character description file not found: {CHARACTER_FILE}\n"
            "Create config/character.txt describing your recurring character."
        )
    text = CHARACTER_FILE.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"{CHARACTER_FILE} is empty. Add a character description.")
    return text


# ---------------------------------------------------------------------------
# Per-project status (projects/<slug>/status.json)
# ---------------------------------------------------------------------------

def init_status(slug: str, concept: str) -> dict:
    status = {
        "slug": slug,
        "concept": concept,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "stage": "created",
        "scenes": {},
        "credits_spent": 0,
        "youtube_video_id": None,
        "errors": [],
    }
    save_status(slug, status)
    return status


def load_status(slug: str):
    path = project_dir(slug) / STATUS_FILENAME
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_status(slug: str, status: dict) -> None:
    pdir = project_dir(slug)
    pdir.mkdir(parents=True, exist_ok=True)
    path = pdir / STATUS_FILENAME
    path.write_text(json.dumps(status, indent=2), encoding="utf-8")


def load_or_init_status(slug: str, concept: str) -> dict:
    status = load_status(slug)
    if status is None:
        status = init_status(slug, concept)
    return status
