"""
Download filenames.

A project title comes from a video title or an uploaded filename, so it can hold
quotes, slashes, newlines and non-ASCII text. Any of those either break a
`Content-Disposition` header or produce a name the OS rejects, so every
user-facing download name is built here.
"""
import re

_UNSAFE = re.compile(r"[^\w\s-]")
_RUNS = re.compile(r"[\s_]+")


def safe_stem(title: str, fallback: str = "clip", limit: int = 40) -> str:
    """Reduce a title to word characters, dashes and single underscores."""
    stem = _UNSAFE.sub("", title or "")
    stem = _RUNS.sub("_", stem.strip()).strip("_")
    return stem[:limit] or fallback


def clip_filename(project_title: str, index: int) -> str:
    """`My_Video_clip3.mp4` — 1-based to match what the UI shows."""
    return f"{safe_stem(project_title)}_clip{index + 1}.mp4"


def archive_filename(project_title: str) -> str:
    return f"{safe_stem(project_title, fallback='clips')}_clips.zip"
