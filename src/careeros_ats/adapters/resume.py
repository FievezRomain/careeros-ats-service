from uuid import UUID

import httpx2
from pydantic import ConfigDict, SecretStr, ValidationError

from careeros_ats.application.extraction import (
    ArtifactNotFound,
    ArtifactTooLarge,
    ArtifactUnavailable,
    Denied,
)
from careeros_ats.domain.artifact import (
    MAX_ARTIFACT_BYTES,
    MEDIA_TYPES,
    ArtifactRef,
    Contract,
    Extracted,
)


class VersionArtifact(Contract):
    model_config = ConfigDict(extra="ignore")
    format: str
    sha256: str


class VersionIdentity(Contract):
    model_config = ConfigDict(extra="ignore")
    resume_id: UUID
    version: int
    profile_snapshot_id: UUID
    artifacts: tuple[VersionArtifact, ...]


class HttpResumeArtifacts:
    def __init__(self, client: httpx2.Client, base_url: str) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")

    def read(self, ref: ArtifactRef, credential: SecretStr, correlation_id: UUID) -> bytes:
        path = f"/v1/resumes/{ref.resume_id}/versions/{ref.version}/artifacts/{ref.format}"
        media_type = MEDIA_TYPES[ref.format]
        return self._read(path, media_type, MAX_ARTIFACT_BYTES, credential, correlation_id)

    def profile_snapshot(
        self, extraction: Extracted, credential: SecretStr, correlation_id: UUID
    ) -> UUID:
        path = f"/v1/resumes/{extraction.resume_id}/versions/{extraction.version}"
        raw = self._read(path, "application/json", 1024 * 1024, credential, correlation_id)
        try:
            version = VersionIdentity.model_validate_json(raw)
        except ValidationError:
            raise ArtifactUnavailable from None
        if (version.resume_id, version.version) != (
            extraction.resume_id,
            extraction.version,
        ) or not any(
            artifact.format == extraction.format and artifact.sha256 == extraction.artifact_sha256
            for artifact in version.artifacts
        ):
            raise ArtifactUnavailable
        return version.profile_snapshot_id

    def _read(
        self,
        path: str,
        media_type: str,
        max_bytes: int,
        credential: SecretStr,
        correlation_id: UUID,
    ) -> bytes:
        try:
            with self._client.stream(
                "GET",
                self._base_url + path,
                headers={
                    "Accept": media_type,
                    "Accept-Encoding": "identity",
                    "Authorization": f"Bearer {credential.get_secret_value()}",
                    "X-Correlation-ID": str(correlation_id),
                },
                follow_redirects=False,
            ) as response:
                if response.status_code in (401, 403):
                    raise Denied
                if response.status_code == 404:
                    raise ArtifactNotFound
                if (
                    response.status_code != 200
                    or response.headers.get("Content-Type", "").split(";", 1)[0] != media_type
                    or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                ):
                    raise ArtifactUnavailable
                content = bytearray()
                for chunk in response.iter_bytes(chunk_size=8192):
                    if len(content) + len(chunk) > max_bytes:
                        raise ArtifactTooLarge
                    content.extend(chunk)
                return bytes(content)
        except httpx2.HTTPError:
            raise ArtifactUnavailable from None
