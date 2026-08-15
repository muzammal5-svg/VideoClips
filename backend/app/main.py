"""
FastAPI application entrypoint.
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core.database import init_db
from app.core.limiter import limiter
from app.services import runner

logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting up — initialising database …")
    await init_db()
    logger.info(
        "Ready. backend=%s workers=%d clip-selection=%s demo=%s",
        settings.PIPELINE_BACKEND,
        settings.PIPELINE_WORKERS,
        settings.active_llm_provider,
        settings.DEMO_MODE,
    )
    yield
    # Let in-flight renders finish rather than leaving half-written MP4s behind.
    logger.info("Shutting down — waiting for active jobs …")
    runner.shutdown(wait=True)


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# ── Rate limiting ─────────────────────────────────────────────────────────────
# Registered even when disabled so `request.state.limiter` always exists.
if limiter is not None:
    from slowapi.errors import RateLimitExceeded
    from slowapi.middleware import SlowAPIMiddleware

    app.state.limiter = limiter
    app.add_middleware(SlowAPIMiddleware)

    @app.exception_handler(RateLimitExceeded)
    async def _rate_limited(request: Request, exc: RateLimitExceeded):
        return JSONResponse(
            status_code=429,
            content={
                "detail": "Too many requests. Please slow down and try again shortly.",
                "limit": str(exc.detail),
            },
            headers={"Retry-After": "60"},
        )


# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # The player needs these to seek; browsers hide them from JS otherwise.
    expose_headers=["Content-Range", "Content-Length", "Accept-Ranges", "Content-Disposition"],
)


# ── Error handling ────────────────────────────────────────────────────────────

@app.exception_handler(RequestValidationError)
async def _validation_error(request: Request, exc: RequestValidationError):
    """Flatten Pydantic's error list into one readable message for the UI."""
    messages = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()) if part != "body")
        message = error.get("msg", "invalid value")
        messages.append(f"{location}: {message}" if location else message)
    return JSONResponse(
        status_code=422,
        content={"detail": "; ".join(messages) or "Invalid request."},
    )


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    """Log the traceback, return a generic message — internals stay server-side."""
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    detail = str(exc) if settings.DEBUG else "Internal server error."
    return JSONResponse(status_code=500, content={"detail": detail})


# ── Static files ──────────────────────────────────────────────────────────────
# Convenience for local development. Rendered media is served through the
# authenticated /api/clips/{id}/stream route, which supports Range requests;
# these mounts are not a substitute for it in production.
os.makedirs(settings.LOCAL_UPLOAD_DIR, exist_ok=True)
os.makedirs(settings.LOCAL_OUTPUT_DIR, exist_ok=True)

if settings.ENVIRONMENT != "production":
    app.mount("/uploads", StaticFiles(directory=settings.LOCAL_UPLOAD_DIR), name="uploads")
    app.mount("/outputs", StaticFiles(directory=settings.LOCAL_OUTPUT_DIR), name="outputs")

# ── Routers ───────────────────────────────────────────────────────────────────
from app.api.routes import auth, clips, health, projects, transcript  # noqa: E402

app.include_router(health.router, prefix="/api")
app.include_router(auth.router, prefix="/api")
app.include_router(projects.router, prefix="/api")
app.include_router(clips.router, prefix="/api")
app.include_router(transcript.router, prefix="/api")


@app.get("/", include_in_schema=False)
async def root():
    return {
        "name": settings.APP_NAME,
        "status": "ok",
        "docs": "/api/docs",
        "health": "/api/health",
    }
