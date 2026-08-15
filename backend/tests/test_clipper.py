"""
Heuristic clip selection.

This is the zero-API-key path: with no LLM configured the app must still pick
sensible clips, so it needs to be correct on its own terms rather than a stub.
"""
import pytest

from app.services import clipper


def _transcript(lines: list[tuple[float, float, str]]) -> dict:
    """Build a transcript with synthesised word-level timings."""
    segments = []
    for index, (start, end, text) in enumerate(lines):
        words = text.split()
        step = (end - start) / max(len(words), 1)
        segments.append(
            {
                "id": index,
                "start": start,
                "end": end,
                "text": text,
                "words": [
                    {
                        "word": word,
                        "start": round(start + i * step, 3),
                        "end": round(start + (i + 1) * step, 3),
                        "probability": 0.99,
                    }
                    for i, word in enumerate(words)
                ],
            }
        )
    return {
        "language": "en",
        "full_text": " ".join(line[2] for line in lines),
        "segments": segments,
    }


SAMPLE = _transcript(
    [
        (0.0, 8.0, "Here is the single biggest mistake people make when they start investing."),
        (8.0, 16.0, "They wait for the perfect moment, and the perfect moment never actually arrives."),
        (16.0, 24.0, "I lost forty thousand dollars learning this lesson the hard way."),
        (24.0, 32.0, "So let me walk you through exactly what I would do differently today."),
        (32.0, 40.0, "First, you have to automate the boring part of the whole process."),
        (40.0, 48.0, "Um, so, you know, there is kind of a thing about, uh, markets I guess."),
        (48.0, 56.0, "The second rule is that compounding rewards patience more than intelligence."),
        (56.0, 64.0, "And that is the reason most people never build any real wealth at all."),
        (64.0, 72.0, "Here is the part nobody on the internet ever wants to tell you about."),
        (72.0, 80.0, "You will be wrong often, and being wrong is genuinely part of the job."),
    ]
)


def test_returns_requested_number_of_clips():
    clips = clipper.select_clips(SAMPLE, n=3, min_duration=10, max_duration=40)
    assert len(clips) == 3


def test_empty_transcript_returns_empty_list():
    assert clipper.select_clips({"segments": []}, n=5) == []


def test_transcript_without_word_timings_still_works():
    """faster-whisper can return segments with no per-word data."""
    plain = {
        "language": "en",
        "segments": [
            {"id": 0, "start": 0.0, "end": 30.0, "text": "A complete thought about something interesting."},
            {"id": 1, "start": 30.0, "end": 60.0, "text": "And here is a second complete thought."},
        ],
    }
    clips = clipper.select_clips(plain, n=2, min_duration=10, max_duration=40)
    assert clips
    assert all(c["end_time"] > c["start_time"] for c in clips)


def test_clip_durations_respect_bounds():
    clips = clipper.select_clips(SAMPLE, n=5, min_duration=15, max_duration=35)
    for clip in clips:
        duration = clip["end_time"] - clip["start_time"]
        # A small tolerance: edges snap to word boundaries and add lead-in/out.
        assert 12 <= duration <= 40, f"{duration}s is outside the requested range"


def test_clips_stay_inside_the_transcript():
    clips = clipper.select_clips(SAMPLE, n=5, min_duration=10, max_duration=40)
    end_of_video = SAMPLE["segments"][-1]["end"]
    for clip in clips:
        assert clip["start_time"] >= 0
        assert clip["end_time"] <= end_of_video + 1.0


def test_results_are_ranked_by_score():
    clips = clipper.select_clips(SAMPLE, n=4, min_duration=10, max_duration=40)
    scores = [c["virality_score"] for c in clips]
    assert scores == sorted(scores, reverse=True)


def test_scores_are_not_all_clamped_to_the_same_value():
    """
    Raw heuristic scores can exceed 100. Clamping instead of compressing them
    would flatten the ranking and make every clip look equally good.
    """
    clips = clipper.select_clips(SAMPLE, n=5, min_duration=10, max_duration=40)
    scores = {c["virality_score"] for c in clips}
    assert len(scores) > 1
    assert all(0 <= s <= 100 for s in scores)


def test_clips_do_not_heavily_overlap():
    clips = sorted(
        clipper.select_clips(SAMPLE, n=5, min_duration=10, max_duration=30),
        key=lambda c: c["start_time"],
    )
    for earlier, later in zip(clips, clips[1:]):
        overlap = earlier["end_time"] - later["start_time"]
        shorter = min(
            earlier["end_time"] - earlier["start_time"],
            later["end_time"] - later["start_time"],
        )
        assert overlap <= shorter * 0.5


def test_every_clip_has_the_fields_the_api_serialises():
    for clip in clipper.select_clips(SAMPLE, n=3, min_duration=10, max_duration=40):
        for field in (
            "start_time", "end_time", "virality_score", "reason",
            "suggested_caption", "hashtags", "transcript_segment",
        ):
            assert field in clip, f"missing {field}"
        assert isinstance(clip["hashtags"], list)


def test_topic_filter_prefers_matching_content():
    """A topic should bias selection toward segments that mention it."""
    clips = clipper.select_clips(
        SAMPLE, n=2, min_duration=10, max_duration=40, topic="compounding patience"
    )
    text = " ".join(c["transcript_segment"].lower() for c in clips)
    assert "compounding" in text or "patience" in text


def test_requesting_more_clips_than_content_allows_is_safe():
    short = _transcript([(0.0, 25.0, "One short thought that stands entirely on its own.")])
    clips = clipper.select_clips(short, n=10, min_duration=10, max_duration=30)
    assert 0 < len(clips) <= 10


def test_clip_count_is_capped_by_settings():
    from app.core.config import settings

    clips = clipper.select_clips(SAMPLE, n=999, min_duration=5, max_duration=30)
    assert len(clips) <= settings.MAX_CLIPS_PER_PROJECT
