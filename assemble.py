#!/usr/bin/env python3
"""assemble.py - final sync, single-word captions and FFmpeg render.

Pipeline
--------
1. Read ``projects/<run>/voiceover.wav`` and ``projects/<run>/timestamps.json``.
2. If the voiceover is longer than 29.5s, speed it up with FFmpeg ``atempo``
   (never more than 1.10x) and scale every timestamp to the new timeline.
3. Strip native audio from ``clips/clip_1..4.mp4`` (``-an``).
4. Time-warp each clip with ``setpts`` so it lasts exactly as long as the
   spoken duration of its narrative beat.
5. Normalise every clip to 1080x1920, 30fps, yuv420p (concat-safe).
6. Write an ``.ass`` track: one word at a time, ALL CAPS, bold, white with a
   thick black outline, lower-centre (Alignment=2, MarginV=280).
7. Concat the 4 clips, burn the captions, merge the cloned voice, hard-cap the
   output at 30s, and write ``projects/<run>/final_video.mp4``.

Exit status: 0 on success, non-zero with a readable message on failure.

Usage:
    python assemble.py --project projects/2026-01-31_lemon-hack
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

VIDEO_W = 1080
VIDEO_H = 1920
FPS = 30

AUDIO_SOFT_LIMIT = 29.5   # speed up above this
MAX_TEMPO = 1.10          # never distort the voice more than 10%
MIN_WORD_SECONDS = 0.08   # a caption must be on screen long enough to read
MAX_WORD_CHARS = 16       # longer words get horizontally squeezed via \fscx
BEAT_LABELS = ("Hook", "Action 1", "Action 2", "Visual Payoff")
BEAT_SPLITS = (0.30, 0.55, 0.80)
TEMP_PREFIX = ".assemble_"
AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac")

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"


class AssemblyError(RuntimeError):
    """A user-facing failure with an actionable message."""


# --------------------------------------------------------------------------- #
# Shell helpers
# --------------------------------------------------------------------------- #


def log(message: str) -> None:
    print(f"[assemble] {message}", flush=True)


def run(cmd: list[str], cwd: Path | None = None) -> str:
    """Run a command, return stdout, raise AssemblyError with stderr on failure."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise AssemblyError(
            f"`{cmd[0]}` was not found on PATH. Install FFmpeg and reopen your terminal."
        ) from exc
    except OSError as exc:
        raise AssemblyError(f"Could not run `{cmd[0]}`: {exc}") from exc

    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout or "").strip().splitlines()[-12:])
        raise AssemblyError(
            f"Command failed ({proc.returncode}): {' '.join(cmd[:6])} ...\n{tail}"
        )
    return proc.stdout or ""


def require_tools() -> None:
    missing = [tool for tool in (FFMPEG, FFPROBE) if shutil.which(tool) is None]
    if missing:
        raise AssemblyError(
            f"Missing required tool(s): {', '.join(missing)}. "
            "Install FFmpeg (with libass) and make sure it is on PATH."
        )


def require_filters(names: tuple[str, ...]) -> None:
    output = run([FFMPEG, "-hide_banner", "-filters"])
    available = {line.split()[1] for line in output.splitlines() if len(line.split()) > 2}
    missing = [name for name in names if name not in available]
    if missing:
        raise AssemblyError(
            "This FFmpeg build is missing filter(s): "
            + ", ".join(missing)
            + ". You need a build with libass (for `ass`) and atempo support."
        )


