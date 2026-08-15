"""
FFmpeg-based video rendering.

Responsibilities: cut a segment, reframe it to the target aspect ratio, burn in
captions, and produce a poster thumbnail.

Design notes:
  - Seeking uses input-side `-ss` (fast) combined with `-accurate_seek` so cuts
    land on the right frame without decoding from zero.
  - Reframing is content-aware: instead of a blind centre crop we detect where
    the action is (via FFmpeg's cropdetect on sampled frames) and bias the crop
    window toward it. Falls back to centre when detection is inconclusive.
  - Captions are burned via an ASS subtitle file (see services/captions.py),
    which avoids drawtext's escaping pitfalls entirely.
"""
import json
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional

from app.core.config import settings
from app.services import captions as captions_mod
from app.services.storage import storage

logger = logging.getLogger(__name__)

# Aspect ratio → output dimensions. Must be even numbers for yuv420p.
ASPECT_RATIO_MAP: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "16:9": (1920, 1080),
    "4:5": (1080, 1350),
}

DEFAULT_ASPECT = "9:16"


class RenderError(RuntimeError):
    """Raised when FFmpeg fails to produce a usable output file."""


@dataclass
class VideoInfo:
    width: int
    height: int
    duration: float
    has_audio: bool
    fps: float


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def ffprobe_available() -> bool:
    return shutil.which("ffprobe") is not None


def require_ffmpeg() -> None:
    if not ffmpeg_available():
        raise RenderError(
            "FFmpeg is not installed or not on PATH. Install it from "
            "https://ffmpeg.org/download.html and restart the server."
        )


def probe_video(path: str) -> Optional[VideoInfo]:
    """Read stream metadata. Returns None if ffprobe is missing or fails."""
    if not ffprobe_available() or not os.path.exists(path):
        return None
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-print_format", "json",
                "-show_streams", "-show_format",
                path,
            ],
            capture_output=True, text=True, timeout=60, check=False,
        )
        if result.returncode != 0:
            logger.warning("ffprobe failed for %s: %s", path, result.stderr[-300:])
            return None
        data = json.loads(result.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
        logger.warning("ffprobe error for %s: %s", path, exc)
        return None

    video_stream = next(
        (s for s in data.get("streams", []) if s.get("codec_type") == "video"), None
    )
    if not video_stream:
        return None
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))

    try:
        duration = float(data.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        duration = 0.0

    fps = 30.0
    rate = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "30/1"
    try:
        num, _, den = rate.partition("/")
        if den and float(den) != 0:
            fps = float(num) / float(den)
    except (ValueError, ZeroDivisionError):
        pass

    return VideoInfo(
        width=int(video_stream.get("width") or 0),
        height=int(video_stream.get("height") or 0),
        duration=duration,
        has_audio=has_audio,
        fps=fps or 30.0,
    )


# ── Content-aware reframing ───────────────────────────────────────────────────

def _detect_content_center(
    source_path: str, start: float, duration: float, info: VideoInfo
) -> Optional[float]:
    """
    Estimate the horizontal centre of the interesting content, 0.0-1.0.

    Samples a few seconds of video through FFmpeg's `cropdetect`, which reports
    the bounding box of non-black content. For letterboxed/pillarboxed sources
    this correctly finds the real frame; for normal footage it returns the full
    width and we fall back to centre.

    Returns None when detection is unavailable or unhelpful.
    """
    if not ffmpeg_available() or info.width <= 0:
        return None

    sample_len = min(6.0, max(1.0, duration))
    sample_start = start + max(0.0, (duration - sample_len) / 2)

    try:
        result = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-nostats",
                "-ss", f"{sample_start:.3f}",
                "-i", source_path,
                "-t", f"{sample_len:.3f}",
                "-vf", "fps=2,cropdetect=limit=24:round=2:reset=0",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=90, check=False,
        )
    except subprocess.SubprocessError as exc:
        logger.debug("cropdetect sampling failed: %s", exc)
        return None

    # cropdetect logs lines like: crop=1280:536:0:92
    crops: list[tuple[int, int]] = []
    for line in result.stderr.splitlines():
        idx = line.rfind("crop=")
        if idx == -1:
            continue
        try:
            w, _h, x, _y = line[idx + 5:].strip().split(":")
            crops.append((int(w), int(x)))
        except (ValueError, IndexError):
            continue

    if not crops:
        return None

    # Use the median detection to shrug off single-frame outliers.
    crops.sort(key=lambda c: c[1])
    w, x = crops[len(crops) // 2]
    if w <= 0 or w >= info.width:
        return None  # Full width detected — no useful signal.

    center = (x + w / 2) / info.width
    return max(0.0, min(1.0, center))


def _build_reframe_filter(
    info: Optional[VideoInfo],
    target_w: int,
    target_h: int,
    mode: str,
    content_center: Optional[float],
) -> str:
    """
    Build the scale/crop/pad chain that fits the source into the target frame.

    Modes:
      crop  — fill the frame, cropping the overflow (default; no bars)
      blur  — fit the whole frame, filling the sides with a blurred copy
      fit   — fit the whole frame on solid black bars
    """
    if mode == "fit":
        return (
            f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black,"
            f"setsar=1"
        )

    if mode == "blur":
        # Blurred, zoomed copy behind the letterboxed original.
        return (
            f"split=2[bg][fg];"
            f"[bg]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},gblur=sigma=28,eq=brightness=-0.12[bgb];"
            f"[fg]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease[fgs];"
            f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1"
        )

    # Default: scale up so both dimensions cover the target, then crop.
    if content_center is None or info is None or info.width <= 0:
        crop_x = "(iw-ow)/2"
    else:
        # Where the subject sits in the *scaled* image, clamped so the crop
        # window never runs past an edge.
        crop_x = f"max(0\\,min(iw-ow\\,iw*{content_center:.4f}-ow/2))"

    return (
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h}:{crop_x}:(ih-oh)/2,"
        f"setsar=1"
    )


