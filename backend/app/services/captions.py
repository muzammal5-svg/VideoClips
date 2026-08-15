"""
Caption rendering via ASS (Advanced SubStation Alpha) subtitles.

Why ASS instead of chaining FFmpeg `drawtext` filters:
  - drawtext requires escaping a minefield of characters (quotes, colons, commas,
    backslashes, percent signs). A single apostrophe in a transcript breaks the
    whole filtergraph.
  - One drawtext per caption line means a 60s clip builds a filter chain with
    hundreds of nodes, which is slow and hits command-line length limits.
  - ASS gives real word-level karaoke highlighting, outlines, shadows, and
    non-Latin/emoji text for free.

We write a .ass file per clip and hand it to the `subtitles` filter.
"""
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CaptionStyle:
    """A visual preset for burned-in captions."""

    name: str
    label: str
    font: str = "Arial"
    # Font size is expressed relative to a 1920px-tall canvas and scaled per output.
    font_size: int = 84
    bold: bool = True
    # Colours are #RRGGBB — converted to ASS's &HBBGGRR at render time.
    primary: str = "#FFFFFF"
    highlight: str = "#FFE600"
    outline: str = "#000000"
    outline_width: float = 4.0
    shadow: float = 1.5
    # 2 = bottom-centre, 5 = middle-centre (ASS \an numbering).
    alignment: int = 2
    margin_v: int = 220
    # Max words shown on screen at once.
    words_per_line: int = 4
    uppercase: bool = False
    karaoke: bool = True
    # Optional translucent box behind the text.
    box: bool = False
    box_color: str = "#000000"
    box_opacity: float = 0.6
    # Hook title: a short line pinned to the top for the opening seconds.
    # Sized relative to the same 1920px reference canvas as `font_size`.
    hook_font_size: int = 92
    hook_margin_v: int = 190


CAPTION_STYLES: dict[str, CaptionStyle] = {
    "default": CaptionStyle(
        name="default",
        label="Bold White",
        font_size=84,
        primary="#FFFFFF",
        highlight="#FFE600",
        outline_width=4.5,
    ),
    "minimal": CaptionStyle(
        name="minimal",
        label="Minimal",
        font_size=68,
        bold=False,
        primary="#FFFFFF",
        highlight="#FFFFFF",
        outline_width=2.5,
        shadow=0.8,
        words_per_line=6,
        karaoke=False,
    ),
    "bold_yellow": CaptionStyle(
        name="bold_yellow",
        label="Bold Yellow",
        font_size=96,
        primary="#FFE600",
        highlight="#FFFFFF",
        outline_width=5.0,
        alignment=5,
        margin_v=0,
        words_per_line=3,
        uppercase=True,
    ),
    "subtitle": CaptionStyle(
        name="subtitle",
        label="Subtitle",
        font_size=58,
        bold=False,
        primary="#FFFFFF",
        highlight="#FFFFFF",
        outline_width=1.5,
        shadow=0.5,
        margin_v=90,
        words_per_line=8,
        karaoke=False,
        box=True,
    ),
    "hormozi": CaptionStyle(
        name="hormozi",
        label="Hype (Green Pop)",
        font_size=104,
        primary="#FFFFFF",
        highlight="#39FF14",
        outline="#000000",
        outline_width=6.0,
        shadow=2.0,
        alignment=5,
        margin_v=0,
        words_per_line=3,
        uppercase=True,
    ),
    "podcast": CaptionStyle(
        name="podcast",
        label="Podcast (Clean Box)",
        font_size=64,
        primary="#FFFFFF",
        highlight="#7DD3FC",
        outline_width=2.0,
        shadow=0.5,
        margin_v=160,
        words_per_line=5,
        box=True,
        box_opacity=0.72,
    ),
}

DEFAULT_STYLE = "default"


def resolve_style(name: Optional[str]) -> CaptionStyle:
    return CAPTION_STYLES.get(name or DEFAULT_STYLE, CAPTION_STYLES[DEFAULT_STYLE])


def available_styles() -> list[dict]:
    """Style metadata for the API/UI."""
    return [
        {"value": s.name, "label": s.label, "uppercase": s.uppercase, "karaoke": s.karaoke}
        for s in CAPTION_STYLES.values()
    ]


# ── Colour helpers ────────────────────────────────────────────────────────────

