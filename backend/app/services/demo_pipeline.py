"""
Demo mode.

Lets someone try the product with no source video, no API key, and no wait for a
long transcription — while still producing **real, playable MP4s**.

The previous implementation wrote 32-byte placeholder files containing an `ftyp`
box and an empty `mdat`, which no player can decode. That was the cause of
"videos don't play in the browser or after download". Demo mode now synthesises
an actual video with FFmpeg and runs it through the real renderer, so every code
path exercised here is the same one production uses.
"""
import logging
import os
import time
from typing import Optional

from app.core.database import sync_session
from app.models.clip import Clip
from app.models.project import Project
from app.services import renderer
from app.services.pipeline import PipelineError, set_project_status as _set_status
from app.services.storage import storage

logger = logging.getLogger(__name__)

DEMO_DURATION = 165.0

# A canned transcript with word-level timings, so caption rendering and karaoke
# highlighting are genuinely exercised rather than stubbed.
_DEMO_LINES: list[tuple[float, float, str]] = [
    (0.0, 8.4, "Here's the one thing nobody tells you about building an audience."),
    (8.8, 17.2, "Most people obsess over the algorithm when the algorithm is not the problem."),
    (17.6, 26.0, "The problem is you're making content for everyone, which means it lands with no one."),
    (26.4, 35.8, "I spent two years posting every single day and got almost nothing back."),
    (36.2, 45.0, "Then I changed one variable, and the next video did four hundred thousand views."),
    (45.4, 54.6, "The change was simple. I started answering one specific question really well."),
    (55.0, 64.2, "Not a broad topic. One question that one kind of person actually types into search."),
    (64.6, 74.0, "That's it. That's the whole strategy, and it took me two years to see it."),
    (74.4, 83.6, "Here's how you find your question. Look at the last ten messages people sent you."),
    (84.0, 93.2, "Nine times out of ten, the same thing comes up in slightly different words."),
    (93.6, 103.0, "That repeated thing is your content. Everything else is you guessing."),
    (103.4, 112.8, "The biggest mistake creators make is treating volume as a substitute for clarity."),
    (113.2, 122.4, "You can post twice a day for a year and stay invisible if nothing you say is specific."),
    (122.8, 132.0, "So before you record anything else, write down the question you're answering."),
    (132.4, 141.6, "If you can't write it in one sentence, your video isn't ready yet."),
    (142.0, 151.4, "Do that for thirty days and your numbers will look completely different."),
    (151.8, 161.0, "It's not more work. It's the same work, pointed somewhere it can actually land."),
]

# Clip windows aligned to sentence boundaries in the transcript above.
_DEMO_CLIPS: list[dict] = [
    {
        "start_time": 0.0,
        "end_time": 45.0,
        "virality_score": 94,
        "reason": "Strong standalone moment — opens with a contrarian hook and ends on a concrete result.",
        "suggested_caption": "The algorithm isn't your problem. Making content for everyone is.",
        "hashtags": ["#contentstrategy", "#creators", "#shorts"],
    },
    {
        "start_time": 45.4,
        "end_time": 83.6,
        "virality_score": 88,
        "reason": "Delivers the payoff of the hook as one specific, actionable rule.",
        "suggested_caption": "One question, answered really well. That's the whole strategy.",
        "hashtags": ["#audiencegrowth", "#marketing", "#viral"],
    },
    {
        "start_time": 74.4,
        "end_time": 112.8,
        "virality_score": 81,
        "reason": "A step-by-step method the viewer can act on immediately.",
        "suggested_caption": "Read the last ten messages people sent you. That's your content.",
        "hashtags": ["#contentideas", "#creatortips", "#fyp"],
    },
    {
        "start_time": 103.4,
        "end_time": 141.6,
        "virality_score": 76,
        "reason": "Names a common mistake and gives a clear test for avoiding it.",
        "suggested_caption": "Volume is not a substitute for clarity.",
        "hashtags": ["#creatoreconomy", "#growth", "#shorts"],
    },
    {
        "start_time": 122.8,
        "end_time": 161.0,
        "virality_score": 71,
        "reason": "Closes on a challenge with a defined timeframe, which drives saves.",
        "suggested_caption": "If you can't write it in one sentence, it isn't ready.",
        "hashtags": ["#productivity", "#contentcreator", "#viral"],
    },
]


def _build_transcript() -> dict:
    """Expand the canned lines into a transcript with per-word timings."""
    segments = []
    for i, (start, end, text) in enumerate(_DEMO_LINES):
        tokens = text.split()
        per = (end - start) / max(1, len(tokens))
        words = [
            {
                "word": token,
                "start": round(start + j * per, 3),
                "end": round(start + (j + 1) * per, 3),
                "probability": 0.98,
            }
            for j, token in enumerate(tokens)
        ]
        segments.append({
            "id": i,
            "start": start,
            "end": end,
            "text": text,
            "words": words,
        })

    return {
        "language": "en",
        "full_text": " ".join(line[2] for line in _DEMO_LINES),
        "segments": segments,
    }


DEMO_TRANSCRIPT = _build_transcript()


