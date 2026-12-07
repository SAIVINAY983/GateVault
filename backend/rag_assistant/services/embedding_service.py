import os
import logging
import threading
from typing import List, Optional, Dict, Any
from django.conf import settings
from django.utils import timezone

from ..models import (
    KnowledgeDocument, 
    KnowledgeChunk, 
    ProcessingStatus, 
    EmbeddingStatus
)
from .onnx_engine import (
    ONNXEmbeddingEngine,
    ONNXAssetMissingError,
    ONNXAssetIntegrityError,
    ONNXEmbeddingError
)

try:
    from api.security import record_audit_event
except ImportError:
    def record_audit_event(*args, **kwargs):
        pass

logger = logging.getLogger('rag_assistant.embeddings')


class EmbeddingService:
    """
    Local embedding generation service for GateVault RAG knowledge chunks.
    Uses sentence-transformers/all-MiniLM-L6-v2 on CPU with thread-safe caching,
    producing 384-dimensional cosine-normalized vector embeddings.
    """

    MODEL_NAME = getattr(settings, 'RAG_EMBEDDING_MODEL_NAME', 'all-MiniLM-L6-v2')
    EXPECTED_DIMENSION = 384
    DEFAULT_BATCH_SIZE = getattr(settings, 'RAG_EMBEDDING_BATCH_SIZE', 16)

    _model: Optional[Any] = None
    _lock = threading.Lock()
    _inference_lock = threading.Lock()

    @classmethod
    def get_engine_type(cls) -> str:
        """Returns the configured embedding engine: 'onnx' (production) or 'local' (worker/dev)."""
        return getattr(settings, 'RAG_EMBEDDING_ENGINE', 'onnx').lower().strip()

    @classmethod
    def is_onnx_available(cls) -> bool:
        """Verifies whether ONNX Runtime, standalone tokenizers, and asset files are present."""
        try:
            import onnxruntime  # noqa: F401
            import tokenizers  # noqa: F401
            m_path = ONNXEmbeddingEngine.get_default_model_path()
            t_path = ONNXEmbeddingEngine.get_default_tokenizer_path()
            return os.path.exists(m_path) and os.path.exists(t_path)
        except ImportError:
            return False

    @classmethod
    def is_local_model_available(cls) -> bool:
        """
        Verifies whether sentence_transformers / PyTorch is available in the current Python environment.
        Returns False in production environments where heavy ML packages are omitted.
        """
        try:
            import sentence_transformers  # noqa: F401
            return True
        except ImportError:
            return False

    @classmethod
    def get_model(cls):
        """
        Thread-safe singleton accessor for the SentenceTransformer model.
        Initializes the model lazily on CPU only when requested in 'local' engine mode.
        Raises RuntimeError if SentenceTransformer is not installed in the environment.
        """
        if cls._model is None:
            with cls._lock:
                if cls._model is None:
                    try:
                        from sentence_transformers import SentenceTransformer
                    except ImportError as exc:
                        raise RuntimeError(
                            f"Heavy ML package 'sentence-transformers' is not installed in this environment. "
                            f"To generate embeddings locally, run 'python manage.py process_embeddings_worker' "
                            f"on a machine with local worker dependencies installed."
                        ) from exc
                    logger.info(f"Initializing SentenceTransformer '{cls.MODEL_NAME}' on CPU...")
                    cls._model = SentenceTransformer(cls.MODEL_NAME, device='cpu')
        return cls._model

    @classmethod
    def embed_text(cls, text: str) -> List[float]:
        """
        Generates a 384-dimensional normalized embedding for a single text string.
        Routes to ONNXEmbeddingEngine (production default) or SentenceTransformer (local mode).
        Validates input and ensures exact vector dimension matching.
        """
        if not text or not str(text).strip():
            raise ValueError("Cannot generate embedding for empty or whitespace-only text.")

        engine_type = cls.get_engine_type()

        if engine_type == 'onnx':
            try:
                return ONNXEmbeddingEngine.embed_text(text)
            except (ONNXAssetMissingError, ONNXAssetIntegrityError) as exc:
                logger.critical(f"RAG ONNX asset failure: {exc}")
                raise RuntimeError(f"RAG embedding service unavailable: {exc}") from exc
            except Exception as exc:
                logger.error(f"RAG ONNX embedding error: {exc}")
                raise
        elif engine_type == 'local':
            model = cls.get_model()
            with cls._inference_lock:
                embedding = model.encode(str(text).strip(), normalize_embeddings=True)

            if len(embedding) != cls.EXPECTED_DIMENSION:
                raise ValueError(
                    f"Generated embedding dimension {len(embedding)} does not match expected {cls.EXPECTED_DIMENSION}."
                )

            return embedding.tolist()
        else:
            raise ValueError(f"Unsupported RAG_EMBEDDING_ENGINE: {engine_type}")

    @classmethod
    def embed_batch(cls, texts: List[str]) -> List[List[float]]:
        """
        Generates normalized embeddings for a batch of strings in a single forward pass.
        Routes to ONNXEmbeddingEngine (production default) or SentenceTransformer (local mode).
        Rejects empty elements and returns list of float vectors.
        """
        if not texts:
            return []

        cleaned = []
        for i, t in enumerate(texts):
            clean_str = str(t or '').strip()
            if not clean_str:
                raise ValueError(f"Batch item at index {i} is empty or whitespace-only.")
            cleaned.append(clean_str)

        engine_type = cls.get_engine_type()

        if engine_type == 'onnx':
            try:
                return ONNXEmbeddingEngine.embed_batch(cleaned)
            except (ONNXAssetMissingError, ONNXAssetIntegrityError) as exc:
                logger.critical(f"RAG ONNX asset failure: {exc}")
                raise RuntimeError(f"RAG embedding service unavailable: {exc}") from exc
            except Exception as exc:
                logger.error(f"RAG ONNX batch embedding error: {exc}")
                raise
        elif engine_type == 'local':
            model = cls.get_model()
            with cls._inference_lock:
                embeddings = model.encode(
                    cleaned,
                    batch_size=cls.DEFAULT_BATCH_SIZE,
                    normalize_embeddings=True,
                    show_progress_bar=False
                )

            results = []
            for emb in embeddings:
                if len(emb) != cls.EXPECTED_DIMENSION:
                    raise ValueError(
                        f"Generated dimension {len(emb)} != expected {cls.EXPECTED_DIMENSION}."
                    )
                results.append(emb.tolist())

            return results
        else:
            raise ValueError(f"Unsupported RAG_EMBEDDING_ENGINE: {engine_type}")

    @classmethod
    def embed_document_chunks(
        cls, 
        document: KnowledgeDocument, 
        batch_size: Optional[int] = None,
        force_reembed: bool = False,
        actor=None
    ) -> Dict[str, Any]:
        """
        Generates vector embeddings for all chunks of a KnowledgeDocument and syncs to ChromaDB.
        Guarantees that:
        1. Document has completed Phase 2 text extraction/chunking.
        2. Chunks are processed in memory-conscious batches.
        3. Database records and ChromaDB collection remain synchronized.
        """
        from .vector_store import VectorStoreService

        # Pre-condition check (Critical Rule: Document must have completed Phase 2)
        if document.processing_status != ProcessingStatus.COMPLETED:
            raise ValueError(
                f"Document '{document.title}' (ID: {document.id}) has status '{document.processing_status}'. "
                "Only documents that have COMPLETED Phase 2 processing can be embedded."
            )

        chunk_qs = document.chunks.all().order_by('chunk_index')
        total_chunks = chunk_qs.count()

        if total_chunks == 0:
            raise ValueError(f"Document '{document.title}' has 0 chunks to embed.")

        if not force_reembed:
            pending_chunks = list(chunk_qs.filter(embedding_status__in=[EmbeddingStatus.PENDING, EmbeddingStatus.FAILED]))
            if not pending_chunks and document.embedding_status == EmbeddingStatus.COMPLETED:
                return {
                    'success': True,
                    'document_id': document.id,
                    'status': EmbeddingStatus.COMPLETED,
                    'embedded_chunks': document.embedded_chunks,
                    'message': 'All document chunks are already embedded in ChromaDB.'
                }
            target_chunks = pending_chunks if pending_chunks else list(chunk_qs)
        else:
            target_chunks = list(chunk_qs)

        # Mark document as processing
        document.embedding_status = EmbeddingStatus.PROCESSING
        document.embedding_error = ""
        document.save(update_fields=['embedding_status', 'embedding_error'])

        effective_batch_size = batch_size or cls.DEFAULT_BATCH_SIZE
        embedded_count = 0
        now = timezone.now()

        try:
            if force_reembed:
                # When force re-embedding, delete prior document vectors from the active vector store first
                VectorStoreService.delete_by_document_id(document.id)

            for start_idx in range(0, len(target_chunks), effective_batch_size):
                batch = target_chunks[start_idx:start_idx + effective_batch_size]
                texts = [c.chunk_text for c in batch]

                # Generate embeddings for current batch
                embeddings = cls.embed_batch(texts)

                # Prepare ChromaDB payloads
                ids = []
                docs = []
                metadatas = []

                for chunk, emb in zip(batch, embeddings):
                    vector_id = chunk.generate_vector_id()
                    ids.append(vector_id)
                    docs.append(chunk.chunk_text)

                    # Build flattened ChromaDB-compatible metadata
                    roles_list = document.allowed_roles or []
                    meta = {
                        'document_id': int(document.id),
                        'chunk_id': int(chunk.id),
                        'chunk_index': int(chunk.chunk_index),
                        'document_title': str(document.title)[:200],
                        'document_category': str(document.category),
                        'allowed_roles': ",".join(roles_list),
                        'role_admin': 1 if 'ADMIN' in roles_list else 0,
                        'role_guard': 1 if 'GUARD' in roles_list else 0,
                        'role_resident': 1 if 'RESIDENT' in roles_list else 0,
                        'original_filename': str(document.original_filename or "")[:200],
                        'page_number': int(chunk.page_number) if chunk.page_number else 1,
                        'processing_version': int(document.version_count or 1),
                        'char_count': int(chunk.char_count or len(chunk.chunk_text)),
                        'created_at': chunk.created_at.isoformat() if chunk.created_at else now.isoformat(),
                    }
                    metadatas.append(meta)

                # Upsert into ChromaDB vector store
                VectorStoreService.upsert_chunks(
                    ids=ids,
                    embeddings=embeddings,
                    documents=docs,
                    metadatas=metadatas
                )

                # Update database chunk status
                for chunk, vector_id in zip(batch, ids):
                    chunk.embedding_status = EmbeddingStatus.COMPLETED
                    chunk.embedding_model = cls.MODEL_NAME
                    chunk.embedding_dimension = cls.EXPECTED_DIMENSION
                    chunk.embedded_at = now
                    chunk.vector_id = vector_id
                    chunk.save(update_fields=[
                        'embedding_status', 'embedding_model', 
                        'embedding_dimension', 'embedded_at', 'vector_id'
                    ])
                    embedded_count += 1

            # Update document summary
            final_embedded_chunks = document.chunks.filter(embedding_status=EmbeddingStatus.COMPLETED).count()
            document.embedded_chunks = final_embedded_chunks
            document.embedding_status = EmbeddingStatus.COMPLETED if final_embedded_chunks == total_chunks else EmbeddingStatus.PARTIAL
            document.embedding_error = ""
            document.embedding_completed_at = timezone.now()
            document.save(update_fields=[
                'embedded_chunks', 'embedding_status', 
                'embedding_error', 'embedding_completed_at'
            ])

            logger.info(f"Successfully embedded {embedded_count} chunks for document '{document.title}'")

            try:
                actor_user = actor or getattr(document, 'uploaded_by', None)
                record_audit_event(
                    event_type="RAG_CHUNKS_EMBEDDED",
                    action_description=f"Generated {embedded_count} embeddings for document '{document.title}' in ChromaDB",
                    actor=actor_user,
                    actor_username=getattr(actor_user, 'username', 'SYSTEM'),
                    actor_role=getattr(actor_user, 'role', 'SYSTEM'),
                    target_entity_type="KnowledgeDocument",
                    target_entity_id=str(document.id),
                    status="SUCCESS",
                    severity="LOW",
                    metadata={
                        'document_id': document.id,
                        'embedded_chunks': embedded_count,
                        'model': cls.MODEL_NAME
                    }
                )
            except Exception as audit_err:
                logger.warning(f"Failed to record audit event for document {document.id}: {audit_err}")

            return {
                'success': True,
                'document_id': document.id,
                'status': document.embedding_status,
                'embedded_chunks': final_embedded_chunks,
                'total_chunks': total_chunks,
                'model': cls.MODEL_NAME,
                'dimension': cls.EXPECTED_DIMENSION,
            }

        except Exception as e:
            err_msg = str(e)
            logger.error(f"Failed embedding document {document.id}: {err_msg}", exc_info=True)
            document.embedding_status = EmbeddingStatus.FAILED
            document.embedding_error = f"Embedding failure: {err_msg[:400]}"
            document.save(update_fields=['embedding_status', 'embedding_error'])

            return {
                'success': False,
                'document_id': document.id,
                'status': EmbeddingStatus.FAILED,
                'error': document.embedding_error
            }

    @classmethod
    def embed_all_pending_documents(cls, batch_size: Optional[int] = None, actor=None) -> Dict[str, Any]:
        """
        Embeds chunks for all active documents that have completed Phase 2 processing
        and have pending or failed embeddings.
        """
        eligible_docs = KnowledgeDocument.objects.filter(
            processing_status=ProcessingStatus.COMPLETED,
            embedding_status__in=[EmbeddingStatus.PENDING, EmbeddingStatus.FAILED, EmbeddingStatus.PARTIAL]
        ).order_by('id')

        total_eligible = eligible_docs.count()
        processed_docs = 0
        succeeded_docs = 0
        failed_docs = 0

        for doc in eligible_docs:
            processed_docs += 1
            res = cls.embed_document_chunks(doc, batch_size=batch_size, actor=actor)
            if res.get('success'):
                succeeded_docs += 1
            else:
                failed_docs += 1

        return {
            'total_eligible': total_eligible,
            'processed_docs': processed_docs,
            'succeeded_docs': succeeded_docs,
            'failed_docs': failed_docs
        }