# ── Main render ───────────────────────────────────────────────────────────────

def render_clip(
    source_path: str,
    project_id: str,
    clip_id: str,
    start_time: float,
    end_time: float,
    aspect_ratio: str = DEFAULT_ASPECT,
    caption_segments: Optional[list] = None,
    caption_style: str = "default",
    burn_captions: bool = True,
    reframe_mode: str = "crop",
    hook_text: Optional[str] = None,
    progress_callback=None,
) -> dict:
    """
    Cut, reframe, caption, and encode a single clip.

    Returns {"output_path", "thumbnail_path", "width", "height", "duration"}.
    Raises RenderError on any failure — the caller marks the clip errored.
    """
    require_ffmpeg()

    if not source_path or not os.path.exists(source_path):
        raise RenderError("Source video file is missing.")

    duration = round(end_time - start_time, 3)
    if duration <= 0:
        raise RenderError("Clip end time must be after its start time.")

    info = probe_video(source_path)
    if info and info.duration > 0:
        # Clamp to the real media length so we never ask FFmpeg for empty tail.
        if start_time >= info.duration:
            raise RenderError("Clip starts after the end of the source video.")
        duration = round(min(duration, info.duration - start_time), 3)
        if duration <= 0.1:
            raise RenderError("Clip is too short to render.")

    out_dir = storage.project_outputs_dir(project_id)
    out_path = os.path.join(out_dir, f"{clip_id}.mp4")
    thumb_path = os.path.join(out_dir, f"{clip_id}_thumb.jpg")
    ass_path = os.path.join(out_dir, f"{clip_id}.ass")

    target_w, target_h = ASPECT_RATIO_MAP.get(aspect_ratio, ASPECT_RATIO_MAP[DEFAULT_ASPECT])

    # Only bother with content detection when we're actually cropping and the
    # aspect change is significant (e.g. 16:9 → 9:16).
    content_center = None
    if reframe_mode == "crop" and info and info.width and info.height:
        src_ar = info.width / info.height
        dst_ar = target_w / target_h
        if src_ar > dst_ar * 1.2 and settings.SMART_REFRAME:
            content_center = _detect_content_center(source_path, start_time, duration, info)
            if content_center is not None:
                logger.info("Smart reframe: content centre at %.2f", content_center)

    filters = [_build_reframe_filter(info, target_w, target_h, reframe_mode, content_center)]

    # Captions and the hook title share one ASS document — two styles, one
    # subtitles filter. `burn_captions` only governs the spoken-word captions;
    # a hook is an explicit title the user typed, so it renders either way.
    style = captions_mod.resolve_style(caption_style)
    hook = (hook_text or "").strip()
    wants_captions = bool(burn_captions and caption_segments)
    wrote_ass = False
    if wants_captions or hook:
        ass_doc = captions_mod.build_ass(
            segments=caption_segments if wants_captions else [],
            clip_start=start_time,
            clip_end=start_time + duration,
            width=target_w,
            height=target_h,
            style=style,
            hook_text=hook or None,
        )
        if ass_doc:
            captions_mod.write_ass_file(ass_doc, ass_path)
            wrote_ass = True
            filters.append(
                f"subtitles='{captions_mod.escape_filter_path(ass_path)}'"
            )
        else:
            logger.info("No caption words in range for clip %s — rendering clean.", clip_id)

    vf = ",".join(filters)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-accurate_seek",
        "-ss", f"{start_time:.3f}",
        "-i", source_path,
        "-t", f"{duration:.3f}",
        "-filter_complex", vf,
        "-c:v", "libx264",
        "-preset", settings.FFMPEG_PRESET,
        "-crf", str(settings.FFMPEG_CRF),
        "-profile:v", "high",
        "-level", "4.1",
        "-pix_fmt", "yuv420p",
        # Keyframe every 2s — required for smooth seeking in browsers.
        "-g", "60",
        "-movflags", "+faststart",
    ]

    if info and not info.has_audio:
        cmd += ["-an"]
    else:
        cmd += ["-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2"]

    cmd.append(out_path)

    logger.info(
        "Rendering clip %s [%.2fs → %.2fs, %s, %s]",
        clip_id, start_time, start_time + duration, aspect_ratio, style.name,
    )

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=settings.RENDER_TIMEOUT_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired as exc:
        _cleanup(out_path)
        raise RenderError(
            f"Rendering timed out after {settings.RENDER_TIMEOUT_SECONDS}s."
        ) from exc
    finally:
        if wrote_ass and not settings.KEEP_INTERMEDIATE_FILES:
            _cleanup(ass_path)

    if result.returncode != 0:
        _cleanup(out_path)
        raise RenderError(_friendly_ffmpeg_error(result.stderr))

    # Guard against FFmpeg exiting 0 with a truncated/empty file.
    if not os.path.exists(out_path) or os.path.getsize(out_path) < 1024:
        _cleanup(out_path)
        raise RenderError("FFmpeg produced an empty output file.")

    out_info = probe_video(out_path)
    if out_info is None or out_info.duration <= 0:
        _cleanup(out_path)
        raise RenderError("Rendered file is not a valid video.")

    generate_thumbnail(out_path, thumb_path, seek=min(1.0, out_info.duration / 3))

    return {
        "output_path": out_path,
        "thumbnail_path": thumb_path if os.path.exists(thumb_path) else None,
        "width": target_w,
        "height": target_h,
        "duration": out_info.duration,
    }


