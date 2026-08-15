from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.services.captions import CAPTION_STYLES
from app.services.renderer import ASPECT_RATIO_MAP

REFRAME_MODES = ("crop", "blur", "fit")


class ClipOut(BaseModel):
    id: str
    project_id: str
    index: int
    start_time: float
    end_time: float
    duration: float
    virality_score: float
    reason: Optional[str] = None
    suggested_caption: Optional[str] = None
    hashtags: Optional[List[str]] = None
    transcript_segment: Optional[str] = None
    aspect_ratio: str
    output_path: Optional[str] = None
    thumbnail_path: Optional[str] = None
    caption_style: str
    render_status: str
    is_published: bool
    hook_text: Optional[str] = None
    reframe_mode: Optional[str] = None
    burn_captions: Optional[bool] = None
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}


def clip_to_dict(clip) -> dict:
    """
    Serialise a Clip ORM row to a plain dict.

    Reading attributes eagerly here avoids lazy-load greenlet errors on the async
    session. Both the clips and projects routers use this one function — two
    hand-maintained copies had already drifted apart and dropped fields.
    """
    return {
        "id": clip.id,
        "project_id": clip.project_id,
        "index": clip.index,
        "start_time": clip.start_time,
        "end_time": clip.end_time,
        "duration": clip.duration,
        "virality_score": clip.virality_score,
        "reason": clip.reason,
        "suggested_caption": clip.suggested_caption,
        "hashtags": clip.hashtags,
        "transcript_segment": clip.transcript_segment,
        "aspect_ratio": clip.aspect_ratio,
        "output_path": clip.output_path,
        "thumbnail_path": clip.thumbnail_path,
        "caption_style": clip.caption_style,
        "render_status": clip.render_status,
        "is_published": clip.is_published,
        "hook_text": clip.hook_text,
        "reframe_mode": clip.reframe_mode,
        "burn_captions": clip.burn_captions,
        "error_message": clip.error_message,
    }


class ClipUpdate(BaseModel):
    """
    Partial clip update.

    Every field is optional; only what's supplied is applied. Changing anything
    that affects the encode marks the clip for re-render.
    """

    start_time: Optional[float] = Field(default=None, ge=0)
    end_time: Optional[float] = Field(default=None, gt=0)
    aspect_ratio: Optional[str] = None
    caption_style: Optional[str] = None
    suggested_caption: Optional[str] = Field(default=None, max_length=300)
    hashtags: Optional[List[str]] = None
    hook_text: Optional[str] = Field(default=None, max_length=80)
    reframe_mode: Optional[str] = None
    burn_captions: Optional[bool] = None
    is_published: Optional[bool] = None

    @field_validator("aspect_ratio")
    @classmethod
    def _known_aspect(cls, v):
        if v is not None and v not in ASPECT_RATIO_MAP:
            raise ValueError(
                f"aspect_ratio must be one of: {', '.join(ASPECT_RATIO_MAP)}"
            )
        return v

    @field_validator("caption_style")
    @classmethod
    def _known_style(cls, v):
        if v is not None and v not in CAPTION_STYLES:
            raise ValueError(
                f"caption_style must be one of: {', '.join(CAPTION_STYLES)}"
            )
        return v

    @field_validator("reframe_mode")
    @classmethod
    def _known_reframe(cls, v):
        if v is not None and v not in REFRAME_MODES:
            raise ValueError(f"reframe_mode must be one of: {', '.join(REFRAME_MODES)}")
        return v

    @field_validator("hashtags")
    @classmethod
    def _tidy_hashtags(cls, v):
        if v is None:
            return v
        cleaned = []
        for tag in v[:10]:
            text = str(tag).strip()
            if not text:
                continue
            cleaned.append(text if text.startswith("#") else f"#{text}")
        return cleaned

    @model_validator(mode="after")
    def _ordered_times(self):
        if self.start_time is not None and self.end_time is not None:
            if self.end_time <= self.start_time:
                raise ValueError("end_time must be after start_time")
            if self.end_time - self.start_time < 1.0:
                raise ValueError("A clip must be at least 1 second long")
        return self
