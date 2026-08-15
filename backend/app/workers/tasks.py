"""
Celery task definitions.

These are deliberately thin: all real work lives in `services/pipeline.py` so
the Celery and in-process backends run byte-for-byte the same logic. Adding a
stage means editing the pipeline, not both call sites.
"""
import logging
from typing import Optional

from app.services import pipeline
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.workers.tasks.process_video_task",
    bind=True,
    # Rendering is long and expensive; a retry storm would be worse than a clean
    # failure the user can see and re-trigger from the UI.
    max_retries=0,
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=60 * 60 * 3,
    time_limit=60 * 60 * 3 + 300,
)
def process_video_task(self, project_id: str, n_clips: Optional[int] = None) -> dict:
    """Run the full pipeline for a project."""
    logger.info("Celery task %s: processing project %s", self.request.id, project_id)
    return pipeline.process_video(project_id, n_clips)


@celery_app.task(
    name="app.workers.tasks.render_clip_task",
    bind=True,
    max_retries=0,
    acks_late=True,
    reject_on_worker_lost=True,
    soft_time_limit=60 * 45,
    time_limit=60 * 45 + 120,
)
def render_clip_task(self, clip_id: str, **kwargs) -> dict:
    """Re-render one clip with new editor settings."""
    logger.info("Celery task %s: re-rendering clip %s", self.request.id, clip_id)
    try:
        return pipeline.rerender_clip(clip_id, **kwargs)
    except pipeline.PipelineError as exc:
        # The clip row is already marked errored — don't retry, just report.
        logger.error("Clip %s re-render failed: %s", clip_id, exc)
        return {"clip_id": clip_id, "error": str(exc)}


# Backwards-compatible aliases: earlier revisions dispatched these names.
process_video = process_video_task
render_clip = render_clip_task