def _hex_to_ass(hex_color: str, alpha: float = 1.0) -> str:
    """
    Convert #RRGGBB to ASS &HAABBGGRR.

    ASS stores colours byte-reversed (BGR) with an *inverted* alpha channel:
    00 is fully opaque, FF is fully transparent.
    """
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = "FFFFFF"
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        r = g = b = 255
    a = int(round((1.0 - max(0.0, min(1.0, alpha))) * 255))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _format_ts(seconds: float) -> str:
    """ASS timestamps are H:MM:SS.cc (centiseconds, single-digit hour)."""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


_ASS_ESCAPE = str.maketrans({
    "\\": r"\\",
    "{": r"\{",
    "}": r"\}",
})


def _escape(text: str) -> str:
    """Escape ASS override-block characters and collapse newlines."""
    cleaned = text.translate(_ASS_ESCAPE)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


# ── Word model ────────────────────────────────────────────────────────────────

@dataclass
class _Word:
    text: str
    start: float
    end: float


def _collect_words(
    segments: Iterable[dict],
    clip_start: float,
    clip_end: float,
) -> list[_Word]:
    """
    Pull words overlapping [clip_start, clip_end], rebased so the clip starts at 0.

    Falls back to synthesising evenly-spaced word timings from segment text when
    the transcript has no word-level data (e.g. the OpenAI API without
    timestamp_granularities, or a hand-edited transcript).
    """
    words: list[_Word] = []
    duration = max(0.0, clip_end - clip_start)

    for seg in segments:
        try:
            seg_start = float(seg.get("start", 0.0))
            seg_end = float(seg.get("end", 0.0))
        except (TypeError, ValueError):
            continue

        # Skip segments entirely outside the clip window.
        if seg_end <= clip_start or seg_start >= clip_end:
            continue

        seg_words = seg.get("words") or []
        if seg_words:
            for w in seg_words:
                try:
                    w_start = float(w["start"])
                    w_end = float(w["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                if w_end <= clip_start or w_start >= clip_end:
                    continue
                text = str(w.get("word", "")).strip()
                if not text:
                    continue
                words.append(_Word(
                    text=text,
                    start=max(0.0, w_start - clip_start),
                    end=min(duration, max(w_end - clip_start, w_start - clip_start + 0.08)),
                ))
        else:
            # No word timings — distribute the segment's words across its span.
            text = str(seg.get("text", "")).strip()
            tokens = [t for t in text.split() if t]
            if not tokens:
                continue
            span = max(0.2, seg_end - seg_start)
            per = span / len(tokens)
            for i, token in enumerate(tokens):
                w_start = seg_start + i * per
                w_end = w_start + per
                if w_end <= clip_start or w_start >= clip_end:
                    continue
                words.append(_Word(
                    text=token,
                    start=max(0.0, w_start - clip_start),
                    end=min(duration, w_end - clip_start),
                ))

    words.sort(key=lambda w: w.start)

    # Repair overlapping/zero-length timings so karaoke timing stays monotonic.
    for i, w in enumerate(words):
        if w.end <= w.start:
            w.end = w.start + 0.12
        if i + 1 < len(words) and w.end > words[i + 1].start:
            w.end = max(w.start + 0.05, words[i + 1].start)

    return words


def _group_lines(words: list[_Word], per_line: int) -> list[list[_Word]]:
    """
    Chunk words into on-screen lines.

    Breaks early on sentence-ending punctuation so a line never straddles two
    sentences, and on gaps longer than ~0.7s (a natural pause).
    """
    lines: list[list[_Word]] = []
    current: list[_Word] = []

    for i, word in enumerate(words):
        current.append(word)

        ends_sentence = word.text.rstrip().endswith((".", "!", "?", "…"))
        gap_next = (
            i + 1 < len(words) and (words[i + 1].start - word.end) > 0.7
        )
        too_long = len(current) >= per_line
        # Avoid orphaning a single short word on its own line.
        chars = sum(len(w.text) + 1 for w in current)

        if too_long or ends_sentence or gap_next or chars > per_line * 12:
            lines.append(current)
            current = []

    if current:
        lines.append(current)
    return lines


# ── ASS generation ────────────────────────────────────────────────────────────

def build_ass(
    segments: Iterable[dict],
    clip_start: float,
    clip_end: float,
    width: int,
    height: int,
    style: CaptionStyle,
    hook_text: Optional[str] = None,
    hook_duration: float = 3.0,
) -> Optional[str]:
    """
    Build a complete .ass document for one clip.

    `hook_text` is burned across the top for the first `hook_duration` seconds —
    the on-screen title that makes someone stop scrolling. It renders even when
    the clip has no speech to caption, so a hook is never silently dropped.

    Returns None when there is nothing to draw at all.
    """
    words = _collect_words(segments, clip_start, clip_end)
    hook = _escape(hook_text or "")
    if not words and not hook:
        return None

    # Scale the style's reference size (designed for 1920px tall) to this canvas.
    scale = height / 1920.0
    font_size = max(16, int(round(style.font_size * scale)))
    hook_size = max(16, int(round(style.hook_font_size * scale)))
    hook_margin_v = int(round(style.hook_margin_v * scale))
    outline_w = round(style.outline_width * scale, 2)
    hook_outline = round((style.outline_width + 1.0) * scale, 2)
    shadow = round(style.shadow * scale, 2)
    margin_v = int(round(style.margin_v * scale))
    margin_h = int(round(width * 0.06))

    primary = _hex_to_ass(style.primary)
    highlight = _hex_to_ass(style.highlight)
    outline = _hex_to_ass(style.outline)
    back = _hex_to_ass(style.box_color, style.box_opacity) if style.box else _hex_to_ass("#000000", 0.0)
    border_style = 3 if style.box else 1  # 3 = opaque box, 1 = outline + shadow
    bold = -1 if style.bold else 0

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: Cap,{style.font},{font_size},{primary},{highlight},"
            f"{outline},{back},{bold},0,0,0,100,100,0,0,{border_style},"
            f"{outline_w},{shadow},{style.alignment},{margin_h},{margin_h},{margin_v},1"
        ),
        # Alignment 8 = top-centre, so MarginV measures down from the top edge.
        (
            f"Style: Hook,{style.font},{hook_size},{primary},{highlight},"
            f"{outline},{_hex_to_ass('#000000', 0.0)},-1,0,0,0,100,100,0,0,1,"
            f"{hook_outline},{shadow},8,{margin_h},{margin_h},{hook_margin_v},1"
        ),
        "",
        "[Events]",
        (
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, "
            "MarginV, Effect, Text"
        ),
    ]

    events: list[str] = []
    clip_duration = max(0.0, clip_end - clip_start)

    if hook:
        # Layer 1 keeps the title above the captions if they ever overlap.
        # A short fade reads as deliberate rather than as a glitch.
        hook_end = min(clip_duration, hook_duration) if clip_duration else hook_duration
        if hook_end > 0:
            events.append(
                f"Dialogue: 1,{_format_ts(0.0)},{_format_ts(hook_end)},"
                f"Hook,,0,0,0,,{{\\fad(200,300)}}{hook.upper()}"
            )

    for line in _group_lines(words, style.words_per_line):
        if not line:
            continue
        line_start = line[0].start
        line_end = min(clip_duration, line[-1].end + 0.12)
        if line_end <= line_start:
            continue

        if style.karaoke:
            # One event per word: the spoken word is highlighted and slightly
            # scaled up, the rest of the line stays in the primary colour.
            for idx, active in enumerate(line):
                seg_start = active.start
                seg_end = (
                    line[idx + 1].start if idx + 1 < len(line)
                    else min(clip_duration, active.end + 0.12)
                )
                if seg_end <= seg_start:
                    continue

                parts = []
                for j, w in enumerate(line):
                    text = w.text.upper() if style.uppercase else w.text
                    text = _escape(text)
                    if j == idx:
                        parts.append(
                            f"{{\\c{highlight}\\fscx108\\fscy108}}{text}"
                            f"{{\\c{primary}\\fscx100\\fscy100}}"
                        )
                    else:
                        parts.append(text)
                body = " ".join(parts)
                events.append(
                    f"Dialogue: 0,{_format_ts(seg_start)},{_format_ts(seg_end)},"
                    f"Cap,,0,0,0,,{body}"
                )
        else:
            text = " ".join(w.text for w in line)
            if style.uppercase:
                text = text.upper()
            events.append(
                f"Dialogue: 0,{_format_ts(line_start)},{_format_ts(line_end)},"
                f"Cap,,0,0,0,,{_escape(text)}"
            )

    if not events:
        return None

    return "\n".join(header + events) + "\n"


def write_ass_file(content: str, path: str) -> str:
    """Write the ASS document as UTF-8 (required for non-Latin scripts)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return path


def escape_filter_path(path: str) -> str:
    """
    Escape a path for use inside an FFmpeg filtergraph argument.

    FFmpeg parses the filter string itself, so on Windows `C:\\x\\y.ass` must
    become `C\\:/x/y.ass` — drive colons escaped, backslashes normalised.
    """
    normalised = os.path.abspath(path).replace("\\", "/")
    # Escape the drive-letter colon and any others the parser would eat.
    normalised = normalised.replace(":", r"\:")
    # Single quotes would terminate the quoted filter argument.
    normalised = normalised.replace("'", r"\'")
    return normalised
