from uuid import UUID

import httpx2
from pydantic import SecretStr

from careeros_ats.application.extraction import (
    ArtifactNotFound,
    ArtifactTooLarge,
    ArtifactUnavailable,
    Denied,
)
from careeros_ats.domain.artifact import MAX_ARTIFACT_BYTES, MEDIA_TYPES, ArtifactRef


class HttpResumeArtifacts:
    def __init__(self, client: httpx2.Client, base_url: str) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")

    def read(self, ref: ArtifactRef, credential: SecretStr, correlation_id: UUID) -> bytes:
        path = f"/v1/resumes/{ref.resume_id}/versions/{ref.version}/artifacts/{ref.format}"
        media_type = MEDIA_TYPES[ref.format]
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
                    if len(content) + len(chunk) > MAX_ARTIFACT_BYTES:
                        raise ArtifactTooLarge
                    content.extend(chunk)
                return bytes(content)
        except httpx2.HTTPError:
            raise ArtifactUnavailable from None
