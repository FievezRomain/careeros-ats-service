from uuid import UUID

from careeros_ats.domain.artifact import Extracted
from careeros_ats.domain.relevance import (
    OfferRef,
    RelevanceEvaluated,
    RelevanceInconclusive,
    Requirement,
    Requirements,
    assess_relevance,
)

OFFER = OfferRef(opportunity_group_id=UUID(int=1), opportunity_version_id=UUID(int=2))


def evaluate(text: str, term: str, quote: str) -> RelevanceEvaluated | RelevanceInconclusive:
    extracted = Extracted(
        resume_id=UUID(int=3), version=1, format="pdf", artifact_sha256="a" * 64, text=text
    )
    requirements = Requirements(
        opportunity_version_id=OFFER.opportunity_version_id,
        extractor_version="requirements-v1",
        status="extracted",
        suggestions=(
            Requirement(
                requirement_id=UUID(int=4), description=term, category="skill", evidence=(quote,)
            ),
        ),
    )
    return assess_relevance(extracted, OFFER, requirements)


def test_evidence_has_original_offsets_and_keeps_negative_context() -> None:
    report = evaluate("Skills\nNo production experience with .NET", ".NET", "Experience with .NET")
    assert isinstance(report, RelevanceEvaluated)
    finding = report.findings[0]
    assert finding.status == "mentioned" and finding.resume_evidence is not None
    assert finding.resume_evidence.line == 2 and finding.resume_evidence.matched_text == ".NET"
    assert finding.resume_evidence.excerpt == "No production experience with .NET"


def test_token_boundary_distinguishes_c_from_cpp() -> None:
    report = evaluate("Built C++ services", "C", "Experience with C")
    assert isinstance(report, RelevanceEvaluated)
    assert report.findings[0].status == "not_mentioned"
    assert report.findings[0].resume_evidence is None


def test_unsupported_suggestion_yields_inconclusive() -> None:
    report = evaluate("Built C services", "C", "Experience with C++")
    assert isinstance(report, RelevanceInconclusive)
    assert report.reason == "no_verified_requirements"


def test_phrase_must_fit_in_a_bounded_excerpt() -> None:
    text = "Data " + "-" * 800 + " Engineering   Data Engineering"
    report = evaluate(text, "Data engineering", "Experience with data engineering")
    assert isinstance(report, RelevanceEvaluated)
    evidence = report.findings[0].resume_evidence
    assert evidence and evidence.matched_text == "Data Engineering"
    assert len(evidence.excerpt) <= 80 + len(evidence.matched_text)
