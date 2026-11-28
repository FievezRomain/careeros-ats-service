from uuid import UUID

from careeros_ats.domain.qualifications import (
    MatchingEvaluation,
    MatchingFinding,
    MatchingResult,
    summarize_qualifications,
)

PROFILE = UUID(int=1)
OFFER = UUID(int=2)


def evaluation() -> MatchingEvaluation:
    return MatchingEvaluation(
        evaluation_id=UUID(int=3),
        match=MatchingResult(
            profile_snapshot_id=PROFILE,
            opportunity_version_id=OFFER,
            findings=(
                MatchingFinding(
                    requirement_id=UUID(int=4),
                    statement="Certification required",
                    hard_eligibility=True,
                    minimum_level=1,
                    confirmed_level=0,
                    status="missing",
                    fact_id=UUID(int=5),
                ),
                MatchingFinding(
                    requirement_id=UUID(int=6),
                    statement="Qualification required",
                    hard_eligibility=True,
                    minimum_level=1,
                    confirmed_level=None,
                    status="unknown",
                ),
            ),
        ),
    )


def test_existing_hard_requirements_distinguish_a_shortfall_from_an_unknown() -> None:
    result = summarize_qualifications(evaluation(), PROFILE, OFFER)
    assert result.status == "evaluated"
    error, warning = result.findings
    assert error.severity == "error" and error.confirmed == 0 and error.fact_id == UUID(int=5)
    assert warning.severity == "warning" and warning.confirmed is None


def test_changed_versions_cannot_report_old_errors() -> None:
    changed_offer = summarize_qualifications(evaluation(), PROFILE, UUID(int=7))
    changed_profile = summarize_qualifications(evaluation(), UUID(int=7), OFFER)
    assert changed_offer.status == "offer_version_changed" and not changed_offer.findings
    assert changed_profile.status == "profile_snapshot_changed" and not changed_profile.findings
