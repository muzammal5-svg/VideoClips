"""
ASS subtitle generation.

The old renderer built a chain of `drawtext` filters and broke on any apostrophe
or colon in the transcript. These tests pin the escaping and the timing maths.
"""
import pytest

from app.services import captions


def _segment(start, end, text):
    words = text.split()
    step = (end - start) / max(len(words), 1)
    return {
        "start": start,
        "end": end,
        "text": text,
        "words": [
            {"word": w, "start": round(start + i * step, 3), "end": round(start + (i + 1) * step, 3)}
            for i, w in enumerate(words)
        ],
    }


def _build(
    segments,
    clip_start=0.0,
    clip_end=6.0,
    style="default",
    width=1080,
    height=1920,
    hook_text=None,
):
    return captions.build_ass(
        segments,
        clip_start,
        clip_end,
        width,
        height,
        captions.resolve_style(style),
        hook_text=hook_text,
    )


def _dialogue(document: str) -> list[str]:
    return [line for line in document.splitlines() if line.startswith("Dialogue:")]


SEGMENTS = [
    _segment(0.0, 3.0, "This is the first line of speech"),
    _segment(3.0, 6.0, "and here is the second line"),
]


# ── Styles ────────────────────────────────────────────────────────────────────

def test_every_style_resolves():
    for name in captions.CAPTION_STYLES:
        assert captions.resolve_style(name).name == name


def test_unknown_style_falls_back_to_default():
    assert captions.resolve_style("no-such-style").name == captions.DEFAULT_STYLE
    assert captions.resolve_style(None).name == captions.DEFAULT_STYLE


def test_available_styles_shape_matches_the_ui_contract():
    styles = captions.available_styles()
    assert len(styles) == len(captions.CAPTION_STYLES)
    for style in styles:
        assert set(style) >= {"value", "label"}


def test_every_style_produces_a_valid_document():
    for name in captions.CAPTION_STYLES:
        document = _build(SEGMENTS, style=name)
        assert document, f"{name} produced nothing"
        assert "[V4+ Styles]" in document
        assert _dialogue(document)


# ── Document structure ────────────────────────────────────────────────────────

def test_document_has_the_sections_libass_requires():
    document = _build(SEGMENTS)
    assert "[Script Info]" in document
    assert "[V4+ Styles]" in document
    assert "[Events]" in document
    assert "ScriptType: v4.00+" in document


def test_playres_matches_the_render_canvas():
    document = _build(SEGMENTS, width=1080, height=1920)
    assert "PlayResX: 1080" in document
    assert "PlayResY: 1920" in document


def test_nothing_to_caption_returns_none():
    """A document with no dialogue makes FFmpeg fail; skip captions instead."""
    assert _build([]) is None
    # Speech entirely outside the clip window is the same case.
    assert _build([_segment(0.0, 3.0, "Long before this clip")], 50.0, 60.0) is None


# ── Timing ────────────────────────────────────────────────────────────────────

def test_times_are_rebased_to_the_clip():
    """A clip starting at 30s must have subtitles starting near 0, not 30."""
    segments = [_segment(30.0, 34.0, "Speech that starts halfway through the video")]
    document = _build(segments, 30.0, 34.0)
    first = _dialogue(document)[0]
    start_stamp = first.split(",")[1]
    assert start_stamp.startswith("0:00:0"), start_stamp


def test_speech_outside_the_window_is_dropped():
    segments = [
        _segment(0.0, 3.0, "Before the clip window"),
        _segment(50.0, 53.0, "Inside the clip window"),
        _segment(90.0, 93.0, "After the clip window"),
    ]
    document = _build(segments, 49.0, 55.0)
    assert "Inside" in document
    assert "Before" not in document
    assert "After" not in document


def test_timestamps_use_ass_centisecond_format():
    assert captions._format_ts(0.0) == "0:00:00.00"
    assert captions._format_ts(65.5) == "0:01:05.50"
    assert captions._format_ts(-3.0) == "0:00:00.00"


def test_words_per_line_limits_how_much_is_on_screen():
    long_line = [_segment(0.0, 10.0, " ".join(f"word{i}" for i in range(24)))]
    # "subtitle" allows 8 words per line, "bold_yellow" only 3.
    assert len(_dialogue(_build(long_line, 0.0, 10.0, style="bold_yellow"))) > len(
        _dialogue(_build(long_line, 0.0, 10.0, style="subtitle"))
    )


# ── Escaping ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "text",
    [
        "It's a colon: right here",
        "Backslash \\ and braces {like this}",
        'Quotes "double" and \'single\'',
        "Percent 100% and comma, separated",
        "Newline\nin the middle",
        "Unicode: café, naïve, 日本語, emoji 🎬",
    ],
)
def test_special_characters_do_not_corrupt_the_document(text):
    """These are exactly the inputs that broke the old drawtext chain."""
    document = _build([_segment(0.0, 3.0, text)], 0.0, 3.0)
    lines = _dialogue(document)
    assert lines
    # A literal newline must not split one event across two lines.
    for line in lines:
        assert line.count("Dialogue:") == 1


def test_escape_neutralises_ass_control_characters():
    """Braces are backslash-escaped so user text can't open an override block."""
    assert captions._escape("a{b}c\nd") == r"a\{b\}c d"


def test_literal_braces_from_speech_are_escaped_not_dropped():
    document = _build([_segment(0.0, 3.0, "braces {like this}")], 0.0, 3.0)
    assert r"\{like" in document
    assert r"this\}" in document


