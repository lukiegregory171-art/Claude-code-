"""Pre-flight credit cost estimation and spend logging for BRAINFORGE.

Before any Higgsfield calls are made, agent.py asks `estimate_video_cost()` for
the expected credit total and `check_budget()` aborts the run if it exceeds
MAX_CREDITS_PER_VIDEO from .env. After a run (whether it finished or stopped
early), `log_spend()` appends the actual credits spent to costs.csv.

Standalone test:
    python -m modules.cost_guard
"""

import csv
from datetime import datetime, timezone

from modules.common import COSTS_CSV, NUM_SCENES, get_env
from modules.higgsfield import MODELS


class CreditLimitExceededError(Exception):
    """Raised by check_budget() when the estimate exceeds MAX_CREDITS_PER_VIDEO."""


def estimate_video_cost(num_scenes: int = NUM_SCENES, video_model: str = "seedance") -> int:
    """Return the estimated total Higgsfield credit cost for one video."""
    if video_model not in MODELS["video"]:
        raise ValueError(f"Unknown video model '{video_model}'. Choose from {list(MODELS['video'])}.")
    image_cost = MODELS["image"]["credit_cost"]
    video_cost = MODELS["video"][video_model]["credit_cost"]
    return num_scenes * (image_cost + video_cost)


def check_budget(estimated_cost: int, slug: str) -> None:
    """Raise CreditLimitExceededError if `estimated_cost` exceeds MAX_CREDITS_PER_VIDEO.

    Also raises if MAX_CREDITS_PER_VIDEO is unset/invalid - the cost guard
    refuses to run "unlimited" by default.
    """
    raw = get_env("MAX_CREDITS_PER_VIDEO")
    if raw is None:
        raise EnvironmentError(
            "MAX_CREDITS_PER_VIDEO is not set in .env. Set a positive credit limit "
            "(see .env.example) before generating any assets."
        )
    try:
        max_credits = float(raw)
    except ValueError as exc:
        raise EnvironmentError(f"MAX_CREDITS_PER_VIDEO={raw!r} is not a number.") from exc

    if max_credits <= 0:
        raise EnvironmentError("MAX_CREDITS_PER_VIDEO must be a positive number.")

    if estimated_cost > max_credits:
        raise CreditLimitExceededError(
            f"Estimated cost {estimated_cost} credits for project '{slug}' exceeds "
            f"MAX_CREDITS_PER_VIDEO={max_credits}. Aborting before any generation calls."
        )


def log_spend(slug: str, credits_spent: float, note: str = "") -> None:
    """Append a row to costs.csv recording credits actually spent on `slug`."""
    is_new = not COSTS_CSV.exists()
    COSTS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with open(COSTS_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(["timestamp", "slug", "credits_spent", "note"])
        writer.writerow([datetime.now(timezone.utc).isoformat(), slug, credits_spent, note])


if __name__ == "__main__":
    for model in MODELS["video"]:
        cost = estimate_video_cost(video_model=model)
        print(f"estimated cost with {model}: {cost} credits for {NUM_SCENES} scenes")

    try:
        check_budget(estimate_video_cost(), "demo-project")
        print("budget check passed (within MAX_CREDITS_PER_VIDEO)")
    except (CreditLimitExceededError, EnvironmentError) as exc:
        print(f"budget check failed: {exc}")
