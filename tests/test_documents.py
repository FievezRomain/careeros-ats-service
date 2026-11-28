from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from pypdf import PdfWriter

from careeros_ats.adapters.documents import MAX_PAGES, MAX_TEXT_CHARS, WORD, DocumentText
from careeros_ats.application.extraction import ExtractionLimit, Unreadable


def word_body(paragraph: str, prefix: str = "") -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as package:
        package.writestr("[Content_Types].xml", "<Types/>")
        package.writestr(
            "word/document.xml",
            prefix + f'<w:document xmlns:w="{WORD[1:-1]}"><w:body>'
            f"<w:p><w:r>{paragraph}</w:r></w:p></w:body></w:document>",
        )
    return stream.getvalue()


def test_docx_preserves_text_runs_breaks_and_tabs() -> None:
    content = word_body("<w:t>Synthetic</w:t><w:tab/><w:t>label</w:t><w:br/><w:t>Body</w:t>")
    assert DocumentText().read(content, "docx") == "Synthetic\tlabel\nBody"


def test_docx_rejects_document_type_declarations() -> None:
    content = word_body("<w:t>Synthetic</w:t>", "<!DOCTYPE document>")
    with pytest.raises(Unreadable):
        DocumentText().read(content, "docx")


def test_docx_text_limit_produces_no_partial_result() -> None:
    content = word_body("<w:t>" + "a" * (MAX_TEXT_CHARS + 1) + "</w:t>")
    with pytest.raises(ExtractionLimit):
        DocumentText().read(content, "docx")


def test_pdf_page_limit_produces_no_partial_result() -> None:
    writer = PdfWriter()
    for _ in range(MAX_PAGES + 1):
        writer.add_blank_page(width=100, height=100)
    stream = BytesIO()
    writer.write(stream)
    with pytest.raises(ExtractionLimit):
        DocumentText().read(stream.getvalue(), "pdf")
