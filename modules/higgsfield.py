"""Higgsfield API client for BRAINFORGE (Phase 1).

Generates a 9:16 keyframe image for a scene, then animates it into an
~8 second clip with an image-to-video model (Seedance or Kling).

=====================================================================================
IMPORTANT - VERIFY THIS CONFIG AGAINST YOUR HIGGSFIELD ACCOUNT BEFORE A REAL RUN
=====================================================================================
docs.higgsfield.ai sits behind bot-protection that returned HTTP 403 to every
automated fetch attempt while this module was written, so the endpoints, request
shapes, and especially CREDIT_COSTS below are BEST-EFFORT, reverse-engineered from
the official `@higgsfield/client` SDK source and the `higgsfield` CLI's model list -
NOT verified against a live call.

Everything is centralized in BASE_URL / MODELS / STATUS_PATH below so a mismatch is
a small, isolated edit:

    1. Log in at https://higgsfield.ai and open your account's API reference
       (the docs site requires login, which is why it couldn't be fetched here).
    2. Confirm the `endpoint` paths and request body field names for the image
       and video models you plan to use.
    3. Confirm the `credit_cost` for each model from your usage/billing page -
       these feed the cost guard (modules/cost_guard.py) and must be accurate
       for the MAX_CREDITS_PER_VIDEO check to mean anything.
    4. If a real call returns 422, the response body (included in the raised
       error message) will usually list the field names the API actually expects.

The polling loop, retry/backoff, download, and mock-mode logic below do NOT need
to change regardless of the exact endpoint shapes.

MOCK MODE: set HIGGSFIELD_MOCK=true in .env to skip the real API entirely. Image
and video generation instead produce local placeholder files (a solid-colour PNG
and a short colour clip via ffmpeg) so the rest of the pipeline (assembly, queue,
metadata...) can be developed and tested without spending credits.

Standalone test:
    HIGGSFIELD_MOCK=true python -m modules.higgsfield
"""

import random
import subprocess
import time
from pathlib import Path

import requests

from modules.common import SCENE_DURATION_SECONDS, get_env, require_env

BASE_URL = "https://platform.higgsfield.ai"

# Generic job-status polling endpoint. The official SDK polls
# `/requests/{request_id}/status`; if a response includes a full `status_url`
# that is used directly instead.
STATUS_PATH = "/v1/requests/{request_id}/status"

# ---------------------------------------------------------------------------
# Model / endpoint registry - SEE MODULE DOCSTRING BEFORE A REAL RUN.
# ---------------------------------------------------------------------------
MODELS = {
    "image": {
        "id": "text2image_soul_v2",
        "endpoint": "/v1/text2image/soul",
        "credit_cost": 4,
    },
    "video": {
        "seedance": {
            "id": "seedance_2_0",
            "endpoint": "/v1/image2video/seedance_2_0",
            "credit_cost": 40,
            "extra_params": {"mode": "std", "resolution": "1080p"},
        },
        "kling": {
            "id": "kling3_0",
            "endpoint": "/v1/image2video/kling3_0",
            "credit_cost": 60,
            "extra_params": {"mode": "std", "sound": "off"},
        },
    },
}

DEFAULT_VIDEO_MODEL = "seedance"

MAX_RETRIES = 5
INITIAL_BACKOFF_SECONDS = 2.0
POLL_INTERVAL_SECONDS = 4.0
POLL_TIMEOUT_SECONDS = 600


class HiggsfieldError(Exception):
    """Raised for any unrecoverable Higgsfield API problem."""


class GenerationFailedError(HiggsfieldError):
    """Raised when a job finishes with status 'failed' or 'nsfw'."""


def is_mock_mode() -> bool:
    return str(get_env("HIGGSFIELD_MOCK", "false")).strip().lower() in ("1", "true", "yes")


