"""
Project endpoints: create from URL or upload, poll status, retry, delete.
"""
import logging
import os
import uuid
from typing import List, Optional

import aiofiles
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import StreamingResponse

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.filenames import archive_filename, clip_filename
from app.core.limiter import limit_create
from app.core.zipstream import stream_zip, zip_members
from app.models.clip import Clip
from app.models.project import Project
from app.models.user import User
from app.schemas.clip import ClipOut, clip_to_dict as _clip_to_dict
from app.schemas.project import ProjectCreate, ProjectDetail, ProjectOut
from app.services import runner
from app.services.downloader import DownloadError, validate_url
from app.services.storage import storage

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["Projects"])

# Container formats FFmpeg can reliably demux for our pipeline.
ALLOWED_VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mpg", ".mpeg", ".wmv", ".flv",
    ".m4a", ".mp3", ".wav", ".aac", ".ogg",  # audio-only sources are valid too
}

_STATUSES_IN_FLIGHT = {"pending", "downloading", "transcribing", "analyzing", "clipping"}


def _project_to_dict(project: Project) -> dict:
    """Plain dict for serialisation — avoids lazy-load greenlet errors."""
    return {
        "id": project.id,
        "title": project.title,
        "source_url": project.source_url,
        "source_filename": project.source_filename,
        "duration_seconds": project.duration_seconds,
        "language": project.language,
        "status": project.status,
        "progress": project.progress,
        "error_message": project.error_message or None,
        "clip_count": project.clip_count,
        "transcript_json": project.transcript_json,
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


async def _load_owned_project(
    project_id: str, db: AsyncSession, user: User
) -> Project:
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    # 404 rather than 403 so project ids can't be enumerated.
    if not project or project.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


async def _enforce_project_quota(db: AsyncSession, user: User) -> None:
    result = await db.execute(
        select(func.count(Project.id)).where(Project.owner_id == user.id)
    )
    if (result.scalar() or 0) >= settings.MAX_PROJECTS_PER_USER:
        raise HTTPException(
            status_code=429,
            detail=(
                f"You've reached the limit of {settings.MAX_PROJECTS_PER_USER} "
                "projects. Delete an old one to make room."
            ),
        )


def _clamp_clip_params(clip_count: int, min_d: int, max_d: int) -> tuple[int, int, int]:
    """Keep user-supplied clip settings inside sane bounds."""
    clip_count = max(1, min(int(clip_count or 5), settings.MAX_CLIPS_PER_PROJECT))
    min_d = max(5, min(int(min_d or 20), 600))
    max_d = max(min_d + 5, min(int(max_d or 90), 900))
    return clip_count, min_d, max_d


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("", response_model=List[ProjectOut])
async def list_projects(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Project)
        .where(Project.owner_id == current_user.id)
        .order_by(Project.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return [ProjectOut.model_validate(_project_to_dict(p)) for p in result.scalars().all()]


@router.post("/url", response_model=ProjectOut, status_code=202)
@limit_create
async def create_project_from_url(
    request: Request,
    body: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not body.source_url:
        raise HTTPException(status_code=400, detail="A video URL is required.")

    # Reject unsupported schemes and internal addresses before creating anything.
    try:
        validate_url(str(body.source_url))
    except DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await _enforce_project_quota(db, current_user)

    clip_count, min_d, max_d = _clamp_clip_params(
        body.clip_count, body.min_clip_duration, body.max_clip_duration
    )

    project = Project(
        id=str(uuid.uuid4()),
        owner_id=current_user.id,
        source_url=str(body.source_url),
        clip_count=clip_count,
        min_clip_duration=min_d,
        max_clip_duration=max_d,
        clip_topic=(body.clip_topic or None),
        status="pending",
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)

    task_id = runner.submit_processing(project.id, clip_count)
    if task_id:
        project.celery_task_id = task_id
        await db.commit()
        await db.refresh(project)

    return ProjectOut.model_validate(_project_to_dict(project))


@router.post("/upload", response_model=ProjectOut, status_code=202)
@limit_create
async def create_project_from_upload(
    request: Request,
    file: UploadFile = File(...),
    clip_count: int = Form(5),
    min_clip_duration: int = Form(20),
    max_clip_duration: int = Form(90),
    clip_topic: Optional[str] = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail=(
                f"'{ext or 'unknown'}' files aren't supported. Upload a video or "
                "audio file (MP4, MOV, MKV, WEBM, MP3, WAV…)."
            ),
        )

    await _enforce_project_quota(db, current_user)
    clip_count, min_d, max_d = _clamp_clip_params(
        clip_count, min_clip_duration, max_clip_duration
    )

    project_id = str(uuid.uuid4())
    upload_dir = storage.project_uploads_dir(project_id)
    dest_path = os.path.join(upload_dir, f"upload_{uuid.uuid4().hex[:8]}{ext}")

    # Stream to disk, enforcing the size cap as we go — a Content-Length header
    # can't be trusted, and buffering a 2 GB upload in memory is not an option.
    written = 0
    try:
        async with aiofiles.open(dest_path, "wb") as fh:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > settings.MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            "That file is larger than the "
                            f"{settings.MAX_UPLOAD_BYTES // (1024**3)} GB upload limit."
                        ),
                    )
                await fh.write(chunk)
    except HTTPException:
        _discard_upload(dest_path, project_id)
        raise
    except Exception as exc:
        _discard_upload(dest_path, project_id)
        logger.exception("Upload failed for user %s", current_user.id)
        raise HTTPException(status_code=500, detail="The upload could not be saved.") from exc

    if written == 0:
        _discard_upload(dest_path, project_id)
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    project = Project(
        id=project_id,
        owner_id=current_user.id,
        title=os.path.splitext(file.filename or "")[0] or "Untitled video",
        source_filename=file.filename,
        source_path=dest_path,
        clip_count=clip_count,
        min_clip_duration=min_d,
        max_clip_duration=max_d,
        clip_topic=(clip_topic or None),
        status="pending",
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)

    task_id = runner.submit_processing(project.id, clip_count)
    if task_id:
        project.celery_task_id = task_id
        await db.commit()
        await db.refresh(project)

    return ProjectOut.model_validate(_project_to_dict(project))


def _discard_upload(path: str, project_id: str) -> None:
    """Remove a partial upload and its directory."""
    try:
        if os.path.exists(path):
            os.remove(path)
        storage.delete_project(project_id)
    except OSError as exc:
        logger.warning("Could not clean up partial upload %s: %s", path, exc)


@router.get("/{project_id}", response_model=ProjectDetail)
async def get_project(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = await _load_owned_project(project_id, db, current_user)

    clips_result = await db.execute(
        select(Clip).where(Clip.project_id == project_id).order_by(Clip.index)
    )
    clips = clips_result.scalars().all()

    payload = _project_to_dict(project)
    payload["clips"] = [ClipOut.model_validate(_clip_to_dict(c)) for c in clips]
    return ProjectDetail.model_validate(payload)


@router.post("/{project_id}/retry", response_model=ProjectOut, status_code=202)
async def retry_project(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Re-run a failed job.

    Transient causes are common — a network blip during download, a provider
    timeout — so this is worth exposing rather than forcing a re-upload.
    """
    project = await _load_owned_project(project_id, db, current_user)

    if project.status in _STATUSES_IN_FLIGHT:
        raise HTTPException(
            status_code=409, detail="This project is already being processed."
        )

    # Clear previous output so the retry starts clean.
    await db.execute(Clip.__table__.delete().where(Clip.project_id == project_id))
    project.status = "pending"
    project.progress = 0
    project.error_message = None
    await db.commit()
    await db.refresh(project)

    task_id = runner.submit_processing(project.id, project.clip_count)
    if task_id:
        project.celery_task_id = task_id
        await db.commit()
        await db.refresh(project)

    return ProjectOut.model_validate(_project_to_dict(project))


@router.delete("/{project_id}", status_code=204)
async def delete_project(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project = await _load_owned_project(project_id, db, current_user)

    await db.delete(project)
    await db.commit()

    # Files last: a failed unlink shouldn't leave an orphan row behind.
    try:
        storage.delete_project(project_id)
    except OSError as exc:
        logger.warning("Could not remove files for project %s: %s", project_id, exc)


@router.get("/{project_id}/download")
async def download_all_clips(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Stream every rendered clip as one ZIP.

    The frontend used to click a hidden <a> once per clip, which browsers block
    after the first download. One archive is a single user-initiated download,
    and it streams so a 20-clip project never has to fit in memory.
    """
    project = await _load_owned_project(project_id, db, current_user)

    result = await db.execute(
        select(Clip)
        .where(Clip.project_id == project_id, Clip.render_status == "done")
        .order_by(Clip.index)
    )
    clips = [c for c in result.scalars().all() if c.output_path]

    members = zip_members(
        (clip.output_path, clip_filename(project.title, clip.index)) for clip in clips
    )

    if not members:
        raise HTTPException(
            status_code=404, detail="This project has no rendered clips to download yet."
        )

    return StreamingResponse(
        stream_zip(members),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{archive_filename(project.title)}"',
            "Cache-Control": "no-store",
        },
    )
