"""
Bulk download: filename safety and the streaming ZIP.

"Download all" used to click a hidden <a> once per clip, which browsers block
after the first one. It's now a single streamed archive, so the archive has to
be valid, complete, and safe to name.
"""
import io
import zipfile

import pytest

from app.core import zipstream
from app.core.filenames import archive_filename, clip_filename, safe_stem


async def _collect(members) -> bytes:
    return b"".join([chunk async for chunk in zipstream.stream_zip(members)])


# ── Filenames ─────────────────────────────────────────────────────────────────

def test_clip_filename_is_one_based():
    """Clip indexes are 0-based internally but 1-based everywhere the user looks."""
    assert clip_filename("My Video", 0) == "My_Video_clip1.mp4"
    assert clip_filename("My Video", 4) == "My_Video_clip5.mp4"


@pytest.mark.parametrize(
    "title",
    [
        'quote"inside',
        "semi;colon",
        "slash/and\\backslash",
        "new\nline",
        "../../etc/passwd",
        "emoji 🎬 title",
        "   ",
        "",
    ],
)
def test_filenames_survive_hostile_titles(title):
    """
    A title comes from a video's metadata or an uploaded filename, so it can hold
    anything. The result must be a plain filename — no quotes to break the
    Content-Disposition header, no separators to escape the download directory.
    """
    name = clip_filename(title, 0)
    assert not any(c in name for c in '"\\/;\n\r')
    assert ".." not in name
    assert name.endswith(".mp4")
    assert len(name) > len("_clip1.mp4")  # a fallback stem was substituted


def test_blank_title_falls_back_rather_than_producing_a_bare_extension():
    assert clip_filename("", 0) == "clip_clip1.mp4"
    assert archive_filename("") == "clips_clips.zip"


def test_long_titles_are_truncated():
    assert len(safe_stem("word " * 200)) <= 40


def test_unicode_only_title_still_yields_a_usable_name():
    """Stripping non-word characters can empty the stem entirely."""
    name = archive_filename("日本語")
    assert name.endswith(".zip")
    assert len(name) > len(".zip")


# ── Archive ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_archive_contains_every_member(tmp_path):
    files = []
    for i in range(3):
        path = tmp_path / f"clip{i}.mp4"
        path.write_bytes(b"video-payload-%d" % i)
        files.append((str(path), f"clip{i + 1}.mp4"))

    data = await _collect(files)

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == ["clip1.mp4", "clip2.mp4", "clip3.mp4"]
        assert archive.read("clip2.mp4") == b"video-payload-1"
        assert archive.testzip() is None


@pytest.mark.asyncio
async def test_archive_is_readable_by_a_standard_zip_reader(tmp_path):
    """
    The archive is written to an unseekable stream, so zipfile falls back to data
    descriptors. If that goes wrong the central directory is unreadable.
    """
    path = tmp_path / "big.mp4"
    path.write_bytes(b"x" * (zipstream.READ_SIZE * 2 + 17))  # forces several reads

    data = await _collect([(str(path), "big.mp4")])

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        assert len(archive.read("big.mp4")) == zipstream.READ_SIZE * 2 + 17


@pytest.mark.asyncio
async def test_a_missing_file_does_not_abort_the_archive(tmp_path):
    """One clip deleted mid-download shouldn't lose the clips that are fine."""
    good = tmp_path / "good.mp4"
    good.write_bytes(b"still here")

    data = await _collect(
        [(str(tmp_path / "gone.mp4"), "gone.mp4"), (str(good), "good.mp4")]
    )

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert archive.namelist() == ["good.mp4"]


@pytest.mark.asyncio
async def test_empty_archive_is_still_a_valid_zip():
    with zipfile.ZipFile(io.BytesIO(await _collect([]))) as archive:
        assert archive.namelist() == []


@pytest.mark.asyncio
async def test_output_is_streamed_not_buffered(tmp_path):
    """Bytes must arrive before the archive is finished, or memory scales with size."""
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"y" * (zipstream.READ_SIZE * 3))

    chunks = [c async for c in zipstream.stream_zip([(str(path), "clip.mp4")])]
    assert len(chunks) > 1


# ── Member filtering ──────────────────────────────────────────────────────────

def test_zip_members_drops_empty_and_missing_files(tmp_path):
    """A zero-byte file means a render went wrong — don't ship it to the user."""
    real = tmp_path / "real.mp4"
    real.write_bytes(b"content")
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")

    members = zipstream.zip_members(
        [
            (str(real), "real.mp4"),
            (str(empty), "empty.mp4"),
            (str(tmp_path / "missing.mp4"), "missing.mp4"),
            ("", "blank.mp4"),
            (None, "none.mp4"),
        ]
    )

    assert members == [(str(real), "real.mp4")]