class HiggsfieldClient:
    """Thin client over the Higgsfield V2 API (text2image + image2video)."""

    def __init__(self):
        self.mock = is_mock_mode()
        self.api_key = None if self.mock else require_env("HIGGSFIELD_API_KEY")

    # -- low level ---------------------------------------------------------

    def _headers(self) -> dict:
        return {
            "Authorization": f"Key {self.api_key}",
            "Content-Type": "application/json",
        }

    def _request(self, method: str, path_or_url: str, json_body: dict = None) -> dict:
        url = path_or_url if path_or_url.startswith("http") else f"{BASE_URL}{path_or_url}"
        backoff = INITIAL_BACKOFF_SECONDS

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = requests.request(
                    method, url, headers=self._headers(), json=json_body, timeout=60
                )
            except requests.RequestException as exc:
                if attempt == MAX_RETRIES:
                    raise HiggsfieldError(f"Network error calling {url}: {exc}") from exc
                time.sleep(backoff + random.uniform(0, 1))
                backoff *= 2
                continue

            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 401:
                raise HiggsfieldError(
                    "Higgsfield authentication failed (401). Check HIGGSFIELD_API_KEY in .env."
                )
            if resp.status_code == 403:
                raise HiggsfieldError(
                    "Higgsfield rejected the request (403) - likely insufficient credits."
                )
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < MAX_RETRIES:
                time.sleep(backoff + random.uniform(0, 1))
                backoff *= 2
                continue

            raise HiggsfieldError(
                f"Higgsfield API error {resp.status_code} for {method} {url}: {resp.text[:500]}"
            )

        raise HiggsfieldError(f"Higgsfield API: exceeded {MAX_RETRIES} retries for {method} {url}")

    def _submit(self, endpoint: str, input_body: dict) -> dict:
        return self._request("POST", endpoint, {"input": input_body})

    def _poll(self, job: dict) -> dict:
        request_id = job.get("request_id")
        status_url = job.get("status_url") or STATUS_PATH.format(request_id=request_id)
        status = job.get("status")
        elapsed = 0.0

        while status not in ("completed", "failed", "nsfw"):
            time.sleep(POLL_INTERVAL_SECONDS)
            elapsed += POLL_INTERVAL_SECONDS
            if elapsed > POLL_TIMEOUT_SECONDS:
                raise HiggsfieldError(
                    f"Timed out after {POLL_TIMEOUT_SECONDS}s waiting for request {request_id}"
                )
            job = self._request("GET", status_url)
            status = job.get("status")

        if status != "completed":
            raise GenerationFailedError(f"Request {request_id} ended with status={status!r}")
        return job

    def _download(self, url: str, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        backoff = INITIAL_BACKOFF_SECONDS

        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = requests.get(url, stream=True, timeout=120)
            except requests.RequestException:
                resp = None

            if resp is not None and resp.status_code == 200:
                with open(dest, "wb") as f:
                    for chunk in resp.iter_content(chunk_size=8192):
                        f.write(chunk)
                return dest

            if attempt < MAX_RETRIES:
                time.sleep(backoff)
                backoff *= 2

        raise HiggsfieldError(f"Failed to download {url} after {MAX_RETRIES} attempts")

    # -- public API ----------------------------------------------------------

    def generate_image(self, prompt: str, dest: Path, aspect_ratio: str = "9:16") -> dict:
        """Generate a 9:16 keyframe image for `prompt`, download it to `dest`.

        Returns {"path": Path, "url": str|None}. `url` is the hosted URL
        Higgsfield returned for the image, which is passed straight into
        generate_video() as the source frame for the image-to-video model
        (avoiding a separate upload step).
        """
        if self.mock:
            return {"path": _mock_image(dest, aspect_ratio), "url": f"mock://{dest.name}"}

        cfg = MODELS["image"]
        job = self._submit(cfg["endpoint"], {"prompt": prompt, "aspect_ratio": aspect_ratio})
        job = self._poll(job)

        images = job.get("images") or []
        if not images:
            raise HiggsfieldError(f"No images in completed response: {job}")
        url = images[0]["url"]
        return {"path": self._download(url, dest), "url": url}

    def generate_video(
        self,
        image_url: str,
        motion_prompt: str,
        dest: Path,
        model: str = DEFAULT_VIDEO_MODEL,
        aspect_ratio: str = "9:16",
        duration: int = SCENE_DURATION_SECONDS,
    ) -> Path:
        """Animate `image_url` (from generate_image) into a clip at `dest`."""
        if self.mock:
            return _mock_video(dest, duration)

        if model not in MODELS["video"]:
            raise ValueError(f"Unknown video model '{model}'. Choose from {list(MODELS['video'])}.")
        cfg = MODELS["video"][model]

        input_body = {
            "prompt": motion_prompt,
            "image_url": image_url,
            "aspect_ratio": aspect_ratio,
            "duration": duration,
        }
        input_body.update(cfg.get("extra_params", {}))

        job = self._submit(cfg["endpoint"], input_body)
        job = self._poll(job)

        video = job.get("video") or {}
        url = video.get("url")
        if not url:
            raise HiggsfieldError(f"No video URL in completed response: {job}")
        return self._download(url, dest)


# ---------------------------------------------------------------------------
# Mock mode helpers - produce local placeholder media via Pillow/ffmpeg only.
# ---------------------------------------------------------------------------

_MOCK_COLORS = [
    (240, 128, 128), (135, 206, 235), (152, 251, 152), (255, 215, 0),
    (221, 160, 221), (255, 160, 122), (175, 238, 238), (244, 164, 96),
]


def _mock_image(dest: Path, aspect_ratio: str = "9:16") -> Path:
    from PIL import Image

    width, height = (1080, 1920) if aspect_ratio == "9:16" else (1920, 1080)
    color = random.choice(_MOCK_COLORS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, height), color=color).save(dest)
    return dest


def _mock_video(dest: Path, duration: int) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    r, g, b = random.choice(_MOCK_COLORS)
    color_hex = f"0x{r:02x}{g:02x}{b:02x}"
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c={color_hex}:s=1080x1920:d={duration}:r=30",
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
        "-shortest", "-pix_fmt", "yuv420p",
        str(dest),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise HiggsfieldError(f"mock video generation failed (ffmpeg): {result.stderr}")
    return dest


if __name__ == "__main__":
    import os

    os.environ.setdefault("HIGGSFIELD_MOCK", "true")
    client = HiggsfieldClient()
    print(f"mock mode: {client.mock}")

    out_dir = Path("/tmp/brainforge_higgsfield_test")
    image = client.generate_image("a peg-doll character on a beach", out_dir / "scene_01.png")
    print("image:", image)

    video = client.generate_video(image["url"], "slow push-in on the character", out_dir / "scene_01.mp4")
    print("video:", video)
