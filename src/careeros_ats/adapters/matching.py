from uuid import UUID

import httpx2
from pydantic import BaseModel, SecretStr, ValidationError

from careeros_ats.application.extraction import Denied
from careeros_ats.application.relevance import EvidenceNotFound, EvidenceUnavailable
from careeros_ats.domain.qualifications import MatchingEvaluation
from careeros_ats.domain.relevance import Requirements

MAX_EVIDENCE_BYTES = 2 * 1024 * 1024


class HttpRequirementEvidence:
    def __init__(self, client: httpx2.Client, base_url: str) -> None:
        self._client = client
        self._base_url = base_url.rstrip("/")

    def read(self, group_id: UUID, credential: SecretStr, correlation_id: UUID) -> Requirements:
        path = f"/v1/recommendations/{group_id}/extraction"
        return self._read(path, Requirements, credential, correlation_id)

    def evaluation(
        self, group_id: UUID, credential: SecretStr, correlation_id: UUID
    ) -> MatchingEvaluation:
        return self._read(
            f"/v1/recommendations/{group_id}", MatchingEvaluation, credential, correlation_id
        )

    def _read[T: BaseModel](
        self, path: str, model: type[T], credential: SecretStr, correlation_id: UUID
    ) -> T:
        try:
            with self._client.stream(
                "GET",
                self._base_url + path,
                headers={
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                    "Authorization": f"Bearer {credential.get_secret_value()}",
                    "X-Correlation-ID": str(correlation_id),
                },
                follow_redirects=False,
            ) as response:
                if response.status_code in (401, 403):
                    raise Denied
                if response.status_code == 404:
                    raise EvidenceNotFound
                if (
                    response.status_code != 200
                    or response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                    != "application/json"
                    or response.headers.get("Content-Encoding", "identity").lower() != "identity"
                ):
                    raise EvidenceUnavailable
                content = bytearray()
                for chunk in response.iter_bytes(chunk_size=8192):
                    if len(content) + len(chunk) > MAX_EVIDENCE_BYTES:
                        raise EvidenceUnavailable
                    content.extend(chunk)
                return model.model_validate_json(content)
        except (httpx2.HTTPError, ValidationError):
            raise EvidenceUnavailable from None
