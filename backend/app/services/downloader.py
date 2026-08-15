"""
Video download via yt-dlp.

Uses the yt-dlp Python API rather than shelling out to a `yt-dlp` binary, so it
works wherever the package is installed (no PATH dependency).
Supports YouTube, Vimeo, direct MP4 URLs, and anything yt-dlp handles.
"""
import ipaddress
import logging
import os
import shutil
import subprocess
from typing import Callable, Optional
from urllib.parse import urlparse

from app.core.config import settings
from app.services.storage import storage

logger = logging.getLogger(__name__)

# Extensions we consider a usable video container, in preference order.
_VIDEO_EXTS = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi")

# Hosts we refuse to fetch to avoid SSRF against internal infrastructure.
_BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "metadata.google.internal"}


class DownloadError(RuntimeError):
    """Raised when a video cannot be retrieved."""


def validate_url(url: str) -> None:
    """
    Reject non-HTTP schemes and internal targets (SSRF guard).

    Called both here and at the API boundary, so a bad URL is refused before a
    project row is even created.
    """
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https"):
        raise DownloadError("Only http:// and https:// URLs are supported.")

    host = (parsed.hostname or "").lower()
    if not host:
        raise DownloadError("That doesn't look like a valid URL.")
    if host in _BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        raise DownloadError("Refusing to fetch from an internal address.")

    # If the host is a literal IP, check it properly rather than by prefix.
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return  # a domain name; DNS rebinding is out of scope for this guard

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        raise DownloadError("Refusing to fetch from a private network address.")


# Kept for callers written against the previous private name.
_validate_url = validate_url


def download_video(
    project_id: str,
    url: str,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> dict:
    """
    Download a video from a URL.

    Args:
        project_id: owning project — determines the output directory.
        url: any URL yt-dlp can handle.
        progress_callback: optional fn receiving 0-100 download percentage.

    Returns:
        {"path": str, "title": str, "duration": float | None, "language": str | None}

    Raises:
        DownloadError on invalid URL, network failure, or missing output.
    """
    _validate_url(url)

    try:
        import yt_dlp
    except ImportError as exc:  # pragma: no cover - dependency is declared
        raise DownloadError(
            "yt-dlp is not installed. Run: pip install -r requirements.txt"
        ) from exc

    out_dir = storage.project_uploads_dir(project_id)
    output_template = os.path.join(out_dir, "source.%(ext)s")

    def _hook(d: dict) -> None:
        if not progress_callback or d.get("status") != "downloading":
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes") or 0
        if total:
            try:
                progress_callback(max(0, min(100, int(done / total * 100))))
            except (TypeError, ZeroDivisionError):
                pass

    ydl_opts = {
        "format": "bestvideo[ext=mp4][height<=1080]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 3,
        "socket_timeout": 30,
        "progress_hooks": [_hook],
        # Keep runaway sources from filling the disk.
        "max_filesize": settings.MAX_DOWNLOAD_BYTES,
    }
    if settings.MAX_SOURCE_DURATION_SECONDS > 0:
        ydl_opts["match_filter"] = yt_dlp.utils.match_filter_func(
            f"duration < {settings.MAX_SOURCE_DURATION_SECONDS}"
        )

    logger.info("Downloading %s → %s", url, out_dir)
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as exc:
        raise DownloadError(_friendly_error(exc)) from exc

    if info is None:
        raise DownloadError(
            "Video was rejected by the download filter — it may be too long or too large."
        )

    # Playlists/multi-entry results: take the first entry.
    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]

    video_path = _resolve_downloaded_path(info, out_dir)
    if not video_path:
        raise DownloadError("Download finished but no video file was found on disk.")

    duration = info.get("duration") or probe_duration(video_path)

    return {
        "path": video_path,
        "title": (info.get("title") or "Untitled Video").strip(),
        "duration": float(duration) if duration else None,
        "language": info.get("language"),
    }


def _friendly_error(exc: Exception) -> str:
    """Translate yt-dlp noise into something a user can act on."""
    msg = str(exc)
    lowered = msg.lower()
    if "private video" in lowered or "sign in" in lowered:
        return "This video is private or requires sign-in."
    if "unavailable" in lowered or "removed" in lowered:
        return "This video is unavailable or has been removed."
    if "unsupported url" in lowered:
        return "That URL isn't supported. Try a YouTube, Vimeo, or direct MP4 link."
    if "copyright" in lowered or "blocked" in lowered:
        return "This video is blocked in the server's region."
    if "max-filesize" in lowered or "file is larger" in lowered:
        return "That video exceeds the maximum allowed size."
    if "timed out" in lowered or "timeout" in lowered:
        return "The download timed out. Check the URL and try again."
    # Strip the noisy "ERROR: [youtube] abc123:" prefix when present.
    cleaned = msg.split(": ", 1)[-1] if msg.startswith("ERROR") else msg
    return f"Download failed: {cleaned[:200]}"


def _resolve_downloaded_path(info: dict, out_dir: str) -> Optional[str]:
    """Find the file yt-dlp actually produced."""
    # yt-dlp reports the final path after post-processing.
    candidates = []
    requested = info.get("requested_downloads") or []
    for entry in requested:
        for key in ("filepath", "_filename"):
            if entry.get(key):
                candidates.append(entry[key])
    if info.get("_filename"):
        candidates.append(info["_filename"])

    for path in candidates:
        if path and os.path.exists(path) and os.path.getsize(path) > 0:
            return path

    # Fall back to scanning the directory, largest usable file wins.
    found: list[tuple[int, str]] = []
    if os.path.isdir(out_dir):
        for fname in os.listdir(out_dir):
            if fname.endswith(".part") or fname.endswith(".ytdl"):
                continue
            if fname.lower().endswith(_VIDEO_EXTS):
                full = os.path.join(out_dir, fname)
                try:
                    found.append((os.path.getsize(full), full))
                except OSError:
                    continue
    if found:
        found.sort(reverse=True)
        return found[0][1]
    return None


def probe_duration(path: str) -> Optional[float]:
    """Return duration in seconds via ffprobe, or None if unavailable."""
    if not shutil.which("ffprobe"):
        logger.warning("ffprobe not found on PATH — cannot probe duration.")
        return None
    try:
        result = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                path,
            ],
            capture_output=True, text=True, timeout=60, check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return float(result.stdout.strip())
    except (ValueError, subprocess.SubprocessError) as exc:
        logger.warning("ffprobe failed for %s: %s", path, exc)
    return None


# Backwards-compatible alias — older call sites used the private name.
_probe_duration = probe_duration
