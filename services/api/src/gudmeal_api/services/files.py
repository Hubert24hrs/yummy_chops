"""Private files (riders' ID cards, photos of support requests and of deliveries): kept by the API, never public.

Clients send files through the API, which checks what they are (by their first bytes, not the name the client gives)
and how big they are, then stores them:

* `memory`: tests;
* `local`: a git-ignored folder on this computer (the local stack and the phone test);
* `gcs`: the project's Cloud Storage bucket, under `applications/{uid}/`, `support/{ticket}/` and `deliveries/{order}/`,
  which storage.rules closes to everybody. The API reaches it with its own service account.

Files are read back only through API endpoints that check who is asking.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import shutil
from pathlib import Path
from typing import Any, Protocol

from ..errors import NotFound, ValidationFailed

MAX_BYTES = 5 * 1024 * 1024  # a phone photo after the app has shrunk it is well under this

_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"%PDF-", "application/pdf"),
)
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}


def sniff(data: bytes) -> str | None:
    """What the bytes really are: JPEG, PNG, WebP or PDF, else None."""
    for signature, content_type in _SIGNATURES:
        if data.startswith(signature):
            return content_type
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def read_upload(data: str, otherwise: str = "The file could not be read") -> bytes:
    """The bytes of a file sent as base64, also as the data URL a browser makes."""
    if data.startswith("data:") and "," in data:
        data = data.split(",", 1)[1]
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationFailed(otherwise) from exc


def check_upload(data: bytes, allowed: set[str]) -> str:
    """The upload's content type, after checking its size and that it is one of the allowed kinds."""
    if not data:
        raise ValidationFailed("The file is empty")
    if len(data) > MAX_BYTES:
        raise ValidationFailed(f"The file is too large (at most {MAX_BYTES // (1024 * 1024)} MB)")
    content_type = sniff(data)
    if content_type not in allowed:
        kinds = " or ".join(sorted({EXTENSIONS[t].upper() for t in allowed}))
        raise ValidationFailed(f"Upload a {kinds} file")
    return content_type


class FileStore(Protocol):
    async def put(self, path: str, data: bytes, content_type: str) -> None: ...

    async def get(self, path: str) -> tuple[bytes, str]: ...

    async def delete(self, path: str) -> None: ...  # one that is not there is already deleted

    async def delete_folder(self, folder: str) -> None: ...  # everything in it


class MemoryFileStore:
    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, str]] = {}

    async def put(self, path: str, data: bytes, content_type: str) -> None:
        self.files[path] = (data, content_type)

    async def get(self, path: str) -> tuple[bytes, str]:
        if path not in self.files:
            raise NotFound("File not found")
        return self.files[path]

    async def delete(self, path: str) -> None:
        self.files.pop(path, None)

    async def delete_folder(self, folder: str) -> None:
        for path in [p for p in self.files if p.startswith(f"{folder}/")]:
            del self.files[path]


class LocalFileStore:
    """A folder on this computer; each file's content type is kept next to it."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()

    def _file(self, path: str) -> Path:
        target = (self.root / path).resolve()
        if self.root not in target.parents:
            raise ValidationFailed("Invalid file path")
        return target

    async def put(self, path: str, data: bytes, content_type: str) -> None:
        target = self._file(path)

        def write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.with_name(target.name + ".type").write_text(content_type, encoding="utf-8")

        await asyncio.to_thread(write)

    async def get(self, path: str) -> tuple[bytes, str]:
        target = self._file(path)

        def read() -> tuple[bytes, str]:
            if not target.is_file():
                raise NotFound("File not found")
            kind = target.with_name(target.name + ".type")
            content_type = kind.read_text(encoding="utf-8") if kind.is_file() else "application/octet-stream"
            return target.read_bytes(), content_type

        return await asyncio.to_thread(read)

    async def delete(self, path: str) -> None:
        target = self._file(path)

        def remove() -> None:
            target.unlink(missing_ok=True)
            target.with_name(target.name + ".type").unlink(missing_ok=True)

        await asyncio.to_thread(remove)

    async def delete_folder(self, folder: str) -> None:
        await asyncio.to_thread(shutil.rmtree, self._file(folder), ignore_errors=True)


class GcsFileStore:
    """The project's Cloud Storage bucket (Firebase Storage)."""

    def __init__(self, bucket_name: str, client: Any | None = None) -> None:
        if client is None:
            from google.cloud import storage

            client = storage.Client()
        self.bucket = client.bucket(bucket_name)

    async def put(self, path: str, data: bytes, content_type: str) -> None:
        blob = self.bucket.blob(path)
        await asyncio.to_thread(blob.upload_from_string, data, content_type=content_type)

    async def get(self, path: str) -> tuple[bytes, str]:
        blob = self.bucket.blob(path)

        def read() -> tuple[bytes, str]:
            if not blob.exists():
                raise NotFound("File not found")
            data = blob.download_as_bytes()
            return data, blob.content_type or "application/octet-stream"

        return await asyncio.to_thread(read)

    async def delete(self, path: str) -> None:
        blob = self.bucket.blob(path)

        def remove() -> None:
            if blob.exists():
                blob.delete()

        await asyncio.to_thread(remove)

    async def delete_folder(self, folder: str) -> None:
        def remove() -> None:
            for blob in self.bucket.list_blobs(prefix=f"{folder}/"):
                blob.delete()

        await asyncio.to_thread(remove)


__all__ = [
    "EXTENSIONS",
    "MAX_BYTES",
    "FileStore",
    "GcsFileStore",
    "LocalFileStore",
    "MemoryFileStore",
    "check_upload",
    "sniff",
]