def ffprobe_json(path: Path) -> dict:
    raw = run(
        [
            FFPROBE,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
    )
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise AssemblyError(f"ffprobe returned invalid JSON for {path.name}") from exc


def media_duration(path: Path) -> float:
    data = ffprobe_json(path)
    try:
        duration = float(data.get("format", {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        durations = []
        for stream in data.get("streams", []):
            try:
                durations.append(float(stream.get("duration") or 0.0))
            except (TypeError, ValueError):
                continue
        duration = max(durations, default=0.0)
    if duration <= 0:
        raise AssemblyError(f"Could not read a duration for {path} (is the file corrupt?)")
    return duration


# --------------------------------------------------------------------------- #
# Inputs
# --------------------------------------------------------------------------- #


def find_voiceover(project: Path) -> Path:
    preferred = project / "voiceover.wav"
    if preferred.is_file() and preferred.stat().st_size > 0:
        return preferred
    candidates = sorted(
        p
        for p in project.glob("voiceover.*")
        if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES and p.stat().st_size > 0
    )
    if candidates:
        return candidates[0]
    raise AssemblyError(
        f"No voiceover found in {project}. Expected voiceover.wav "
        "(see AGENTS.md Phase 3: VoiceStudio voice cloning)."
    )


def find_clips(project: Path) -> list[Path]:
    clip_dir = project / "clips"
    if not clip_dir.is_dir():
        raise AssemblyError(f"Missing clips folder: {clip_dir}. Run AGENTS.md Phase 4 first.")

    def sort_key(path: Path) -> tuple[int, str]:
        digits = "".join(ch for ch in path.stem if ch.isdigit())
        return (int(digits) if digits else 10**9, path.name)

    clips = sorted(
        (p for p in clip_dir.glob("clip_*.mp4") if p.is_file() and p.stat().st_size > 0),
        key=sort_key,
    )
    if len(clips) < 4:
        raise AssemblyError(
            f"Expected 4 clips in {clip_dir}, found {len(clips)}. "
            "Generate clip_1.mp4 through clip_4.mp4 with Google Flow first."
        )
    if len(clips) > 4:
        log(f"Found {len(clips)} clips; using the first 4 in numeric order.")
        clips = clips[:4]
    return clips


def load_timestamps(project: Path) -> dict:
    path = project / "timestamps.json"
    if not path.is_file():
        raise AssemblyError(
            f"Missing {path}. Run local Whisper word-level transcription "
            "(AGENTS.md Phase 3) before assembling."
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AssemblyError(f"timestamps.json is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise AssemblyError("timestamps.json must be a JSON object with a `words` list.")
    return data


def parse_words(data: dict) -> list[dict]:
    raw = data.get("words")
    if not isinstance(raw, list) or not raw:
        raise AssemblyError(
            "timestamps.json has no `words` list. Re-run the Whisper transcription step."
        )

    words: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        token = str(item.get("word", "")).strip()
        if not token:
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(start) or not math.isfinite(end):
            continue
        start = max(0.0, start)
        end = max(start + MIN_WORD_SECONDS, end)
        words.append({"word": token, "start": start, "end": end})

    if not words:
        raise AssemblyError("timestamps.json contains no usable word timestamps.")

    words.sort(key=lambda w: (w["start"], w["end"]))
    # Repair overlaps / non-monotonic timings from the ASR model.
    for index in range(1, len(words)):
        if words[index]["start"] < words[index - 1]["start"]:
            words[index]["start"] = words[index - 1]["start"]
        if words[index]["end"] <= words[index - 1]["start"]:
            words[index]["end"] = words[index]["start"] + MIN_WORD_SECONDS
    return words


def derive_beats(words: list[dict], duration: float) -> list[dict]:
    """Split the transcript into 4 contiguous beats at 30% / 55% / 80%."""
    count = len(words)
    starts = [0.0]
    for fraction in BEAT_SPLITS:
        idx = min(count - 1, int(count * fraction))
        starts.append(words[idx]["start"])
    starts.append(max(duration, words[-1]["end"]))

    beats: list[dict] = []
    for index, label in enumerate(BEAT_LABELS):
        start = starts[index]
        end = starts[index + 1]
        beats.append(
            {
                "index": index + 1,
                "label": label,
                "start": max(0.0, start),
                "end": max(start + 0.2, end),
            }
        )
    return beats


def parse_beats(data: dict, words: list[dict], audio_duration: float) -> list[dict]:
    raw = data.get("beats")
    beats: list[dict] = []
    if isinstance(raw, list) and len(raw) == 4:
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                beats = []
                break
            try:
                start = float(item.get("start"))
                end = float(item.get("end"))
            except (TypeError, ValueError):
                beats = []
                break
            if not (math.isfinite(start) and math.isfinite(end)) or end <= start:
                beats = []
                break
            label = str(item.get("label") or BEAT_LABELS[index])
            beats.append(
                {
                    "index": index + 1,
                    "label": label,
                    "start": max(0.0, start),
                    "end": end,
                }
            )
        if beats and any(b["end"] - b["start"] < 0.2 for b in beats):
            log("Beat durations are degenerate; deriving beats from word timings instead.")
            beats = []

    if not beats:
        log("No usable `beats` in timestamps.json; deriving 4 beats from word timings.")
        beats = derive_beats(words, audio_duration)

    # Contiguous timeline: beat N ends where beat N+1 starts, beat 1 starts at 0.
    beats[0]["start"] = 0.0
    for index in range(1, 4):
        if beats[index]["start"] < beats[index - 1]["start"] + 0.2:
            beats[index]["start"] = beats[index - 1]["start"] + 0.2
    for index in range(3):
        beats[index]["end"] = beats[index + 1]["start"]
    beats[3]["end"] = max(beats[3]["end"], audio_duration)
    if beats[3]["end"] <= beats[3]["start"] + 0.2:
        beats[3]["end"] = beats[3]["start"] + 0.2
    return beats


def scale_timeline(words: list[dict], beats: list[dict], factor: float) -> None:
    """Multiply all timings by ``factor`` (1 / atempo) in place."""
    for word in words:
        word["start"] *= factor
        word["end"] *= factor
    for beat in beats:
        beat["start"] *= factor
        beat["end"] *= factor


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #


def fit_audio(source: Path, work: Path, duration: float) -> tuple[Path, float, float]:
    """Return (audio_path, tempo, scaled_duration).

    Speeds the voice up with atempo if it is longer than AUDIO_SOFT_LIMIT, capped
    at MAX_TEMPO; the caller scales timestamps by ``1 / tempo``.
    """
    if duration <= AUDIO_SOFT_LIMIT:
        log(f"Voiceover is {duration:.2f}s - no speed-up needed.")
        return source, 1.0, duration

    tempo = min(MAX_TEMPO, duration / AUDIO_SOFT_LIMIT)
    tempo = max(1.0, round(tempo, 6))
    target = work / "voiceover_fit.wav"
    log(
        f"Voiceover is {duration:.2f}s - applying atempo={tempo:.4f} "
        f"to fit inside {AUDIO_SOFT_LIMIT}s."
    )
    run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-vn",
            "-filter:a",
            f"atempo={tempo:.6f}",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(target),
        ]
    )
    fitted = media_duration(target)
    log(f"Fitted voiceover: {fitted:.2f}s")
    if fitted > 30.0:
        log(
            "WARNING: the voiceover is still over 30s after the maximum speed-up. "
            "The render will be hard-capped, so shorten the script for a clean result."
        )
    return target, tempo, fitted


# --------------------------------------------------------------------------- #
# Captions
# --------------------------------------------------------------------------- #

ASS_HEADER = """[Script Info]
; Generated by assemble.py - do not edit while a render is running.
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Viral,{font},{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,4,2,2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    centis = int(round(seconds * 100))
    hours, centis = divmod(centis, 360000)
    minutes, centis = divmod(centis, 6000)
    secs, centis = divmod(centis, 100)
    return f"{hours:d}:{minutes:02d}:{secs:02d}.{centis:02d}"


def escape_ass_text(text: str) -> str:
    text = " ".join(text.split())
    text = text.replace("\\", "/").replace("{", "(").replace("}", ")")
    return text.upper()


def build_captions(
    words: list[dict],
    destination: Path,
    font: str,
    font_size: int,
    margin_v: int,
    hard_limit: float,
) -> int:
    lines = [
        ASS_HEADER.format(
            width=VIDEO_W,
            height=VIDEO_H,
            font=font,
            size=font_size,
            margin_v=margin_v,
        )
    ]
    events = 0
    previous_end = 0.0

    for index, word in enumerate(words):
        text = escape_ass_text(str(word["word"]))
        if not text:
            continue

        start = max(0.0, float(word["start"]), previous_end)
        end = max(float(word["end"]), start + MIN_WORD_SECONDS)

        # Hold each word until the next one starts (keeps the frame filled),
        # but never past the next word's start + a small tail.
        if index + 1 < len(words):
            next_start = max(float(words[index + 1]["start"]), start + MIN_WORD_SECONDS)
            end = max(end, min(next_start, start + 0.6))
            end = min(end, next_start) if next_start > start else end
        else:
            end = min(max(end, start + 0.25), hard_limit - 0.05)

        end = min(end, hard_limit - 0.05)
        if end <= start:
            continue

        scale = 100
        if len(text) > MAX_WORD_CHARS:
            scale = max(55, int(round(100 * MAX_WORD_CHARS / len(text))))

        prefix = f"{{\\fscx{scale}\\fscy{scale}}}" if scale < 100 else ""
        lines.append(
            f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Viral,,0,0,0,,{prefix}{text}"
        )
        events += 1
        previous_end = end

    if events == 0:
        raise AssemblyError("Could not build any caption events from the word timestamps.")

    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return events


# --------------------------------------------------------------------------- #
# Video
# --------------------------------------------------------------------------- #


def normalise_clip(
    source: Path,
    destination: Path,
    target_seconds: float,
    crf: int,
    preset: str,
) -> float:
    """Time-warp + letterbox-crop a clip to exactly target_seconds at 1080x1920."""
    native = media_duration(source)
    raw_ratio = target_seconds / native
    # Keep the warp sane so clips never turn into slideshows or time-lapse.
    ratio = min(max(raw_ratio, 0.25), 4.0)
    if abs(ratio - raw_ratio) > 1e-6:
        log(
            f"WARNING: {source.name} needs x{raw_ratio:.2f} to fill its beat; "
            f"capping at x{ratio:.2f}. The last frame is held to cover the difference."
        )

    filters = (
        f"setpts={ratio:.6f}*PTS,"
        f"fps={FPS},"
        f"scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={VIDEO_W}:{VIDEO_H},"
        f"setsar=1,"
        f"format=yuv420p"
    )
    run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-an",
            "-vf",
            filters,
            "-t",
            f"{target_seconds:.3f}",
            "-r",
            str(FPS),
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(destination),
        ]
    )
    actual = media_duration(destination)
    log(
        f"{source.name}: native {native:.2f}s -> beat {target_seconds:.2f}s "
        f"(setpts x{ratio:.3f}) -> rendered {actual:.2f}s"
    )
    return actual


def render_final(
    segments: list[Path],
    audio: Path,
    audio_seconds: float,
    captions: Path | None,
    output: Path,
    project: Path,
    duration_limit: float,
    crf: int,
    preset: str,
) -> None:
    concat_list = project / f"{TEMP_PREFIX}concat.txt"
    body = "\n".join(
        "file '" + str(segment.resolve()).replace("'", "'\\''") + "'" for segment in segments
    )
    concat_list.write_text(body + "\n", encoding="utf-8")

    # tpad clones the last frame for up to 2s so a slightly short beat chain never
    # ends before the voice does; -t then trims to the voice length (never the
    # other way round, which would leave a frozen silent tail).
    filters = "tpad=stop_mode=clone:stop_duration=2"
    if captions is not None:
        filters += f",ass={captions.name}"

    render_seconds = min(duration_limit, max(0.1, audio_seconds))

    cmd = [
        FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        concat_list.name,
        "-i",
        str(audio.resolve()),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-vf",
        filters,
        "-t",
        f"{render_seconds:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-r",
        str(FPS),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(output.resolve()),
    ]
    # Run from the project dir so the ass= filter argument needs no path escaping.
    run(cmd, cwd=project)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #


def assemble(args: argparse.Namespace) -> int:
    require_tools()
    require_filters(("atempo", "setpts", "concat", "ass") if not args.no_captions
                    else ("atempo", "setpts", "concat"))

    project = Path(args.project).expanduser()
    if not project.is_dir():
        raise AssemblyError(f"Project folder not found: {project}")
    project = project.resolve()

    output = Path(args.output).expanduser() if args.output else project / "final_video.mp4"
    if not output.is_absolute():
        output = (project / output).resolve()

    duration_limit = float(args.max_duration)
    if duration_limit <= 0 or duration_limit > 30.0:
        raise AssemblyError("--max-duration must be between 0 and 30.0 seconds.")

    log(f"Project: {project}")
    voiceover = find_voiceover(project)
    clips = find_clips(project)
    data = load_timestamps(project)

    words = parse_words(data)
    audio_duration = media_duration(voiceover)
    beats = parse_beats(data, words, audio_duration)
    log(f"Loaded {len(words)} words, {len(beats)} beats, audio {audio_duration:.2f}s")

    work = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=str(project)))
    try:
        # -------- 1. Fit the voice inside 29.5s --------
        fitted_audio, tempo, fitted_duration = fit_audio(voiceover, work, audio_duration)
        if tempo != 1.0:
            scale_timeline(words, beats, 1.0 / tempo)

        # -------- 2. Beat durations == clip targets --------
        targets = []
        for beat in beats:
            target = beat["end"] - beat["start"]
            if target <= 0.2:
                raise AssemblyError(
                    f"Beat {beat['index']} ({beat['label']}) has a non-positive duration."
                )
            targets.append(target)
        total_beats = sum(targets)
        log(
            "Beat durations: "
            + " | ".join(
                f"{beat['label']} {target:.2f}s" for beat, target in zip(beats, targets)
            )
            + f" (total {total_beats:.2f}s)"
        )

        # -------- 3. Captions from word timestamps --------
        captions_path: Path | None = None
        if args.no_captions:
            log("Captions disabled (--no-captions).")
        else:
            captions_path = project / "captions.ass"
            events = build_captions(
                words,
                captions_path,
                args.font,
                args.font_size,
                args.margin_v,
                min(duration_limit, fitted_duration + 0.5),
            )
            log(f"Wrote {captions_path.name} with {events} single-word events.")

        # -------- 4. Normalise each clip to its beat --------
        segments: list[Path] = []
        for index, (clip, target) in enumerate(zip(clips, targets), start=1):
            segment = work / f"seg_{index}.mp4"
            normalise_clip(clip, segment, target, args.crf, args.preset)
            segments.append(segment)

        # -------- 5. Concat + burn + mux + hard cap --------
        log("Rendering final video ...")
        render_final(
            segments,
            fitted_audio,
            fitted_duration,
            captions_path,
            output,
            project,
            duration_limit,
            args.crf,
            args.preset,
        )

        if not output.is_file() or output.stat().st_size == 0:
            raise AssemblyError("FFmpeg reported success but the output file is empty.")

        info = ffprobe_json(output)
        streams = info.get("streams", [])
        has_video = any(s.get("codec_type") == "video" for s in streams)
        has_audio = any(s.get("codec_type") == "audio" for s in streams)
        final_duration = float(info.get("format", {}).get("duration") or 0.0)

        if not has_video or not has_audio:
            raise AssemblyError("Final video is missing a video and/or audio stream.")
        if final_duration > 30.0 + 1e-6:
            raise AssemblyError(
                f"Final video is {final_duration:.2f}s, which exceeds the 30.0s hard cap."
            )

        video_stream = next(s for s in streams if s.get("codec_type") == "video")
        size_mb = output.stat().st_size / (1024 * 1024)
        log("")
        log("=" * 62)
        log("DONE")
        log(f"  file      : {output}")
        log(
            f"  video     : {video_stream.get('width')}x{video_stream.get('height')} "
            f"{video_stream.get('codec_name')} @ {video_stream.get('avg_frame_rate')}"
        )
        log(f"  duration  : {final_duration:.2f}s (limit {duration_limit:.1f}s)")
        log(f"  size      : {size_mb:.2f} MB")
        log(f"  captions  : {'none' if captions_path is None else captions_path.name}")
        log(f"  audio     : {fitted_audio.name} (atempo x{tempo:.3f})")
        log("=" * 62)
        log(f'Next: python verify_assets.py --stage final --project "{project}"')
        return 0

    finally:
        if args.keep_temp:
            log(f"Kept intermediate files in {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
        concat_stub = project / f"{TEMP_PREFIX}concat.txt"
        if concat_stub.exists():
            concat_stub.unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sync 4 Flow clips to a cloned voiceover and burn single-word captions.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--project", required=True, help="run folder, e.g. projects/2026-01-31_slug")
    parser.add_argument("--output", default=None, help="output file (default <project>/final_video.mp4)")
    parser.add_argument("--font", default="Arial Black", help="caption font family")
    parser.add_argument("--font-size", type=int, default=96, help="caption font size")
    parser.add_argument("--margin-v", type=int, default=280, help="caption distance from bottom")
    parser.add_argument("--crf", type=int, default=18, help="x264 quality (lower = better)")
    parser.add_argument("--preset", default="medium", help="x264 preset")
    parser.add_argument(
        "--max-duration",
        type=float,
        default=30.0,
        help="hard duration cap in seconds (cannot exceed 30.0)",
    )
    parser.add_argument("--no-captions", action="store_true", help="skip burned captions")
    parser.add_argument("--keep-temp", action="store_true", help="keep intermediate files")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return assemble(args)
    except AssemblyError as exc:
        print(f"\n[assemble] ERROR: {exc}\n", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[assemble] Cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
