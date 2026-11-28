from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

ArtifactFormat = Literal["pdf", "docx"]
InconclusiveReason = Literal["no_text", "unreadable", "limits_exceeded"]
MEDIA_TYPES: dict[ArtifactFormat, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
MAX_VERSION = 2_147_483_647


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, alias_generator=to_camel, validate_by_name=True
    )


class ArtifactRef(Contract):
    resume_id: UUID
    version: int = Field(strict=True, gt=0, le=MAX_VERSION)
    format: ArtifactFormat


class Extraction(ArtifactRef):
    artifact_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    extractor_version: Literal["text-v1"] = "text-v1"


class Extracted(Extraction):
    status: Literal["extracted"] = "extracted"
    text: str = Field(min_length=1)


class Inconclusive(Extraction):
    status: Literal["inconclusive"] = "inconclusive"
    reason: InconclusiveReason
