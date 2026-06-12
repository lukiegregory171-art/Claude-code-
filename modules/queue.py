"""Approval queue + TikTok hand-off for BRAINFORGE (Phase 3).

Finished videos are added to queue/<slug>.json with status "pending".
`agent.py review` lists pending entries and lets you approve/reject each one.
`agent.py upload` only acts on entries with status "approved":
  - uploads to YouTube as a Short (modules/youtube.py)
  - copies final.mp4 + a caption.txt into ready_for_tiktok/<slug>/ for manual
    posting (no automated TikTok posting, per BRAINFORGE rules)

Standalone test:
    python -m modules.queue
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from modules.common import QUEUE_DIR, READY_FOR_TIKTOK_DIR, load_status, project_dir, save_status

VALID_STATUSES = ("pending", "approved", "rejected", "uploaded")


class QueueError(Exception):
    """Raised for queue entry problems (missing project, bad status, etc.)."""


def _entry_path(slug: str) -> Path:
    return QUEUE_DIR / f"{slug}.json"


def enqueue(slug: str) -> Path:
    """Add a finished project to the review queue with status 'pending'."""
    pdir = project_dir(slug)
    meta_path = pdir / "meta.json"
    if not meta_path.exists():
        raise QueueError(f"{meta_path} not found - generate metadata before enqueueing.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    entry = {
        "slug": slug,
        "title": meta.get("title"),
        "added_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": None,
        "status": "pending",
    }

    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    path = _entry_path(slug)
    path.write_text(json.dumps(entry, indent=2), encoding="utf-8")

    status = load_status(slug) or {}
    status["stage"] = "queued"
    save_status(slug, status)
    return path


def list_queue(status_filter: str = None) -> list:
    """Return queue entries, optionally filtered by status."""
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    entries = []
    for path in sorted(QUEUE_DIR.glob("*.json")):
        entry = json.loads(path.read_text(encoding="utf-8"))
        if status_filter is None or entry.get("status") == status_filter:
            entries.append(entry)
    return entries


def set_status(slug: str, new_status: str) -> dict:
    if new_status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{new_status}'. Choose from {VALID_STATUSES}.")

    path = _entry_path(slug)
    if not path.exists():
        raise QueueError(f"No queue entry for '{slug}' ({path} not found).")

    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["status"] = new_status
    entry["updated_at"] = datetime.now(timezone.utc).isoformat()
    path.write_text(json.dumps(entry, indent=2), encoding="utf-8")

    status = load_status(slug) or {}
    status["stage"] = new_status
    save_status(slug, status)
    return entry


def approve(slug: str) -> dict:
    return set_status(slug, "approved")


def reject(slug: str) -> dict:
    return set_status(slug, "rejected")


def prep_for_tiktok(slug: str) -> Path:
    """Copy final.mp4 + a caption.txt into ready_for_tiktok/<slug>/ for manual posting."""
    pdir = project_dir(slug)
    final_video = pdir / "final.mp4"
    if not final_video.exists():
        raise QueueError(f"{final_video} not found - run assembly before TikTok prep.")

    meta_path = pdir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

    dest_dir = READY_FOR_TIKTOK_DIR / slug
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(final_video, dest_dir / "final.mp4")

    caption_lines = [meta.get("title", slug)]
    if meta.get("description"):
        caption_lines += ["", meta["description"]]
    tiktok_hashtags = (meta.get("hashtags") or {}).get("tiktok") or []
    if tiktok_hashtags:
        caption_lines += ["", " ".join(tiktok_hashtags)]

    (dest_dir / "caption.txt").write_text("\n".join(caption_lines) + "\n", encoding="utf-8")
    return dest_dir


if __name__ == "__main__":
    for status in VALID_STATUSES:
        entries = list_queue(status_filter=status)
        print(f"{status}: {[e['slug'] for e in entries]}")
