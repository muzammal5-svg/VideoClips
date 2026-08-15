"""
Clip endpoints: read, edit (with re-render), delete, stream, download, thumbnail.
"""
import logging
import os
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.filenames import clip_filename
from app.core.ranged import ranged_file_response
from app.models.clip import Clip
from app.models.project import Project
from app.models.user import User
from app.schemas.clip import ClipOut, ClipUpdate, clip_to_dict as _clip_to_dict
from app.services import runner
from app.services.captions import available_styles

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clips", tags=["Clips"])

# Changing any of these alters the encoded output, so the clip must be re-cut.
# hook_text is here because it is burned into the video, not just metadata.
_RENDER_AFFECTING = {
    "start_time", "end_time", "aspect_ratio", "caption_style",
    "reframe_mode", "burn_captions", "hook_text",
}


async def _load_owned_clip(clip_id: str, db: AsyncSession, user: User) -> Clip:
    """Fetch a clip, 404ing unless the caller owns its project."""
    result = await db.execute(
        select(Clip, Project)
        .join(Project, Project.id == Clip.project_id)
        .where(Clip.id == clip_id)
    )
    row = result.first()
    # 404 rather than 403 everywhere so ids can't be probed for existence.
    if row is None or row[1].owner_id != user.id:
        raise HTTPException(status_code=404, detail="Clip not found")
    return row[0]


# ── Metadata ──────────────────────────────────────────────────────────────────

@router.get("/styles", tags=["Clips"])
async def list_caption_styles():
    """Caption presets available to the editor."""
    return {"styles": available_styles()}


@router.get("/{clip_id}", response_model=ClipOut)
async def get_clip(
    clip_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clip = await _load_owned_clip(clip_id, db, current_user)
    return ClipOut.model_validate(_clip_to_dict(clip))


@router.patch("/{clip_id}", response_model=ClipOut)
async def update_clip(
    clip_id: str,
    body: ClipUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Update a clip. Edits that change the encode queue a re-render and return with
    `render_status: "pending"` — the client polls until it flips to "done".
    """
    clip = await _load_owned_clip(clip_id, db, current_user)

    if clip.render_status == "rendering":
        raise HTTPException(
            status_code=409, detail="This clip is currently rendering. Try again shortly."
        )

    # `exclude_unset` keeps this a true PATCH — only fields the client sent are
    # applied. `exclude_none` is deliberately NOT used: an explicit null is the
    # way to clear a nullable field (hook_text) rather than skip it.
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        return ClipOut.model_validate(_clip_to_dict(clip))

    needs_rerender = bool(_RENDER_AFFECTING & changes.keys())

    for field, value in changes.items():
        setattr(clip, field, value)

    # Validate the trim against the source before committing to a render.
    if needs_rerender:
        project = await db.get(Project, clip.project_id)
        source_duration = (project.duration_seconds or 0) if project else 0
        if source_duration and clip.end_time > source_duration + 0.5:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"end_time is past the end of the video "
                    f"({source_duration:.1f}s)."
                ),
            )
        if clip.end_time <= clip.start_time:
            raise HTTPException(status_code=400, detail="end_time must be after start_time.")

        clip.duration = round(clip.end_time - clip.start_time, 3)
        clip.render_status = "pending"
        clip.error_message = None

    await db.commit()
    await db.refresh(clip)

    if needs_rerender:
        runner.submit_rerender(
            clip.id,
            aspect_ratio=clip.aspect_ratio,
            caption_style=clip.caption_style,
            burn_captions=bool(clip.burn_captions),
            start_time=clip.start_time,
            end_time=clip.end_time,
            reframe_mode=clip.reframe_mode or "crop",
        )

    return ClipOut.model_validate(_clip_to_dict(clip))


@router.post("/{clip_id}/rerender", response_model=ClipOut, status_code=202)
async def rerender_clip_endpoint(
    clip_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Re-run the render with the clip's current settings (retry after a failure)."""
    clip = await _load_owned_clip(clip_id, db, current_user)

    if clip.render_status == "rendering":
        raise HTTPException(status_code=409, detail="This clip is already rendering.")

    clip.render_status = "pending"
    clip.error_message = None
    await db.commit()
    await db.refresh(clip)

    runner.submit_rerender(
        clip.id,
        aspect_ratio=clip.aspect_ratio,
        caption_style=clip.caption_style,
        burn_captions=bool(clip.burn_captions),
        start_time=clip.start_time,
        end_time=clip.end_time,
        reframe_mode=clip.reframe_mode or "crop",
    )
    return ClipOut.model_validate(_clip_to_dict(clip))


@router.delete("/{clip_id}", status_code=204)
async def delete_clip(
    clip_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clip = await _load_owned_clip(clip_id, db, current_user)
    paths = [clip.output_path, clip.thumbnail_path]

    await db.delete(clip)
    await db.commit()

    for path in paths:
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError as exc:
                logger.warning("Could not delete %s: %s", path, exc)


# ── Media ─────────────────────────────────────────────────────────────────────

@router.get("/{clip_id}/stream")
async def stream_clip(
    clip_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Stream a clip with Range support.

    `<video>` relies on 206 responses to seek and, in Safari, to start playback
    at all — so this must not be a plain FileResponse.
    """
    clip = await _load_owned_clip(clip_id, db, current_user)
    _require_rendered(clip)
    return ranged_file_response(
        clip.output_path,
        request,
        media_type="video/mp4",
        cache_seconds=3600,
    )


@router.get("/{clip_id}/download")
async def download_clip(
    clip_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clip = await _load_owned_clip(clip_id, db, current_user)
    _require_rendered(clip)

    project = await db.get(Project, clip.project_id)
    filename = clip_filename(project.title if project else "clip", clip.index)

    return ranged_file_response(
        clip.output_path,
        request,
        media_type="video/mp4",
        filename=filename,
        as_attachment=True,
    )


@router.get("/{clip_id}/thumbnail")
async def get_thumbnail(
    clip_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    clip = await _load_owned_clip(clip_id, db, current_user)

    if not clip.thumbnail_path or not os.path.exists(clip.thumbnail_path):
        raise HTTPException(status_code=404, detail="Thumbnail not available yet.")

    return ranged_file_response(
        clip.thumbnail_path,
        request,
        media_type="image/jpeg",
        cache_seconds=86400,
    )


def _require_rendered(clip: Clip) -> None:
    """Turn "not ready" into a clear status code the UI can act on."""
    if clip.render_status == "error":
        raise HTTPException(
            status_code=422,
            detail=clip.error_message or "This clip failed to render.",
        )
    if clip.render_status != "done" or not clip.output_path:
        raise HTTPException(
            status_code=409,
            detail="This clip is still rendering. Try again in a moment.",
        )
    if not os.path.exists(clip.output_path):
        raise HTTPException(
            status_code=404,
            detail="The rendered file is missing from the server.",
        )
