"""
Database engines and session factories.

Two engines share one schema:
  - async  — used by FastAPI request handlers
  - sync   — used by background pipeline workers (threads and Celery tasks),
             which run blocking FFmpeg/Whisper code and cannot drive an event loop
"""
import logging
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _engine_kwargs() -> dict:
    """Connection-pool settings appropriate to the configured database."""
    if settings.is_sqlite:
        # SQLite has no server-side pool; keep connections cheap and allow
        # cross-thread use since the pipeline runs on a worker pool.
        return {"connect_args": {"check_same_thread": False, "timeout": 30}}
    return {
        "pool_size": 10,
        "max_overflow": 20,
        "pool_pre_ping": True,   # drop connections killed by a proxy/restart
        "pool_recycle": 1800,
    }


# ── Async (request path) ──────────────────────────────────────────────────────

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=settings.DEBUG,
    **_engine_kwargs(),
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


async def get_db() -> AsyncSession:  # type: ignore[return]
    async with AsyncSessionLocal() as session:
        yield session


# ── Sync (worker path) ────────────────────────────────────────────────────────

sync_engine = create_engine(
    settings.sync_database_url,
    echo=False,
    **_engine_kwargs(),
)

SyncSessionLocal = sessionmaker(
    bind=sync_engine,
    class_=Session,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


if settings.is_sqlite:
    @event.listens_for(sync_engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):
        """
        WAL lets the API keep reading while a worker writes progress updates.
        Without it, SQLite locks the whole file and requests block mid-render.
        """
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=30000")
        except Exception as exc:  # pragma: no cover — non-fatal tuning
            logger.debug("Could not apply SQLite pragmas: %s", exc)
        finally:
            cursor.close()


@contextmanager
def sync_session() -> Iterator[Session]:
    """
    Session scope for worker code: commits on success, rolls back on error.

    Workers hold a session for the length of a job stage rather than the whole
    pipeline, so a long render never pins a connection.
    """
    session = SyncSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _sync_missing_columns(conn) -> None:
    """
    Add columns that exist on the models but not yet in the database.

    `create_all` only creates missing *tables*, so a schema change would
    otherwise leave an existing database broken until it was deleted by hand.
    This covers the additive case (new nullable columns), which is all the
    project has needed; anything more involved warrants a real migration tool.
    """
    from sqlalchemy import inspect, text

    inspector = inspect(conn)
    existing_tables = set(inspector.get_table_names())

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue  # create_all just made it, so it's current

        present = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in present:
                continue

            ddl_type = column.type.compile(dialect=conn.dialect)
            statement = f'ALTER TABLE {table.name} ADD COLUMN "{column.name}" {ddl_type}'

            # A non-null column needs a default to apply to existing rows.
            default = column.default.arg if column.default is not None else None
            if default is not None and not callable(default):
                literal = f"'{default}'" if isinstance(default, str) else int(default) if isinstance(default, bool) else default
                statement += f" DEFAULT {literal}"

            try:
                conn.execute(text(statement))
                logger.info("Added missing column %s.%s", table.name, column.name)
            except Exception as exc:
                logger.warning(
                    "Could not add column %s.%s: %s", table.name, column.name, exc
                )


async def init_db():
    async with engine.begin() as conn:
        from app.models import user, project, clip  # noqa: F401 — registers models

        await conn.run_sync(Base.metadata.create_all)
        await conn.run_sync(_sync_missing_columns)
