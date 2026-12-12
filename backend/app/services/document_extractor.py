"""Secure upload validation and PDF/DOCX text extraction for BriefReady."""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass
from typing import Protocol

import docx
from docx.document import Document as DocxDocument
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.exceptions import DocumentValidationError, PayloadTooLargeError
from app.repositories.models import (
    DocumentExtractionStatus,
    DocumentFormat,
    DocumentPageSegmentRecord,
)

_CHUNK_SIZE = 65_536
_DOCX_MAX_ARCHIVE_ENTRIES = 500
_DOCX_MAX_SINGLE_ENTRY_BYTES = 25_000_000
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_PDF_ALLOWED_MIMES: frozenset[str] = frozenset(
    {
        "",
        "application/pdf",
        "application/x-pdf",
        "application/octet-stream",
    }
)
_DOCX_ALLOWED_MIMES: frozenset[str] = frozenset(
    {
        "",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/x-zip-compressed",
        "application/octet-stream",
    }
)
_DISALLOWED_DOCX_EXTENSIONS: tuple[str, ...] = (
    ".bin",
    ".vba",
    ".vbs",
    ".js",
    ".jse",
    ".ps1",
    ".bat",
    ".cmd",
    ".exe",
    ".dll",
    ".scr",
)


class AsyncReadableUpload(Protocol):
    """Minimal protocol satisfied by FastAPI UploadFile for chunked reading."""

    filename: str | None
    content_type: str | None

    async def read(self, size: int = -1) -> bytes: ...


@dataclass(frozen=True, slots=True)
class ValidatedUpload:
    """Validated upload payload normalized strictly on the server."""

    sanitized_filename: str
    file_format: DocumentFormat
    mime_type: str
    file_bytes: bytes
    file_size_bytes: int
    content_sha256: str


@dataclass(frozen=True, slots=True)
class ExtractedDocumentResult:
    """Structured result from passive PDF or DOCX text extraction."""

    extraction_status: DocumentExtractionStatus
    page_count: int | None
    extracted_text: str | None
    extracted_char_count: int
    page_segments: list[DocumentPageSegmentRecord]
    error_code: str | None = None
    error_message: str | None = None


def sanitize_upload_filename(raw_filename: str | None) -> str:
    """Strip path traversal components and unsafe control characters from display filenames."""
    if not isinstance(raw_filename, str):
        raise DocumentValidationError(message="Uploaded document must include a filename.")

    leaf = raw_filename.replace("\\", "/").split("/")[-1]
    cleaned = _CONTROL_CHAR_RE.sub("", leaf).strip().lstrip(".")
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        raise DocumentValidationError(message="Uploaded document filename is invalid.")
    if len(cleaned) > 255:
        stem, dot, ext = cleaned.rpartition(".")
        if dot and len(ext) <= 10:
            cleaned = stem[: max(1, 255 - len(ext) - 1)] + "." + ext
        else:
            cleaned = cleaned[:255]
    return cleaned


def _normalize_mime_type(raw_mime: str | None) -> str:
    if not isinstance(raw_mime, str):
        return ""
    return raw_mime.split(";", 1)[0].strip().lower()


def _detect_format_from_filename(filename: str) -> DocumentFormat:
    lowered = filename.lower()
    if lowered.endswith(".pdf"):
        return "PDF"
    if lowered.endswith(".docx"):
        return "DOCX"
    raise DocumentValidationError(
        message="Unsupported file type. Only .pdf and .docx documents are supported.",
    )


