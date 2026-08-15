"""
The video processing pipeline, written once and shared by every backend.

Stages: acquire source → transcribe → select clips → render each clip.

This module is deliberately synchronous and framework-free. It knows nothing
about Celery, threads, or FastAPI — `services/runner.py` decides where it runs.
That keeps one implementation of the actual work regardless of deployment shape.

Progress is written straight to the database so the UI can poll it, and each
stage owns a slice of the 0-100 range:

    download/upload    0 → 20
    transcription     20 → 45
    clip selection    45 → 55
    rendering         55 → 100
"""
import json
import logging
import os
from typing import Optional

from app.core.database import sync_session
from app.models.clip import Clip
from app.models.project import Project
from app.services import clipper, downloader, renderer
from app.services.storage import storage
from app.services.transcriber import TranscriptionError, transcribe

logger = logging.getLogger(__name__)

# Stage progress boundaries.
_P_DOWNLOAD = (0, 20)
_P_TRANSCRIBE = (20, 45)
_P_SELECT = (45, 55)
_P_RENDER = (55, 100)


class PipelineError(RuntimeError):
    """A stage failed in a way that should mark the project errored."""


# ── Database helpers ──────────────────────────────────────────────────────────

def _set_status(
    project_id: str,
    status: Optional[str] = None,
    progress: Optional[int] = None,
    error: Optional[str] = None,
    **fields,
) -> None:
    """Patch project state in its own short transaction."""
    try:
        with sync_session() as db:
            project = db.get(Project, project_id)
            if project is None:
                return
            if status is not None:
                project.status = status
            if progress is not None:
                project.progress = max(0, min(100, int(progress)))
            if error is not None:
                project.error_message = error[:2000]
            for key, value in fields.items():
                setattr(project, key, value)
    except Exception as exc:
        # Never let a status write break the job it's reporting on.
        logger.warning("Could not update project %s: %s", project_id, exc)


def _scaled_progress(bounds: tuple[int, int], pct: float) -> int:
    low, high = bounds
    return int(low + (high - low) * max(0.0, min(100.0, pct)) / 100.0)


def _stage_reporter(project_id: str, bounds: tuple[int, int]):
    """A callback that maps a 0-100 stage percentage into the global range."""
    last = {"value": -1}

    def report(pct: float) -> None:
        value = _scaled_progress(bounds, pct)
        # Only write when the number actually moves — keeps DB churn down.
        if value != last["value"]:
            last["value"] = value
            _set_status(project_id, progress=value)

    return report


# ── Stages ────────────────────────────────────────────────────────────────────

def _acquire_source(project_id: str) -> tuple[str, dict]:
    """
    Make sure a local source file exists, downloading it if the project was
    created from a URL. Returns (path, metadata).
    """
    with sync_session() as db:
        project = db.get(Project, project_id)
        if project is None:
            raise PipelineError("Project no longer exists.")
        source_url = project.source_url
        source_path = project.source_path
        title = project.title

    if source_path and os.path.exists(source_path):
        # Uploaded file — already on disk.
        _set_status(project_id, status="downloading", progress=_P_DOWNLOAD[1])
        info = renderer.probe_video(source_path)
        return source_path, {
            "duration": info.duration if info else None,
            "title": title,
        }

    if not source_url:
        raise PipelineError("This project has no source file or URL.")

    _set_status(project_id, status="downloading", progress=_P_DOWNLOAD[0], error="")
    try:
        result = downloader.download_video(
            project_id,
            source_url,
            progress_callback=_stage_reporter(project_id, _P_DOWNLOAD),
        )
    except downloader.DownloadError as exc:
        raise PipelineError(str(exc)) from exc

    _set_status(
        project_id,
        progress=_P_DOWNLOAD[1],
        source_path=result["path"],
        title=title or result.get("title") or "Untitled video",
        duration_seconds=result.get("duration"),
    )
    return result["path"], result


