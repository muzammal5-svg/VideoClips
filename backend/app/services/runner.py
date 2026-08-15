"""
Job dispatch: decides where the pipeline actually runs.

Backends (set via `PIPELINE_BACKEND`):

  thread  — a bounded ThreadPoolExecutor inside the API process. No Redis, no
            separate worker, nothing to deploy. The work is subprocess-bound
            (FFmpeg) and C-extension-bound (CTranslate2), both of which release
            the GIL, so threads give real parallelism here. This is the default
            because it makes the app work out of the box.

  celery  — dispatch to Celery workers over Redis for horizontal scale-out.

Both call the same `services.pipeline` functions, so behaviour is identical;
only the execution location differs.
"""
import atexit
import logging
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

_executor: Optional[ThreadPoolExecutor] = None
_executor_lock = threading.Lock()

# Keeps a reference to in-flight futures so they aren't garbage collected and so
# /health can report queue depth.
_inflight: dict[str, Future] = {}
_inflight_lock = threading.Lock()


def _get_executor() -> ThreadPoolExecutor:
    global _executor
    if _executor is None:
        with _executor_lock:
            if _executor is None:
                _executor = ThreadPoolExecutor(
                    max_workers=settings.PIPELINE_WORKERS,
                    thread_name_prefix="pipeline",
                )
                logger.info(
                    "Started in-process pipeline pool (%d workers).",
                    settings.PIPELINE_WORKERS,
                )
    return _executor


def _track(job_id: str, future: Future) -> None:
    with _inflight_lock:
        _inflight[job_id] = future

    def _done(_f: Future) -> None:
        with _inflight_lock:
            _inflight.pop(job_id, None)

    future.add_done_callback(_done)


def active_jobs() -> int:
    """How many jobs are queued or running in-process."""
    with _inflight_lock:
        return len(_inflight)


# ── Dispatch ──────────────────────────────────────────────────────────────────

def submit_processing(project_id: str, n_clips: Optional[int] = None) -> Optional[str]:
    """
    Queue the full pipeline for a project.

    Returns a task id for Celery, or None for the thread backend (there's no
    external handle to track — progress lives on the project row either way).
    """
    if settings.DEMO_MODE:
        # Demo mode still renders real video, so it runs on the same pool; it
        # just skips the download and transcription work.
        from app.services.demo_pipeline import run_demo_pipeline

        future = _get_executor().submit(run_demo_pipeline, project_id, n_clips)
        _track(f"demo:{project_id}", future)
        logger.info("Queued demo project %s.", project_id)
        return None

    if settings.PIPELINE_BACKEND == "celery":
        return _submit_celery("process_video", project_id, n_clips)

    from app.services.pipeline import process_video

    future = _get_executor().submit(process_video, project_id, n_clips)
    _track(f"process:{project_id}", future)
    logger.info("Queued project %s on the in-process pool.", project_id)
    return None


def submit_rerender(clip_id: str, **kwargs) -> Optional[str]:
    """Queue a single-clip re-render (editor changes)."""
    if settings.PIPELINE_BACKEND == "celery":
        return _submit_celery("render_clip", clip_id, kwargs)

    from app.services.pipeline import rerender_clip

    def _run():
        try:
            return rerender_clip(clip_id, **kwargs)
        except Exception:
            # rerender_clip already recorded the failure on the clip row; log and
            # swallow so the pool thread doesn't die with an unretrieved exception.
            logger.exception("Re-render job failed for clip %s", clip_id)
            return None

    future = _get_executor().submit(_run)
    _track(f"render:{clip_id}", future)
    return None


def _submit_celery(kind: str, *args) -> Optional[str]:
    """Dispatch to Celery, falling back to threads if the broker is unreachable."""
    try:
        from app.workers.tasks import process_video_task, render_clip_task

        task = process_video_task if kind == "process_video" else render_clip_task
        if kind == "process_video":
            project_id, n_clips = args
            result = task.delay(project_id, n_clips)
        else:
            clip_id, kwargs = args
            result = task.delay(clip_id, **kwargs)
        return result.id
    except Exception as exc:
        # A dead broker shouldn't turn into a 500 — degrade to in-process work.
        logger.error(
            "Celery dispatch failed (%s) — running in-process instead. "
            "Check that Redis is reachable at %s.",
            exc, settings.CELERY_BROKER_URL,
        )
        if kind == "process_video":
            from app.services.pipeline import process_video

            future = _get_executor().submit(process_video, *args)
            _track(f"process:{args[0]}", future)
        else:
            from app.services.pipeline import rerender_clip

            clip_id, kwargs = args
            future = _get_executor().submit(rerender_clip, clip_id, **kwargs)
            _track(f"render:{clip_id}", future)
        return None


def shutdown(wait: bool = False) -> None:
    """Stop the pool on application shutdown."""
    global _executor
    with _executor_lock:
        if _executor is not None:
            logger.info("Shutting down the pipeline pool.")
            _executor.shutdown(wait=wait, cancel_futures=not wait)
            _executor = None


atexit.register(shutdown, False)
