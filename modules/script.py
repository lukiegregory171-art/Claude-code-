"""Script + metadata generation for BRAINFORGE (Phase 1).

Given a one-line concept, this module asks Claude for an 8-scene shot list
(~8 seconds per scene, ~60s total) for a faceless "AI brainrot build" video,
and separately for YouTube/TikTok metadata (title, description, hashtags).

Output:
    projects/<slug>/script.json   (via generate_script)
    projects/<slug>/meta.json      (via generate_metadata, written by agent.py)

Standalone test:
    python -m modules.script "peg man builds a supercar out of a giant watermelon"
"""

import json
from datetime import datetime, timezone

from modules.common import (
    NUM_SCENES,
    SCENE_DURATION_SECONDS,
    get_character_description,
    get_env,
    project_dir,
    require_env,
    slugify,
)

DEFAULT_MODEL = "claude-sonnet-4-6"

SYSTEM_PROMPT = """You are a creative director for BRAINFORGE, a channel that produces \
short, oddly-satisfying "AI brainrot build" videos for YouTube Shorts and TikTok. \
Each video shows a recurring character building or assembling something absurd, \
filmed as a hyper-realistic 3D render in vivid beach / luxury-resort settings \
(infinity pools, yachts, palm trees, golden-hour light, polished marble, tropical \
gardens).

You will be given:
- A CONCEPT for the video
- A CHARACTER description that must appear, consistently described, in every scene

Produce exactly 8 scenes (~8 seconds each, ~60 seconds total) that tell a simple \
beginning-to-end "build" story: gathering materials, shaping/building, escalating \
absurd progress, and a satisfying final reveal in scene 8.

For each scene produce:
- image_prompt: a single, richly detailed prompt for a hyper-realistic 3D-render \
text-to-image model. ALWAYS include the full character description verbatim so the \
character stays visually consistent, plus the specific setting, pose, props, \
lighting, and camera framing for that scene. The image is a 9:16 vertical frame.
- motion_prompt: a short (1-2 sentence) description of camera movement and action \
for an image-to-video model animating that keyframe (e.g. "slow push-in as Pego \
hammers the watermelon shell, camera shakes slightly on impact").

Keep continuity: props and progress introduced in one scene should persist or \
visibly progress in later scenes."""

SCRIPT_TOOL = {
    "name": "submit_shot_list",
    "description": "Submit the 8-scene shot list for an AI brainrot build video.",
    "input_schema": {
        "type": "object",
        "required": ["scenes"],
        "properties": {
            "scenes": {
                "type": "array",
                "minItems": NUM_SCENES,
                "maxItems": NUM_SCENES,
                "items": {
                    "type": "object",
                    "required": ["scene_number", "image_prompt", "motion_prompt"],
                    "properties": {
                        "scene_number": {
                            "type": "integer",
                            "description": "1-indexed scene number, 1 through 8.",
                        },
                        "image_prompt": {
                            "type": "string",
                            "description": (
                                "Full text-to-image prompt including the verbatim "
                                "character description, setting, props, lighting, "
                                "and 9:16 camera framing."
                            ),
                        },
                        "motion_prompt": {
                            "type": "string",
                            "description": "Short motion/camera description for image-to-video.",
                        },
                    },
                },
            }
        },
    },
}

METADATA_SYSTEM_PROMPT = """You write titles, descriptions, and hashtags for BRAINFORGE \
short-form videos (YouTube Shorts + TikTok). Titles must be punchy, hook-style, under \
70 characters, and create curiosity (e.g. "He Built a SUPERCAR... Out of a Watermelon?!"). \
Descriptions are 1-3 sentences plus a short call-to-action. Provide separate hashtag \
lists tuned for each platform's discovery algorithm: include #shorts for YouTube and \
#fyp for TikTok, plus relevant niche/trend tags. Also provide a plain (no '#') list of \
YouTube video tags/keywords."""

