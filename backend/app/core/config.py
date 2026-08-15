"""
Application settings.

Values come from environment variables / backend/.env, with sane defaults so a
fresh checkout runs without configuration.
"""
import logging
import os
import secrets
from typing import Literal, Optional

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

_INSECURE_SECRETS = {
    "change-me-in-production-super-secret-key",
    "change-me-please-use-a-long-random-string",
    "change-me",
    "secret",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ── App ───────────────────────────────────────────────────────────────────
    APP_NAME: str = "VideoClips AI"
    ENVIRONMENT: Literal["development", "production"] = "development"
    DEBUG: bool = False
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # ── Database ──────────────────────────────────────────────────────────────
    DATABASE_URL: str = "sqlite+aiosqlite:///./videoclips.db"

    # ── Redis / Celery ────────────────────────────────────────────────────────
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/0"

    # ── Background processing ─────────────────────────────────────────────────
    # "thread" runs the real pipeline in-process on a bounded worker pool — no
    # Redis required, ideal for single-machine deployments and local dev.
    # "celery" dispatches to Celery workers for horizontal scale-out.
    PIPELINE_BACKEND: Literal["thread", "celery"] = "thread"
    # Concurrent video jobs. Transcoding is CPU-bound; more than 2-3 on a
    # typical machine just thrashes.
    PIPELINE_WORKERS: int = 2

    # ── Storage ───────────────────────────────────────────────────────────────
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    LOCAL_UPLOAD_DIR: str = "./uploads"
    LOCAL_OUTPUT_DIR: str = "./outputs"
    S3_BUCKET: Optional[str] = None
    S3_REGION: Optional[str] = "us-east-1"
    S3_ENDPOINT_URL: Optional[str] = None  # set for Cloudflare R2 / MinIO
    AWS_ACCESS_KEY_ID: Optional[str] = None
    AWS_SECRET_ACCESS_KEY: Optional[str] = None

    # ── Limits ────────────────────────────────────────────────────────────────
    MAX_UPLOAD_BYTES: int = 2 * 1024 * 1024 * 1024        # 2 GB
    MAX_DOWNLOAD_BYTES: int = 4 * 1024 * 1024 * 1024      # 4 GB
    MAX_SOURCE_DURATION_SECONDS: int = 4 * 3600           # 4 hours; 0 disables
    RENDER_TIMEOUT_SECONDS: int = 1800                    # 30 min per clip
    MAX_CLIPS_PER_PROJECT: int = 20
    MAX_PROJECTS_PER_USER: int = 200

    # ── AI providers ──────────────────────────────────────────────────────────
    # Clip selection uses an LLM when a key is present, and a built-in heuristic
    # scorer otherwise — the app is fully functional with no API key at all.
    OPENAI_API_KEY: Optional[str] = None
    OPENAI_MODEL: str = "gpt-4o-mini"
    OPENAI_BASE_URL: Optional[str] = None  # for OpenAI-compatible gateways

    ANTHROPIC_API_KEY: Optional[str] = None
    ANTHROPIC_MODEL: str = "claude-sonnet-5"

    # "auto" picks Anthropic → OpenAI → heuristic based on which keys exist.
    LLM_PROVIDER: Literal["auto", "openai", "anthropic", "heuristic"] = "auto"

    # ── Whisper ───────────────────────────────────────────────────────────────
    WHISPER_BACKEND: Literal["faster", "openai"] = "faster"
    WHISPER_MODEL: str = "base"        # tiny | base | small | medium | large-v3
    WHISPER_DEVICE: str = "auto"       # auto | cpu | cuda
    WHISPER_COMPUTE_TYPE: str = "auto"  # auto | int8 | float16 | float32
    WHISPER_BEAM_SIZE: int = 5
    # Keep the model resident between jobs — loading `base` costs ~2s, `large` ~30s.
    WHISPER_CACHE_MODEL: bool = True

    # ── Rendering ─────────────────────────────────────────────────────────────
    FFMPEG_PRESET: str = "veryfast"    # ultrafast … veryslow
    FFMPEG_CRF: int = 21               # lower = better quality, bigger file
    SMART_REFRAME: bool = True         # content-aware crop when changing aspect
    CAPTION_FONT: str = "Arial"
    KEEP_INTERMEDIATE_FILES: bool = False

    # ── Clipping defaults ─────────────────────────────────────────────────────
    DEFAULT_CLIP_COUNT: int = 5
    DEFAULT_MIN_CLIP_DURATION: int = 20
    DEFAULT_MAX_CLIP_DURATION: int = 90

    # ── Demo mode ─────────────────────────────────────────────────────────────
    # Generates a real synthetic video and runs it through the actual pipeline,
    # so output is genuinely playable. Useful for trying the app without a
    # source video or API key.
    DEMO_MODE: bool = False

    # ── Rate limiting ─────────────────────────────────────────────────────────
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_AUTH: str = "10/minute"       # login/register attempts
    RATE_LIMIT_CREATE: str = "20/hour"       # new projects
    RATE_LIMIT_DEFAULT: str = "300/minute"   # everything else

    # ── CORS ──────────────────────────────────────────────────────────────────
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
        ]
    )

    # ── Validators ────────────────────────────────────────────────────────────

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _parse_cors(cls, v):
        """Accept a JSON array or a plain comma-separated list."""
        if isinstance(v, str):
            raw = v.strip()
            if raw.startswith("["):
                import json
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    pass
            return [item.strip() for item in raw.split(",") if item.strip()]
        return v

    @field_validator("OPENAI_API_KEY", "ANTHROPIC_API_KEY", mode="before")
    @classmethod
    def _blank_placeholder_keys(cls, v):
        """Treat empty strings and `sk-...` placeholders as "not configured"."""
        if not v:
            return None
        text = str(v).strip()
        if not text or text in {"sk-...", "sk-xxx", "your-key-here", "..."}:
            return None
        return text

    @field_validator("PIPELINE_WORKERS")
    @classmethod
    def _sane_worker_count(cls, v: int) -> int:
        return max(1, min(16, v))

    @field_validator("FFMPEG_CRF")
    @classmethod
    def _sane_crf(cls, v: int) -> int:
        return max(0, min(51, v))

    @model_validator(mode="after")
    def _finalise(self):
        # A missing/placeholder secret is fatal in production and auto-generated
        # in development (tokens simply don't survive a restart).
        if not self.SECRET_KEY or self.SECRET_KEY in _INSECURE_SECRETS:
            if self.ENVIRONMENT == "production":
                raise ValueError(
                    "SECRET_KEY must be set to a strong random value in production. "
                    "Generate one with: python -c \"import secrets; "
                    "print(secrets.token_urlsafe(48))\""
                )
            object.__setattr__(self, "SECRET_KEY", secrets.token_urlsafe(48))
            logger.warning(
                "SECRET_KEY was unset or insecure — generated a temporary one. "
                "Existing sessions are invalidated on restart. Set SECRET_KEY in "
                "backend/.env to make logins persist."
            )

        if self.ENVIRONMENT == "production" and self.DEBUG:
            object.__setattr__(self, "DEBUG", False)
            logger.warning("DEBUG forced off because ENVIRONMENT=production.")

        # Resolve storage dirs to absolute paths so worker threads and the API
        # agree regardless of each process's working directory.
        for field_name in ("LOCAL_UPLOAD_DIR", "LOCAL_OUTPUT_DIR"):
            object.__setattr__(
                self, field_name, os.path.abspath(getattr(self, field_name))
            )

        return self

    # ── Convenience ───────────────────────────────────────────────────────────

    @property
    def has_llm(self) -> bool:
        """True when a real LLM can be used for clip selection."""
        if self.LLM_PROVIDER == "heuristic":
            return False
        if self.LLM_PROVIDER == "openai":
            return bool(self.OPENAI_API_KEY)
        if self.LLM_PROVIDER == "anthropic":
            return bool(self.ANTHROPIC_API_KEY)
        return bool(self.OPENAI_API_KEY or self.ANTHROPIC_API_KEY)

    @property
    def active_llm_provider(self) -> str:
        """Which provider clip selection will actually use."""
        if self.LLM_PROVIDER == "heuristic":
            return "heuristic"
        if self.LLM_PROVIDER == "openai":
            return "openai" if self.OPENAI_API_KEY else "heuristic"
        if self.LLM_PROVIDER == "anthropic":
            return "anthropic" if self.ANTHROPIC_API_KEY else "heuristic"
        if self.ANTHROPIC_API_KEY:
            return "anthropic"
        if self.OPENAI_API_KEY:
            return "openai"
        return "heuristic"

    @property
    def sync_database_url(self) -> str:
        """Synchronous DB URL for worker threads / Celery tasks."""
        url = self.DATABASE_URL
        url = url.replace("sqlite+aiosqlite://", "sqlite://")
        url = url.replace("postgresql+asyncpg://", "postgresql://")
        url = url.replace("+aiopg", "")
        return url

    @property
    def is_sqlite(self) -> bool:
        return "sqlite" in self.DATABASE_URL


settings = Settings()
