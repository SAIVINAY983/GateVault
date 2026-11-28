import io
from dataclasses import dataclass
from typing import List, Optional


class ExtractionError(Exception):
    """Base exception for document text extraction failures."""
    pass


class OcrRequiredError(ExtractionError):
    """Raised when an image-only / scanned PDF without extractable text is detected."""
    pass


@dataclass
class ExtractedPage:
    """Represents text extracted from a single logical page or document segment."""
    page_number: Optional[int]
    text: str


@dataclass
class ExtractionResult:
    """Container for document extraction pipeline output."""
    pages: List[ExtractedPage]
    raw_full_text: str
    total_pages: int
    char_count: int
    is_ocr_required: bool = False


class DocumentExtractor:
    """
    Multi-format document text extraction engine.
    Supports PDF (PyMuPDF / fitz), Microsoft Word (python-docx), and Plain Text.
    Preserves page and structural references while catching empty or corrupted files.
    """

    @classmethod
    def extract_from_file_object(cls, file_obj, file_type: str) -> ExtractionResult:
        """
        Dispatches extraction based on normalized file type (PDF, DOCX, TXT).
        Accepts Django FieldFile or bytes-like object.
        """
        fmt = (file_type or '').strip().upper()

        # Read file bytes into memory buffer safely
        try:
            if hasattr(file_obj, 'open'):
                file_obj.open('rb')
            if hasattr(file_obj, 'seek'):
                file_obj.seek(0)
            file_bytes = file_obj.read()
        except Exception as e:
            raise ExtractionError(f"Failed to read file from storage: {str(e)}")

        if not file_bytes or len(file_bytes) == 0:
            raise ExtractionError("The uploaded document is empty (0 bytes).")

        if fmt == 'PDF':
            return cls.extract_pdf(file_bytes)
        elif fmt == 'DOCX':
            return cls.extract_docx(file_bytes)
        elif fmt == 'TXT':
            return cls.extract_txt(file_bytes)
        else:
            raise ExtractionError(f"Unsupported extraction format '{file_type}'. Supported: PDF, DOCX, TXT.")

    @classmethod
    def extract_pdf(cls, file_bytes: bytes) -> ExtractionResult:
        """
        Extracts text from PDF documents page by page using PyMuPDF (fitz).
        Detects image-only/scanned documents requiring OCR.
        """
        try:
            import fitz
        except ImportError:
            raise ExtractionError("PyMuPDF (fitz) is not installed in the environment.")

        try:
            doc = fitz.open(stream=file_bytes, filetype="pdf")
        except Exception as e:
            raise ExtractionError(f"Invalid or corrupted PDF file: {str(e)}")

        total_pages = len(doc)
        if total_pages == 0:
            doc.close()
            raise ExtractionError("PDF document has 0 pages.")

        pages_extracted: List[ExtractedPage] = []
        total_text_chars = 0
        total_images_found = 0

        for page_idx in range(total_pages):
            try:
                page = doc[page_idx]
                page_text = page.get_text("text") or ""
                # Check for embedded raster images
                images = page.get_images(full=True)
                total_images_found += len(images)

                clean_page_text = page_text.strip()
                total_text_chars += len(clean_page_text)

                pages_extracted.append(ExtractedPage(
                    page_number=page_idx + 1,
                    text=clean_page_text
                ))
            except Exception as e:
                # Log page read error and continue
                pages_extracted.append(ExtractedPage(
                    page_number=page_idx + 1,
                    text=""
                ))

        doc.close()

        # Scanned PDF Detection Rule:
        # If total extracted characters across all pages is fewer than 15 characters,
        # but the document has pages (especially with images), it is a scanned document.
        if total_text_chars < 15:
            if total_images_found > 0 or total_pages > 0:
                raise OcrRequiredError(
                    "Scanned image-only PDF detected with no extractable text. OCR processing required."
                )
            raise ExtractionError("PDF document contains no readable text content.")

        full_text = "\n\n".join([p.text for p in pages_extracted if p.text])

        return ExtractionResult(
            pages=pages_extracted,
            raw_full_text=full_text,
            total_pages=total_pages,
            char_count=len(full_text),
            is_ocr_required=False
        )

    @classmethod
    def extract_docx(cls, file_bytes: bytes) -> ExtractionResult:
        """
        Extracts text from Microsoft Word (.docx) files using python-docx.
        Preserves paragraph flow and extracts structured tables.
        """
        try:
            import docx
        except ImportError:
            raise ExtractionError("python-docx is not installed in the environment.")

        try:
            stream = io.BytesIO(file_bytes)
            doc = docx.Document(stream)
        except Exception as e:
            raise ExtractionError(f"Invalid or corrupted DOCX document: {str(e)}")

        paragraphs = []
        for p in doc.paragraphs:
            text = p.text.strip()
            if text:
                paragraphs.append(text)

        # Extract table content with clean tabular structure
        table_sections = []
        for table in doc.tables:
            table_rows = []
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    table_rows.append(" | ".join(cells))
            if table_rows:
                table_sections.append("\n".join(table_rows))

        combined_sections = paragraphs + table_sections
        if not combined_sections:
            raise ExtractionError("DOCX document contains no readable text or table content.")

        full_text = "\n\n".join(combined_sections)

        # DOCX files do not have explicit fixed page structures in raw OpenXML;
        # treat as page 1 or section 1.
        pages = [ExtractedPage(page_number=1, text=full_text)]

        return ExtractionResult(
            pages=pages,
            raw_full_text=full_text,
            total_pages=1,
            char_count=len(full_text),
            is_ocr_required=False
        )

    @classmethod
    def extract_txt(cls, file_bytes: bytes) -> ExtractionResult:
        """
        Extracts text from plain text files with robust UTF-8 and Latin-1 fallback decoding.
        """
        text = None
        for encoding in ['utf-8', 'utf-8-sig', 'latin-1', 'cp1252']:
            try:
                text = file_bytes.decode(encoding)
                break
            except (UnicodeDecodeError, LookupError):
                continue

        if text is None:
            text = file_bytes.decode('utf-8', errors='replace')

        cleaned = text.strip()
        if not cleaned:
            raise ExtractionError("Plain text document contains no readable characters.")

        pages = [ExtractedPage(page_number=1, text=cleaned)]

        return ExtractionResult(
            pages=pages,
            raw_full_text=cleaned,
            total_pages=1,
            char_count=len(cleaned),
            is_ocr_required=False
        )