def _friendly_ffmpeg_error(stderr: str) -> str:
    """Surface the useful line from FFmpeg's output."""
    text = (stderr or "").strip()
    lowered = text.lower()
    if "no such file" in lowered:
        return "Source video file could not be opened."
    if "invalid data found" in lowered:
        return "Source video is corrupt or in an unsupported format."
    if "fontconfig" in lowered or "no default font" in lowered:
        return (
            "Caption rendering failed — no usable font found. "
            "Install a system font or set CAPTION_FONT to one that exists."
        )
    if "unable to parse option value" in lowered or "invalid argument" in lowered:
        return f"FFmpeg rejected the filter settings: {text[-200:]}"
    if "permission denied" in lowered:
        return "Permission denied writing the output file."
    tail = text[-300:] if text else "unknown error"
    return f"FFmpeg render failed: {tail}"


def _cleanup(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def generate_thumbnail(video_path: str, thumb_path: str, seek: float = 1.0) -> Optional[str]:
    """Grab a poster frame. Non-fatal — returns None on failure."""
    if not ffmpeg_available():
        return None
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-ss", f"{max(0.0, seek):.3f}",
        "-i", video_path,
        "-frames:v", "1",
        "-vf", "scale=480:-2",
        "-q:v", "3",
        thumb_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
        if result.returncode == 0 and os.path.exists(thumb_path):
            return thumb_path
        logger.warning("Thumbnail generation failed: %s", result.stderr[-200:])
    except subprocess.SubprocessError as exc:
        logger.warning("Thumbnail generation error: %s", exc)
    return None


def extract_audio(video_path: str, audio_path: str) -> Optional[str]:
    """
    Extract a 16kHz mono WAV for transcription.

    Whisper resamples to 16kHz mono anyway; doing it once up front means we hand
    the model a small file instead of decoding a multi-GB video repeatedly.
    """
    if not ffmpeg_available():
        return None
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", video_path,
        "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1",
        audio_path,
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=settings.RENDER_TIMEOUT_SECONDS, check=False,
        )
        if result.returncode == 0 and os.path.exists(audio_path):
            return audio_path
        logger.warning("Audio extraction failed: %s", result.stderr[-300:])
    except subprocess.SubprocessError as exc:
        logger.warning("Audio extraction error: %s", exc)
    return None


def make_sample_video(out_path: str, duration: float = 165.0) -> str:
    """
    Generate a real, playable demo video with FFmpeg's synthetic sources.

    Used by demo mode so the app produces genuine MP4s that play in a browser
    instead of placeholder bytes.
    """
    require_ffmpeg()
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
        "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={duration:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=48000:duration={duration:.2f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28",
        "-pix_fmt", "yuv420p", "-g", "60",
        "-c:a", "aac", "-b:a", "96k",
        "-movflags", "+faststart",
        "-shortest",
        out_path,
    ]
    result = subprocess.run(
        cmd, capture_output=True, text=True, timeout=600, check=False
    )
    if result.returncode != 0 or not os.path.exists(out_path):
        raise RenderError(f"Could not generate the demo video: {result.stderr[-300:]}")
    return out_path
