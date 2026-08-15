"""
Clip editing: PATCH semantics, re-render triggering, and trim validation.

Clips are normally created by the pipeline, which these tests deliberately do
not run (see the `no_background_jobs` fixture). Instead a clip row is inserted
directly, which is also what lets a test pin `render_status` to states the API
would otherwise take minutes to reach.
"""
import uuid

import pytest


def _make_project_with_clip(auth_client, **clip_fields) -> tuple[str, str]:
    """Create a real owned project, then attach one clip row to it."""
    created = auth_client.post(
        "/api/projects/url",
        json={"source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert created.status_code == 202, created.text
    project_id = created.json()["id"]

    from app.core.database import SyncSessionLocal
    from app.models.clip import Clip
    from app.models.project import Project

    clip_id = str(uuid.uuid4())
    with SyncSessionLocal() as session:
        # The pipeline is stubbed, so give the project a duration by hand —
        # trim validation reads it.
        project = session.get(Project, project_id)
        project.duration_seconds = clip_fields.pop("source_duration", 600.0)

        defaults = dict(
            id=clip_id,
            project_id=project_id,
            index=0,
            start_time=10.0,
            end_time=40.0,
            duration=30.0,
            render_status="done",
            aspect_ratio="9:16",
            caption_style="default",
            reframe_mode="crop",
            burn_captions=True,
            hook_text="Wait for it",
        )
        session.add(Clip(**{**defaults, **clip_fields}))
        session.commit()

    return project_id, clip_id


# ── PATCH semantics ───────────────────────────────────────────────────────────

def test_metadata_edit_does_not_trigger_a_rerender(auth_client, no_background_jobs):
    _, clip_id = _make_project_with_clip(auth_client)

    response = auth_client.patch(
        f"/api/clips/{clip_id}",
        json={"suggested_caption": "A brand new caption"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["suggested_caption"] == "A brand new caption"
    assert body["render_status"] == "done"
    assert not [job for job in no_background_jobs if job[0] == "rerender"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("start_time", 12.0),
        ("end_time", 38.0),
        ("aspect_ratio", "1:1"),
        ("caption_style", "hormozi"),
        ("reframe_mode", "blur"),
        ("burn_captions", False),
        ("hook_text", "New hook"),
    ],
)
def test_render_affecting_edits_queue_a_rerender(
    auth_client, no_background_jobs, field, value
):
    _, clip_id = _make_project_with_clip(auth_client)

    response = auth_client.patch(f"/api/clips/{clip_id}", json={field: value})
    assert response.status_code == 200, response.text
    # "pending" until a worker picks it up; the client polls for "done".
    assert response.json()["render_status"] == "pending"

    rerenders = [job for job in no_background_jobs if job[0] == "rerender"]
    assert len(rerenders) == 1
    assert rerenders[0][1] == clip_id


def test_explicit_null_clears_the_hook(auth_client):
    _, clip_id = _make_project_with_clip(auth_client, hook_text="Wait for it")

    response = auth_client.patch(f"/api/clips/{clip_id}", json={"hook_text": None})
    assert response.status_code == 200, response.text
    assert response.json()["hook_text"] is None


def test_an_empty_patch_is_a_no_op(auth_client, no_background_jobs):
    _, clip_id = _make_project_with_clip(auth_client)

    response = auth_client.patch(f"/api/clips/{clip_id}", json={})
    assert response.status_code == 200, response.text
    assert response.json()["render_status"] == "done"
    assert not [job for job in no_background_jobs if job[0] == "rerender"]


def test_duration_is_recomputed_from_the_trim(auth_client):
    _, clip_id = _make_project_with_clip(auth_client)

    response = auth_client.patch(
        f"/api/clips/{clip_id}", json={"start_time": 20.0, "end_time": 65.0}
    )
    assert response.status_code == 200, response.text
    assert response.json()["duration"] == pytest.approx(45.0)


# ── Guards ────────────────────────────────────────────────────────────────────

def test_editing_a_rendering_clip_is_rejected(auth_client):
    _, clip_id = _make_project_with_clip(auth_client, render_status="rendering")

    response = auth_client.patch(f"/api/clips/{clip_id}", json={"start_time": 5.0})
    assert response.status_code == 409


def test_a_trim_past_the_end_of_the_video_is_rejected(auth_client):
    _, clip_id = _make_project_with_clip(auth_client, source_duration=100.0)

    response = auth_client.patch(f"/api/clips/{clip_id}", json={"end_time": 240.0})
    assert response.status_code == 400
    assert "past the end" in response.json()["detail"]


def test_an_inverted_trim_is_rejected_by_the_schema(auth_client):
    """Both bounds supplied — Pydantic catches the ordering before the router runs."""
    _, clip_id = _make_project_with_clip(auth_client)

    response = auth_client.patch(
        f"/api/clips/{clip_id}", json={"start_time": 40.0, "end_time": 20.0}
    )
    assert response.status_code == 422


def test_a_partial_edit_that_inverts_the_trim_is_rejected_by_the_router(auth_client):
    """
    Only one bound supplied, so the schema can't compare them — the router has to
    check the merged result against the row's existing value.
    """
    _, clip_id = _make_project_with_clip(auth_client)  # 10.0 → 40.0

    response = auth_client.patch(f"/api/clips/{clip_id}", json={"end_time": 5.0})
    assert response.status_code == 400
    assert "after" in response.json()["detail"]


def test_an_unknown_caption_style_is_rejected(auth_client):
    _, clip_id = _make_project_with_clip(auth_client)

    response = auth_client.patch(
        f"/api/clips/{clip_id}", json={"caption_style": "not-a-real-style"}
    )
    assert response.status_code == 422


def test_another_user_cannot_edit_the_clip(auth_client, client):
    _, clip_id = _make_project_with_clip(auth_client)

    intruder = client.post(
        "/api/auth/register",
        json={"email": f"other-{uuid.uuid4().hex[:8]}@example.com", "password": "another-password"},
    )
    assert intruder.status_code == 201
    client.headers.update({"Authorization": f"Bearer {intruder.json()['access_token']}"})

    # 404, not 403 — ids must not be probeable for existence.
    assert client.patch(f"/api/clips/{clip_id}", json={"start_time": 1.0}).status_code == 404
    assert client.delete(f"/api/clips/{clip_id}").status_code == 404
