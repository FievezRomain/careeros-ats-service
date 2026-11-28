from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from careeros_ats.application.extraction import Actor, Denied
from careeros_ats.domain.artifact import Extracted, Inconclusive
from careeros_ats.domain.relevance import (
    OfferRef,
    RelevanceEvaluated,
    RelevanceInconclusive,
    Requirements,
    assess_relevance,
)

REQUIREMENTS_READ = "matching:recommendations:read"


class EvidenceNotFound(Exception):
    pass


class EvidenceUnavailable(Exception):
    pass


class RequirementEvidence(Protocol):
    def read(self, group_id: UUID, credential: SecretStr, correlation_id: UUID) -> Requirements: ...


class AssessRelevance:
    def __init__(self, requirements: RequirementEvidence) -> None:
        self._requirements = requirements

    def execute(
        self,
        actor: Actor,
        extraction: Extracted | Inconclusive,
        offer: OfferRef,
        credential: SecretStr,
        correlation_id: UUID,
    ) -> RelevanceEvaluated | RelevanceInconclusive:
        if REQUIREMENTS_READ not in actor.scopes:
            raise Denied
        requirements = self._requirements.read(
            offer.opportunity_group_id, credential, correlation_id
        )
        return assess_relevance(extraction, offer, requirements)
