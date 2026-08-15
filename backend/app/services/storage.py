"""
Unified storage abstraction — local filesystem or S3.
"""
import os
import shutil
import aiofiles
from pathlib import Path
from typing import Optional
from app.core.config import settings


def _ensure_dir(path: str):
    Path(path).mkdir(parents=True, exist_ok=True)


class LocalStorage:
    def __init__(self):
        _ensure_dir(settings.LOCAL_UPLOAD_DIR)
        _ensure_dir(settings.LOCAL_OUTPUT_DIR)

    def uploads_path(self, *parts) -> str:
        return os.path.join(settings.LOCAL_UPLOAD_DIR, *parts)

    def outputs_path(self, *parts) -> str:
        return os.path.join(settings.LOCAL_OUTPUT_DIR, *parts)

    def project_uploads_dir(self, project_id: str) -> str:
        p = self.uploads_path(project_id)
        _ensure_dir(p)
        return p

    def project_outputs_dir(self, project_id: str) -> str:
        p = self.outputs_path(project_id)
        _ensure_dir(p)
        return p

    async def save_upload(self, project_id: str, filename: str, data: bytes) -> str:
        dest = os.path.join(self.project_uploads_dir(project_id), filename)
        async with aiofiles.open(dest, "wb") as f:
            await f.write(data)
        return dest

    def get_public_url(self, file_path: str) -> str:
        """Return a URL path relative to the API server's static mount."""
        # Normalise to forward slashes for URL
        rel = os.path.relpath(file_path, start=".")
        return "/" + rel.replace("\\", "/")

    def delete_project(self, project_id: str):
        for base in [settings.LOCAL_UPLOAD_DIR, settings.LOCAL_OUTPUT_DIR]:
            d = os.path.join(base, project_id)
            if os.path.exists(d):
                shutil.rmtree(d)


storage = LocalStorage()
