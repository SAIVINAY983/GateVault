import logging
from typing import List, Optional, Dict, Any
from django.conf import settings
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied, ValidationError

from ..models import KnowledgeDocument, DocumentStatus
from .embedding_service import EmbeddingService
from .vector_store import VectorStoreService

try:
    from api.security import record_audit_event
except ImportError:
    def record_audit_event(*args, **kwargs):
        pass

logger = logging.getLogger('rag_assistant.retrieval')


class RetrievalService:
    """
    Semantic similarity retrieval engine for GateVault RAG assistant.
    Orchestrates query validation, query embedding, vector database search,
    and server-enforced Role-Based Access Control (RBAC) filtering.
    """

    DEFAULT_TOP_K = 5
    MAX_TOP_K = 30

    @classmethod
    def search(
        cls,
        query: str,
        user,
        top_k: int = DEFAULT_TOP_K,
        category: Optional[str] = None,
        min_similarity: float = 0.0
    ) -> Dict[str, Any]:
        """
        Executes semantic similarity search with server-enforced role filtering.

        Security Enforcement Rules:
        - Unauthenticated user: Rejected with PermissionDenied.
        - RESIDENT: Can ONLY retrieve chunks permitted for residents (role_resident = 1).
        - GUARD: Can ONLY retrieve chunks permitted for guards (role_guard = 1).
        - ADMIN / Superuser: Can retrieve all active documents.
        """
        # 1. User authentication verification
        if not user or not user.is_authenticated:
            raise PermissionDenied("Authentication required to query GateVault knowledge base.")

        # 2. Query validation
        clean_query = (query or '').strip()
        if not clean_query:
            raise ValidationError("Search query cannot be empty or whitespace-only.")

        if len(clean_query) < 2:
            raise ValidationError("Search query must be at least 2 characters.")

        if len(clean_query) > 1000:
            raise ValidationError("Search query exceeds maximum allowed length (1,000 characters).")

        effective_top_k = max(1, min(cls.MAX_TOP_K, int(top_k or cls.DEFAULT_TOP_K)))

        # 3. Determine user role and construct backend ChromaDB 'where' filter
        user_role = getattr(user, 'role', '').upper()
        is_admin = user_role == 'ADMIN' or getattr(user, 'is_superuser', False)

        where_clause: Optional[Dict[str, Any]] = None

        if not is_admin:
            if user_role == 'GUARD':
                role_filter = {'role_guard': 1}
            elif user_role == 'RESIDENT':
                role_filter = {'role_resident': 1}
            else:
                # Any other unexpected role has 0 document access
                return {
                    'query': clean_query,
                    'count': 0,
                    'top_k': effective_top_k,
                    'results': []
                }

            if category:
                where_clause = {'$and': [role_filter, {'document_category': category}]}
            else:
                where_clause = role_filter
        else:
            # Admin can filter by category if requested
            if category:
                where_clause = {'document_category': category}

        # 4. Generate query embedding using the same model
        try:
            query_embedding = EmbeddingService.embed_text(clean_query)
        except Exception as e:
            logger.error(f"Failed to generate query embedding: {str(e)}")
            raise ValidationError(f"Error encoding query: {str(e)}")

        # 5. Query ChromaDB vector collection (fetch up to 2x top_k to account for active doc checks)
        fetch_limit = min(cls.MAX_TOP_K, effective_top_k * 2)
        raw_matches = VectorStoreService.query_similarity(
            query_embedding=query_embedding,
            n_results=fetch_limit,
            where=where_clause
        )

        if not raw_matches:
            return {
                'query': clean_query,
                'count': 0,
                'top_k': effective_top_k,
                'results': []
            }

        # 6. Defense-in-depth: Verify against SQL database
        # Ensure document is ACTIVE and user role is genuinely in allowed_roles
        doc_ids = list(set([m['document_id'] for m in raw_matches if m.get('document_id')]))
        active_docs = {
            d.id: d for d in KnowledgeDocument.objects.filter(
                id__in=doc_ids,
                status=DocumentStatus.ACTIVE
            )
        }

        verified_results = []
        for match in raw_matches:
            doc_id = match.get('document_id')
            doc = active_docs.get(doc_id)
            if not doc:
                continue

            # Secondary RBAC check
            if not is_admin and user_role not in (doc.allowed_roles or []):
                continue

            # Similarity threshold filtering
            effective_min_sim = min_similarity if min_similarity > 0.0 else getattr(settings, 'RAG_MIN_RELEVANCE_THRESHOLD', 0.0)
            sim_score = match.get('similarity_score', 0.0)
            if effective_min_sim > 0.0 and sim_score < effective_min_sim:
                continue

            verified_results.append({
                'vector_id': match['vector_id'],
                'document_id': doc.id,
                'chunk_id': match.get('chunk_id'),
                'document_title': doc.title,
                'category': doc.category,
                'category_display': doc.get_category_display(),
                'page_number': match.get('page_number', 1),
                'chunk_index': match.get('chunk_index', 0),
                'chunk_text': match.get('chunk_text', ''),
                'similarity_score': sim_score,
                'allowed_roles': doc.allowed_roles,
                'original_filename': doc.original_filename
            })

            if len(verified_results) >= effective_top_k:
                break

        # 7. Audit logging
        try:
            record_audit_event(
                event_type='RAG_SEMANTIC_SEARCH',
                action_description=f"User '{getattr(user, 'username', 'anon')}' ({user_role}) queried knowledge base: '{clean_query[:50]}' ({len(verified_results)} hits)",
                actor=user,
                actor_username=getattr(user, 'username', 'ANON'),
                actor_role=user_role,
                target_entity_type='KnowledgeCollection',
                target_entity_id='gatevault_knowledge',
                status='SUCCESS',
                severity='LOW',
                metadata={
                    'query': clean_query[:100],
                    'results_count': len(verified_results),
                    'user_role': user_role
                }
            )
        except Exception:
            pass

        return {
            'query': clean_query,
            'count': len(verified_results),
            'top_k': effective_top_k,
            'user_role': user_role,
            'results': verified_results
        }
