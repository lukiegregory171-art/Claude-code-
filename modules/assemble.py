"""ffmpeg-based assembly of final.mp4 + thumbnail for BRAINFORGE (Phase 2).

Takes the 8 generated clips in projects/<slug>/clips/, normalises each to
1080x1920 @ 30fps, concatenates them in order, mixes in a royalty-free
background track from assets/audio/, and writes:

    projects/<slug>/final.mp4
    projects/<slug>/thumbnail.jpg   (frame 1 of final.mp4)

Standalone test (after populating projects/<slug>/clips/ with 8 mp4s, e.g.
via `HIGGSFIELD_MOCK=true python -m modules.higgsfield`):
    python -m modules.assemble <slug>
"""

import random
import subprocess
from pathlib import Path

from modules.common import NUM_SCENES, AUDIO_DIR, project_dir

TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920
TARGET_FPS = 30


class AssemblyError(Exception):
    """Raised for any ffmpeg/assembly failure."""


def _check_ffmpeg() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run([binary, "-version"], capture_output=True, check=True)
        except (FileNotFoundError, subprocess.CalledProcessError) as exc:
            raise AssemblyError(
                f"'{binary}' not found. Install ffmpeg and ensure it's on your PATH."
            ) from exc


def _run_ffmpeg(args: list) -> None:
    cmd = ["ffmpeg", "-y", "-loglevel", "error"] + args
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssemblyError(f"ffmpeg failed: {' '.join(cmd)}\n{result.stderr}")


def _has_audio_stream(src: Path) -> bool:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-select_streams", "a",
            "-show_entries", "stream=index",
            "-of", "csv=p=0",
            str(src),
        ],
        capture_output=True, text=True,
    )
    return bool(result.stdout.strip())


def _normalize_clip(src: Path, dest: Path) -> None:
    vf = (
        f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={TARGET_WIDTH}:{TARGET_HEIGHT},fps={TARGET_FPS}"
    )
    base_args = [
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "44100", "-ac", "2",
    ]

    if _has_audio_stream(src):
        _run_ffmpeg(["-i", str(src), *base_args, str(dest)])
    else:
        _run_ffmpeg([
            "-i", str(src),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-map", "0:v", "-map", "1:a",
            *base_args,
            "-shortest",
            str(dest),
        ])


def _pick_audio_track() -> Path | None:
    tracks = []
    for pattern in ("*.mp3", "*.wav", "*.m4a", "*.aac"):
        tracks.extend(sorted(AUDIO_DIR.glob(pattern)))
    return random.choice(tracks) if tracks else None


def assemble_video(slug: str) -> Path:
    """Build projects/<slug>/final.mp4 and thumbnail.jpg. Returns the final.mp4 path."""
    _check_ffmpeg()

    pdir = project_dir(slug)
    clips_dir = pdir / "clips"
    clips = sorted(clips_dir.glob("scene_*.mp4"))
    if len(clips) != NUM_SCENES:
        raise AssemblyError(
            f"Expected {NUM_SCENES} clips in {clips_dir}, found {len(clips)}: "
            f"{[c.name for c in clips]}"
        )

    norm_dir = pdir / "clips_normalized"
    norm_dir.mkdir(parents=True, exist_ok=True)
    normalized = []
    for clip in clips:
        out = norm_dir / clip.name
        _normalize_clip(clip, out)
        normalized.append(out)

    concat_list = pdir / "concat_list.txt"
    with open(concat_list, "w", encoding="utf-8") as f:
        for clip in normalized:
            f.write(f"file '{clip.resolve()}'\n")

    concatenated = pdir / "concatenated.mp4"
    _run_ffmpeg([
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy",
        str(concatenated),
    ])

    final = pdir / "final.mp4"
    audio_track = _pick_audio_track()
    if audio_track is not None:
        _run_ffmpeg([
            "-i", str(concatenated),
            "-stream_loop", "-1", "-i", str(audio_track),
            "-filter_complex",
            "[0:a]volume=0.25[a0];[1:a]volume=0.9[a1];"
            "[a0][a1]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-shortest",
            str(final),
        ])
    else:
        concatenated.replace(final)

    thumbnail = pdir / "thumbnail.jpg"
    _run_ffmpeg([
        "-i", str(final),
        "-vframes", "1",
        "-q:v", "2",
        str(thumbnail),
    ])

    return final


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("usage: python -m modules.assemble <slug>")
        raise SystemExit(1)

    final_path = assemble_video(sys.argv[1])
    print(f"wrote {final_path}")
    print(f"wrote {final_path.parent / 'thumbnail.jpg'}")
