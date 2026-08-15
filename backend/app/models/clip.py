import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.core.database import Base


class Clip(Base):
    __tablename__ = "clips"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_id: Mapped[str] = mapped_column(
        String, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Segment info
    index: Mapped[int] = mapped_column(Integer, default=0)  # rank in the project
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
    duration: Mapped[float] = mapped_column(Float, nullable=False)
    virality_score: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(Text, nullable=True)

    # Generated metadata
    suggested_caption: Mapped[str] = mapped_column(Text, nullable=True)
    hashtags: Mapped[list] = mapped_column(JSON, nullable=True)
    transcript_segment: Mapped[str] = mapped_column(Text, nullable=True)
    hook_text: Mapped[str] = mapped_column(String, nullable=True)

    # Render settings
    aspect_ratio: Mapped[str] = mapped_column(String, default="9:16")  # 9:16 | 1:1 | 16:9 | 4:5
    caption_style: Mapped[str] = mapped_column(String, default="default")
    reframe_mode: Mapped[str] = mapped_column(String, default="crop")  # crop | blur | fit
    burn_captions: Mapped[bool] = mapped_column(Boolean, default=True)

    # Output files
    output_path: Mapped[str] = mapped_column(String, nullable=True)
    thumbnail_path: Mapped[str] = mapped_column(String, nullable=True)

    # Status
    render_status: Mapped[str] = mapped_column(String, default="pending")
    # pending | rendering | done | error
    error_message: Mapped[str] = mapped_column(Text, nullable=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    published_to: Mapped[list] = mapped_column(JSON, nullable=True)

    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    project: Mapped["Project"] = relationship("Project", back_populates="clips")
