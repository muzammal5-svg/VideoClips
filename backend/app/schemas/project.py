from pydantic import BaseModel
from typing import Optional, List, TYPE_CHECKING
from datetime import datetime

if TYPE_CHECKING:
    from app.schemas.clip import ClipOut


class ProjectCreate(BaseModel):
    source_url: Optional[str] = None
    clip_count: int = 5
    min_clip_duration: int = 30
    max_clip_duration: int = 90
    clip_topic: Optional[str] = None


class ProjectOut(BaseModel):
    id: str
    title: Optional[str] = None
    source_url: Optional[str] = None
    source_filename: Optional[str] = None
    duration_seconds: Optional[float] = None
    language: Optional[str] = None
    status: str
    progress: int
    error_message: Optional[str] = None
    clip_count: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ProjectDetail(ProjectOut):
    transcript_json: Optional[dict] = None
    clips: List["ClipOut"] = []

    model_config = {"from_attributes": True}


# Resolve forward reference
from app.schemas.clip import ClipOut  # noqa: E402
ProjectDetail.model_rebuild()
