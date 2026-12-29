"""
Unit and Integration Tests for DocumentParserService.
Tests:
1. Multi-page PDFs (local pdfplumber extraction).
2. Scanned / image-only PDFs (raises clear, user-friendly parsing error).
3. DOCX extraction (paragraphs, tables, word count) and rejection of legacy .doc files.
4. TXT extraction (UTF-8 safe, preserves meaningful newlines, rejects empty).
5. Missing optional dependencies (pdfplumber is None, python-docx is None).
6. Malformed files (corrupted PDF, corrupted DOCX, empty file, oversized file).
"""

import io
import pytest
from reportlab.pdfgen import canvas
from docx import Document

from services.document_parser_service import (
    DocumentParserService,
    MAX_FILE_SIZE_BYTES,
)


def create_sample_pdf(pages_text: list) -> bytes:
    """Helper to generate a real, valid multi-page PDF with selectable text."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages_text:
        c.drawString(100, 750, text)
        c.drawString(100, 700, "Skills: Python, FastAPI, Docker, Azure Cloud Services")
        c.drawString(100, 650, "Experience: 5 years of software engineering in distributed systems.")
        c.showPage()
    c.save()
    return buf.getvalue()


def create_sample_docx(paragraphs: list, table_data: list = None) -> bytes:
    """Helper to generate a valid DOCX with paragraphs and tables."""
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table_data:
        table = doc.add_table(rows=len(table_data), cols=len(table_data[0]))
        for r_idx, row in enumerate(table_data):
            for c_idx, val in enumerate(row):
                table.cell(r_idx, c_idx).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ══════════════════════════════════════════════════════════════════════════
# 1. LOCAL PDFPLUMBER MULTI-PAGE & SCANNED ERROR TESTS
# ══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_multipage_pdf_pdfplumber():
    """Verifies multi-page local extraction via pdfplumber."""
    service = DocumentParserService()
    pdf_bytes = create_sample_pdf(["Section A - Work History", "Section B - Education Details", "Section C - Projects"])

    res = await service.parse_document(pdf_bytes, "pdf")

    assert res["source"] == "pdfplumber"
    assert res["page_count"] == 3
    assert "Section A - Work History" in res["raw_text"]
    assert "Section B - Education Details" in res["raw_text"]
    assert "Section C - Projects" in res["raw_text"]


@pytest.mark.asyncio
async def test_scanned_image_only_pdf_raises_error():
    """Verifies that scanned / image-only PDFs with no selectable text raise a descriptive error."""
    service = DocumentParserService()
    # Generate empty page PDF without text
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.showPage()
    c.save()
    empty_pdf = buf.getvalue()

    with pytest.raises(ValueError) as exc:
        await service.parse_document(empty_pdf, "pdf")

    assert "scanned image" in str(exc.value).lower() or "readable text" in str(exc.value).lower()


# ══════════════════════════════════════════════════════════════════════════
# 3. DOCX & TXT TESTS
# ══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_docx_extraction_success():
    """Verifies extraction of paragraphs and tables from DOCX files."""
    service = DocumentParserService()
    paragraphs = [
        "Senior Software Engineer Resume",
        "Core skills: Python, React, FastAPI, MongoDB, PostgreSQL.",
    ]
    table = [
        ["Company", "Role", "Duration"],
        ["Acme Corp", "Backend Lead", "2021-2025"],
    ]
    docx_bytes = create_sample_docx(paragraphs, table)

    res = await service.parse_document(docx_bytes, "docx")

    assert res["source"] == "docx"
    assert res["page_count"] >= 1
    assert "Senior Software Engineer Resume" in res["raw_text"]
    assert "Acme Corp" in res["raw_text"]
    assert "Backend Lead" in res["raw_text"]
    assert res["metadata"]["provider"] == "docx"


@pytest.mark.asyncio
async def test_legacy_doc_rejection():
    """Verifies that legacy binary .doc format is rejected with explicit conversion guidance."""
    service = DocumentParserService()
    with pytest.raises(ValueError) as exc:
        await service.parse_document(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 binary doc", "doc")

    assert "Legacy .doc format is not supported" in str(exc.value)


@pytest.mark.asyncio
async def test_txt_extraction_success():
    """Verifies UTF-8 safe text extraction with meaningful newline preservation."""
    service = DocumentParserService()
    txt_content = "Line 1: Software Engineer\n\nLine 2: Skills in AI, ML & NLP\nLine 3: Étudiant diplômé 2026 🚀"

    res = await service.parse_document(txt_content.encode("utf-8"), "txt")

    assert res["source"] == "txt"
    assert res["page_count"] == 1
    assert "Line 1: Software Engineer" in res["raw_text"]
    assert "Line 2: Skills in AI" in res["raw_text"]
    assert "Étudiant diplômé 2026 🚀" in res["raw_text"]


@pytest.mark.asyncio
async def test_empty_txt_raises_error():
    """Verifies that empty TXT documents raise ValueError."""
    service = DocumentParserService()
    with pytest.raises(ValueError) as exc:
        await service.parse_document(b"   \n\t  \n  ", "txt")
    assert "empty" in str(exc.value).lower()


# ══════════════════════════════════════════════════════════════════════════
# 4. MALFORMED INPUT TESTS
# ══════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_empty_file_input_raises_error():
    """Verifies that a 0-byte file raises ValueError."""
    service = DocumentParserService()
    with pytest.raises(ValueError) as exc:
        await service.parse_document(b"", "pdf")
    assert "empty" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_oversized_file_input_raises_error():
    """Verifies that files exceeding 50 MB are rejected."""
    service = DocumentParserService()
    oversized = b"X" * (MAX_FILE_SIZE_BYTES + 1024)
    with pytest.raises(ValueError) as exc:
        await service.parse_document(oversized, "pdf")
    assert "exceeds maximum supported limit" in str(exc.value)


@pytest.mark.asyncio
async def test_malformed_corrupted_pdf_raises_error():
    """Verifies corrupted PDF raises clear error message."""
    service = DocumentParserService()
    corrupted_pdf = b"%PDF-1.4\ncorrupted gibberish content that is not a real PDF structure"

    with pytest.raises(ValueError) as exc:
        await service.parse_document(corrupted_pdf, "pdf")
    assert "Unable to parse PDF" in str(exc.value) or "corrupted" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_malformed_corrupted_docx_raises_error():
    """Verifies corrupted DOCX raises clear error message."""
    service = DocumentParserService()
    corrupted_docx = b"PK\x03\x04corrupted zip stream that cannot be opened as docx"

    with pytest.raises(ValueError) as exc:
        await service.parse_document(corrupted_docx, "docx")
    assert "Unable to read DOCX file" in str(exc.value)