def _run_transcription(project_id: str, source_path: str) -> dict:
    _set_status(project_id, status="transcribing", progress=_P_TRANSCRIBE[0])
    try:
        transcript = transcribe(
            source_path,
            progress_callback=_stage_reporter(project_id, _P_TRANSCRIBE),
        )
    except TranscriptionError as exc:
        raise PipelineError(str(exc)) from exc

    # Persist the transcript both as JSON on the row (for the API) and as a file
    # (so a large transcript doesn't have to be re-derived).
    transcript_path = os.path.join(
        storage.project_outputs_dir(project_id), "transcript.json"
    )
    try:
        with open(transcript_path, "w", encoding="utf-8") as fh:
            json.dump(transcript, fh, ensure_ascii=False)
    except OSError as exc:
        logger.warning("Could not write transcript file: %s", exc)
        transcript_path = None

    _set_status(
        project_id,
        progress=_P_TRANSCRIBE[1],
        transcript_json=transcript,
        transcript_path=transcript_path,
        language=transcript.get("language"),
    )
    return transcript


def _select_and_store_clips(project_id: str, transcript: dict) -> list[str]:
    """Pick clips and write them as pending Clip rows. Returns their ids in rank order."""
    _set_status(project_id, status="analyzing", progress=_P_SELECT[0])

    with sync_session() as db:
        project = db.get(Project, project_id)
        if project is None:
            raise PipelineError("Project no longer exists.")
        n = project.clip_count or 5
        min_d = project.min_clip_duration or 20
        max_d = project.max_clip_duration or 90
        topic = project.clip_topic
        aspect = "9:16"

    selections = clipper.select_clips(
        transcript, n=n, min_duration=min_d, max_duration=max_d, topic=topic
    )
    if not selections:
        raise PipelineError(
            "No suitable clips were found. The video may be too short or contain "
            "little speech."
        )

    clip_ids: list[str] = []
    with sync_session() as db:
        for index, sel in enumerate(selections):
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
                transcript_segment=sel["transcript_segment"],
                hook_text=sel.get("hook_text"),
                aspect_ratio=aspect,
                render_status="pending",
            )
            db.add(clip)
            db.flush()  # assign the id before we leave the transaction
            clip_ids.append(clip.id)

    _set_status(project_id, progress=_P_SELECT[1])
    logger.info("Project %s: stored %d clips.", project_id, len(clip_ids))
    return clip_ids


def _render_clips(project_id: str, source_path: str, clip_ids: list[str], transcript: dict) -> int:
    """
    Render every pending clip. Returns the number that succeeded.

    One clip failing doesn't fail the project — that clip is marked errored and
    the rest still render, which is almost always what the user wants.
    """
    _set_status(project_id, status="clipping", progress=_P_RENDER[0])

    segments = transcript.get("segments") or []
    total = len(clip_ids) or 1
    succeeded = 0

    for position, clip_id in enumerate(clip_ids):
        with sync_session() as db:
            clip = db.get(Clip, clip_id)
            if clip is None:
                continue
            clip.render_status = "rendering"
            params = {
                "start_time": clip.start_time,
                "end_time": clip.end_time,
                "aspect_ratio": clip.aspect_ratio or "9:16",
                "caption_style": clip.caption_style or "default",
                "reframe_mode": clip.reframe_mode or "crop",
                "burn_captions": clip.burn_captions if clip.burn_captions is not None else True,
                "hook_text": clip.hook_text,
            }

        try:
            result = renderer.render_clip(
                source_path=source_path,
                project_id=project_id,
                clip_id=clip_id,
                start_time=params["start_time"],
                end_time=params["end_time"],
                aspect_ratio=params["aspect_ratio"],
                caption_segments=segments,
                caption_style=params["caption_style"],
                burn_captions=params["burn_captions"],
                reframe_mode=params["reframe_mode"],
                hook_text=params["hook_text"],
            )
        except Exception as exc:
            logger.exception("Clip %s failed to render.", clip_id)
            _mark_clip_error(clip_id, str(exc))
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
            progress=_scaled_progress(_P_RENDER, (position + 1) / total * 100),
        )

    return succeeded


# ── Entry points ──────────────────────────────────────────────────────────────

