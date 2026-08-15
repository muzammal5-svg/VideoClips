"""
HTTP Range support for serving video.

Browsers don't just GET a video and play it. `<video>` issues a Range request to
read the moov atom, then more ranges as the user seeks. A plain 200 with the
whole body makes Safari refuse to play at all and breaks the seek bar
everywhere else, so a 206 path is required rather than nice to have.

Implements the subset of RFC 9110 §14 that matters here: single ranges,
open-ended (`bytes=500-`) and suffix (`bytes=-500`) forms, and 416 on an
unsatisfiable range.
"""
import logging
import os
import re
from typing import AsyncIterator, Optional

from fastapi import HTTPException
from fastapi.responses import FileResponse, StreamingResponse

logger = logging.getLogger(__name__)

# 256 KB balances syscall overhead against memory per concurrent viewer.
CHUNK_SIZE = 256 * 1024

# Anchored at both ends: a trailing comma means multipart/byteranges, which we
# deliberately don't implement, and must therefore not be parsed as a single range.
_RANGE_RE = re.compile(r"^bytes\s*=\s*(\d*)\s*-\s*(\d*)$", re.IGNORECASE)


def _parse_range(header: str, file_size: int) -> Optional[tuple[int, int]]:
    """
    Parse a single-range header into inclusive (start, end) byte offsets.

    Returns None when the header is absent, malformed, or asks for multiple
    ranges — callers then serve the full body, which is what the spec allows for
    a Range we can't satisfy as partial content.
    Raises HTTPException(416) when the range is syntactically valid but outside
    the file.
    """
    if not header:
        return None

    match = _RANGE_RE.match(header.strip())
    if not match:
        return None

    raw_start, raw_end = match.group(1), match.group(2)

    if not raw_start and not raw_end:
        return None

    if not raw_start:
        # Suffix form: the last N bytes.
        length = int(raw_end)
        if length <= 0:
            raise HTTPException(
                status_code=416,
                detail="Requested range not satisfiable",
                headers={"Content-Range": f"bytes */{file_size}"},
            )
        start = max(0, file_size - length)
        end = file_size - 1
    else:
        start = int(raw_start)
        end = int(raw_end) if raw_end else file_size - 1

    end = min(end, file_size - 1)

    if start > end or start >= file_size:
        raise HTTPException(
            status_code=416,
            detail="Requested range not satisfiable",
            headers={"Content-Range": f"bytes */{file_size}"},
        )

    return start, end


def _strip_range_header(request) -> None:
    """
    Drop Range from the raw ASGI headers.

    Starlette caches `request.headers`, so both the cache and the underlying
    scope have to be rewritten for FileResponse to stop seeing the header.
    """
    try:
        scope = request.scope
        scope["headers"] = [
            (name, value)
            for name, value in scope.get("headers", [])
            if name.lower() != b"range"
        ]
        request._headers = None  # force a rebuild from the edited scope
    except Exception as exc:  # pragma: no cover — never fail a read over this
        logger.debug("Could not strip Range header: %s", exc)


async def _stream_file(path: str, start: int, length: int) -> AsyncIterator[bytes]:
    """Yield `length` bytes from `path` starting at `start`."""
    remaining = length
    with open(path, "rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break  # file truncated underneath us
            remaining -= len(chunk)
            yield chunk


def ranged_file_response(
    path: str,
    request,
    media_type: str = "video/mp4",
    filename: Optional[str] = None,
    as_attachment: bool = False,
    cache_seconds: int = 0,
):
    """
    Serve a file, honouring Range when the client asks for one.

    Returns 206 + Content-Range for a range request, 200 with Accept-Ranges
    otherwise. `Accept-Ranges` is only advertised because this function really
    does implement it.
    """
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="File not found")

    file_size = os.path.getsize(path)
    if file_size == 0:
        # A zero-byte file means a render went wrong; don't hand the browser
        # something it can only fail on.
        raise HTTPException(status_code=422, detail="The file on disk is empty.")

    headers: dict[str, str] = {
        "Accept-Ranges": "bytes",
        # Byte ranges must not be served from a cache keyed only on the URL.
        "Cache-Control": (
            f"private, max-age={cache_seconds}" if cache_seconds else "no-store"
        ),
    }
    if filename:
        disposition = "attachment" if as_attachment else "inline"
        headers["Content-Disposition"] = f'{disposition}; filename="{filename}"'

    byte_range = _parse_range(request.headers.get("range", ""), file_size)

    if byte_range is None:
        # Starlette's FileResponse parses Range itself and answers 400 on a
        # header it can't read. A malformed Range shouldn't fail the request, so
        # hide it and let FileResponse serve the whole file.
        if request.headers.get("range"):
            _strip_range_header(request)
        headers["Content-Length"] = str(file_size)
        return FileResponse(path, media_type=media_type, headers=headers)

    start, end = byte_range
    length = end - start + 1
    headers.update({
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(length),
    })

    return StreamingResponse(
        _stream_file(path, start, length),
        status_code=206,
        media_type=media_type,
        headers=headers,
    )
