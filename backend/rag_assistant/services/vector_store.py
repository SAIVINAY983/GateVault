import os
import sys
import logging
import threading
from typing import List, Optional, Dict, Any
from django.conf import settings
import chromadb
from chromadb.config import Settings as ChromaSettings

from .pinecone_adapter import (
    PineconeVectorStoreAdapter,
    PineconeError,
    PineconeConfigurationError,
    PineconeValidationError,
    PineconeRequestError,
    PineconeUnavailableError,
    VectorStoreUnavailableError,
    validate_synthetic_test_namespace,
)

logger = logging.getLogger('rag_assistant.vector_store')


class VectorStoreService:
    """
    Modular vector database service for GateVault RAG knowledge base.
    Supports:
      - 'chromadb' (default local/test backend, collection 'gatevault_knowledge', cosine space)
      - 'pinecone' (hosted Pinecone Serverless Vectors REST backend, 384-dim cosine)
    Never silently falls back from Pinecone to ChromaDB on failure.
    """

    COLLECTION_NAME = getattr(settings, 'CHROMADB_COLLECTION_NAME', 'gatevault_knowledge')

    _client: Optional[chromadb.ClientAPI] = None
    _collection = None
    _custom_client: Optional[chromadb.ClientAPI] = None
    _custom_persist_dir: Optional[str] = None
    _pinecone_adapter: Optional[PineconeVectorStoreAdapter] = None
    _custom_pinecone_adapter: Optional[PineconeVectorStoreAdapter] = None
    _lock = threading.RLock()
    _reconciliation_lock = threading.Lock()

    @classmethod
    def get_backend(cls) -> str:
        """Returns configured vector store backend ('chromadb' default, or 'pinecone')."""
        backend = getattr(settings, 'VECTOR_STORE_BACKEND', 'chromadb')
        normalized = (backend or 'chromadb').lower().strip()
        if normalized not in ('chromadb', 'pinecone'):
            raise ValueError(f"Unsupported VECTOR_STORE_BACKEND: '{normalized}'. Allowed: 'chromadb', 'pinecone'.")
        return normalized

    @classmethod
    def set_custom_pinecone_adapter(cls, adapter: Optional[PineconeVectorStoreAdapter]):
        """Injects a custom/mocked Pinecone adapter for testing."""
        with cls._lock:
            cls._custom_pinecone_adapter = adapter
            cls._pinecone_adapter = adapter

    @classmethod
    def get_pinecone_adapter(cls) -> PineconeVectorStoreAdapter:
        """Lazily initializes and returns the configured Pinecone REST adapter."""
        if cls._custom_pinecone_adapter is not None:
            return cls._custom_pinecone_adapter
        if cls._pinecone_adapter is None:
            with cls._lock:
                if cls._pinecone_adapter is None:
                    cls._pinecone_adapter = PineconeVectorStoreAdapter()
        return cls._pinecone_adapter

    @classmethod
    def get_persist_dir(cls) -> str:
        """Dynamically retrieves configured ChromaDB storage directory."""
        if cls._custom_persist_dir is not None:
            return cls._custom_persist_dir
        return (
            getattr(settings, 'CHROMADB_PERSIST_DIRECTORY', None)
            or getattr(settings, 'CHROMA_PERSISTENCE_PATH', None)
            or str(settings.BASE_DIR / 'chroma_db')
        )

    @classmethod
    def set_persist_dir(cls, path: Optional[str]):
        """Sets custom storage directory and invalidates cached client/collection."""
        with cls._lock:
            cls._custom_persist_dir = path
            cls._custom_client = None
            cls._client = None
            cls._collection = None

    @classmethod
    def set_custom_client(cls, client: Optional[chromadb.ClientAPI]):
        """Injects a custom client (e.g. EphemeralClient for in-memory fast testing)."""
        with cls._lock:
            cls._custom_client = client
            cls._client = client
            cls._collection = None

    @classmethod
    def get_client(cls) -> chromadb.ClientAPI:
        """
        Initializes and caches the ChromaDB client using configured storage directory.
        Defaults to an in-memory EphemeralClient during test runs to ensure high performance
        and eliminate Windows SQLite disk-lock contention.
        """
        if cls._custom_client is not None:
            return cls._custom_client

        if cls._client is None:
            with cls._lock:
                if cls._client is None:
                    is_test_mode = getattr(settings, 'IS_TESTING', False) or 'test' in sys.argv or os.environ.get('TESTING') == 'True'
                    if is_test_mode and cls._custom_persist_dir is None:
                        logger.info("Connecting to in-memory Ephemeral ChromaDB client for testing...")
                        cls._client = chromadb.EphemeralClient()
                    else:
                        persist_path = cls.get_persist_dir()
                        try:
                            os.makedirs(persist_path, exist_ok=True)
                            test_probe = os.path.join(persist_path, '.gatevault_write_test')
                            with open(test_probe, 'w') as f:
                                f.write('probe')
                            if os.path.exists(test_probe):
                                os.remove(test_probe)
                        except (OSError, PermissionError) as exc:
                            error_msg = (
                                f"FATAL: ChromaDB persistent storage directory '{persist_path}' is unavailable or not writable: {exc}. "
                                "Ensure directory exists and has write permissions, or verify Render Persistent Disk mount."
                            )
                            logger.critical(error_msg)
                            raise RuntimeError(error_msg) from exc

                        logger.info(f"Connecting to persistent ChromaDB at '{persist_path}'...")
                        try:
                            cls._client = chromadb.PersistentClient(
                                path=persist_path,
                                settings=ChromaSettings(anonymized_telemetry=False)
                            )
                        except Exception as exc:
                            error_msg = (
                                f"FATAL: Failed initializing ChromaDB PersistentClient at '{persist_path}': {exc}. "
                                "The application will not silently fall back to ephemeral storage in production."
                            )
                            logger.critical(error_msg)
                            raise RuntimeError(error_msg) from exc
        return cls._client

    @classmethod
    def get_collection(cls):
        """
        Retrieves or creates the GateVault knowledge collection configured for cosine distance.
        """
        if cls._collection is None:
            with cls._lock:
                if cls._collection is None:
                    client = cls.get_client()
                    cls._collection = client.get_or_create_collection(
                        name=cls.COLLECTION_NAME,
                        metadata={"hnsw:space": "cosine"}
                    )
        return cls._collection

    @classmethod
    def reset_client(cls):
        """
        Resets cached client, collection, and Pinecone adapter instances.
        Enables test isolation and simulation of application restarts.
        """
        with cls._lock:
            cls._client = None
            cls._collection = None
            cls._pinecone_adapter = None
            cls._custom_pinecone_adapter = None

    @classmethod
    def upsert_chunks(
        cls,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> int:
        """
        Upserts document chunk embeddings and metadata into the configured vector store.
        For Pinecone, unrestricted chunk text ('documents') is NOT placed in vector metadata;
        SQL KnowledgeChunk remains canonical.
        """
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if not ids:
            return 0

        if cls.get_backend() == 'pinecone':
            adapter = cls.get_pinecone_adapter()
            return adapter.upsert_chunks(
                ids=ids,
                embeddings=embeddings,
                metadatas=metadatas,
                namespace=namespace,
                synthetic_test=synthetic_test,
            )

        with cls._lock:
            coll = cls.get_collection()
            coll.upsert(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas
            )
        return len(ids)

    @classmethod
    def delete_by_document_id(
        cls,
        document_id: int,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> int:
        """
        Deletes all vector embeddings associated with a specific KnowledgeDocument ID.
        Ensures obsolete vectors are purged when documents are re-processed or removed.
        """
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if cls.get_backend() == 'pinecone':
            adapter = cls.get_pinecone_adapter()
            return adapter.delete_by_document_id(
                document_id=document_id,
                namespace=namespace,
                synthetic_test=synthetic_test,
            )

        try:
            with cls._lock:
                coll = cls.get_collection()
                # Find matching vector IDs first
                existing = coll.get(where={"document_id": int(document_id)})
                found_ids = existing.get('ids', []) if existing else []
                if found_ids:
                    coll.delete(ids=found_ids)
                    logger.info(f"Deleted {len(found_ids)} vectors for document ID {document_id} from ChromaDB.")
                    return len(found_ids)
            return 0
        except Exception as e:
            logger.warning(f"Error deleting vectors for document {document_id}: {str(e)}")
            return 0

    @classmethod
    def delete_vectors(
        cls,
        vector_ids: List[str],
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> int:
        """
        Deletes specific vectors by their unique vector IDs.
        """
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if not vector_ids:
            return 0

        if cls.get_backend() == 'pinecone':
            adapter = cls.get_pinecone_adapter()
            return adapter.delete_vectors(
                vector_ids=vector_ids,
                namespace=namespace,
                synthetic_test=synthetic_test,
            )

        try:
            with cls._lock:
                coll = cls.get_collection()
                coll.delete(ids=vector_ids)
            return len(vector_ids)
        except Exception as e:
            logger.error(f"Failed deleting vectors from ChromaDB: {str(e)}")
            return 0

    @classmethod
    def fetch_vectors(
        cls,
        vector_ids: List[str],
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> Dict[str, Any]:
        """Fetches stored vector records by ID from the active vector backend."""
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if not vector_ids:
            return {}
        if cls.get_backend() == 'pinecone':
            return cls.get_pinecone_adapter().fetch_vectors(
                vector_ids=vector_ids,
                namespace=namespace,
                synthetic_test=synthetic_test,
            )

        coll = cls.get_collection()
        res = coll.get(ids=vector_ids, include=['metadatas', 'documents'])
        fetched: Dict[str, Any] = {}
        ids = res.get('ids', []) if res else []
        metas = res.get('metadatas', []) if res else []
        docs = res.get('documents', []) if res else []
        for idx, vid in enumerate(ids):
            fetched[vid] = {
                'id': vid,
                'metadata': metas[idx] if idx < len(metas) else {},
                'document': docs[idx] if idx < len(docs) else '',
            }
        return fetched

    @classmethod
    def list_vector_ids(
        cls,
        prefix: Optional[str] = None,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> List[str]:
        """Lists stored vector IDs for reconciliation and audit checks."""
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if cls.get_backend() == 'pinecone':
            return cls.get_pinecone_adapter().list_vector_ids(
                prefix=prefix,
                namespace=namespace,
                synthetic_test=synthetic_test,
            )

        coll = cls.get_collection()
        all_ids = list(coll.get().get('ids', []))
        if prefix:
            return [vid for vid in all_ids if vid.startswith(prefix)]
        return all_ids

    @classmethod
    def query_similarity(
        cls,
        query_embedding: List[float],
        n_results: int = 5,
        where: Optional[Dict[str, Any]] = None,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Executes semantic similarity search against the active vector store backend.
        - ChromaDB: converts raw cosine distance (1 - cos) to bounded similarity (0.0 - 1.0).
        - Pinecone: preserves raw unclipped cosine similarity score in [-1.0, 1.0].
        """
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if cls.get_backend() == 'pinecone':
            adapter = cls.get_pinecone_adapter()
            return adapter.query_similarity(
                query_embedding=query_embedding,
                n_results=n_results,
                where=where,
                namespace=namespace,
                synthetic_test=synthetic_test,
            )

        coll = cls.get_collection()
        total_in_collection = coll.count()
        if total_in_collection == 0:
            return []

        effective_limit = min(n_results, total_in_collection)

        query_kwargs: Dict[str, Any] = {
            'query_embeddings': [query_embedding],
            'n_results': effective_limit,
            'include': ['documents', 'metadatas', 'distances']
        }
        if where:
            query_kwargs['where'] = where

        try:
            raw_results = coll.query(**query_kwargs)
        except Exception as e:
            logger.error(f"ChromaDB query execution error: {str(e)}")
            return []

        if not raw_results or not raw_results.get('ids') or len(raw_results['ids'][0]) == 0:
            return []

        ids = raw_results['ids'][0]
        docs = raw_results['documents'][0] if raw_results.get('documents') else []
        metas = raw_results['metadatas'][0] if raw_results.get('metadatas') else []
        distances = raw_results['distances'][0] if raw_results.get('distances') else []

        structured_results = []
        for i in range(len(ids)):
            raw_dist = float(distances[i]) if i < len(distances) else 1.0
            # Cosine distance in Chroma: dist = 1 - cosine_similarity
            # Therefore similarity = 1 - dist
            sim_score = round(max(0.0, min(1.0, 1.0 - raw_dist)), 4)

            meta = metas[i] if i < len(metas) else {}
            structured_results.append({
                'vector_id': ids[i],
                'document_id': meta.get('document_id'),
                'chunk_id': meta.get('chunk_id'),
                'chunk_index': meta.get('chunk_index'),
                'document_title': meta.get('document_title', ''),
                'document_category': meta.get('document_category', ''),
                'allowed_roles': meta.get('allowed_roles', '').split(',') if meta.get('allowed_roles') else [],
                'page_number': meta.get('page_number', 1),
                'chunk_text': docs[i] if i < len(docs) else '',
                'similarity_score': sim_score,
                'raw_distance': round(raw_dist, 5),
                'metadata': meta
            })

        return structured_results

    @classmethod
    def get_collection_stats(
        cls,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> Dict[str, Any]:
        """
        Returns real-time health and count statistics for the active vector database.
        """
        if synthetic_test:
            validate_synthetic_test_namespace(namespace)

        if cls.get_backend() == 'pinecone':
            try:
                return cls.get_pinecone_adapter().describe_index_stats(
                    namespace=namespace,
                    synthetic_test=synthetic_test,
                )
            except PineconeConfigurationError:
                if synthetic_test:
                    raise
                return {
                    'status': "ERROR: Invalid Pinecone configuration.",
                    'backend': 'pinecone',
                    'collection_name': namespace if namespace is not None else getattr(settings, 'PINECONE_NAMESPACE', cls.COLLECTION_NAME),
                    'distance_metric': 'cosine',
                    'total_vectors': 0,
                }
            except Exception as e:
                return {
                    'status': f"ERROR: {str(e)}",
                    'backend': 'pinecone',
                    'collection_name': namespace if namespace is not None else getattr(settings, 'PINECONE_NAMESPACE', cls.COLLECTION_NAME),
                    'distance_metric': 'cosine',
                    'total_vectors': 0,
                }

        try:
            coll = cls.get_collection()
            count = coll.count()
            status_str = "OPERATIONAL"
        except Exception as e:
            count = 0
            status_str = f"ERROR: {str(e)}"

        return {
            'status': status_str,
            'backend': 'chromadb',
            'collection_name': cls.COLLECTION_NAME,
            'persist_directory': cls.get_persist_dir(),
            'distance_metric': 'cosine',
            'total_vectors': count
        }

    @classmethod
    def reconcile_with_db(cls) -> Dict[str, Any]:
        """
        Reconciles the relational database (SQL) against the active vector store:
        1. Identifies missing vectors: Chunks marked COMPLETED in SQL that have no vector in store.
        2. Identifies orphan vectors: Vectors in store that have no active chunk in SQL.
        """
        from ..models import KnowledgeChunk, KnowledgeDocument, EmbeddingStatus, DocumentStatus

        stored_vector_ids = set(cls.list_vector_ids())

        # 1. SQL Chunks that should have vectors
        sql_completed_chunks = KnowledgeChunk.objects.filter(
            document__status=DocumentStatus.ACTIVE,
            embedding_status=EmbeddingStatus.COMPLETED
        ).select_related('document')

        sql_expected_vector_ids = set()
        chunk_by_vector_id = {}
        for c in sql_completed_chunks:
            vid = c.vector_id or c.generate_vector_id()
            sql_expected_vector_ids.add(vid)
            chunk_by_vector_id[vid] = c

        # 2. Find discrepancies
        missing_in_vector_store = list(sql_expected_vector_ids - stored_vector_ids)
        orphan_in_vector_store = list(stored_vector_ids - sql_expected_vector_ids)

        return {
            'backend': cls.get_backend(),
            'sql_completed_chunks_count': len(sql_expected_vector_ids),
            'chroma_total_vectors_count': len(stored_vector_ids),
            'vector_store_total_count': len(stored_vector_ids),
            'in_sync': len(missing_in_vector_store) == 0 and len(orphan_in_vector_store) == 0,
            'missing_in_vector_store_count': len(missing_in_vector_store),
            'missing_in_vector_store_ids': missing_in_vector_store[:50],
            'orphan_in_vector_store_count': len(orphan_in_vector_store),
            'orphan_in_vector_store_ids': orphan_in_vector_store[:50],
        }

    @classmethod
    def sync_reconciliation(cls, purge_orphans: bool = True, reembed_missing: bool = True, dry_run: bool = False) -> Dict[str, Any]:
        """
        Automated reconciliation execution: purges orphan vectors and re-embeds missing chunks.
        Thread-safe with non-blocking concurrency guard and dry-run simulation mode.
        """
        from .embedding_service import EmbeddingService
        from ..models import KnowledgeChunk, EmbeddingStatus

        acquired = cls._reconciliation_lock.acquire(blocking=False)
        if not acquired:
            return {
                'success': False,
                'error': 'A reconciliation operation is already in progress.',
                'in_progress': True,
                'action_taken': {'purged_orphans': 0, 'reembedded_documents': 0}
            }

        errors = []
        purged_count = 0
        reembedded_count = 0

        try:
            reconciliation = cls.reconcile_with_db()

            doc_ids_to_reembed = []
            if reembed_missing and reconciliation['missing_in_vector_store_count'] > 0:
                missing_ids = reconciliation['missing_in_vector_store_ids']
                missing_chunks = KnowledgeChunk.objects.filter(vector_id__in=missing_ids)
                doc_ids_to_reembed = list(set(missing_chunks.values_list('document_id', flat=True)))

            # Dry-run evaluation: return planned actions without mutating state
            if dry_run:
                return {
                    'success': True,
                    'dry_run': True,
                    'action_taken': {
                        'purged_orphans': 0,
                        'reembedded_documents': 0
                    },
                    'planned_actions': {
                        'orphans_to_purge': reconciliation['orphan_in_vector_store_count'] if purge_orphans else 0,
                        'documents_to_reembed': len(doc_ids_to_reembed) if reembed_missing else 0,
                        'document_ids_to_reembed': doc_ids_to_reembed
                    },
                    'post_sync_status': reconciliation,
                    'errors': []
                }

            # Purge orphans
            if purge_orphans and reconciliation['orphan_in_vector_store_count'] > 0:
                try:
                    all_orphans = list(set(cls.list_vector_ids()) - set(
                        KnowledgeChunk.objects.filter(embedding_status=EmbeddingStatus.COMPLETED).values_list('vector_id', flat=True)
                    ))
                    if all_orphans:
                        cls.delete_vectors(all_orphans)
                        purged_count = len(all_orphans)
                        logger.info(f"Purged {purged_count} orphan vectors from vector store.")
                except Exception as e:
                    err_msg = f"Failed purging orphan vectors: {str(e)}"
                    logger.error(err_msg)
                    errors.append(err_msg)

            # Re-embed missing
            if reembed_missing and doc_ids_to_reembed:
                for doc_id in doc_ids_to_reembed:
                    try:
                        from ..models import KnowledgeDocument
                        doc = KnowledgeDocument.objects.get(id=doc_id)
                        EmbeddingService.embed_document_chunks(doc, force_reembed=True)
                        reembedded_count += 1
                    except Exception as e:
                        err_msg = f"Failed re-embedding document {doc_id} during sync: {str(e)}"
                        logger.error(err_msg)
                        errors.append(err_msg)

            post_reconciliation = cls.reconcile_with_db()
            return {
                'success': len(errors) == 0,
                'dry_run': False,
                'action_taken': {
                    'purged_orphans': purged_count,
                    'reembedded_documents': reembedded_count
                },
                'post_sync_status': post_reconciliation,
                'errors': errors
            }
        finally:
            cls._reconciliation_lock.release()