def test_unicode_survives_a_write_roundtrip(tmp_path):
    document = _build([_segment(0.0, 3.0, "日本語 café 🎬")], 0.0, 3.0)
    path = captions.write_ass_file(document, str(tmp_path / "u.ass"))
    assert "日本語" in open(path, encoding="utf-8").read()


# ── Karaoke ───────────────────────────────────────────────────────────────────

def test_karaoke_highlights_the_active_word():
    """
    Highlighting is done with one event per word carrying colour + scale
    overrides, not with ASS `\\k` timing tags.
    """
    document = _build(SEGMENTS, style="default")
    assert "\\fscx108" in document
    style = captions.resolve_style("default")
    assert captions._hex_to_ass(style.highlight) in document


def test_non_karaoke_styles_emit_one_event_per_line():
    document = _build(SEGMENTS, style="minimal")
    assert "\\fscx108" not in document
    # Two segments at 6 words per line stay well under one event per word.
    assert len(_dialogue(document)) < sum(len(s["words"]) for s in SEGMENTS)


def test_karaoke_emits_more_events_than_plain_lines():
    karaoke = _dialogue(_build(SEGMENTS, style="default"))
    plain = _dialogue(_build(SEGMENTS, style="minimal"))
    assert len(karaoke) > len(plain)


def test_uppercase_style_uppercases_the_text():
    document = _build(SEGMENTS, style="hormozi")
    assert "THIS" in document
    assert "This is the first" not in document


def test_segments_without_word_timings_still_produce_captions():
    """Whisper may return no per-word data; captions must degrade, not vanish."""
    plain = [{"start": 0.0, "end": 4.0, "text": "A line with no word level timings at all"}]
    document = _build(plain, 0.0, 4.0)
    assert document and _dialogue(document)


# ── Colours ───────────────────────────────────────────────────────────────────

def test_colour_conversion_is_ass_bgr():
    """ASS stores &HAABBGGRR — getting this backwards swaps red and blue."""
    assert captions._hex_to_ass("#FF0000") == "&H000000FF"
    assert captions._hex_to_ass("#0000FF") == "&H00FF0000"
    assert captions._hex_to_ass("#FFFFFF") == "&H00FFFFFF"


def test_colour_alpha_is_inverted():
    """In ASS, 00 alpha is opaque and FF is transparent."""
    assert captions._hex_to_ass("#000000", alpha=1.0).startswith("&H00")
    assert captions._hex_to_ass("#000000", alpha=0.0).startswith("&HFF")


def test_malformed_colour_falls_back_to_white():
    assert captions._hex_to_ass("nonsense") == "&H00FFFFFF"
    assert captions._hex_to_ass("#GGHHII") == "&H00FFFFFF"


def test_three_digit_hex_is_expanded():
    assert captions._hex_to_ass("#F00") == "&H000000FF"


# ── FFmpeg path escaping ──────────────────────────────────────────────────────

def test_filter_path_escaping_handles_windows_drives():
    escaped = captions.escape_filter_path(r"C:\temp\subs.ass")
    assert "\\" not in escaped.replace("\\:", "")
    assert r"\:" in escaped


# ── Hook title ────────────────────────────────────────────────────────────────

def test_hook_renders_even_with_no_speech():
    """A hook is the clip's title — it must draw even on a silent clip."""
    document = _build([], clip_start=0.0, clip_end=10.0, hook_text="Wait for it")
    assert document is not None
    events = _dialogue(document)
    assert len(events) == 1
    assert "Hook,,0,0,0,," in events[0]
    assert "WAIT FOR IT" in events[0]


def test_hook_uses_the_style_highlight_colour():
    document = _build([], clip_start=0.0, clip_end=10.0, hook_text="Watch this")
    highlight = captions._hex_to_ass(captions.resolve_style("default").highlight)
    assert highlight in document


def test_hook_is_uppercased_like_burned_titles():
    document = _build([], clip_start=0.0, clip_end=10.0, hook_text="lower case hook")
    assert "LOWER CASE HOOK" in document


def test_hook_text_is_escaped_against_override_injection():
    """User text can't open an override block — braces and backslashes are escaped."""
    document = _build([], clip_start=0.0, clip_end=10.0, hook_text=r"try {\pos(0,0)} me")
    event = [e for e in _dialogue(document) if "Hook" in e][0]
    # The fade override we control survives intact...
    assert r"{\fad(200,300)}" in event
    # ...while the user's braces are neutralised, so libass reads them as glyphs.
    assert r"\{" in event and r"\}" in event
    assert r"{\pos" not in event


def test_hook_and_captions_coexist():
    document = _build(SEGMENTS, clip_start=0.0, clip_end=6.0, hook_text="Big idea")
    events = _dialogue(document)
    assert any("Hook,,0,0,0,," in e for e in events)
    assert any("Cap,,0,0,0,," in e for e in events)


def test_hook_only_lasts_the_configured_window():
    document = _build([], clip_start=0.0, clip_end=10.0, hook_text="Shown briefly")
    event = [e for e in _dialogue(document) if "Hook" in e][0]
    _, start, end = event.split(",")[:3]
    assert start == "0:00:00.00"
    assert end == "0:00:03.00"


def test_hook_is_clamped_to_a_clip_shorter_than_the_window():
    document = _build([], clip_start=0.0, clip_end=1.5, hook_text="Very short clip")
    event = [e for e in _dialogue(document) if "Hook" in e][0]
    assert event.split(",")[2] == "0:00:01.50"


def test_no_hook_and_no_speech_returns_none():
    assert _build([], clip_start=0.0, clip_end=10.0) is None
