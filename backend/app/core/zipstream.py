"""
Streaming ZIP archives.

Building a ZIP of a project's clips in memory or in a temp file would mean
holding hundreds of megabytes per request, and the client would wait for the
whole archive before the download even starts. `zipfile` supports unseekable
output (it falls back to data descriptors), so the archive can be produced and
sent incrementally instead.

Clip MP4s are already compressed, so members are stored rather than deflated —
that keeps CPU cost near zero for no meaningful size penalty.
"""
import logging
import os
import zipfile
from typing import AsyncIterator, Iterable

logger = logging.getLogger(__name__)

READ_SIZE = 256 * 1024


class _Sink:
    """A write-only file object that hands each write straight to the caller."""

    def __init__(self) -> None:
        self._buffer = bytearray()

    def write(self, data: bytes) -> int:
        self._buffer.extend(data)
        return len(data)

    def flush(self) -> None:  # zipfile calls this on close
        pass

    def drain(self) -> bytes:
        chunk = bytes(self._buffer)
        del self._buffer[:]
        return chunk


async def stream_zip(members: Iterable[tuple[str, str]]) -> AsyncIterator[bytes]:
    """
    Yield a ZIP containing `members`, an iterable of (source path, name in archive).

    A file that disappears mid-archive is skipped with a warning: one missing
    clip shouldn't abort a download that already has valid members in it.
    """
    sink = _Sink()

    with zipfile.ZipFile(sink, mode="w", compression=zipfile.ZIP_STORED) as archive:
        for source, arcname in members:
            try:
                info = zipfile.ZipInfo.from_file(source, arcname)
            except OSError as exc:
                logger.warning("Skipping %s in archive: %s", source, exc)
                continue

            try:
                with open(source, "rb") as fh, archive.open(info, "w") as entry:
                    while True:
                        block = fh.read(READ_SIZE)
                        if not block:
                            break
                        entry.write(block)
                        if chunk := sink.drain():
                            yield chunk
            except OSError as exc:
                logger.warning("Truncated %s in archive: %s", source, exc)

            if chunk := sink.drain():
                yield chunk

    # The central directory is written on close.
    if chunk := sink.drain():
        yield chunk


def zip_members(paths_and_names: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """Keep only entries that point at a non-empty file on disk."""
    return [
        (path, name)
        for path, name in paths_and_names
        if path and os.path.isfile(path) and os.path.getsize(path) > 0
    ]