def _validate_docx_zip_package(raw_bytes: bytes, *, max_bytes: int) -> None:
    """Validate ZIP magic, container completeness, macro absence, and zip-bomb bounds."""
    if not (raw_bytes.startswith(b"PK\x03\x04") or raw_bytes.startswith(b"PK\x05\x06")):
        raise DocumentValidationError(
            message="File signature does not match a valid DOCX archive.",
        )

    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r") as archive:
            infos = archive.infolist()
            if len(infos) == 0 or len(infos) > _DOCX_MAX_ARCHIVE_ENTRIES:
                raise DocumentValidationError(
                    message="Uploaded DOCX archive structure is invalid or exceeds safe entry limits.",
                )

            max_uncompressed_total = max(50_000_000, max_bytes * 10)
            total_uncompressed = 0
            names: set[str] = set()
            for info in infos:
                name_lower = info.filename.lower()
                names.add(name_lower)
                if ".." in info.filename or info.filename.startswith(("/", "\\")):
                    raise DocumentValidationError(
                        message="Uploaded DOCX archive contains unsafe path entries.",
                    )
                if (
                    name_lower.endswith(_DISALLOWED_DOCX_EXTENSIONS)
                    or "/vba" in name_lower
                    or "vbaproject" in name_lower
                    or "oleobject" in name_lower
                ):
                    raise DocumentValidationError(
                        message="DOCX files containing embedded macros, scripts, or active objects are not permitted.",
                    )
                if info.flag_bits & 0x1:
                    raise DocumentValidationError(
                        message="Encrypted DOCX archives cannot be processed.",
                    )
                if info.file_size > _DOCX_MAX_SINGLE_ENTRY_BYTES:
                    raise DocumentValidationError(
                        message="Uploaded DOCX contains an oversized internal entry.",
                    )
                total_uncompressed += max(0, info.file_size)
                if total_uncompressed > max_uncompressed_total:
                    raise DocumentValidationError(
                        message="Uploaded DOCX uncompressed size exceeds safe limits.",
                    )

            if "[content_types].xml" not in names or "word/document.xml" not in names:
                raise DocumentValidationError(
                    message="Uploaded file is not a valid Word DOCX document.",
                )
    except DocumentValidationError:
        raise
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError) as exc:
        raise DocumentValidationError(
            message="Uploaded DOCX file is corrupted or malformed.",
        ) from exc


def _validate_pdf_package(raw_bytes: bytes, *, max_pages: int) -> None:
    """Validate PDF signature and confirm structural readability without executing scripts."""
    leading = raw_bytes[:32].lstrip(b"\xef\xbb\xbf \t\r\n")
    if not leading.startswith(b"%PDF-"):
        raise DocumentValidationError(
            message="File signature does not match a valid PDF document.",
        )
    try:
        reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
        if not reader.is_encrypted:
            page_count = len(reader.pages)
            if page_count < 1:
                raise DocumentValidationError(
                    message="Uploaded PDF contains no readable pages.",
                )
            if page_count > max_pages:
                raise DocumentValidationError(
                    message=f"Uploaded PDF has {page_count} pages, exceeding the limit of {max_pages}.",
                )
    except DocumentValidationError:
        raise
    except (PdfReadError, Exception) as exc:
        raise DocumentValidationError(
            message="Uploaded PDF file is corrupted or cannot be parsed.",
        ) from exc


async def read_upload_bounded(upload: AsyncReadableUpload, *, max_bytes: int) -> bytes:
    """Read uploaded bytes in chunks, rejecting empty and oversized payloads safely."""
    chunks: list[bytes] = []
    total_bytes = 0
    while True:
        chunk = await upload.read(_CHUNK_SIZE)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > max_bytes:
            raise PayloadTooLargeError(
                message=f"Uploaded document exceeds the maximum limit of {max_bytes} bytes.",
            )
        chunks.append(chunk)

    if total_bytes == 0:
        raise DocumentValidationError(message="Uploaded document is empty.")
    return b"".join(chunks)


