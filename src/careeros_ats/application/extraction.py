from hashlib import sha256
from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from careeros_ats.domain.artifact import (
    ArtifactFormat,
    ArtifactRef,
    Contract,
    Extracted,
    Inconclusive,
)


class Actor(Contract):
    account_id: UUID
    tenant_id: UUID
    scopes: tuple[str, ...]


class Denied(Exception):
    pass


class ArtifactNotFound(Exception):
    pass


class ArtifactUnavailable(Exception):
    pass


class ArtifactTooLarge(Exception):
    pass


class ResumeArtifacts(Protocol):
    def read(self, ref: ArtifactRef, credential: SecretStr, correlation_id: UUID) -> bytes: ...


class ParseText(Protocol):
    def read(self, content: bytes, format: ArtifactFormat) -> str: ...


class Unreadable(Exception):
    pass


class ExtractionLimit(Exception):
    pass


class ExtractText:
    def __init__(self, artifacts: ResumeArtifacts, parser: ParseText) -> None:
        self._artifacts = artifacts
        self._parser = parser

    def execute(
        self, actor: Actor, ref: ArtifactRef, credential: SecretStr, correlation_id: UUID
    ) -> Extracted | Inconclusive:
        if not {"ats:extractions:read", "resume:versions:read"}.issubset(actor.scopes):
            raise Denied
        content = self._artifacts.read(ref, credential, correlation_id)
        digest = sha256(content).hexdigest()
        metadata = {
            "resume_id": ref.resume_id,
            "version": ref.version,
            "format": ref.format,
            "artifact_sha256": digest,
        }
        try:
            text = self._parser.read(content, ref.format)
        except ExtractionLimit:
            return Inconclusive.model_validate(dict(metadata, reason="limits_exceeded"))
        except Unreadable:
            return Inconclusive.model_validate(dict(metadata, reason="unreadable"))
        if not any(character.isalnum() for character in text):
            return Inconclusive.model_validate(dict(metadata, reason="no_text"))
        return Extracted.model_validate(dict(metadata, text=text))
