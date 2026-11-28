from uuid import UUID

from careeros_ats.domain.artifact import Extracted, Inconclusive
from careeros_ats.domain.structure import Evaluated, StructureInconclusive, assess_structure


def evaluate(text: str) -> Evaluated:
    report = assess_structure(
        Extracted(
            resume_id=UUID(int=1), version=1, format="docx", artifact_sha256="a" * 64, text=text
        )
    )
    assert isinstance(report, Evaluated)
    return report


def test_french_headings_and_years() -> None:
    report = evaluate(
        "EXPÉRIENCES PROFESSIONNELLES :\nSynthetic engineer\nMars 2021\nCompétences\nPython"
    )
    assert report.technical_score == 100
    assert all(check.status == "passed" for check in report.checks)
    assert report.checks[1].line == 1


def test_bad_glyph_identifies_the_first_affected_line() -> None:
    report = evaluate("Experience\n2020\nSynthetic \ufffd text\nPrivate glyph \ue000")
    check = report.checks[0]
    assert check.rule_id == "text_integrity"
    assert check.status == "needs_attention" and check.line == 3
    assert check.correction and report.technical_score == 60


def test_empty_headings_do_not_count_as_sections() -> None:
    report = evaluate("Synthetic CV\nExperience\nSkills")
    assert report.checks[1].status == "needs_attention"
    assert report.checks[2].status == "not_applicable"
    assert (report.earned_points, report.applicable_points, report.technical_score) == (40, 75, 53)


def test_dates_flag_the_experience_section_without_a_standalone_year() -> None:
    report = evaluate("Experience\n2020\nWork experience\nRef ATS2023")
    check = report.checks[2]
    assert check.status == "needs_attention" and check.line == 3
    assert report.technical_score == 75


def test_inconclusive_report_carries_the_original_reason() -> None:
    extraction = Inconclusive(
        resume_id=UUID(int=1),
        version=2,
        format="pdf",
        artifact_sha256="a" * 64,
        reason="unreadable",
    )
    report = assess_structure(extraction)
    assert isinstance(report, StructureInconclusive)
    assert report.reason == "unreadable" and report.version == 2
    assert "technical_score" not in report.model_dump()