async def validate_upload(
    upload: AsyncReadableUpload,
    *,
    max_bytes: int,
    max_pages: int,
) -> ValidatedUpload:
    """Validate filename, MIME type, size bounds, magic header, and container integrity."""
    sanitized_filename = sanitize_upload_filename(upload.filename)
    file_format = _detect_format_from_filename(sanitized_filename)
    client_mime = _normalize_mime_type(upload.content_type)

    if file_format == "PDF" and client_mime not in _PDF_ALLOWED_MIMES:
        raise DocumentValidationError(
            message="Uploaded MIME type does not match a PDF document.",
        )
    if file_format == "DOCX" and client_mime not in _DOCX_ALLOWED_MIMES:
        raise DocumentValidationError(
            message="Uploaded MIME type does not match a DOCX document.",
        )

    raw_bytes = await read_upload_bounded(upload, max_bytes=max_bytes)

    def _validate_structure() -> None:
        if file_format == "PDF":
            _validate_pdf_package(raw_bytes, max_pages=max_pages)
        else:
            _validate_docx_zip_package(raw_bytes, max_bytes=max_bytes)

    await asyncio.to_thread(_validate_structure)

    canonical_mime = (
        "application/pdf"
        if file_format == "PDF"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    return ValidatedUpload(
        sanitized_filename=sanitized_filename,
        file_format=file_format,
        mime_type=canonical_mime,
        file_bytes=raw_bytes,
        file_size_bytes=len(raw_bytes),
        content_sha256=sha256_hex,
    )


def _clean_extracted_text(text: str) -> str:
    cleaned = _CONTROL_CHAR_RE.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.split("\n")]
    collapsed: list[str] = []
    previous_blank = False
    for line in lines:
        if not line:
            if not previous_blank and collapsed:
                collapsed.append("")
            previous_blank = True
        else:
            collapsed.append(line)
            previous_blank = False
    return "\n".join(collapsed).strip()


def _truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    suffix = "\n[... truncated to safe processing limit ...]"
    budget = max(0, max_chars - len(suffix))
    return text[:budget].rstrip() + suffix


def _extract_pdf_sync(
    raw_bytes: bytes,
    *,
    max_chars: int,
    max_pages: int,
) -> ExtractedDocumentResult:
    """Synchronously extract text page-by-page from a PDF byte buffer."""
    try:
        reader = PdfReader(io.BytesIO(raw_bytes), strict=False)
    except Exception:
        return ExtractedDocumentResult(
            extraction_status="FAILED",
            page_count=None,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="CORRUPT_PDF",
            error_message="The PDF file could not be parsed cleanly.",
        )

    if reader.is_encrypted:
        return ExtractedDocumentResult(
            extraction_status="FAILED",
            page_count=None,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="PDF_ENCRYPTED",
            error_message="Encrypted or password-protected PDFs cannot be extracted.",
        )

    page_count = len(reader.pages)
    if page_count < 1:
        return ExtractedDocumentResult(
            extraction_status="FAILED",
            page_count=None,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="EMPTY_PDF",
            error_message="The uploaded PDF contains no pages.",
        )

    if page_count > max_pages:
        return ExtractedDocumentResult(
            extraction_status="FAILED",
            page_count=page_count,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="PAGE_LIMIT_EXCEEDED",
            error_message=f"PDF page count ({page_count}) exceeds limit ({max_pages}).",
        )

    segments: list[DocumentPageSegmentRecord] = []
    combined_parts: list[str] = []
    total_chars = 0

    for page_idx, page in enumerate(reader.pages, start=1):
        try:
            raw_page_text = page.extract_text() or ""
        except Exception:
            raw_page_text = ""

        cleaned_page = _clean_extracted_text(raw_page_text)
        if not cleaned_page:
            continue

        remaining = max_chars - total_chars
        if remaining <= 0:
            break
        bounded_page_text = cleaned_page[:remaining].rstrip()
        if not bounded_page_text:
            break

        segments.append(
            DocumentPageSegmentRecord(
                page=page_idx,
                label=f"Page {page_idx}",
                text=bounded_page_text,
                char_count=len(bounded_page_text),
            )
        )
        combined_parts.append(f"[Page {page_idx}]\n{bounded_page_text}")
        total_chars += len(bounded_page_text)

    combined_text = _truncate_text("\n\n".join(combined_parts), max_chars) if combined_parts else ""
    alnum_count = sum(1 for ch in combined_text if ch.isalnum())

    if alnum_count < 5:
        return ExtractedDocumentResult(
            extraction_status="OCR_REQUIRED",
            page_count=page_count,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="OCR_REQUIRED",
            error_message=(
                "No selectable text was found in this PDF. It appears to be a scanned "
                "document requiring OCR before AI extraction."
            ),
        )

    return ExtractedDocumentResult(
        extraction_status="COMPLETED",
        page_count=page_count,
        extracted_text=combined_text,
        extracted_char_count=len(combined_text),
        page_segments=segments,
    )


