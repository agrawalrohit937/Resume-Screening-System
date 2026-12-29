"""
Document Parser Service — Server-Side Document Extraction.
PDF: pdfplumber. DOCX: python-docx. TXT: utf-8.
"""

from __future__ import annotations

import io
import math
import re
import time
from pathlib import Path
from typing import Any, Dict, Union

import structlog
import pdfplumber
from docx import Document

logger = structlog.get_logger(__name__)

MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB
MAX_DOCUMENT_PAGES = 25


class DocumentParserService:
    """Server-side document extraction service supporting PDF, DOCX, and TXT."""

    async def parse_document(
        self,
        file_input: Union[str, Path, bytes],
        file_type: str = "pdf",
    ) -> Dict[str, Any]:
        """Extract text from PDF, DOCX, or TXT document."""
        t0 = time.perf_counter()
        clean_ext = file_type.lower().lstrip(".")
        if clean_ext == "doc":
            raise ValueError(
                "Legacy .doc format is not supported directly. Please convert the file to .docx or .pdf."
            )
        if clean_ext not in ("pdf", "docx", "txt"):
            raise ValueError(
                f"Unsupported document file type: '{file_type}'. Supported formats: PDF, DOCX, TXT."
            )

        raw_bytes = self._get_bytes(file_input)
        if clean_ext == "pdf":
            return self._extract_pdfplumber(raw_bytes, t0)
        if clean_ext == "docx":
            return self._parse_docx(raw_bytes, t0)
        return self._parse_txt(raw_bytes, t0)

    def _build_result(self, text: str, page_count: int, source: str, start_time: float) -> Dict[str, Any]:
        elapsed_ms = int((time.perf_counter() - start_time) * 1000)
        logger.info("Document extraction successful", provider=source, page_count=page_count, elapsed_ms=elapsed_ms)
        return {
            "raw_text": text,
            "page_count": page_count,
            "source": source,
            "metadata": {
                "provider": source,
                "word_count": len(text.split()),
                "processing_time_ms": elapsed_ms,
            },
        }

    # ── PDF Parsing ───────────────────────────────────────────────────────────

    def _extract_pdfplumber(
        self,
        pdf_bytes: bytes,
        start_time: float,
    ) -> Dict[str, Any]:
        """Extracts text locally using pdfplumber with layout-aware tolerance fallback."""
        text_parts = []
        page_count = 0

        try:
            with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
                page_count = len(pdf.pages)
                if page_count > MAX_DOCUMENT_PAGES:
                    raise ValueError(f"PDF exceeds maximum page limit of {MAX_DOCUMENT_PAGES} pages (got {page_count}).")

                for page in pdf.pages:
                    page_text = None
                    try:
                        page_text = page.extract_text(layout=True)
                    except Exception:
                        pass
                    if not page_text or len(page_text.strip()) < 30:
                        try:
                            page_text = page.extract_text(x_tolerance=2, y_tolerance=2)
                        except Exception:
                            pass
                    if page_text and page_text.strip():
                        text_parts.append(page_text.strip())

                    # Also extract tabular contents
                    try:
                        for table in page.extract_tables() or []:
                            for row in table or []:
                                cells = [str(c).strip() for c in (row or []) if c and str(c).strip()]
                                if cells:
                                    text_parts.append(" | ".join(cells))
                    except Exception:
                        pass
        except ValueError:
            raise
        except Exception as err:
            logger.error("Local pdfplumber extraction encountered an error", error=str(err))
            raise ValueError("Unable to parse PDF document. The file may be corrupted, malformed, or password-protected.")

        cleaned = self._clean_text("\n\n".join(text_parts))
        if len(cleaned) < 30:
            raise ValueError("Could not extract readable text from PDF. The document may be empty, corrupted, or a scanned image without selectable text.")

        return self._build_result(cleaned, page_count, "pdfplumber", start_time)

    # ── DOCX & TXT Parsing ────────────────────────────────────────────────────

    def _parse_docx(self, docx_bytes: bytes, start_time: float) -> Dict[str, Any]:
        """Extracts text from DOCX files using python-docx."""
        try:
            doc = Document(io.BytesIO(docx_bytes))
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            for table in doc.tables:
                for row in table.rows:
                    row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                    if row_text:
                        paragraphs.append(row_text)

            cleaned = self._clean_text("\n\n".join(paragraphs))
            if len(cleaned) < 15:
                raise ValueError("DOCX document appears to be empty.")

            return self._build_result(cleaned, math.ceil(len(cleaned) / 2800), "docx", start_time)
        except ValueError:
            raise
        except Exception as e:
            logger.error("Failed to parse DOCX file", error=str(e))
            raise ValueError("Unable to read DOCX file. Please ensure it is a valid, uncorrupted Microsoft Word (.docx) document.")

    def _parse_txt(self, txt_bytes: bytes, start_time: float) -> Dict[str, Any]:
        """Safely reads UTF-8 plain text preserving meaningful newlines."""
        cleaned = self._clean_text(txt_bytes.decode("utf-8", errors="replace"))
        if not cleaned:
            raise ValueError("Text document is empty.")
        return self._build_result(cleaned, 1, "txt", start_time)

    # ── Utility & Sanitization ────────────────────────────────────────────────

    @staticmethod
    def _get_bytes(file_input: Union[str, Path, bytes]) -> bytes:
        """Loads and validates file input bytes, enforcing upload size constraints."""
        data = Path(file_input).read_bytes() if isinstance(file_input, (str, Path)) else file_input
        if not data:
            raise ValueError("Document file is empty (0 bytes).")
        if len(data) > MAX_FILE_SIZE_BYTES:
            raise ValueError(f"File size exceeds maximum supported limit of 50 MB (got {len(data) / (1024 * 1024):.1f} MB).")
        return data

    @staticmethod
    def _clean_text(text: str) -> str:
        """Removes null and control characters while preserving meaningful newlines and layout."""
        if not text:
            return ""
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", text).replace("\r\n", "\n")
        cleaned = re.sub(r"[ \t]{3,}", "  ", cleaned)
        cleaned = re.sub(r"\n{4,}", "\n\n\n", cleaned)
        return cleaned.strip()


document_parser = DocumentParserService()
