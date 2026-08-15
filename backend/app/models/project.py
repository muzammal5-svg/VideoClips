from sqlalchemy import String, Integer, Float, Text, ForeignKey, DateTime, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.core.database import Base
import uuid


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    owner_id: Mapped[str] = mapped_column(String, ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=True)
    source_url: Mapped[str] = mapped_column(String, nullable=True)          # original YouTube/video URL
    source_filename: Mapped[str] = mapped_column(String, nullable=True)     # uploaded filename
    source_path: Mapped[str] = mapped_column(String, nullable=True)         # server-side path
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=True)
    language: Mapped[str] = mapped_column(String, nullable=True)

    # Job tracking
    celery_task_id: Mapped[str] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="pending")
    # pending | downloading | transcribing | analyzing | clipping | done | error
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    error_message: Mapped[str] = mapped_column(Text, nullable=True)

    # Transcript
    transcript_path: Mapped[str] = mapped_column(String, nullable=True)
    transcript_json: Mapped[dict] = mapped_column(JSON, nullable=True)

    # Clip config (stored so UI can show what was requested)
    clip_count: Mapped[int] = mapped_column(Integer, default=5)
    min_clip_duration: Mapped[int] = mapped_column(Integer, default=30)
    max_clip_duration: Mapped[int] = mapped_column(Integer, default=90)
    clip_topic: Mapped[str] = mapped_column(String, nullable=True)

    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    owner: Mapped["User"] = relationship("User", back_populates="projects")
    clips: Mapped[list["Clip"]] = relationship("Clip", back_populates="project", cascade="all, delete-orphan")
