from typing import Protocol
from uuid import UUID

from pydantic import SecretStr

from careeros_ats.application.extraction import (
    Actor,
    ArtifactNotFound,
    ArtifactTooLarge,
    ArtifactUnavailable,
    Denied,
)
from careeros_ats.domain.artifact import Extracted, Inconclusive
from careeros_ats.domain.qualifications import (
    MatchingEvaluation,
    QualificationAssessment,
    summarize_qualifications,
)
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

    def evaluation(
        self, group_id: UUID, credential: SecretStr, correlation_id: UUID
    ) -> MatchingEvaluation: ...


class ResumeProfile(Protocol):
    def profile_snapshot(
        self, extraction: Extracted, credential: SecretStr, correlation_id: UUID
    ) -> UUID: ...


class AssessRelevance:
    def __init__(
        self, requirements: RequirementEvidence, profiles: ResumeProfile | None = None
    ) -> None:
        self._requirements = requirements
        self._profiles = profiles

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
        report = assess_relevance(extraction, offer, requirements)
        if not isinstance(report, RelevanceEvaluated) or not isinstance(extraction, Extracted):
            return report
        if self._profiles is None:
            return report
        try:
            evaluation = self._requirements.evaluation(
                offer.opportunity_group_id, credential, correlation_id
            )
            profile = self._profiles.profile_snapshot(extraction, credential, correlation_id)
        except (
            EvidenceNotFound,
            EvidenceUnavailable,
            ArtifactNotFound,
            ArtifactUnavailable,
            ArtifactTooLarge,
        ):
            qualifications = QualificationAssessment(status="unavailable")
        else:
            qualifications = summarize_qualifications(
                evaluation, profile, offer.opportunity_version_id
            )
        return report.model_copy(update={"qualification_assessment": qualifications})
