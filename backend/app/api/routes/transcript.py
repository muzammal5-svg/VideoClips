from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel

from app.core.database import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.models.project import Project

router = APIRouter(prefix="/transcript", tags=["Transcript"])


class TranscriptUpdate(BaseModel):
    segments: list


@router.get("/{project_id}")
async def get_transcript(
    project_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project or project.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Project not found")

    transcript = project.transcript_json
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not yet available")

    return transcript


@router.put("/{project_id}")
async def update_transcript(
    project_id: str,
    body: TranscriptUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project or project.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Project not found")

    existing = project.transcript_json or {}
    project.transcript_json = {
        **existing,
        "segments": body.segments,
        "full_text": " ".join(s.get("text", "") for s in body.segments),
    }
    await db.commit()
    return {"message": "Transcript updated", "segment_count": len(body.segments)}
