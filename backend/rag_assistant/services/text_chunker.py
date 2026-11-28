import re
from dataclasses import dataclass
from typing import List, Optional
from .document_extractor import ExtractedPage


@dataclass
class GeneratedChunk:
    """Represents a discrete semantic chunk ready for database persistence."""
    chunk_index: int
    text: str
    page_number: Optional[int]
    page_range: str
    token_count: int
    char_count: int


def estimate_token_count(text: str) -> int:
    """
    Consistent, deterministic token estimation strategy:
    Uses whitespace/punctuation word tokenization with a standard 1.33 subword expansion ratio
    (averaging ~4 characters per token). Documented consistently across Phase 2.
    """
    if not text:
        return 0
    words = re.findall(r'\S+', text)
    if not words:
        return max(1, len(text) // 4)
    # Estimate: words * 1.33 or character count // 4, whichever is more representative
    word_estimate = int(len(words) * 1.33)
    char_estimate = max(1, len(text) // 4)
    return max(1, (word_estimate + char_estimate) // 2)


class TextChunker:
    """
    Intelligent recursive semantic text chunker.
    Splits text along natural structural boundaries:
    1. Paragraph boundaries (\n\n)
    2. Sentence boundaries (. / ! / ?)
    3. Word boundaries

    Preserves page references, enforces chunk overlap, and avoids sentence fragmentation.
    """

    DEFAULT_TARGET_CHUNK_TOKENS = 800
    DEFAULT_CHUNK_OVERLAP_TOKENS = 120

    # Sentence boundary regex: looks for period, exclamation, or question mark followed by whitespace
    SENTENCE_END_RE = re.compile(r'(?<=[.!?])\s+')

    @classmethod
    def chunk_pages(
        cls, 
        pages: List[ExtractedPage], 
        target_tokens: int = DEFAULT_TARGET_CHUNK_TOKENS, 
        overlap_tokens: int = DEFAULT_CHUNK_OVERLAP_TOKENS
    ) -> List[GeneratedChunk]:
        """
        Chunks a list of page objects, maintaining PDF page reference mapping.
        """
        if not pages:
            return []

        # If multiple pages exist, break down text into page-annotated sentences/paragraphs
        units: List[dict] = []
        for page in pages:
            p_text = page.text.strip()
            if not p_text:
                continue

            # Split page into paragraphs
            paragraphs = p_text.split('\n\n')
            for para in paragraphs:
                para = para.strip()
                if not para:
                    continue

                # If paragraph fits within target tokens, keep intact as atomic unit
                para_tokens = estimate_token_count(para)
                if para_tokens <= target_tokens:
                    units.append({
                        'text': para,
                        'page': page.page_number,
                        'tokens': para_tokens
                    })
                else:
                    # Paragraph is large: split on sentence boundaries
                    sentences = cls.SENTENCE_END_RE.split(para)
                    for sent in sentences:
                        sent = sent.strip()
                        if sent:
                            units.append({
                                'text': sent,
                                'page': page.page_number,
                                'tokens': estimate_token_count(sent)
                            })

        if not units:
            return []

        # Assemble units into chunks with overlap
        chunks: List[GeneratedChunk] = []
        current_units: List[dict] = []
        current_token_count = 0
        chunk_idx = 0
        seen_chunks = set()

        def build_chunk(u_list: List[dict], idx: int) -> Optional[GeneratedChunk]:
            if not u_list:
                return None
            combined_text = "\n\n".join([u['text'] for u in u_list]).strip()
            if not combined_text:
                return None

            # Deduplication guard
            text_hash = hash(combined_text)
            if text_hash in seen_chunks:
                return None
            seen_chunks.add(text_hash)

            pages_covered = sorted(list({u['page'] for u in u_list if u['page'] is not None}))
            if not pages_covered:
                p_num = None
                p_range = "N/A"
            elif len(pages_covered) == 1:
                p_num = pages_covered[0]
                p_range = str(p_num)
            else:
                p_num = pages_covered[0]
                p_range = f"{pages_covered[0]}-{pages_covered[-1]}"

            tokens = estimate_token_count(combined_text)
            return GeneratedChunk(
                chunk_index=idx,
                text=combined_text,
                page_number=p_num,
                page_range=p_range,
                token_count=tokens,
                char_count=len(combined_text)
            )

        unit_idx = 0
        while unit_idx < len(units):
            unit = units[unit_idx]

            # If adding this unit exceeds target chunk tokens and we already have content:
            if current_units and (current_token_count + unit['tokens'] > target_tokens):
                c = build_chunk(current_units, chunk_idx)
                if c:
                    chunks.append(c)
                    chunk_idx += 1

                # Calculate overlap units for sliding window
                overlap_units = []
                overlap_accum = 0
                for prev_u in reversed(current_units):
                    if overlap_accum + prev_u['tokens'] <= overlap_tokens:
                        overlap_units.insert(0, prev_u)
                        overlap_accum += prev_u['tokens']
                    else:
                        break

                current_units = overlap_units
                current_token_count = sum(u['tokens'] for u in current_units)

            current_units.append(unit)
            current_token_count += unit['tokens']
            unit_idx += 1

        # Flush any remaining units
        if current_units:
            c = build_chunk(current_units, chunk_idx)
            if c:
                chunks.append(c)

        return chunks
