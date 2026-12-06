# QPE Artifact Storage Operations

**Document ID:** QPE-ASO-021  
**Phase:** Phase 7 — Operational Readiness & Staging Preparation  
**Date:** 2026-12-06

---

## 1. Current Implementation (`backend/app/reports/storage.py`)
- `ArtifactStorageBackend` defines `save_pdf`, `read_pdf`, and `delete_pdf`.
- `LocalArtifactStorageBackend` enforces UUID `.pdf` keys, prevents path traversal, computes/verifies SHA-256 digests, and deletes files when report records are deleted.
- Ownership is enforced server-side before `read_pdf` or `delete_pdf`, and raw filesystem paths are never exposed in API responses.

## 2. Production Object-Storage Requirements
- **Why Local Storage Is Insufficient:** Multi-worker or ephemeral containers cannot share `backend/data/report_artifacts/` reliably.
- **Target Design:** Implement an `S3ArtifactStorageBackend` / `AzureBlobArtifactStorageBackend` behind `ArtifactStorageBackend` using:
  - Private bucket/container with public access disabled.
  - Server-side encryption (SSE-KMS / AES-256) and versioning.
  - Backend-proxied downloads after ownership + SHA-256 verification (no public unsigned URLs).
  - Environment variables (`ARTIFACT_STORAGE_BACKEND`, `ARTIFACT_BUCKET`, `ARTIFACT_REGION`, IAM/Managed Identity credentials).
- **Status:** Local backend **Implemented & Tested Locally**; cloud object-storage provider **Not Implemented / Not Provisioned**.
