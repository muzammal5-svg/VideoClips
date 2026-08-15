"""
API behaviour: auth, ownership isolation, validation, and error codes.
"""
import io
import uuid

import pytest


def _register(client, email=None):
    email = email or f"user-{uuid.uuid4().hex[:12]}@example.com"
    response = client.post(
        "/api/auth/register",
        json={"email": email, "password": "a-strong-test-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


# ── Health ────────────────────────────────────────────────────────────────────

def test_health_is_public(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_capabilities_reports_provider_and_limits(client):
    body = client.get("/api/health/capabilities").json()
    # With no API key configured the app must still be fully usable.
    assert body["clip_selection"]["provider"] == "heuristic"
    assert body["limits"]["max_clips_per_project"] > 0
    assert "9:16" in body["rendering"]["aspect_ratios"]


def test_capabilities_never_leaks_key_material(client):
    body = client.get("/api/health/capabilities").json()
    selection = body["clip_selection"]
    # Booleans only — never the key itself.
    assert isinstance(selection["openai_configured"], bool)
    assert not any("sk-" in str(v) for v in selection.values())


# ── Auth ──────────────────────────────────────────────────────────────────────

def test_register_then_login_roundtrip(client):
    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": "pw-long-enough-123"})

    response = client.post(
        "/api/auth/login", json={"email": email, "password": "pw-long-enough-123"}
    )
    assert response.status_code == 200
    assert response.json()["access_token"]


def test_duplicate_email_is_rejected(client):
    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    payload = {"email": email, "password": "pw-long-enough-123"}
    assert client.post("/api/auth/register", json=payload).status_code == 201
    assert client.post("/api/auth/register", json=payload).status_code == 400


def test_wrong_password_is_401(client):
    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    client.post("/api/auth/register", json={"email": email, "password": "pw-long-enough-123"})

    response = client.post(
        "/api/auth/login", json={"email": email, "password": "the-wrong-password"}
    )
    assert response.status_code == 401


def test_very_long_password_does_not_500(client):
    """bcrypt rejects input over 72 bytes rather than truncating it."""
    email = f"user-{uuid.uuid4().hex[:12]}@example.com"
    long_password = "x" * 500
    response = client.post(
        "/api/auth/register", json={"email": email, "password": long_password}
    )
    assert response.status_code in (201, 422)

    if response.status_code == 201:
        # If it was accepted it must also verify — same truncation on both paths.
        login = client.post(
            "/api/auth/login", json={"email": email, "password": long_password}
        )
        assert login.status_code == 200


def test_protected_route_requires_a_token(client):
    client.headers.pop("Authorization", None)
    assert client.get("/api/projects").status_code in (401, 403)


def test_garbage_token_is_rejected(client):
    response = client.get(
        "/api/projects", headers={"Authorization": "Bearer not-a-real-jwt"}
    )
    assert response.status_code in (401, 403)


# ── Ownership isolation ───────────────────────────────────────────────────────

def test_users_cannot_see_each_others_projects(client):
    token_a = _register(client)
    client.headers.update({"Authorization": f"Bearer {token_a}"})
    created = client.post(
        "/api/projects/url",
        json={"source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert created.status_code == 202, created.text
    project_id = created.json()["id"]

    token_b = _register(client)
    client.headers.update({"Authorization": f"Bearer {token_b}"})

    # 404 rather than 403 — ids must not be probeable for existence.
    assert client.get(f"/api/projects/{project_id}").status_code == 404
    assert client.delete(f"/api/projects/{project_id}").status_code == 404


def test_unknown_clip_is_404(auth_client):
    assert auth_client.get(f"/api/clips/{uuid.uuid4()}").status_code == 404


# ── Validation ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/video.mp4",
        "http://localhost:8000/video.mp4",
        "http://169.254.169.254/latest/meta-data/",   # cloud metadata endpoint
        "http://10.0.0.5/video.mp4",
        "http://192.168.1.1/video.mp4",
        "file:///etc/passwd",
        "ftp://example.com/video.mp4",
        "not-a-url-at-all",
    ],
)
def test_ssrf_and_scheme_guards_reject_unsafe_urls(auth_client, url):
    response = auth_client.post("/api/projects/url", json={"source_url": url})
    assert response.status_code == 400, f"{url} was not rejected"


def test_public_video_url_is_accepted(auth_client):
    response = auth_client.post(
        "/api/projects/url",
        json={"source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert response.status_code == 202


def test_upload_rejects_a_non_video_file(auth_client):
    response = auth_client.post(
        "/api/projects/upload",
        files={"file": ("notes.txt", io.BytesIO(b"just text"), "text/plain")},
    )
    assert response.status_code == 415


def test_clip_count_is_clamped_not_rejected(auth_client):
    """An absurd clip_count should be clamped to the cap, not 500."""
    response = auth_client.post(
        "/api/projects/url",
        json={
            "source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "clip_count": 9999,
        },
    )
    assert response.status_code == 202
    assert response.json()["clip_count"] <= 20


def test_validation_error_is_a_readable_string(client):
    response = client.post(
        "/api/auth/register", json={"email": "not-an-email", "password": "x"}
    )
    assert response.status_code == 422
    # Flattened to one string rather than Pydantic's raw error list.
    assert isinstance(response.json()["detail"], str)
