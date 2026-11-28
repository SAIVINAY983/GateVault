import logging
from django.db import transaction
from django.utils import timezone

from ..models import (
    KnowledgeDocument, 
    KnowledgeDocumentVersion, 
    KnowledgeChunk, 
    ProcessingStatus,
    EmbeddingStatus
)
from .document_extractor import (
    DocumentExtractor, 
    ExtractionError, 
    OcrRequiredError, 
    ExtractionResult
)
from .text_cleaner import TextCleaner
from .text_chunker import TextChunker, GeneratedChunk
from .metadata_builder import MetadataBuilder

try:
    from api.security import record_audit_event
except ImportError:
    def record_audit_event(*args, **kwargs):
        pass

logger = logging.getLogger('rag_assistant.processor')


class DocumentProcessingService:
    """
    Central orchestration service for Phase 2 Document Processing Pipeline:
    Validation -> Extraction -> Cleaning -> Chunking -> Metadata -> Atomic DB Storage -> Status.
    """

    @classmethod
    def process_document(
        cls, 
        document: KnowledgeDocument, 
        target_chunk_tokens: int = TextChunker.DEFAULT_TARGET_CHUNK_TOKENS,
        overlap_tokens: int = TextChunker.DEFAULT_CHUNK_OVERLAP_TOKENS,
        actor=None
    ) -> dict:
        """
        Executes the end-to-end extraction and chunking pipeline on a KnowledgeDocument.
        Guarantees transactional consistency: clears old chunks before inserting new ones.
        """
        if not document.file:
            document.processing_status = ProcessingStatus.FAILED
            document.processing_error = "Document has no attached physical file in storage."
            document.save(update_fields=['processing_status', 'processing_error'])
            return {
                'success': False,
                'status': ProcessingStatus.FAILED,
                'error': document.processing_error
            }

        # 1. Update status to PROCESSING
        document.processing_status = ProcessingStatus.PROCESSING
        document.processing_error = ""
        document.save(update_fields=['processing_status', 'processing_error'])

        try:
            # 2. Text Extraction
            extraction: ExtractionResult = DocumentExtractor.extract_from_file_object(
                document.file, 
                document.file_type
            )

            # 3. Text Cleaning
            cleaned_pages = TextCleaner.clean_pages(extraction.pages)
            if not cleaned_pages:
                raise ExtractionError("Document text cleaning resulted in empty content.")

            cleaned_full_text = "\n\n".join([p.text for p in cleaned_pages])
            cleaned_char_count = len(cleaned_full_text)

            # 4. Intelligent Text Chunking
            generated_chunks: list[GeneratedChunk] = TextChunker.chunk_pages(
                cleaned_pages,
                target_tokens=target_chunk_tokens,
                overlap_tokens=overlap_tokens
            )

            if not generated_chunks:
                raise ExtractionError("Chunking algorithm generated 0 text segments from content.")

            # Resolve latest version
            latest_version = document.versions.order_by('-version_number').first()

            # 5. Atomic Database Storage (clears existing chunks to prevent duplicates)
            with transaction.atomic():
                # Purge old chunks for this document to ensure idempotency
                document.chunks.all().delete()

                # Purge any old ChromaDB vectors for this document
                try:
                    from .vector_store import VectorStoreService
                    VectorStoreService.delete_by_document_id(document.id)
                except Exception as e:
                    logger.warning(f"Could not purge vector store during re-processing: {str(e)}")

                chunk_records = []
                for chunk in generated_chunks:
                    meta = MetadataBuilder.build_chunk_metadata(document, chunk)
                    chunk_records.append(KnowledgeChunk(
                        document=document,
                        document_version=latest_version,
                        chunk_text=chunk.text,
                        chunk_index=chunk.chunk_index,
                        page_number=chunk.page_number,
                        token_count=chunk.token_count,
                        char_count=chunk.char_count,
                        metadata=meta,
                        embedding_status=EmbeddingStatus.PENDING
                    ))

                # Bulk insert chunks
                KnowledgeChunk.objects.bulk_create(chunk_records, batch_size=200)

                # 6. Update Document Status & Metrics
                document.processing_status = ProcessingStatus.COMPLETED
                document.processing_error = ""
                document.total_chunks = len(chunk_records)
                document.extracted_chars = cleaned_char_count
                document.page_count = extraction.total_pages
                document.cleaned_text_preview = cleaned_full_text[:2000]
                document.processed_at = timezone.now()
                document.embedding_status = EmbeddingStatus.PENDING
                document.embedded_chunks = 0
                document.embedding_error = ""
                document.save()

                if latest_version:
                    latest_version.processing_status = ProcessingStatus.COMPLETED
                    latest_version.save(update_fields=['processing_status'])

            # 7. Audit Log
            try:
                record_audit_event(
                    event_type='RAG_DOC_PROCESSED',
                    action_description=f"Extracted and chunked document '{document.title}' ({len(chunk_records)} chunks, {cleaned_char_count} chars)",
                    actor=actor,
                    actor_username=getattr(actor, 'username', 'SYSTEM'),
                    actor_role=getattr(actor, 'role', 'SYSTEM'),
                    target_entity_type='KnowledgeDocument',
                    target_entity_id=str(document.id),
                    status='SUCCESS',
                    severity='LOW',
                    metadata={
                        'total_chunks': len(chunk_records),
                        'page_count': extraction.total_pages,
                        'char_count': cleaned_char_count
                    }
                )
            except Exception:
                pass

            return {
                'success': True,
                'status': ProcessingStatus.COMPLETED,
                'total_chunks': len(chunk_records),
                'extracted_chars': cleaned_char_count,
                'page_count': extraction.total_pages,
                'preview': document.cleaned_text_preview
            }

        except OcrRequiredError as e:
            # Handle scanned image-only PDF
            document.processing_status = ProcessingStatus.OCR_REQUIRED
            document.processing_error = str(e)
            document.save(update_fields=['processing_status', 'processing_error'])

            return {
                'success': False,
                'status': ProcessingStatus.OCR_REQUIRED,
                'error': document.processing_error
            }

        except ExtractionError as e:
            document.processing_status = ProcessingStatus.FAILED
            document.processing_error = str(e)
            document.save(update_fields=['processing_status', 'processing_error'])

            return {
                'success': False,
                'status': ProcessingStatus.FAILED,
                'error': document.processing_error
            }

        except Exception as e:
            logger.exception("Unexpected error processing document id=%s", document.id)
            document.processing_status = ProcessingStatus.FAILED
            document.processing_error = "An error occurred during text extraction and chunk processing."
            document.save(update_fields=['processing_status', 'processing_error'])

            return {
                'success': False,
                'status': ProcessingStatus.FAILED,
                'error': document.processing_error
            }
