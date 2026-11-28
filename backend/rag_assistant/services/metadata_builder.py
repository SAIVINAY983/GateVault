from django.utils import timezone
from .text_chunker import GeneratedChunk


class MetadataBuilder:
    """
    Constructs normalized, enriched metadata payloads for KnowledgeChunk records.
    Prepares metadata for Phase 3 vector database indexing and retrieval filtering.
    """

    @classmethod
    def build_chunk_metadata(cls, document, chunk: GeneratedChunk) -> dict:
        """
        Builds standardized metadata dictionary for an individual chunk.
        """
        return {
            'document_id': document.id,
            'document_title': document.title,
            'category': document.category,
            'category_display': document.get_category_display(),
            'allowed_roles': list(document.allowed_roles or []),
            'source_filename': document.original_filename,
            'file_type': document.file_type,
            'file_hash': document.file_hash,
            'page_number': chunk.page_number,
            'page_range': chunk.page_range,
            'chunk_index': chunk.chunk_index,
            'token_estimate': chunk.token_count,
            'char_count': chunk.char_count,
            'processing_version': document.version_count,
            'processed_at': timezone.now().isoformat()
        }