METADATA_TOOL = {
    "name": "submit_metadata",
    "description": "Submit title/description/hashtags/tags for the video.",
    "input_schema": {
        "type": "object",
        "required": ["title", "description", "hashtags", "tags"],
        "properties": {
            "title": {
                "type": "string",
                "description": "Hook-style title, under 70 characters.",
            },
            "description": {
                "type": "string",
                "description": "1-3 sentence description with a short call-to-action.",
            },
            "hashtags": {
                "type": "object",
                "required": ["youtube", "tiktok"],
                "properties": {
                    "youtube": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Hashtags including '#shorts', each starting with '#'.",
                    },
                    "tiktok": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Hashtags including '#fyp', each starting with '#'.",
                    },
                },
            },
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Plain YouTube video tags/keywords, no '#' prefix.",
            },
        },
    },
}


def _client():
    api_key = require_env("ANTHROPIC_API_KEY")
    from anthropic import Anthropic

    return Anthropic(api_key=api_key)


def _model() -> str:
    return get_env("ANTHROPIC_MODEL", DEFAULT_MODEL)


def _tool_input(response, tool_name: str) -> dict:
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == tool_name:
            return block.input
    raise ValueError(f"Model response did not include a '{tool_name}' tool call.")


def generate_script(concept: str, slug: str = None) -> dict:
    """Generate the 8-scene shot list for `concept` and write script.json.

    Returns the script dict: {concept, slug, created_at, character, scenes: [...]}.
    """
    slug = slug or slugify(concept)
    character = get_character_description()
    client = _client()

    response = client.messages.create(
        model=_model(),
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        tools=[SCRIPT_TOOL],
        tool_choice={"type": "tool", "name": "submit_shot_list"},
        messages=[
            {
                "role": "user",
                "content": (
                    f"CONCEPT: {concept}\n\n"
                    f"CHARACTER:\n{character}\n\n"
                    "Generate the 8-scene shot list now."
                ),
            }
        ],
    )

    tool_input = _tool_input(response, "submit_shot_list")
    scenes = tool_input["scenes"]
    if len(scenes) != NUM_SCENES:
        raise ValueError(f"Expected {NUM_SCENES} scenes, model returned {len(scenes)}.")

    scenes = sorted(scenes, key=lambda s: s["scene_number"])
    for scene in scenes:
        scene.setdefault("duration_seconds", SCENE_DURATION_SECONDS)

    script_data = {
        "concept": concept,
        "slug": slug,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "character": character,
        "scenes": scenes,
    }

    pdir = project_dir(slug)
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "script.json").write_text(json.dumps(script_data, indent=2), encoding="utf-8")
    return script_data


def generate_metadata(script_data: dict, concept: str = None) -> dict:
    """Generate title/description/hashtags/tags for a finished video.

    Does not write to disk; callers should save the result as meta.json.
    """
    concept = concept or script_data["concept"]
    client = _client()

    scene_summaries = "\n".join(
        f"Scene {s['scene_number']}: {s['motion_prompt']}" for s in script_data["scenes"]
    )

    response = client.messages.create(
        model=_model(),
        max_tokens=1024,
        system=METADATA_SYSTEM_PROMPT,
        tools=[METADATA_TOOL],
        tool_choice={"type": "tool", "name": "submit_metadata"},
        messages=[
            {
                "role": "user",
                "content": (
                    f"CONCEPT: {concept}\n\n"
                    f"SCENES:\n{scene_summaries}\n\n"
                    "Generate the metadata now."
                ),
            }
        ],
    )

    metadata = _tool_input(response, "submit_metadata")
    if len(metadata["title"]) > 70:
        metadata["title"] = metadata["title"][:70].rstrip()
    return metadata


if __name__ == "__main__":
    import sys

    concept = " ".join(sys.argv[1:]) or "peg man builds a supercar out of a giant watermelon"
    print(f"Generating script for: {concept!r}\n")
    script_data = generate_script(concept)
    print(json.dumps(script_data, indent=2))

    print("\nGenerating metadata...\n")
    meta = generate_metadata(script_data)
    print(json.dumps(meta, indent=2))
