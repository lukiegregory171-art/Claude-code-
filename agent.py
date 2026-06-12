#!/usr/bin/env python3
"""BRAINFORGE - automated AI "brainrot build" video pipeline.

Commands:
    python agent.py create "<concept>"   Generate a full video end-to-end
    python agent.py review               Approve/reject queued videos
    python agent.py upload               Upload approved videos to YouTube + prep TikTok
    python agent.py status               Show pipeline status for all projects

See README.md for setup (.env, Higgsfield API key, YouTube OAuth, ffmpeg).
"""

import argparse
import json
import sys

from modules import assemble, common, cost_guard, queue as queue_module, script as script_module
from modules import youtube as youtube_module
from modules.higgsfield import MODELS, HiggsfieldClient

MAX_SCENE_ATTEMPTS = 3


def cmd_create(args: argparse.Namespace) -> None:
    concept = args.concept
    video_model = args.video_model
    slug = common.slugify(concept)
    pdir = common.project_dir(slug)
    (pdir / "clips").mkdir(parents=True, exist_ok=True)
    (pdir / "images").mkdir(parents=True, exist_ok=True)

    status = common.load_or_init_status(slug, concept)
    print(f"Project: {slug}")

    # --- 1. Script ---------------------------------------------------------
    script_path = pdir / "script.json"
    if script_path.exists():
        print("[1/6] script.json already exists, reusing it")
        script_data = json.loads(script_path.read_text(encoding="utf-8"))
    else:
        print("[1/6] Generating 8-scene shot list...")
        script_data = script_module.generate_script(concept, slug)
        print(f"      wrote {script_path}")

    # --- 2. Cost guard -------------------------------------------------------
    print("[2/6] Checking cost guard...")
    estimate = cost_guard.estimate_video_cost(video_model=video_model)
    print(f"      estimated cost: {estimate} credits (model={video_model})")
    try:
        cost_guard.check_budget(estimate, slug)
    except (cost_guard.CreditLimitExceededError, EnvironmentError) as exc:
        print(f"ABORTING before any generation calls: {exc}")
        sys.exit(1)

    # --- 3. Assets via Higgsfield --------------------------------------------
    print(f"[3/6] Generating assets via Higgsfield (mock={HiggsfieldClient().mock})...")
    client = HiggsfieldClient()

    for scene in script_data["scenes"]:
        n = scene["scene_number"]
        scene_key = str(n)
        scene_status = status["scenes"].setdefault(
            scene_key, {"image": "pending", "video": "pending", "image_url": None, "attempts": 0}
        )

        if scene_status["video"] == "done":
            print(f"      scene {n}: already done, skipping")
            continue

        image_path = pdir / "images" / f"scene_{n:02d}.png"
        clip_path = pdir / "clips" / f"scene_{n:02d}.mp4"

        succeeded = False
        start_attempt = scene_status["attempts"]
        for attempt in range(start_attempt, MAX_SCENE_ATTEMPTS):
            try:
                if scene_status["image"] != "done":
                    print(f"      scene {n}: generating image (attempt {attempt + 1}/{MAX_SCENE_ATTEMPTS})")
                    result = client.generate_image(scene["image_prompt"], image_path)
                    scene_status["image"] = "done"
                    scene_status["image_url"] = result["url"]
                    status["credits_spent"] += MODELS["image"]["credit_cost"]
                    common.save_status(slug, status)

                print(f"      scene {n}: generating video (attempt {attempt + 1}/{MAX_SCENE_ATTEMPTS})")
                client.generate_video(
                    scene_status["image_url"],
                    scene["motion_prompt"],
                    clip_path,
                    model=video_model,
                    duration=scene.get("duration_seconds", common.SCENE_DURATION_SECONDS),
                )
                scene_status["video"] = "done"
                status["credits_spent"] += MODELS["video"][video_model]["credit_cost"]
                common.save_status(slug, status)
                succeeded = True
                break

            except Exception as exc:  # noqa: BLE001 - any failure counts as a scene attempt
                scene_status["attempts"] = attempt + 1
                status["errors"].append(f"scene {n} attempt {attempt + 1}: {exc}")
                common.save_status(slug, status)
                print(f"      scene {n}: FAILED attempt {attempt + 1}/{MAX_SCENE_ATTEMPTS}: {exc}")

        if not succeeded:
            cost_guard.log_spend(slug, status["credits_spent"], note="stopped early - scene failed 3x")
            print(
                f"\nScene {n} failed {MAX_SCENE_ATTEMPTS} times. Progress saved to "
                f"{pdir / common.STATUS_FILENAME}. Stopping without burning further credits.\n"
                f"Re-run `python agent.py create {concept!r}` to resume from here."
            )
            sys.exit(1)

    status["stage"] = "assets_done"
    common.save_status(slug, status)

    # --- 4. Assembly -----------------------------------------------------------
    print("[4/6] Assembling final.mp4 + thumbnail...")
    final_path = assemble.assemble_video(slug)
    status["stage"] = "assembled"
    common.save_status(slug, status)
    print(f"      wrote {final_path}")

    # --- 5. Metadata -------------------------------------------------------------
    meta_path = pdir / "meta.json"
    if meta_path.exists():
        print("[5/6] meta.json already exists, reusing it")
    else:
        print("[5/6] Generating title/description/hashtags...")
        meta = script_module.generate_metadata(script_data, concept)
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        print(f"      wrote {meta_path}")

    # --- 6. Queue ------------------------------------------------------------------
    print("[6/6] Adding to review queue...")
    queue_module.enqueue(slug)
    cost_guard.log_spend(slug, status["credits_spent"], note="completed")
    status["stage"] = "queued"
    common.save_status(slug, status)

    print(f"\nDone. Total credits spent: {status['credits_spent']}")
    print(f"Run `python agent.py review` to approve or reject '{slug}'.")


