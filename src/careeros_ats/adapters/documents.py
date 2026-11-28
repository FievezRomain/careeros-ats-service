from collections.abc import Iterator
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as CompressionError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError, fromstring
from pypdf import PdfReader, apply_configuration
from pypdf.errors import LimitReachedError, PyPdfError

from careeros_ats.application.extraction import ExtractionLimit, Unreadable
from careeros_ats.domain.artifact import ArtifactFormat

MAX_PAGES = 20
MAX_PART_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _pdf(content: bytes) -> Iterator[str]:
    with apply_configuration(
        maximum_declared_stream_length=MAX_PART_BYTES,
        array_based_stream_maximum_output_length=MAX_PART_BYTES,
        zlib_maximum_output_length=MAX_PART_BYTES,
        lzw_maximum_output_length=MAX_PART_BYTES,
        run_length_maximum_output_length=MAX_PART_BYTES,
        brotli_maximum_output_length=MAX_PART_BYTES,
        image_maximum_buffer_size=MAX_PART_BYTES,
        stream_decoding_work_maximum_length=MAX_PART_BYTES * 4,
        page_tree_maximum_entries=256,
        jbig2dec_binary=None,
    ):
        reader = PdfReader(BytesIO(content), strict=True)
        if reader.is_encrypted:
            raise Unreadable
        if len(reader.pages) > MAX_PAGES:
            raise ExtractionLimit
        for page in reader.pages:
            yield page.extract_text()


def _docx(content: bytes) -> Iterator[str]:
    with ZipFile(BytesIO(content)) as package:
        parts = [part for part in package.infolist() if part.filename == "word/document.xml"]
        if len(parts) != 1 or "[Content_Types].xml" not in package.namelist():
            raise Unreadable
        part = parts[0]
        if part.file_size > MAX_PART_BYTES:
            raise ExtractionLimit
        if part.compress_type not in {ZIP_STORED, ZIP_DEFLATED} or part.flag_bits & 1:
            raise Unreadable
        with package.open(part) as body:
            xml = body.read(MAX_PART_BYTES + 1)
    if len(xml) > MAX_PART_BYTES:
        raise ExtractionLimit
    root = fromstring(xml, forbid_dtd=True)
    body_tree = root.find(f"{WORD}body")
    if root.tag != f"{WORD}document" or body_tree is None:
        raise Unreadable
    separators = {f"{WORD}tab": "\t", f"{WORD}br": "\n", f"{WORD}cr": "\n"}
    for paragraph in body_tree.iter(f"{WORD}p"):
        yield "".join(
            (node.text or "") if node.tag == f"{WORD}t" else separators.get(str(node.tag), "")
            for node in paragraph.iter()
        )


class DocumentText:
    def read(self, content: bytes, format: ArtifactFormat) -> str:
        parts = _pdf(content) if format == "pdf" else _docx(content)
        text: list[str] = []
        length = 0
        try:
            for part in parts:
                value = part.strip()
                if value:
                    length += len(value) + bool(text)
                    if length > MAX_TEXT_CHARS:
                        raise ExtractionLimit
                    text.append(value)
        except LimitReachedError:
            raise ExtractionLimit from None
        except (
            BadZipFile,
            CompressionError,
            DefusedXmlException,
            ParseError,
            PyPdfError,
            EOFError,
            IndexError,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ):
            raise Unreadable from None
        return "\n".join(text)
