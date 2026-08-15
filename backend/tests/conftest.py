"""
Shared pytest fixtures.

Every test runs against a throwaway SQLite file and throwaway storage dirs, so
a test run never touches the developer's real database or rendered clips.
Environment is set *before* app modules are imported, because `settings` is
instantiated at import time.
"""
import os
import shutil
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="videoclips-tests-")

os.environ.update(
    {
        "ENVIRONMENT": "development",
        "DEBUG": "false",
        "SECRET_KEY": "test-secret-key-not-used-anywhere-else-0123456789",
        "DATABASE_URL": f"sqlite+aiosqlite:///{_TMP}/test.db",
        "LOCAL_UPLOAD_DIR": os.path.join(_TMP, "uploads"),
        "LOCAL_OUTPUT_DIR": os.path.join(_TMP, "outputs"),
        "RATE_LIMIT_ENABLED": "false",   # otherwise the auth tests trip the limiter
        "DEMO_MODE": "false",
        "LLM_PROVIDER": "heuristic",     # never call a real API from a test
        "PIPELINE_BACKEND": "thread",
    }
)


@pytest.fixture(scope="session", autouse=True)
def _cleanup_tmp():
    yield
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def tmp_root() -> str:
    return _TMP


@pytest.fixture(autouse=True)
def no_background_jobs(monkeypatch):
    """
    Stop API tests from starting real pipeline work.

    Creating a project normally submits a job that downloads a video and loads a
    Whisper model — minutes of work and a network fetch per test. These tests
    cover HTTP behaviour, so the submission is recorded and not executed.
    Pipeline logic is exercised directly in test_pipeline.py instead.
    """
    submitted: list[tuple] = []

    def _fake_submit(project_id, n_clips=None):
        submitted.append(("process", project_id, n_clips))
        return f"test-task-{project_id}"

    def _fake_rerender(clip_id, **kwargs):
        submitted.append(("rerender", clip_id, kwargs))
        return f"test-task-{clip_id}"

    from app.services import runner

    monkeypatch.setattr(runner, "submit_processing", _fake_submit)
    monkeypatch.setattr(runner, "submit_rerender", _fake_rerender)
    return submitted


@pytest.fixture()
def client():
    """A TestClient with the lifespan run, so the schema exists."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth_client(client):
    """A client with a registered user's bearer token already attached."""
    import uuid

    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "a-strong-test-password", "full_name": "Test"},
    )
    assert response.status_code == 201, response.text
    token = response.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    client.email = email  # type: ignore[attr-defined]
    return client