def _ensure_demo_source() -> str:
    """
    Get a real demo source video, generating it once and reusing it after.

    Cached at the uploads root rather than per project — regenerating ~3 minutes
    of footage on every demo run would be wasteful.
    """
    cache_path = storage.uploads_path("_demo_source.mp4")

    if os.path.exists(cache_path) and os.path.getsize(cache_path) > 100_000:
        info = renderer.probe_video(cache_path)
        if info and info.duration > 10:
            return cache_path
        try:
            os.remove(cache_path)  # corrupt or truncated cache
        except OSError:
            pass

    logger.info("Generating the demo source video (one-off, %.0fs of footage).", DEMO_DURATION)
    renderer.make_sample_video(cache_path, duration=DEMO_DURATION)

    # Verify before anything depends on it — exactly the check that was missing
    # when demo mode wrote placeholder bytes.
    info = renderer.probe_video(cache_path)
    if info is None or info.duration <= 0:
        raise PipelineError("Could not generate a valid demo video with FFmpeg.")

    return cache_path


def run_demo_pipeline(project_id: str, n_clips: Optional[int] = None) -> dict:
    """
    Simulate a full job against real media.

    Stages are paced so the progress bar animates realistically, but every output
    is a genuine MP4 produced by the production renderer.
    """
    logger.info("Demo pipeline starting for project %s", project_id)
    requested = max(1, min(n_clips or len(_DEMO_CLIPS), len(_DEMO_CLIPS)))

    try:
        renderer.require_ffmpeg()

        # Stage 1: "download"
        _set_status(project_id, status="downloading", progress=5, error="")
        source_path = _ensure_demo_source()
        _set_status(
            project_id,
            progress=20,
            source_path=source_path,
            duration_seconds=DEMO_DURATION,
            title=_demo_title(project_id),
        )

        # Stage 2: "transcription"
        _set_status(project_id, status="transcribing", progress=25)
        time.sleep(0.6)
        _set_status(
            project_id,
            progress=45,
            transcript_json=DEMO_TRANSCRIPT,
            language="en",
        )

        # Stage 3: "analysis"
        _set_status(project_id, status="analyzing", progress=50)
        time.sleep(0.4)

        clip_ids: list[str] = []
        with sync_session() as db:
            for index, sel in enumerate(_DEMO_CLIPS[:requested]):
                clip = Clip(
                    project_id=project_id,
                    index=index,
                    start_time=sel["start_time"],
                    end_time=sel["end_time"],
                    duration=round(sel["end_time"] - sel["start_time"], 3),
                    virality_score=sel["virality_score"],
                    reason=sel["reason"],
                    suggested_caption=sel["suggested_caption"],
                    hashtags=sel["hashtags"],
                    transcript_segment=_text_between(sel["start_time"], sel["end_time"]),
                    aspect_ratio="9:16",
                    render_status="pending",
                )
                db.add(clip)
                db.flush()
                clip_ids.append(clip.id)
        _set_status(project_id, progress=55)

        # Stage 4: real rendering, through the production renderer
        _set_status(project_id, status="clipping", progress=58)
        segments = DEMO_TRANSCRIPT["segments"]
        succeeded = 0

        for position, clip_id in enumerate(clip_ids):
            with sync_session() as db:
                clip = db.get(Clip, clip_id)
                if clip is None:
                    continue
                clip.render_status = "rendering"
                bounds = (clip.start_time, clip.end_time, clip.aspect_ratio, clip.caption_style)

            try:
                result = renderer.render_clip(
                    source_path=source_path,
                    project_id=project_id,
                    clip_id=clip_id,
                    start_time=bounds[0],
                    end_time=bounds[1],
                    aspect_ratio=bounds[2] or "9:16",
                    caption_segments=segments,
                    caption_style=bounds[3] or "default",
                    burn_captions=True,
                )
            except Exception as exc:
                logger.exception("Demo clip %s failed to render.", clip_id)
                with sync_session() as db:
                    clip = db.get(Clip, clip_id)
                    if clip is not None:
                        clip.render_status = "error"
                        clip.reason = f"{clip.reason}\n[Render failed: {exc}]"[:2000]
            else:
                succeeded += 1
                with sync_session() as db:
                    clip = db.get(Clip, clip_id)
                    if clip is not None:
                        clip.output_path = result["output_path"]
                        clip.thumbnail_path = result["thumbnail_path"]
                        clip.duration = result["duration"]
                        clip.render_status = "done"

            _set_status(
                project_id,
                progress=int(58 + (position + 1) / len(clip_ids) * 42),
            )

        if succeeded == 0:
            raise PipelineError("Demo rendering failed — check that FFmpeg works.")

        _set_status(project_id, status="done", progress=100, error="")
        logger.info("Demo pipeline finished for project %s (%d clips).", project_id, succeeded)
        return {"project_id": project_id, "clips": succeeded, "demo": True}

    except Exception as exc:
        logger.exception("Demo pipeline failed for project %s", project_id)
        _set_status(project_id, status="error", error=f"Demo mode failed: {exc}")
        return {"project_id": project_id, "error": str(exc)}


def _demo_title(project_id: str) -> Optional[str]:
    with sync_session() as db:
        project = db.get(Project, project_id)
        if project is None:
            return None
        return project.title or "Demo: How to grow an audience"


def _text_between(start: float, end: float) -> str:
    return " ".join(text for s, e, text in _DEMO_LINES if e > start and s < end).strip()
