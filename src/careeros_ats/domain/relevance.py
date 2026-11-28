import re
import unicodedata
from collections.abc import Iterator
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import ConfigDict, Field, StringConstraints

from careeros_ats.domain.artifact import Contract, Extracted, Extraction, Inconclusive
from careeros_ats.domain.qualifications import QualificationAssessment

TOKEN = re.compile(r"\.?\w+(?:[./-]\w+)*(?:\+\+|#)?")
CONTEXT_CHARS = 40
MAX_MATCH_CHARS = 600
Quote = Annotated[str, StringConstraints(min_length=1, max_length=800)]
EvaluationStatus = Literal["extracted", "partial"]
RelevanceReason = Literal[
    "no_text",
    "unreadable",
    "limits_exceeded",
    "external_to_verify",
    "offer_version_changed",
    "no_verified_requirements",
]


class OfferRef(Contract):
    opportunity_group_id: UUID
    opportunity_version_id: UUID


class Requirement(Contract):
    model_config = ConfigDict(extra="ignore")
    requirement_id: UUID
    description: str = Field(min_length=1, max_length=500)
    category: str = Field(min_length=1, max_length=50)
    evidence: tuple[Quote, ...] = Field(min_length=1, max_length=5)


class Requirements(Contract):
    model_config = ConfigDict(extra="ignore")
    opportunity_version_id: UUID
    extractor_version: Literal["requirements-v1"]
    status: Literal["extracted", "partial", "inconclusive", "external_to_verify"]
    suggestions: tuple[Requirement, ...] = Field(max_length=100)


class ResumeEvidence(Contract):
    line: int = Field(gt=0)
    matched_text: str
    excerpt: str


class RelevanceFinding(Contract):
    rule_id: Literal["source_term_mention"] = "source_term_mention"
    requirement: Requirement
    status: Literal["mentioned", "not_mentioned"]
    resume_evidence: ResumeEvidence | None = None
    correction: str | None = None


class RelevanceAssessment(Extraction, OfferRef):
    relevance_version: Literal["mentions-v1"] = "mentions-v1"
    limitation: str = (
        "CareerOS reports visible terms and checks against the confirmed profile when available. "
        "Employers decide eligibility and interview outcomes."
    )


class RelevanceEvaluated(RelevanceAssessment):
    status: Literal["evaluated"] = "evaluated"
    requirement_extractor_version: Literal["requirements-v1"]
    requirements_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    requirements_status: EvaluationStatus
    findings: tuple[RelevanceFinding, ...]
    qualification_assessment: QualificationAssessment | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class RelevanceInconclusive(RelevanceAssessment):
    status: Literal["inconclusive"] = "inconclusive"
    reason: RelevanceReason


def _terms(matches: tuple[re.Match[str], ...]) -> tuple[str, ...]:
    return tuple(unicodedata.normalize("NFKC", match.group()).casefold() for match in matches)


def _positions(terms: tuple[str, ...], phrase: tuple[str, ...]) -> Iterator[int]:
    return (
        index
        for index, term in enumerate(terms)
        if term == phrase[0] and terms[index : index + len(phrase)] == phrase
    )


def _verified(requirements: Requirements) -> list[tuple[Requirement, tuple[str, ...]]]:
    verified = []
    for requirement in requirements.suggestions:
        phrase = _terms(tuple(TOKEN.finditer(requirement.description)))
        if phrase and any(
            next(_positions(_terms(tuple(TOKEN.finditer(quote))), phrase), None) is not None
            for quote in requirement.evidence
        ):
            verified.append((requirement, phrase))
    return verified


def _findings(
    text: str, verified: list[tuple[Requirement, tuple[str, ...]]]
) -> tuple[RelevanceFinding, ...]:
    lines = [
        (number, line, matches, _terms(matches))
        for number, line in enumerate(text.split("\n"), start=1)
        if (matches := tuple(TOKEN.finditer(line)))
    ]
    findings = []
    for requirement, phrase in verified:
        evidence = None
        for number, line, matches, terms in lines:
            for index in _positions(terms, phrase):
                start = matches[index].start()
                end = matches[index + len(phrase) - 1].end()
                if end - start > MAX_MATCH_CHARS:
                    continue
                evidence = ResumeEvidence(
                    line=number,
                    matched_text=line[start:end],
                    excerpt=line[max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS],
                )
                break
            if evidence is not None:
                break
        findings.append(
            RelevanceFinding(
                requirement=requirement,
                status="mentioned" if evidence else "not_mentioned",
                resume_evidence=evidence,
                correction=(
                    None
                    if evidence
                    else "If your confirmed experience supports this requirement, state it clearly."
                ),
            )
        )
    return tuple(findings)


def assess_relevance(
    extraction: Extracted | Inconclusive, offer: OfferRef, requirements: Requirements
) -> RelevanceEvaluated | RelevanceInconclusive:
    metadata = extraction.model_dump(exclude={"status", "reason", "text"}) | offer.model_dump()
    if requirements.opportunity_version_id != offer.opportunity_version_id:
        return RelevanceInconclusive.model_validate(dict(metadata, reason="offer_version_changed"))
    if requirements.status == "external_to_verify":
        return RelevanceInconclusive.model_validate(dict(metadata, reason="external_to_verify"))
    if isinstance(extraction, Inconclusive):
        return RelevanceInconclusive.model_validate(dict(metadata, reason=extraction.reason))
    verified = _verified(requirements)
    if not verified or requirements.status == "inconclusive":
        return RelevanceInconclusive.model_validate(
            dict(metadata, reason="no_verified_requirements")
        )
    complete = requirements.status == "extracted" and len(verified) == len(requirements.suggestions)
    return RelevanceEvaluated.model_validate(
        dict(
            metadata,
            requirement_extractor_version=requirements.extractor_version,
            requirements_sha256=sha256(requirements.model_dump_json().encode()).hexdigest(),
            requirements_status="extracted" if complete else "partial",
            findings=_findings(extraction.text, verified),
        )
    )
