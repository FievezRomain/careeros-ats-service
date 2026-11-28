from typing import Literal
from uuid import UUID

from pydantic import ConfigDict

from careeros_ats.domain.artifact import Contract

Status = Literal["met", "not_met", "unknown"]
Value = int | Literal["A1", "A2", "B1", "B2", "C1", "C2"]
AssessmentStatus = Literal[
    "evaluated", "unavailable", "offer_version_changed", "profile_snapshot_changed"
]


class Qualification(Contract):
    model_config = ConfigDict(extra="ignore")
    unit: Literal["level", "experience_months", "cefr"]
    required: Value
    confirmed: Value | None
    status: Status


class MatchingFinding(Contract):
    model_config = ConfigDict(extra="ignore")
    requirement_id: UUID
    statement: str
    hard_eligibility: bool
    minimum_level: int
    confirmed_level: int | None
    fact_id: UUID | None = None
    status: Literal["satisfied", "partial", "missing", "unknown"]
    qualification: Qualification | None = None


class MatchingResult(Contract):
    model_config = ConfigDict(extra="ignore")
    profile_snapshot_id: UUID
    opportunity_version_id: UUID
    findings: tuple[MatchingFinding, ...]


class MatchingEvaluation(Contract):
    model_config = ConfigDict(extra="ignore")
    evaluation_id: UUID
    match: MatchingResult


class QualificationFinding(Qualification):
    requirement_id: UUID
    statement: str
    severity: Literal["info", "warning", "error"]
    fact_id: UUID | None


class QualificationAssessment(Contract):
    status: AssessmentStatus
    profile_snapshot_id: UUID | None = None
    evaluation_id: UUID | None = None
    findings: tuple[QualificationFinding, ...] = ()


def summarize_qualifications(
    evaluation: MatchingEvaluation, profile_snapshot_id: UUID, opportunity_version_id: UUID
) -> QualificationAssessment:
    match = evaluation.match
    if match.opportunity_version_id != opportunity_version_id:
        return QualificationAssessment(status="offer_version_changed")
    if match.profile_snapshot_id != profile_snapshot_id:
        return QualificationAssessment(status="profile_snapshot_changed")
    findings = []
    for item in match.findings:
        check = item.qualification
        if check is None:
            if not item.hard_eligibility:
                continue
            status: Status = "unknown"
            if item.confirmed_level is not None:
                status = "met" if item.status == "satisfied" else "not_met"
            check = Qualification(
                unit="level",
                required=item.minimum_level,
                confirmed=item.confirmed_level,
                status=status,
            )
        severity: Literal["info", "warning", "error"] = "info"
        if check.status != "met":
            severity = (
                "error"
                if (
                    item.hard_eligibility
                    and check.status == "not_met"
                    and check.confirmed is not None
                    and item.fact_id is not None
                )
                else "warning"
            )
        findings.append(
            QualificationFinding(
                requirement_id=item.requirement_id,
                statement=item.statement,
                unit=check.unit,
                required=check.required,
                confirmed=check.confirmed,
                status=check.status,
                severity=severity,
                fact_id=item.fact_id,
            )
        )
    return QualificationAssessment(
        status="evaluated",
        profile_snapshot_id=profile_snapshot_id,
        evaluation_id=evaluation.evaluation_id,
        findings=tuple(findings),
    )
