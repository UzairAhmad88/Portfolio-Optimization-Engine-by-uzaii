"""
Artifact storage abstraction and safe local development filesystem backend
for institutional report PDFs.

Limitations:
- Local filesystem storage is intended for local development and single-node
  testing only. Production multi-worker deployments should swap in an approved
  object-storage provider implementing `ArtifactStorageBackend`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from hashlib import sha256
import os
from pathlib import Path
import re

_VALID_ARTIFACT_KEY_RE = re.compile(r"^[0-9a-fA-F\-]{36}\.pdf$")


class ArtifactStorageError(ValueError):
    pass


class ArtifactStorageBackend(ABC):
    @abstractmethod
    def save_pdf(self, report_id: str, content: bytes) -> tuple[str, str, int]:
        """Saves PDF bytes and returns (artifact_key, sha256_hex, size_bytes)."""
        pass

    @abstractmethod
    def read_pdf(self, artifact_key: str, expected_sha256: str | None = None) -> bytes:
        """Reads PDF bytes and verifies SHA-256 integrity if expected_sha256 is provided."""
        pass

    @abstractmethod
    def delete_pdf(self, artifact_key: str) -> None:
        """Deletes stored artifact if it exists."""
        pass


class LocalArtifactStorageBackend(ArtifactStorageBackend):
    """
    Safe local filesystem storage preventing path traversal and verifying SHA-256 digests.
    """

    def __init__(self, base_dir: Path | None = None) -> None:
        if base_dir is None:
            env_dir = os.environ.get("ARTIFACT_STORAGE_DIR", "").strip()
            base_dir = Path(env_dir) if env_dir else Path(__file__).resolve().parents[2] / "data" / "report_artifacts"
        self.base_dir = base_dir.resolve()

    def _resolve_safe_path(self, artifact_key: str) -> Path:
        if not _VALID_ARTIFACT_KEY_RE.match(artifact_key):
            raise ArtifactStorageError(f"Invalid artifact key format: '{artifact_key}'.")
        candidate = (self.base_dir / artifact_key).resolve()
        if candidate.parent != self.base_dir:
            raise ArtifactStorageError("Path traversal detected in artifact key.")
        return candidate

    def save_pdf(self, report_id: str, content: bytes) -> tuple[str, str, int]:
        if not content or not content.startswith(b"%PDF"):
            raise ArtifactStorageError("Artifact content must be a valid PDF binary.")
        artifact_key = f"{report_id}.pdf"
        self.base_dir.mkdir(parents=True, exist_ok=True)
        path = self._resolve_safe_path(artifact_key)
        digest = sha256(content).hexdigest()
        path.write_bytes(content)
        return artifact_key, digest, len(content)

    def read_pdf(self, artifact_key: str, expected_sha256: str | None = None) -> bytes:
        path = self._resolve_safe_path(artifact_key)
        if not path.is_file():
            raise ArtifactStorageError("Report artifact file is missing from storage.")
        data = path.read_bytes()
        if expected_sha256:
            actual = sha256(data).hexdigest()
            if actual != expected_sha256:
                raise ArtifactStorageError(
                    f"Artifact integrity check failed (expected {expected_sha256[:12]}, got {actual[:12]})."
                )
        return data

    def delete_pdf(self, artifact_key: str) -> None:
        path = self._resolve_safe_path(artifact_key)
        if path.is_file():
            path.unlink()


default_artifact_storage = LocalArtifactStorageBackend()