def _iter_docx_blocks(doc: DocxDocument):
    """Yield Paragraph and Table objects in exact document body order."""
    body = doc.element.body
    for child in body.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, doc)
        elif isinstance(child, CT_Tbl):
            yield Table(child, doc)


def _extract_docx_sync(raw_bytes: bytes, *, max_chars: int) -> ExtractedDocumentResult:
    """Synchronously extract headings, paragraphs, and tables from a DOCX buffer."""
    try:
        doc = docx.Document(io.BytesIO(raw_bytes))
    except Exception:
        return ExtractedDocumentResult(
            extraction_status="FAILED",
            page_count=None,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="CORRUPT_DOCX",
            error_message="The DOCX document could not be parsed cleanly.",
        )

    sections: list[tuple[str, list[str]]] = []
    current_heading = "Document Overview"
    current_lines: list[str] = []

    for block in _iter_docx_blocks(doc):
        if isinstance(block, Paragraph):
            text = _clean_extracted_text(block.text or "")
            if not text:
                continue
            style_name = (block.style.name if block.style is not None else "") or ""
            lower_style = style_name.lower()
            if lower_style.startswith("heading") or lower_style == "title":
                if current_lines:
                    sections.append((current_heading, current_lines))
                    current_lines = []
                level = 1
                digits = "".join(ch for ch in style_name if ch.isdigit())
                if digits:
                    level = max(1, min(6, int(digits[0])))
                current_heading = text[:120]
                current_lines.append(f"{'#' * level} {text}")
            else:
                current_lines.append(text)
        elif isinstance(block, Table):
            for row in block.rows:
                cells = [_clean_extracted_text(cell.text or "").replace("\n", " ") for cell in row.cells]
                if any(cells):
                    current_lines.append("| " + " | ".join(cells) + " |")

    if current_lines:
        sections.append((current_heading, current_lines))

    segments: list[DocumentPageSegmentRecord] = []
    combined_parts: list[str] = []
    total_chars = 0

    for label, lines in sections:
        section_text = _clean_extracted_text("\n".join(lines))
        if not section_text:
            continue
        remaining = max_chars - total_chars
        if remaining <= 0:
            break
        bounded_section = section_text[:remaining].rstrip()
        if not bounded_section:
            break
        segments.append(
            DocumentPageSegmentRecord(
                page=1,
                label=label[:120],
                text=bounded_section,
                char_count=len(bounded_section),
            )
        )
        combined_parts.append(bounded_section)
        total_chars += len(bounded_section)

    combined_text = _truncate_text("\n\n".join(combined_parts), max_chars) if combined_parts else ""
    if sum(1 for ch in combined_text if ch.isalnum()) < 5:
        return ExtractedDocumentResult(
            extraction_status="FAILED",
            page_count=None,
            extracted_text=None,
            extracted_char_count=0,
            page_segments=[],
            error_code="EMPTY_DOCUMENT_TEXT",
            error_message="The uploaded DOCX document contains no readable project text.",
        )

    return ExtractedDocumentResult(
        extraction_status="COMPLETED",
        page_count=None,
        extracted_text=combined_text,
        extracted_char_count=len(combined_text),
        page_segments=segments,
    )


async def extract_document_content(
    raw_bytes: bytes,
    *,
    file_format: DocumentFormat,
    max_chars: int,
    max_pages: int,
) -> ExtractedDocumentResult:
    """Run CPU-bound PDF/DOCX extraction on a worker thread so async handlers stay non-blocking."""
    if file_format == "PDF":
        return await asyncio.to_thread(
            _extract_pdf_sync,
            raw_bytes,
            max_chars=max_chars,
            max_pages=max_pages,
        )
    if file_format == "DOCX":
        return await asyncio.to_thread(
            _extract_docx_sync,
            raw_bytes,
            max_chars=max_chars,
        )
    return ExtractedDocumentResult(
        extraction_status="UNSUPPORTED",
        page_count=None,
        extracted_text=None,
        extracted_char_count=0,
        page_segments=[],
        error_code="UNSUPPORTED_FORMAT",
        error_message="Unsupported document format.",
    )
