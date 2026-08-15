"""
HTTP Range handling.

These cover the defect that made videos unplayable: the API advertised
`Accept-Ranges: bytes` but ignored the `Range` header, so seeking broke and
Safari refused to start playback at all.
"""
import os

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.core.ranged import ranged_file_response

CONTENT = bytes(range(256)) * 40  # 10,240 bytes, every byte value represented


@pytest.fixture()
def served_file(tmp_path):
    path = tmp_path / "sample.bin"
    path.write_bytes(CONTENT)
    return str(path)


@pytest.fixture()
def range_client(served_file):
    app = FastAPI()

    @app.get("/file")
    async def _serve(request: Request):
        return ranged_file_response(served_file, request, media_type="video/mp4")

    return TestClient(app)


def test_full_request_returns_200_and_whole_body(range_client):
    response = range_client.get("/file")
    assert response.status_code == 200
    assert response.content == CONTENT
    assert response.headers["accept-ranges"] == "bytes"


def test_range_returns_206_with_exact_slice(range_client):
    response = range_client.get("/file", headers={"Range": "bytes=0-99"})
    assert response.status_code == 206
    assert response.content == CONTENT[:100]
    assert response.headers["content-range"] == f"bytes 0-99/{len(CONTENT)}"
    assert response.headers["content-length"] == "100"


def test_open_ended_range_runs_to_end_of_file(range_client):
    start = len(CONTENT) - 50
    response = range_client.get("/file", headers={"Range": f"bytes={start}-"})
    assert response.status_code == 206
    assert response.content == CONTENT[start:]


def test_suffix_range_returns_last_n_bytes(range_client):
    """`bytes=-500` means the *last* 500 bytes, not the first 500."""
    response = range_client.get("/file", headers={"Range": "bytes=-500"})
    assert response.status_code == 206
    assert response.content == CONTENT[-500:]


def test_range_past_end_is_clamped(range_client):
    response = range_client.get("/file", headers={"Range": "bytes=10000-999999"})
    assert response.status_code == 206
    assert response.content == CONTENT[10000:]


def test_unsatisfiable_range_returns_416_with_size(range_client):
    response = range_client.get("/file", headers={"Range": "bytes=999999-1000000"})
    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{len(CONTENT)}"


def test_malformed_range_falls_back_to_200(range_client):
    """A header we can't parse must not break playback — serve the whole file."""
    response = range_client.get("/file", headers={"Range": "bytes=abc-def"})
    assert response.status_code == 200
    assert response.content == CONTENT


def test_multipart_range_is_not_claimed_as_partial(range_client):
    """We don't implement multipart/byteranges, so we must not answer 206."""
    response = range_client.get("/file", headers={"Range": "bytes=0-10,20-30"})
    assert response.status_code == 200


def test_attachment_sets_content_disposition(served_file):
    app = FastAPI()

    @app.get("/dl")
    async def _serve(request: Request):
        return ranged_file_response(
            served_file, request, filename="my clip.mp4", as_attachment=True
        )

    response = TestClient(app).get("/dl")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]


def test_missing_file_404s(tmp_path):
    app = FastAPI()

    @app.get("/gone")
    async def _serve(request: Request):
        return ranged_file_response(str(tmp_path / "nope.mp4"), request)

    assert TestClient(app, raise_server_exceptions=False).get("/gone").status_code == 404


def test_empty_file_is_reported_as_unprocessable(tmp_path):
    """A zero-byte render is the "downloaded video won't play" symptom."""
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")

    app = FastAPI()

    @app.get("/empty")
    async def _serve(request: Request):
        return ranged_file_response(str(empty), request)

    response = TestClient(app, raise_server_exceptions=False).get("/empty")
    assert response.status_code == 422
