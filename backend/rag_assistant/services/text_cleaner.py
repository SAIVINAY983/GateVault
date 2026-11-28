import re
from typing import List
from .document_extractor import ExtractedPage


class TextCleaner:
    """
    Dedicated text cleaning service for GateVault RAG documents.
    Normalizes whitespace and removes control characters while strictly preserving:
    - Paragraph and sentence boundaries
    - Critical punctuation (periods, colons, hyphens, quotes, parentheses)
    - Numbers, dates, times, currency, and alphanumeric policy identifiers
    - Tabular line structures
    """

    # Unwanted ASCII control characters (< 32, excluding \t, \n, \r)
    CONTROL_CHAR_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]')

    # Unicode non-breaking and zero-width spaces
    UNICODE_SPACES_RE = re.compile(r'[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]')
    ZERO_WIDTH_RE = re.compile(r'[\u200b-\u200d\ufeff]')

    # Consecutive horizontal whitespace (spaces, tabs)
    HORIZONTAL_WS_RE = re.compile(r'[ \t]+')

    # Excessive blank lines (3 or more newlines reduced to 2)
    EXCESS_NEWLINES_RE = re.compile(r'\n{3,}')

    @classmethod
    def clean_text(cls, text: str) -> str:
        """
        Cleans and normalizes a raw text string without over-cleaning.
        """
        if not text:
            return ""

        # 1. Normalize line endings to standard Unix newline
        t = text.replace('\r\n', '\n').replace('\r', '\n')

        # 2. Strip dangerous or non-printable control characters
        t = cls.CONTROL_CHAR_RE.sub('', t)

        # 3. Replace zero-width characters with empty string
        t = cls.ZERO_WIDTH_RE.sub('', t)

        # 4. Normalize unicode non-breaking spaces to standard space
        t = cls.UNICODE_SPACES_RE.sub(' ', t)

        # 5. Clean individual lines: collapse horizontal spaces and strip line edges
        cleaned_lines = []
        for line in t.split('\n'):
            cleaned_line = cls.HORIZONTAL_WS_RE.sub(' ', line).strip()
            cleaned_lines.append(cleaned_line)

        # Recombine lines
        normalized = '\n'.join(cleaned_lines)

        # 6. Normalize paragraph gaps (maximum 2 consecutive newlines)
        normalized = cls.EXCESS_NEWLINES_RE.sub('\n\n', normalized)

        return normalized.strip()

    @classmethod
    def clean_pages(cls, pages: List[ExtractedPage]) -> List[ExtractedPage]:
        """
        Applies cleaning across page objects while preserving individual page numbering.
        Filters out completely empty pages.
        """
        cleaned_pages: List[ExtractedPage] = []
        for p in pages:
            c_text = cls.clean_text(p.text)
            if c_text:
                cleaned_pages.append(ExtractedPage(
                    page_number=p.page_number,
                    text=c_text
                ))
        return cleaned_pages
