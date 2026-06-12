"""YouTube Data API v3 upload for BRAINFORGE Shorts (Phase 3).

Uploads projects/<slug>/final.mp4 as a YouTube Short using title/description/
tags from meta.json, sets the thumbnail from thumbnail.jpg, and sets
status.containsSyntheticMedia = true (the "Altered or synthetic content"
disclosure required for realistic AI-generated video, added to the API on
2024-10-30).

Requires:
    - A Google Cloud project with the YouTube Data API v3 enabled
    - An OAuth 2.0 "Desktop app" client, downloaded as client_secret.json
    - YOUTUBE_CLIENT_SECRETS_FILE / YOUTUBE_TOKEN_FILE in .env (see .env.example)

The first call opens a browser for the OAuth consent flow and caches the
resulting refresh token in YOUTUBE_TOKEN_FILE; subsequent calls reuse it.

Standalone test (uploads as 'private' so it's safe to try):
    python -m modules.youtube <slug>
"""

import json

from modules.common import ROOT_DIR, get_env, project_dir

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
CATEGORY_ID = "24"  # "Entertainment" - change if a different category fits better


class YouTubeUploadError(Exception):
    """Raised for OAuth/config/upload problems."""


def _get_credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    client_secrets_path = ROOT_DIR / get_env("YOUTUBE_CLIENT_SECRETS_FILE", "client_secret.json")
    token_path = ROOT_DIR / get_env("YOUTUBE_TOKEN_FILE", "youtube_token.json")

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not client_secrets_path.exists():
                raise YouTubeUploadError(
                    f"Missing {client_secrets_path}. Download an OAuth 2.0 'Desktop app' "
                    "client from Google Cloud Console (APIs & Services > Credentials) "
                    "and save it at that path - see README.md."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return creds


def upload_short(slug: str, privacy_status: str = "public") -> str:
    """Upload projects/<slug>/final.mp4 as a YouTube Short. Returns the video ID."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    if privacy_status not in ("public", "unlisted", "private"):
        raise ValueError("privacy_status must be 'public', 'unlisted', or 'private'.")

    pdir = project_dir(slug)
    video_path = pdir / "final.mp4"
    thumb_path = pdir / "thumbnail.jpg"
    meta_path = pdir / "meta.json"

    if not video_path.exists():
        raise YouTubeUploadError(f"{video_path} not found - run assembly first.")
    if not meta_path.exists():
        raise YouTubeUploadError(f"{meta_path} not found - generate metadata first.")

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    title = meta["title"][:100]
    description = meta.get("description", "")
    youtube_hashtags = (meta.get("hashtags") or {}).get("youtube") or []
    description_with_tags = "\n\n".join(filter(None, [description, " ".join(youtube_hashtags)]))
    tags = meta.get("tags") or []

    creds = _get_credentials()
    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": title,
            "description": description_with_tags,
            "tags": tags,
            "categoryId": CATEGORY_ID,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
            # Required disclosure for realistic AI-generated/altered video.
            "containsSyntheticMedia": True,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response["id"]

    if thumb_path.exists():
        youtube.thumbnails().set(
            videoId=video_id, media_body=MediaFileUpload(str(thumb_path))
        ).execute()

    return video_id


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("usage: python -m modules.youtube <slug>")
        raise SystemExit(1)

    vid = upload_short(sys.argv[1], privacy_status="private")
    print(f"uploaded: https://youtube.com/shorts/{vid} (privacy=private)")
