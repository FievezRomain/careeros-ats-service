import re
import unicodedata
from itertools import pairwise
from typing import Literal

from pydantic import Field

from careeros_ats.domain.artifact import (
    Contract,
    Extracted,
    Extraction,
    Inconclusive,
    InconclusiveReason,
)

RuleId = Literal["text_integrity", "section_headings", "experience_dates"]
CheckStatus = Literal["passed", "needs_attention", "not_applicable"]
EXPERIENCE = {
    "experience",
    "experiences",
    "work experience",
    "professional experience",
    "experience professionnelle",
    "experiences professionnelles",
}
HEADINGS = EXPERIENCE | {
    "education",
    "formation",
    "skills",
    "technical skills",
    "competences",
    "projects",
    "projets",
    "certifications",
    "languages",
    "langues",
    "summary",
    "profil",
}
YEAR = re.compile(r"\b(?:19|20)[0-9]{2}\b")


class Check(Contract):
    rule_id: RuleId
    label: str
    status: CheckStatus
    weight: int = Field(gt=0)
    line: int | None = Field(default=None, gt=0)
    correction: str | None = None


class StructuralAssessment(Extraction):
    rubric_version: Literal["structure-v1"] = "structure-v1"


class Evaluated(StructuralAssessment):
    status: Literal["evaluated"] = "evaluated"
    score_scope: Literal["careeros_document_structure"] = "careeros_document_structure"
    technical_score: int = Field(ge=0, le=100)
    earned_points: int = Field(ge=0, le=100)
    applicable_points: int = Field(gt=0, le=100)
    checks: tuple[Check, ...]


class StructureInconclusive(StructuralAssessment):
    status: Literal["inconclusive"] = "inconclusive"
    reason: InconclusiveReason


def _heading(line: str) -> str:
    normalized = unicodedata.normalize("NFKD", line)
    folded = "".join(character for character in normalized if not unicodedata.combining(character))
    return " ".join(folded.strip().removesuffix(":").casefold().split())


def _text_integrity(lines: list[str]) -> Check:
    affected = next(
        (
            number
            for number, line in enumerate(lines, start=1)
            if any(
                character == "\ufffd"
                or (character != "\t" and unicodedata.category(character) in {"Cc", "Co", "Cs"})
                for character in line
            )
        ),
        None,
    )
    return Check(
        rule_id="text_integrity",
        label="Readable text characters",
        status="needs_attention" if affected is not None else "passed",
        weight=40,
        line=affected,
        correction=(
            "Replace the unreadable characters on this line with standard text and export again."
            if affected is not None
            else None
        ),
    )


def _checks(text: str) -> tuple[Check, ...]:
    lines = text.split("\n")
    headings = [
        (index, heading)
        for index, line in enumerate(lines)
        if (heading := _heading(line)) in HEADINGS
    ]
    populated: list[tuple[int, str, list[str]]] = []
    for (index, heading), (end, _) in pairwise([*headings, (len(lines), "")]):
        body = lines[index + 1 : end]
        if any(line.strip() for line in body):
            populated.append((index + 1, heading, body))

    section_check = Check(
        rule_id="section_headings",
        label="Recognizable section heading with content",
        status="passed" if populated else "needs_attention",
        weight=35,
        line=populated[0][0] if populated else None,
        correction=(
            None
            if populated
            else "Use a standard heading such as Experience or Skills above its text."
        ),
    )

    experience = [(line, body) for line, heading, body in populated if heading in EXPERIENCE]
    missing = next(
        (line for line, body in experience if not any(YEAR.search(value) for value in body)), None
    )
    date_check = Check(
        rule_id="experience_dates",
        label="Readable years in experience sections",
        status="needs_attention" if missing else "passed" if experience else "not_applicable",
        weight=25,
        line=missing,
        correction=(
            "Add readable start or end dates with a four-digit year for the verified experience."
            if missing
            else None
        ),
    )
    return _text_integrity(lines), section_check, date_check


def assess_structure(extraction: Extracted | Inconclusive) -> Evaluated | StructureInconclusive:
    metadata = extraction.model_dump(exclude={"status", "reason", "text"})
    if isinstance(extraction, Inconclusive):
        return StructureInconclusive.model_validate(dict(metadata, reason=extraction.reason))
    checks = _checks(extraction.text)
    earned = sum(check.weight for check in checks if check.status == "passed")
    applicable = sum(check.weight for check in checks if check.status != "not_applicable")
    return Evaluated.model_validate(
        dict(
            metadata,
            technical_score=(100 * earned + applicable // 2) // applicable,
            earned_points=earned,
            applicable_points=applicable,
            checks=checks,
        )
    )