def process_video(project_id: str, n_clips: Optional[int] = None) -> dict:
    """
    Run the whole pipeline for a project.

    Called by every backend (thread pool, Celery, or synchronously in tests).
    Catches its own exceptions and records them on the project, because there is
    no caller waiting to handle them.
    """
    logger.info("Pipeline starting for project %s", project_id)

    if n_clips:
        _set_status(project_id, clip_count=n_clips)

    try:
        renderer.require_ffmpeg()

        source_path, _meta = _acquire_source(project_id)
        transcript = _run_transcription(project_id, source_path)
        clip_ids = _select_and_store_clips(project_id, transcript)
        succeeded = _render_clips(project_id, source_path, clip_ids, transcript)

        if succeeded == 0:
            raise PipelineError(
                "Every clip failed to render. Check the server logs and that "
                "FFmpeg is working."
            )

        message = ""
        if succeeded < len(clip_ids):
            message = f"{len(clip_ids) - succeeded} of {len(clip_ids)} clips failed to render."

        _set_status(project_id, status="done", progress=100, error=message)
        logger.info(
            "Pipeline finished for project %s (%d/%d clips).",
            project_id, succeeded, len(clip_ids),
        )
        return {"project_id": project_id, "clips": succeeded, "requested": len(clip_ids)}

    except PipelineError as exc:
        logger.error("Pipeline failed for project %s: %s", project_id, exc)
        _set_status(project_id, status="error", error=str(exc))
        return {"project_id": project_id, "error": str(exc)}

    except Exception as exc:
        logger.exception("Unexpected pipeline failure for project %s", project_id)
        _set_status(
            project_id,
            status="error",
            error=f"Unexpected error while processing the video: {exc}",
        )
        return {"project_id": project_id, "error": str(exc)}


def rerender_clip(
    clip_id: str,
    aspect_ratio: Optional[str] = None,
    caption_style: Optional[str] = None,
    burn_captions: bool = True,
    start_time: Optional[float] = None,
    end_time: Optional[float] = None,
    reframe_mode: str = "crop",
) -> dict:
    """
    Re-render a single clip with new settings (aspect ratio, caption style, trim).

    Used by the editor. Returns {"clip_id", "output_path"} or raises PipelineError.
    """
    with sync_session() as db:
        clip = db.get(Clip, clip_id)
        if clip is None:
            raise PipelineError("Clip not found.")

        project = db.get(Project, clip.project_id)
        if project is None:
            raise PipelineError("Parent project not found.")

        if aspect_ratio:
            clip.aspect_ratio = aspect_ratio
        if caption_style:
            clip.caption_style = caption_style
        if start_time is not None:
            clip.start_time = max(0.0, float(start_time))
        if end_time is not None:
            clip.end_time = float(end_time)
        clip.duration = round(clip.end_time - clip.start_time, 3)
        clip.render_status = "rendering"
        clip.error_message = None
        clip.reframe_mode = reframe_mode
        clip.burn_captions = burn_captions

        params = {
            "project_id": clip.project_id,
            "start_time": clip.start_time,
            "end_time": clip.end_time,
            "aspect_ratio": clip.aspect_ratio or "9:16",
            "caption_style": clip.caption_style or "default",
            # Read from the row: the router commits hook edits before submitting,
            # so this is always the value the user just saved.
            "hook_text": clip.hook_text,
            "source_path": project.source_path,
            "transcript": project.transcript_json or {},
        }

    if not params["source_path"] or not os.path.exists(params["source_path"]):
        _mark_clip_error(clip_id, "The original video file is no longer available.")
        raise PipelineError(
            "The original video file is no longer available on the server."
        )

    try:
        result = renderer.render_clip(
            source_path=params["source_path"],
            project_id=params["project_id"],
            clip_id=clip_id,
            start_time=params["start_time"],
            end_time=params["end_time"],
            aspect_ratio=params["aspect_ratio"],
            caption_segments=(params["transcript"].get("segments") or []),
            caption_style=params["caption_style"],
            burn_captions=burn_captions,
            reframe_mode=reframe_mode,
            hook_text=params["hook_text"],
        )
    except Exception as exc:
        logger.exception("Re-render failed for clip %s", clip_id)
        _mark_clip_error(clip_id, str(exc))
        raise PipelineError(str(exc)) from exc

    with sync_session() as db:
        clip = db.get(Clip, clip_id)
        if clip is not None:
            clip.output_path = result["output_path"]
            clip.thumbnail_path = result["thumbnail_path"]
            clip.duration = result["duration"]
            clip.render_status = "done"

    return {"clip_id": clip_id, "output_path": result["output_path"]}


# Public alias — demo mode reports progress through the same writer.
set_project_status = _set_status


def _mark_clip_error(clip_id: str, message: str) -> None:
    try:
        with sync_session() as db:
            clip = db.get(Clip, clip_id)
            if clip is not None:
                clip.render_status = "error"
                clip.error_message = str(message)[:2000]
    except Exception as exc:
        logger.warning("Could not mark clip %s errored: %s", clip_id, exc)

