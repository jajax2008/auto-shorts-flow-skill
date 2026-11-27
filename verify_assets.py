#!/usr/bin/env python3
"""verify_assets.py - pre-flight and post-render checks for a shorts run.

Two stages:

  --stage images   Every frame_1..4.png exists, is a non-empty, non-corrupted,
                   decodable image with a 9:16 portrait aspect ratio.
  --stage final    final_video.mp4 exists, is non-empty, has a valid video
                   stream AND an audio stream, and lasts <= 30.0 seconds.

Exit codes: 0 = all checks passed, 1 = at least one check failed,
            2 = bad usage / missing tooling.

Usage:
    python verify_assets.py --stage images --project projects/2026-01-31_lemon-hack
    python verify_assets.py --stage final  --project projects/2026-01-31_lemon-hack
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

EXPECTED_FRAMES = 4
FRAME_TEMPLATE = "frame_{index}.png"

TARGET_RATIO = 9.0 / 16.0          # 0.5625
RATIO_TOLERANCE = 0.02             # absolute deviation on w/h
MIN_IMAGE_EDGE = 540               # warn below this (720x1280 is the usual minimum)
MAX_DURATION = 30.0
TARGET_WIDTH = 1080
TARGET_HEIGHT = 1920

FFPROBE = "ffprobe"


# --------------------------------------------------------------------------- #
# Output helpers
# --------------------------------------------------------------------------- #

PASS = "[PASS]"
FAIL = "[FAIL]"
WARN = "[WARN]"


def ok(message: str) -> None:
    print(f"{PASS} {message}", flush=True)


def err(message: str) -> None:
    print(f"{FAIL} {message}", flush=True)


def warn(message: str) -> None:
    print(f"{WARN} {message}", flush=True)


def info(message: str) -> None:
    print(f"[INFO] {message}", flush=True)


# --------------------------------------------------------------------------- #
# Generic checks
# --------------------------------------------------------------------------- #


def check_file(path: Path, label: str) -> bool:
    """Exists, is a file, and is non-empty."""
    if not path.exists():
        err(f"{label} is missing: {path}")
        return False
    if not path.is_file():
        err(f"{label} is not a file: {path}")
        return False
    size = path.stat().st_size
    if size <= 0:
        err(f"{label} is empty (0 bytes): {path}")
        return False
    ok(f"{label} exists ({size:,} bytes) - {path.name}")
    return True


def ffprobe_json(path: Path) -> dict | None:
    try:
        proc = subprocess.run(
            [
                FFPROBE,
                "-v",
                "error",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        err("ffprobe was not found on PATH. Install FFmpeg and reopen your terminal.")
        return None
    except OSError as exc:
        err(f"Could not run ffprobe: {exc}")
        return None

    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").strip().splitlines()[-6:])
        err(f"ffprobe could not read {path.name}: {tail}")
        return None
    try:
        return json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        err(f"ffprobe returned invalid JSON for {path.name}")
        return None


def stream_duration(info: dict) -> float:
    try:
        duration = float(info.get("format", {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration > 0:
        return duration
    durations = []
    for stream in info.get("streams", []):
        try:
            durations.append(float(stream.get("duration") or 0.0))
        except (TypeError, ValueError):
            continue
    return max(durations, default=0.0)


# --------------------------------------------------------------------------- #
# Stage: images
# --------------------------------------------------------------------------- #


def verify_images(project: Path) -> bool:
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        err("Pillow is not installed. Run: pip install -r requirements.txt")
        return False

    image_dir = project / "images"
    if not image_dir.is_dir():
        err(f"Images folder is missing: {image_dir}")
        return False

    passed = True
    for index in range(1, EXPECTED_FRAMES + 1):
        name = FRAME_TEMPLATE.format(index=index)
        path = image_dir / name

        if not check_file(path, f"Frame {index} ({name})"):
            passed = False
            continue

        try:
            with Image.open(path) as image:
                image.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            err(f"{name} is not a valid/decodeable image (corrupted?): {exc}")
            passed = False
            continue

        # verify() consumes the file object, so reopen to read real pixels.
        try:
            with Image.open(path) as image:
                image.load()
                width, height = image.size
                image_format = image.format or "?"
                image_mode = image.mode
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            err(f"{name} could not be decoded (truncated file?): {exc}")
            passed = False
            continue

        if width <= 0 or height <= 0:
            err(f"{name} has invalid dimensions: {width}x{height}")
            passed = False
            continue

        if height <= width:
            err(
                f"{name} is {width}x{height} - not vertical/portrait. "
                "Regenerate it as 9:16."
            )
            passed = False
            continue

        ratio = width / height
        deviation = abs(ratio - TARGET_RATIO)
        if deviation > RATIO_TOLERANCE:
            err(
                f"{name} is {width}x{height} (w/h={ratio:.4f}); expected 9:16 "
                f"(w/h={TARGET_RATIO:.4f}, tolerance +/-{RATIO_TOLERANCE}). "
                "Regenerate it as a vertical 9:16 frame."
            )
            passed = False
            continue

        ok(
            f"{name} is a valid {image_format} {width}x{height} "
            f"({image_mode}, w/h={ratio:.4f}) - 9:16"
        )
        if min(width, height) < MIN_IMAGE_EDGE:
            warn(
                f"{name} is small ({width}x{height}); "
                f"ideally at least {int(MIN_IMAGE_EDGE * 9 / 16)}x{MIN_IMAGE_EDGE}."
            )

    if passed:
        ok(f"All {EXPECTED_FRAMES} frames are present and valid 9:16 images.")
    else:
        err(f"Image verification failed. Fix the files above, then re-run this stage.")
    return passed


# --------------------------------------------------------------------------- #
# Stage: final
# --------------------------------------------------------------------------- #


def verify_final(project: Path, max_duration: float) -> bool:
    if shutil.which(FFPROBE) is None:
        err("ffprobe was not found on PATH. Install FFmpeg and reopen your terminal.")
        return False

    output = project / "final_video.mp4"
    if not check_file(output, "Final video (final_video.mp4)"):
        return False

    data = ffprobe_json(output)
    if data is None:
        return False

    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    passed = True
    if video is None:
        err("final_video.mp4 has no video stream.")
        passed = False
    else:
        width = int(video.get("width") or 0)
        height = int(video.get("height") or 0)
        ok(
            f"Video stream found: {video.get('codec_name', '?')} {width}x{height} "
            f"@ {video.get('avg_frame_rate', '?')} fps, {video.get('pix_fmt', '?')}"
        )
        if width and height:
            ratio = width / height
            if abs(ratio - TARGET_RATIO) > RATIO_TOLERANCE:
                warn(
                    f"Video is {width}x{height}, not 9:16 "
                    f"({TARGET_WIDTH}x{TARGET_HEIGHT} expected)."
                )
            elif (width, height) != (TARGET_WIDTH, TARGET_HEIGHT):
                info(f"Resolution {width}x{height} is 9:16 but not {TARGET_WIDTH}x{TARGET_HEIGHT}.")

    if audio is None:
        err("final_video.mp4 has no audio stream - the voiceover is missing.")
        passed = False
    else:
        ok(
            f"Audio stream found: {audio.get('codec_name', '?')} "
            f"{audio.get('sample_rate', '?')} Hz, {audio.get('channels', '?')} ch"
        )

    duration = stream_duration(data)
    if duration <= 0 or not math.isfinite(duration):
        err("Could not determine the final video duration.")
        passed = False
    elif duration > max_duration + 1e-6:
        err(
            f"Final video is {duration:.3f}s, which exceeds the {max_duration:.1f}s limit. "
            "Shorten the script or speed up the audio, then re-run assemble.py."
        )
        passed = False
    else:
        ok(f"Duration {duration:.3f}s is within the {max_duration:.1f}s limit.")

    if passed:
        ok("Final video passed all checks (streams + duration).")
    else:
        err("Final verification failed. Fix the issue above, then re-run assemble.py.")
    return passed


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verify images or the final video for an auto-shorts run.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--stage",
        required=True,
        choices=("images", "final"),
        help="which stage to verify",
    )
    parser.add_argument(
        "--project",
        required=True,
        help="run folder, e.g. projects/2026-01-31_lemon-hack",
    )
    parser.add_argument(
        "--max-duration",
        type=float,
        default=MAX_DURATION,
        help="maximum allowed final duration in seconds",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    project = Path(args.project).expanduser()
    if not project.is_dir():
        err(f"Project folder not found: {project}")
        return 2
    project = project.resolve()

    info(f"Stage '{args.stage}' - project {project}")

    if args.stage == "images":
        return 0 if verify_images(project) else 1

    if args.max_duration > 30.0:
        err("--max-duration cannot exceed 30.0 seconds for this pipeline.")
        return 2
    return 0 if verify_final(project, args.max_duration) else 1


if __name__ == "__main__":
    raise SystemExit(main())