def cmd_review(args: argparse.Namespace) -> None:
    entries = queue_module.list_queue(status_filter="pending")
    if not entries:
        print("No videos pending review.")
        return

    for entry in entries:
        slug = entry["slug"]
        pdir = common.project_dir(slug)
        meta_path = pdir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}

        print("=" * 60)
        print(f"slug:        {slug}")
        print(f"title:       {meta.get('title')}")
        print(f"description: {meta.get('description')}")
        print(f"video:       {pdir / 'final.mp4'}")
        print(f"thumbnail:   {pdir / 'thumbnail.jpg'}")

        while True:
            choice = input("Approve (a) / Reject (r) / Skip (s)? ").strip().lower()
            if choice in ("a", "approve"):
                queue_module.approve(slug)
                print("  -> approved")
                break
            if choice in ("r", "reject"):
                queue_module.reject(slug)
                print("  -> rejected")
                break
            if choice in ("s", "skip", ""):
                print("  -> skipped")
                break
            print("  please enter 'a', 'r', or 's'")


def cmd_upload(args: argparse.Namespace) -> None:
    entries = queue_module.list_queue(status_filter="approved")
    if not entries:
        print("No approved videos to upload.")
        return

    for entry in entries:
        slug = entry["slug"]
        print(f"Uploading '{slug}' to YouTube (privacy={args.privacy})...")
        try:
            video_id = youtube_module.upload_short(slug, privacy_status=args.privacy)
        except Exception as exc:  # noqa: BLE001 - report and continue with next video
            print(f"  FAILED: {exc}")
            continue

        print(f"  uploaded: https://youtube.com/shorts/{video_id}")

        status = common.load_status(slug) or {}
        status["youtube_video_id"] = video_id
        common.save_status(slug, status)

        tiktok_dir = queue_module.prep_for_tiktok(slug)
        print(f"  TikTok files ready in {tiktok_dir} (post manually)")

        queue_module.set_status(slug, "uploaded")


def cmd_status(args: argparse.Namespace) -> None:
    if not common.PROJECTS_DIR.exists():
        print("No projects yet.")
        return

    found = False
    for pdir in sorted(common.PROJECTS_DIR.iterdir()):
        if not pdir.is_dir():
            continue
        status = common.load_status(pdir.name)
        if status is None:
            continue
        found = True
        print(
            f"{pdir.name:40s} stage={status.get('stage', '?'):12s} "
            f"credits_spent={status.get('credits_spent', 0)}"
        )

    if not found:
        print("No projects yet.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="agent.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    create_p = sub.add_parser("create", help="Generate a new video end-to-end from a concept")
    create_p.add_argument("concept", help="e.g. 'peg man builds a supercar out of a giant watermelon'")
    create_p.add_argument(
        "--video-model", choices=list(MODELS["video"]), default="seedance",
        help="Image-to-video model to use (default: seedance)",
    )
    create_p.set_defaults(func=cmd_create)

    review_p = sub.add_parser("review", help="Approve or reject queued videos")
    review_p.set_defaults(func=cmd_review)

    upload_p = sub.add_parser("upload", help="Upload approved videos to YouTube + prep TikTok")
    upload_p.add_argument(
        "--privacy", choices=["public", "unlisted", "private"], default="public",
        help="YouTube privacy status for uploaded Shorts (default: public)",
    )
    upload_p.set_defaults(func=cmd_upload)

    status_p = sub.add_parser("status", help="Show pipeline status for all projects")
    status_p.set_defaults(func=cmd_status)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
