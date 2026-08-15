"""
Health and capability reporting.

`/health` is a liveness probe. `/health/ready` is a readiness probe that fails
when a dependency the pipeline actually needs is missing — most often FFmpeg,
which is the difference between "the API is up" and "videos can be produced".
"""
import logging

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.core.config import settings
from app.core.database import engine
from app.services import runner

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Health"])


def _ffmpeg_status() -> dict:
    from app.services import renderer

    return {
        "ffmpeg": renderer.ffmpeg_available(),
        "ffprobe": renderer.ffprobe_available(),
    }


async def _database_ok() -> bool:
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        return False


@router.get("/health")
async def health():
    """Liveness: the process is serving requests."""
    return {"status": "ok", "app": settings.APP_NAME, "version": "1.0.0"}


@router.get("/health/ready")
async def ready(response: Response):
    """
    Readiness: everything needed to process a video is present.

    Returns 503 when it isn't, so a load balancer or `docker healthcheck` can
    keep traffic away from an instance that would only produce failed jobs.
    """
    media = _ffmpeg_status()
    database_ok = await _database_ok()

    checks = {
        "database": database_ok,
        "ffmpeg": media["ffmpeg"],
        "ffprobe": media["ffprobe"],
    }
    ok = all(checks.values())
    if not ok:
        response.status_code = 503

    return {
        "status": "ready" if ok else "degraded",
        "checks": checks,
        "hint": None if ok else "Install FFmpeg and make sure it is on PATH.",
    }


@router.get("/health/capabilities")
async def capabilities():
    """
    What this instance can do, for the UI to adapt to.

    No secrets are returned — only whether a key is configured.
    """
    media = _ffmpeg_status()
    return {
        "pipeline": {
            "backend": settings.PIPELINE_BACKEND,
            "workers": settings.PIPELINE_WORKERS,
            "active_jobs": runner.active_jobs(),
            "demo_mode": settings.DEMO_MODE,
        },
        "media": media,
        "transcription": {
            "backend": settings.WHISPER_BACKEND,
            "model": settings.WHISPER_MODEL,
            "device": settings.WHISPER_DEVICE,
        },
        "clip_selection": {
            "provider": settings.active_llm_provider,
            "llm_available": settings.has_llm,
            # The heuristic scorer means no key is ever required.
            "openai_configured": bool(settings.OPENAI_API_KEY),
            "anthropic_configured": bool(settings.ANTHROPIC_API_KEY),
        },
        "limits": {
            "max_upload_bytes": settings.MAX_UPLOAD_BYTES,
            "max_clips_per_project": settings.MAX_CLIPS_PER_PROJECT,
            "max_source_duration_seconds": settings.MAX_SOURCE_DURATION_SECONDS,
        },
        "rendering": {
            "aspect_ratios": _aspect_ratios(),
            "caption_styles": _caption_styles(),
            "reframe_modes": ["crop", "blur", "fit"],
        },
    }


def _aspect_ratios() -> list[str]:
    from app.services.renderer import ASPECT_RATIO_MAP

    return list(ASPECT_RATIO_MAP)


def _caption_styles() -> list[str]:
    from app.services.captions import CAPTION_STYLES

    return list(CAPTION_STYLES)
