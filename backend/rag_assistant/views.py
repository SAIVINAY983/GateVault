import os
import mimetypes
import logging
from django.conf import settings
from django.db.models import Sum, Count, Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.pagination import PageNumberPagination

from .models import (
    KnowledgeDocument, 
    KnowledgeDocumentVersion, 
    KnowledgeChunk, 
    DocumentCategory, 
    DocumentStatus,
    ProcessingStatus,
    EmbeddingStatus,
    CATEGORY_DEFAULT_ROLES,
    ChatConversation,
    ChatMessage,
    ConversationStatus,
    MessageSenderType,
)
from .serializers import (
    KnowledgeDocumentSerializer,
    KnowledgeDocumentUploadSerializer,
    KnowledgeDocumentUpdateSerializer,
    KnowledgeDocumentVersionSerializer,
    KnowledgeChunkSerializer,
    SemanticSearchQuerySerializer,
    LLMTestPromptSerializer,
    RAGRetrieveQuerySerializer,
    RAGAskQuerySerializer,
    ChatConversationSerializer,
    ChatConversationCreateSerializer,
    ChatMessageSerializer,
    ChatSendMessageSerializer,
)
from .permissions import IsAdminForRag, HasKnowledgeDocumentAccess
from .services.document_processor import DocumentProcessingService
from .services.embedding_service import EmbeddingService
from .services.vector_store import VectorStoreService, VectorStoreUnavailableError
from .services.retrieval_service import RetrievalService
from .services.llm_service import GeminiLLMService
from .services.context_builder import ContextBuilder
from .services.answer_generation_service import RAGAnswerGenerationService

try:
    from api.security import record_audit_event
except ImportError:
    def record_audit_event(*args, **kwargs):
        pass

logger = logging.getLogger('rag_assistant.views')


class KnowledgeDocumentListAPIView(APIView):
    """
    GET /api/rag/documents/
    Lists knowledge base documents with server-enforced Role-Based Access Control:
    - Community Admins: View all documents with status and category filtering.
    - Security Guards: View active documents permitted for guards.
    - Residents: View active documents permitted for residents.
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]

    def get(self, request):
        user = request.user
        queryset = KnowledgeDocument.objects.all().select_related('uploaded_by')

        # Role-based query filtering enforced at database level
        if user.role != 'ADMIN' and not user.is_superuser:
            # Non-admins only see ACTIVE documents
            queryset = queryset.filter(status=DocumentStatus.ACTIVE)
            
            # Filter by role in allowed_roles JSON array
            # SQLite / MySQL compatible JSON query
            if user.role == 'GUARD':
                queryset = [doc for doc in queryset if 'GUARD' in (doc.allowed_roles or [])]
            elif user.role == 'RESIDENT':
                queryset = [doc for doc in queryset if 'RESIDENT' in (doc.allowed_roles or [])]
            else:
                queryset = []
        else:
            # Admin can filter by status if provided
            status_param = request.query_params.get('status')
            if status_param and status_param.upper() in DocumentStatus.values:
                queryset = queryset.filter(status=status_param.upper())

        # Additional query filters
        category = request.query_params.get('category')
        if category and category in DocumentCategory.values:
            if isinstance(queryset, list):
                queryset = [doc for doc in queryset if doc.category == category]
            else:
                queryset = queryset.filter(category=category)

        file_type = request.query_params.get('file_type')
        if file_type:
            ft_clean = file_type.upper()
            if isinstance(queryset, list):
                queryset = [doc for doc in queryset if doc.file_type == ft_clean]
            else:
                queryset = queryset.filter(file_type=ft_clean)

        search = request.query_params.get('search', '').strip()
        if search:
            if isinstance(queryset, list):
                queryset = [
                    doc for doc in queryset
                    if search.lower() in doc.title.lower() or 
                       search.lower() in (doc.description or '').lower() or
                       search.lower() in (doc.original_filename or '').lower()
                ]
            else:
                queryset = queryset.filter(
                    Q(title__icontains=search) | 
                    Q(description__icontains=search) |
                    Q(original_filename__icontains=search)
                )

        serializer = KnowledgeDocumentSerializer(queryset, many=True)
        return Response({
            'count': len(serializer.data),
            'results': serializer.data
        }, status=status.HTTP_200_OK)


class KnowledgeDocumentUploadAPIView(APIView):
    """
    POST /api/rag/documents/upload/
    Strictly restricted to Community Administrators.
    Validates file format, magic bytes, size limits, and registers initial version snapshot.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        serializer = KnowledgeDocumentUploadSerializer(data=request.data, context={'request': request})
        if not serializer.is_valid():
            return Response({
                'error': 'Validation failed',
                'details': serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        document = serializer.save()

        # Run Phase 2 automated extraction and chunking pipeline
        process_summary = DocumentProcessingService.process_document(document, actor=request.user)

        # Record tamper-evident security audit log
        try:
            record_audit_event(
                event_type='RAG_DOC_UPLOAD',
                action_description=f"Admin uploaded knowledge document '{document.title}' ({document.file_type}, {document.file_size} bytes)",
                actor=request.user,
                actor_username=request.user.username,
                actor_role=request.user.role,
                target_entity_type='KnowledgeDocument',
                target_entity_id=str(document.id),
                status='SUCCESS',
                severity='MEDIUM',
                ip_address=request.META.get('REMOTE_ADDR'),
                metadata={
                    'category': document.category,
                    'file_type': document.file_type,
                    'file_size': document.file_size,
                    'file_hash': document.file_hash,
                    'allowed_roles': document.allowed_roles,
                }
            )
        except Exception:
            pass

        return Response({
            'message': 'Document uploaded and validated successfully.',
            'document': KnowledgeDocumentSerializer(document).data
        }, status=status.HTTP_201_CREATED)


class KnowledgeDocumentDetailAPIView(APIView):
    """
    GET /api/rag/documents/{id}/
    PUT /api/rag/documents/{id}/
    DELETE /api/rag/documents/{id}/
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_object(self, pk, user):
        try:
            doc = KnowledgeDocument.objects.select_related('uploaded_by').get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Knowledge document not found.")

        self.check_object_permissions(self.request, doc)
        return doc

    def get(self, request, pk):
        document = self.get_object(pk, request.user)
        serializer = KnowledgeDocumentSerializer(document)
        versions = KnowledgeDocumentVersionSerializer(document.versions.all(), many=True).data
        chunks_count = document.chunks.count()
        
        return Response({
            'document': serializer.data,
            'versions': versions,
            'chunks_count': chunks_count
        }, status=status.HTTP_200_OK)

    def put(self, request, pk):
        document = self.get_object(pk, request.user)
        # Update strictly requires Admin authority
        if not (request.user.role == 'ADMIN' or request.user.is_superuser):
            return Response({'error': 'Permission denied. Only Administrators can update knowledge documents.'}, status=status.HTTP_403_FORBIDDEN)

        serializer = KnowledgeDocumentUpdateSerializer(document, data=request.data, partial=True, context={'request': request})
        if not serializer.is_valid():
            return Response({
                'error': 'Validation failed',
                'details': serializer.errors
            }, status=status.HTTP_400_BAD_REQUEST)

        updated_doc = serializer.save()

        try:
            record_audit_event(
                event_type='RAG_DOC_UPDATE',
                action_description=f"Admin updated knowledge document '{updated_doc.title}' (version {updated_doc.version_count})",
                actor=request.user,
                actor_username=request.user.username,
                actor_role=request.user.role,
                target_entity_type='KnowledgeDocument',
                target_entity_id=str(updated_doc.id),
                status='SUCCESS',
                severity='MEDIUM',
                ip_address=request.META.get('REMOTE_ADDR'),
                metadata={'status': updated_doc.status, 'allowed_roles': updated_doc.allowed_roles}
            )
        except Exception:
            pass

        return Response({
            'message': 'Document updated successfully.',
            'document': KnowledgeDocumentSerializer(updated_doc).data
        }, status=status.HTTP_200_OK)

    def delete(self, request, pk):
        document = self.get_object(pk, request.user)
        if not (request.user.role == 'ADMIN' or request.user.is_superuser):
            return Response({'error': 'Permission denied. Only Administrators can delete knowledge documents.'}, status=status.HTTP_403_FORBIDDEN)

        permanent = request.query_params.get('permanent', 'false').lower() in ('true', '1')

        try:
            record_audit_event(
                event_type='RAG_DOC_DELETE',
                action_description=f"Admin deleted knowledge document '{document.title}' (permanent={permanent})",
                actor=request.user,
                actor_username=request.user.username,
                actor_role=request.user.role,
                target_entity_type='KnowledgeDocument',
                target_entity_id=str(document.id),
                status='SUCCESS',
                severity='HIGH',
                ip_address=request.META.get('REMOTE_ADDR')
            )
        except Exception:
            pass

        if permanent:
            # Delete physical file and database records
            try:
                if document.file and os.path.exists(document.file.path):
                    os.remove(document.file.path)
            except Exception:
                pass
            try:
                VectorStoreService.delete_by_document_id(document.id)
            except Exception:
                pass
            document.delete()
            return Response({'message': 'Document permanently deleted.'}, status=status.HTTP_200_OK)
        else:
            # Soft deactivation
            document.status = DocumentStatus.INACTIVE
            document.save()
            return Response({'message': 'Document deactivated successfully.', 'status': document.status}, status=status.HTTP_200_OK)


class KnowledgeDocumentDownloadAPIView(APIView):
    """
    GET /api/rag/documents/{id}/download/
    Streams the document file securely to authorized users.
    Prevents unauthorized direct file access or enumeration.
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]

    def get(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        self.check_object_permissions(request, document)

        if not document.file:
            return Response({'error': 'File not attached to this document.'}, status=status.HTTP_404_NOT_FOUND)

        try:
            file_handle = document.file.open('rb')
        except (FileNotFoundError, ValueError):
            return Response({'error': 'Physical document file not found on server.'}, status=status.HTTP_404_NOT_FOUND)

        mime_type, _ = mimetypes.guess_type(document.original_filename or document.file.name)
        if not mime_type:
            if document.file_type == 'PDF':
                mime_type = 'application/pdf'
            elif document.file_type == 'DOCX':
                mime_type = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            else:
                mime_type = 'text/plain'

        try:
            record_audit_event(
                event_type='RAG_DOC_DOWNLOAD',
                action_description=f"User '{request.user.username}' ({request.user.role}) downloaded document '{document.title}'",
                actor=request.user,
                actor_username=request.user.username,
                actor_role=request.user.role,
                target_entity_type='KnowledgeDocument',
                target_entity_id=str(document.id),
                status='SUCCESS',
                severity='LOW',
                ip_address=request.META.get('REMOTE_ADDR')
            )
        except Exception:
            pass

        response = FileResponse(file_handle, content_type=mime_type)
        safe_filename = document.original_filename or f"document_{document.id}.{document.file_type.lower()}"
        response['Content-Disposition'] = f'inline; filename="{safe_filename}"'
        return response


class DocumentCategoriesAPIView(APIView):
    """
    GET /api/rag/categories/
    Returns list of the 8 supported Knowledge Base categories with display names,
    descriptions, and default permitted roles.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        descriptions = {
            DocumentCategory.COMMUNITY_DELIVERY_POLICIES: 'Community rules, courier delivery hours, vehicle entry policies, and parking rules.',
            DocumentCategory.PARCEL_HANDLING_PROCEDURES: 'Standard operating procedures for security intake, barcode scanning, inspection, and shelf storage.',
            DocumentCategory.PARCEL_PICKUP_INSTRUCTIONS: 'Resident guide for OTP verification, QR pass generation, pickup timeouts, and flatmate delegation.',
            DocumentCategory.SECURITY_GUARD_GUIDELINES: 'Security gatehouse protocols, shift handovers, incident reporting, and visitor management.',
            DocumentCategory.RESIDENT_USER_MANUAL: 'Comprehensive mobile and web portal user guide for residents.',
            DocumentCategory.ADMINISTRATOR_GUIDELINES: 'System administration manual, user approvals, shelf management, and audit log monitoring.',
            DocumentCategory.FREQUENTLY_ASKED_QUESTIONS: 'Quick answers to common questions about parcel deliveries, pickup hours, and access permissions.',
            DocumentCategory.EMERGENCY_PRIORITY_PROCEDURES: 'Urgent protocols for damaged parcels, security breaches, system outages, and priority escalations.',
        }

        categories = []
        for key, label in DocumentCategory.choices:
            categories.append({
                'id': key,
                'name': label,
                'description': descriptions.get(key, ''),
                'default_roles': CATEGORY_DEFAULT_ROLES.get(key, ['ADMIN']),
            })

        return Response({
            'count': len(categories),
            'categories': categories
        }, status=status.HTTP_200_OK)


class KnowledgeBaseStatusAPIView(APIView):
    """
    GET /api/rag/knowledge-base/status/
    Returns system status metrics and KPI overview for the RAG Knowledge Base.
    Strictly restricted to Community Administrators.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]

    def get(self, request):
        total_docs = KnowledgeDocument.objects.count()
        active_docs = KnowledgeDocument.objects.filter(status=DocumentStatus.ACTIVE).count()
        inactive_docs = KnowledgeDocument.objects.filter(status=DocumentStatus.INACTIVE).count()
        archived_docs = KnowledgeDocument.objects.filter(status=DocumentStatus.ARCHIVED).count()

        total_storage = KnowledgeDocument.objects.aggregate(total_bytes=Sum('file_size'))['total_bytes'] or 0
        total_chunks = KnowledgeChunk.objects.count()
        total_versions = KnowledgeDocumentVersion.objects.count()

        # Breakdown by category
        category_counts = (
            KnowledgeDocument.objects.values('category')
            .annotate(count=Count('id'))
            .order_by('-count')
        )
        cat_map = {item['category']: item['count'] for item in category_counts}
        categories_breakdown = [
            {
                'category': key,
                'label': label,
                'count': cat_map.get(key, 0)
            }
            for key, label in DocumentCategory.choices
        ]

        # Breakdown by format
        format_counts = (
            KnowledgeDocument.objects.values('file_type')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # Processing status breakdown
        processing_counts = (
            KnowledgeDocument.objects.values('processing_status')
            .annotate(count=Count('id'))
            .order_by('-count')
        )

        # Recent uploads
        recent = KnowledgeDocument.objects.order_by('-created_at')[:5]
        recent_data = KnowledgeDocumentSerializer(recent, many=True).data

        return Response({
            'status': 'OPERATIONAL',
            'phase': 'Phase 2 - Text Extraction and Chunking',
            'overview': {
                'total_documents': total_docs,
                'active_documents': active_docs,
                'inactive_documents': inactive_docs,
                'archived_docs': archived_docs,
                'total_storage_bytes': total_storage,
                'total_storage_mb': round(total_storage / (1024 * 1024), 2),
                'total_versions': total_versions,
                'total_chunks': total_chunks,
            },
            'categories_breakdown': categories_breakdown,
            'format_breakdown': list(format_counts),
            'processing_breakdown': list(processing_counts),
            'recent_uploads': recent_data
        }, status=status.HTTP_200_OK)


class KnowledgeDocumentProcessAPIView(APIView):
    """
    POST /api/rag/documents/{id}/process/
    Admin-only endpoint to trigger or re-run text extraction, cleaning, and chunking.
    Accepts optional target_chunk_tokens and overlap_tokens.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]

    def post(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        target_tokens = request.data.get('target_chunk_tokens', 800)
        overlap_tokens = request.data.get('overlap_tokens', 120)

        try:
            target_tokens = max(100, min(2000, int(target_tokens)))
            overlap_tokens = max(0, min(target_tokens // 2, int(overlap_tokens)))
        except (ValueError, TypeError):
            target_tokens = 800
            overlap_tokens = 120

        result = DocumentProcessingService.process_document(
            document,
            target_chunk_tokens=target_tokens,
            overlap_tokens=overlap_tokens,
            actor=request.user
        )

        resp_status = status.HTTP_200_OK if result.get('success') else status.HTTP_422_UNPROCESSABLE_ENTITY
        return Response({
            'document_id': document.id,
            'title': document.title,
            'status': document.processing_status,
            'error': document.processing_error,
            'total_chunks': document.total_chunks,
            'extracted_chars': document.extracted_chars,
            'page_count': document.page_count,
            'processed_at': document.processed_at,
            'result': result
        }, status=resp_status)


class KnowledgeDocumentProcessingStatusAPIView(APIView):
    """
    GET /api/rag/documents/{id}/processing-status/
    Returns real-time processing status, errors, and chunk metrics for a document.
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]

    def get(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        self.check_object_permissions(request, document)

        return Response({
            'document_id': document.id,
            'title': document.title,
            'processing_status': document.processing_status,
            'processing_error': document.processing_error,
            'total_chunks': document.total_chunks,
            'extracted_chars': document.extracted_chars,
            'page_count': document.page_count,
            'processed_at': document.processed_at,
            'version_count': document.version_count,
        }, status=status.HTTP_200_OK)


class KnowledgeDocumentChunksAPIView(APIView):
    """
    GET /api/rag/documents/{id}/chunks/
    Returns paginated semantic chunks for an authorized document.
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]

    def get(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        self.check_object_permissions(request, document)

        chunks_qs = document.chunks.all().order_by('chunk_index')
        total_count = chunks_qs.count()

        try:
            page = max(1, int(request.query_params.get('page', 1)))
        except (ValueError, TypeError):
            page = 1

        try:
            page_size = max(1, min(100, int(request.query_params.get('page_size', 20))))
        except (ValueError, TypeError):
            page_size = 20

        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        paged_chunks = chunks_qs[start_idx:end_idx]

        serializer = KnowledgeChunkSerializer(paged_chunks, many=True)
        total_pages = (total_count + page_size - 1) // page_size if total_count > 0 else 1

        return Response({
            'document_id': document.id,
            'document_title': document.title,
            'count': total_count,
            'page': page,
            'page_size': page_size,
            'total_pages': total_pages,
            'results': serializer.data
        }, status=status.HTTP_200_OK)


class KnowledgeDocumentPreviewAPIView(APIView):
    """
    GET /api/rag/documents/{id}/preview/
    Returns safe text extraction preview snippet and stats for an authorized document.
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]

    def get(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        self.check_object_permissions(request, document)

        preview_text = document.cleaned_text_preview
        if not preview_text and document.chunks.exists():
            first_chunks = document.chunks.order_by('chunk_index')[:3]
            preview_text = "\n\n---\n\n".join([c.chunk_text for c in first_chunks])

        return Response({
            'document_id': document.id,
            'title': document.title,
            'category': document.category,
            'processing_status': document.processing_status,
            'total_chunks': document.total_chunks,
            'page_count': document.page_count,
            'extracted_chars': document.extracted_chars,
            'preview_snippet': preview_text or 'No text preview available.',
            'processed_at': document.processed_at
        }, status=status.HTTP_200_OK)


# =====================================================================
# PHASE 3: EMBEDDINGS & CHROMADB VECTOR STORE API VIEWS
# =====================================================================

class KnowledgeEmbeddingsGenerateAPIView(APIView):
    """
    POST /api/rag/embeddings/generate/
    Admin endpoint to trigger batch embedding generation across all eligible pending documents.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]

    def post(self, request):
        batch_size = request.data.get('batch_size')
        if batch_size is not None:
            try:
                batch_size = max(1, min(64, int(batch_size)))
            except (ValueError, TypeError):
                batch_size = None

        result = EmbeddingService.embed_all_pending_documents(
            batch_size=batch_size, 
            actor=request.user
        )

        return Response({
            'message': 'Embedding generation completed for eligible pending documents.',
            'result': result
        }, status=status.HTTP_200_OK)


class KnowledgeDocumentEmbedAPIView(APIView):
    """
    POST /api/rag/documents/{id}/embed/
    Admin endpoint to generate or re-generate vector embeddings for a specific document.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]

    def post(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        force_reembed = bool(request.data.get('force_reembed', False))
        batch_size = request.data.get('batch_size')
        if batch_size is not None:
            try:
                batch_size = max(1, min(64, int(batch_size)))
            except (ValueError, TypeError):
                batch_size = None

        try:
            result = EmbeddingService.embed_document_chunks(
                document=document,
                batch_size=batch_size,
                force_reembed=force_reembed,
                actor=request.user
            )
        except ValueError as ve:
            return Response({'error': str(ve)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': f"Embedding failed: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        resp_status = status.HTTP_200_OK if result.get('success') else status.HTTP_422_UNPROCESSABLE_ENTITY
        return Response({
            'document_id': document.id,
            'title': document.title,
            'embedding_status': document.embedding_status,
            'embedded_chunks': document.embedded_chunks,
            'total_chunks': document.total_chunks,
            'embedding_error': document.embedding_error,
            'embedding_completed_at': document.embedding_completed_at,
            'result': result
        }, status=resp_status)


class KnowledgeDocumentEmbeddingStatusAPIView(APIView):
    """
    GET /api/rag/documents/{id}/embedding-status/
    Returns real-time embedding status, metrics, and model details for a document.
    """
    permission_classes = [permissions.IsAuthenticated, HasKnowledgeDocumentAccess]

    def get(self, request, pk):
        try:
            document = KnowledgeDocument.objects.get(pk=pk)
        except KnowledgeDocument.DoesNotExist:
            raise Http404("Document not found.")

        self.check_object_permissions(request, document)

        return Response({
            'document_id': document.id,
            'title': document.title,
            'embedding_status': document.embedding_status,
            'embedded_chunks': document.embedded_chunks,
            'total_chunks': document.total_chunks,
            'embedding_model': EmbeddingService.MODEL_NAME,
            'embedding_dimension': EmbeddingService.EXPECTED_DIMENSION,
            'embedding_error': document.embedding_error,
            'embedding_completed_at': document.embedding_completed_at,
        }, status=status.HTTP_200_OK)


class KnowledgeEmbeddingsStatusAPIView(APIView):
    """
    GET /api/rag/embeddings/status/
    Admin overview of global vector database metrics, chunk embedding counts, and model health.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]

    def get(self, request):
        total_documents = KnowledgeDocument.objects.count()
        embedded_documents = KnowledgeDocument.objects.filter(embedding_status=EmbeddingStatus.COMPLETED).count()
        pending_documents = KnowledgeDocument.objects.filter(embedding_status=EmbeddingStatus.PENDING).count()
        failed_documents = KnowledgeDocument.objects.filter(embedding_status=EmbeddingStatus.FAILED).count()

        total_chunks = KnowledgeChunk.objects.count()
        embedded_chunks = KnowledgeChunk.objects.filter(embedding_status=EmbeddingStatus.COMPLETED).count()
        pending_chunks = KnowledgeChunk.objects.filter(embedding_status=EmbeddingStatus.PENDING).count()
        failed_chunks = KnowledgeChunk.objects.filter(embedding_status=EmbeddingStatus.FAILED).count()

        vector_stats = VectorStoreService.get_collection_stats()

        last_embedded_doc = KnowledgeDocument.objects.filter(
            embedding_completed_at__isnull=False
        ).order_by('-embedding_completed_at').first()

        return Response({
            'model_name': EmbeddingService.MODEL_NAME,
            'embedding_dimension': EmbeddingService.EXPECTED_DIMENSION,
            'distance_metric': 'cosine',
            'documents': {
                'total': total_documents,
                'embedded': embedded_documents,
                'pending': pending_documents,
                'failed': failed_documents
            },
            'chunks': {
                'total': total_chunks,
                'embedded': embedded_chunks,
                'pending': pending_chunks,
                'failed': failed_chunks
            },
            'vector_store': vector_stats,
            'last_embedded_at': last_embedded_doc.embedding_completed_at if last_embedded_doc else None
        }, status=status.HTTP_200_OK)


class KnowledgeSemanticSearchAPIView(APIView):
    """
    POST /api/rag/search/
    Semantic similarity search endpoint for authenticated users (Residents, Guards, Admins).
    Strictly filters results on backend by user role:
    - Residents only receive resident-authorized documents.
    - Guards only receive guard-authorized documents.
    - Admins receive all active documents.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = SemanticSearchQuerySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        query = serializer.validated_data['query']
        top_k = serializer.validated_data.get('top_k', 5)
        category = serializer.validated_data.get('category')
        min_similarity = serializer.validated_data.get('min_similarity', 0.0)

        try:
            results = RetrievalService.search(
                query=query,
                user=request.user,
                top_k=top_k,
                category=category,
                min_similarity=min_similarity
            )
            return Response(results, status=status.HTTP_200_OK)
        except VectorStoreUnavailableError:
            return Response(
                {'error': 'Knowledge vector store is temporarily unavailable. Please try again later.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class KnowledgeEmbeddingsReconciliationAPIView(APIView):
    """
    GET /api/rag/embeddings/reconciliation/
    POST /api/rag/embeddings/reconciliation/
    Inspects and fixes discrepancies between SQL database chunks and ChromaDB vector store.
    """
    permission_classes = [permissions.IsAuthenticated, IsAdminForRag]

    def get(self, request):
        """Strictly read-only discrepancy audit between SQL database and ChromaDB vector store."""
        report = VectorStoreService.reconcile_with_db()
        return Response(report, status=status.HTTP_200_OK)

    def post(self, request):
        """
        Controlled synchronization and repair. Restricted strictly to Community Admins.
        Supports dry_run, purge_orphans, and reembed_missing.
        """
        dry_run = bool(request.data.get('dry_run', False))
        purge_orphans = bool(request.data.get('purge_orphans', True))
        reembed_missing = bool(request.data.get('reembed_missing', True))

        admin_user = request.user
        admin_username = getattr(admin_user, 'username', 'admin')
        logger.info(
            f"Admin '{admin_username}' (ID: {admin_user.id}) triggered embeddings reconciliation. "
            f"Params: dry_run={dry_run}, purge_orphans={purge_orphans}, reembed_missing={reembed_missing}"
        )

        record_audit_event(
            event_type='RAG_EMBEDDINGS_RECONCILIATION',
            action_description=f"Admin '{admin_username}' initiated vector store reconciliation (dry_run={dry_run})",
            actor=admin_user,
            metadata={
                'dry_run': dry_run,
                'purge_orphans': purge_orphans,
                'reembed_missing': reembed_missing,
                'admin_id': admin_user.id
            }
        )

        sync_result = VectorStoreService.sync_reconciliation(
            purge_orphans=purge_orphans,
            reembed_missing=reembed_missing,
            dry_run=dry_run
        )

        if sync_result.get('in_progress'):
            return Response(sync_result, status=status.HTTP_409_CONFLICT)

        return Response(sync_result, status=status.HTTP_200_OK)


class LLMTestAPIView(APIView):
    """
    POST /api/rag/llm/test/
    Connectivity test endpoint for Gemini LLM service (Phase 4, Chunk 1).
    Requires authenticated user (Community Admin, Security Guard, or Resident).
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = LLMTestPromptSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "error": "Invalid request body.",
                    "details": serializer.errors
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        message = serializer.validated_data['message']
        result = GeminiLLMService.generate_text(prompt=message)

        if result.get('success'):
            return Response(
                {
                    "success": True,
                    "message": result.get('text', ''),
                    "model": result.get('model', ''),
                    "usage": result.get('usage', {})
                },
                status=status.HTTP_200_OK
            )

        error_code = result.get('error_code', 'LLM_ERROR')
        error_msg = result.get('error', 'LLM request failed.')

        if error_code == 'RATE_LIMIT_EXCEEDED':
            status_code = status.HTTP_429_TOO_MANY_REQUESTS
        elif error_code == 'TIMEOUT':
            status_code = status.HTTP_504_GATEWAY_TIMEOUT
        elif error_code in ('MISSING_API_KEY', 'AUTH_FAILED', 'SDK_NOT_INSTALLED', 'VECTOR_STORE_UNAVAILABLE'):
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        elif error_code in ('MODEL_NOT_FOUND', 'EMPTY_RESPONSE'):
            status_code = status.HTTP_502_BAD_GATEWAY
        else:
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

        return Response(
            {
                "success": False,
                "error": error_msg,
                "error_code": error_code
            },
            status=status_code
        )


class RAGRetrieveAPIView(APIView):
    """
    POST /api/rag/retrieve/
    Retrieval pipeline endpoint (Phase 4, Chunk 2).
    Authenticates user via SimpleJWT, validates query, performs RBAC-filtered semantic search
    against ChromaDB with authoritative database verification, and prepares structured context.
    Does NOT invoke Gemini LLM generation.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = RAGRetrieveQuerySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "error": "Invalid request parameters.",
                    "details": serializer.errors
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        query = serializer.validated_data['query']
        top_k = serializer.validated_data.get('top_k', 5)

        try:
            # Execute RBAC-enforced retrieval (authoritative user is request.user, not request.data)
            search_response = RetrievalService.search(
                query=query,
                user=request.user,
                top_k=top_k
            )

            raw_results = search_response.get('results', [])

            # Build and deduplicate context
            built_context = ContextBuilder.build_context(
                retrieval_results=raw_results,
                query=query
            )

            # Format for API response
            response_payload = ContextBuilder.to_api_response(built_context)
            return Response(response_payload, status=status.HTTP_200_OK)

        except VectorStoreUnavailableError:
            return Response(
                {
                    "success": False,
                    "error": "Knowledge vector store is temporarily unavailable. Please try again later.",
                    "error_code": "VECTOR_STORE_UNAVAILABLE"
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )
        except Exception as e:
            logger.error(f"RAG retrieval pipeline failure: {str(e)}", exc_info=True)
            return Response(
                {
                    "success": False,
                    "error": "An error occurred while retrieving relevant knowledge. Please try again."
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class RAGAskAPIView(APIView):
    """
    POST /api/rag/ask/
    Grounded answer generation endpoint (Phase 4, Chunk 3).
    Authenticates user, retrieves authorized knowledge chunks from ChromaDB,
    constructs grounded prompt, invokes Gemini LLM, validates source citations,
    and returns verified answer.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = RAGAskQuerySerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "error": "Invalid request parameters.",
                    "details": serializer.errors
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        query = serializer.validated_data['query']
        top_k = serializer.validated_data.get('top_k')

        result = RAGAnswerGenerationService.generate_answer(
            query=query,
            user=request.user,
            top_k=top_k
        )

        if result.get('success'):
            return Response(result, status=status.HTTP_200_OK)

        error_code = result.get('error_code', 'ANSWER_GENERATION_FAILED')
        error_msg = result.get('error', 'Failed to generate answer.')

        if error_code == 'RATE_LIMIT_EXCEEDED':
            status_code = status.HTTP_429_TOO_MANY_REQUESTS
        elif error_code == 'TIMEOUT':
            status_code = status.HTTP_504_GATEWAY_TIMEOUT
        elif error_code in ('MISSING_API_KEY', 'AUTH_FAILED', 'SDK_NOT_INSTALLED', 'VECTOR_STORE_UNAVAILABLE'):
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        elif error_code in ('EMPTY_RESPONSE', 'MODEL_NOT_FOUND'):
            status_code = status.HTTP_502_BAD_GATEWAY
        elif error_code == 'EMPTY_QUERY':
            status_code = status.HTTP_400_BAD_REQUEST
        else:
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

        return Response(
            {
                "success": False,
                "error": error_msg,
                "error_code": error_code,
                "query": query
            },
            status=status_code
        )


class RAGPagination(PageNumberPagination):
    page_size = getattr(settings, 'RAG_MESSAGES_PAGE_SIZE', 50)
    page_size_query_param = 'page_size'
    max_page_size = 100


class ChatConversationListCreateAPIView(APIView):
    """
    GET /api/rag/conversations/
    POST /api/rag/conversations/
    Lists and creates chat conversations strictly scoped to the authenticated user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        queryset = ChatConversation.objects.filter(user=request.user).order_by('-updated_at')
        status_filter = request.query_params.get('status')
        if status_filter and status_filter.upper() in ConversationStatus.values:
            queryset = queryset.filter(status=status_filter.upper())

        paginator = RAGPagination()
        page = paginator.paginate_queryset(queryset, request)
        serializer = ChatConversationSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request):
        max_convs = getattr(settings, 'RAG_MAX_CONVERSATIONS_PER_USER', 100)
        active_count = ChatConversation.objects.filter(user=request.user, status=ConversationStatus.ACTIVE).count()
        if active_count >= max_convs:
            return Response(
                {
                    "success": False,
                    "error": f"Active conversation limit ({max_convs}) reached. Please archive or delete existing conversations."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ChatConversationCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "error": "Invalid conversation parameters.",
                    "details": serializer.errors
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        title = serializer.validated_data.get('title') or 'New Conversation'
        conversation = ChatConversation.objects.create(user=request.user, title=title)
        return Response(
            {
                "success": True,
                "conversation": ChatConversationSerializer(conversation).data
            },
            status=status.HTTP_201_CREATED
        )


class ChatConversationDetailAPIView(APIView):
    """
    GET /api/rag/conversations/{id}/
    DELETE /api/rag/conversations/{id}/
    Retrieves or deletes a conversation session. Returns 404 if not owned by request.user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def _get_conversation(self, pk, user):
        return get_object_or_404(ChatConversation, id=pk, user=user)

    def get(self, request, pk):
        conversation = self._get_conversation(pk, request.user)
        return Response(
            {
                "success": True,
                "conversation": ChatConversationSerializer(conversation).data
            },
            status=status.HTTP_200_OK
        )

    def delete(self, request, pk):
        conversation = self._get_conversation(pk, request.user)
        conversation.delete()
        return Response(
            {
                "success": True,
                "message": "Conversation deleted successfully."
            },
            status=status.HTTP_200_OK
        )


class ChatConversationArchiveAPIView(APIView):
    """
    POST /api/rag/conversations/{id}/archive/
    Archives a conversation session. Returns 404 if not owned by request.user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        conversation = get_object_or_404(ChatConversation, id=pk, user=request.user)
        conversation.status = ConversationStatus.ARCHIVED
        conversation.save(update_fields=['status', 'updated_at'])
        return Response(
            {
                "success": True,
                "message": "Conversation archived successfully.",
                "conversation": ChatConversationSerializer(conversation).data
            },
            status=status.HTTP_200_OK
        )


class ChatMessageListCreateAPIView(APIView):
    """
    GET /api/rag/conversations/{id}/messages/
    POST /api/rag/conversations/{id}/messages/
    Retrieves message history or posts a new user question to receive a grounded answer.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        conversation = get_object_or_404(ChatConversation, id=pk, user=request.user)
        messages = conversation.messages.all().order_by('created_at')
        paginator = RAGPagination()
        page = paginator.paginate_queryset(messages, request)
        serializer = ChatMessageSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

    def post(self, request, pk):
        conversation = get_object_or_404(ChatConversation, id=pk, user=request.user)
        if conversation.status == ConversationStatus.ARCHIVED:
            return Response(
                {
                    "success": False,
                    "error": "Cannot send messages to an archived conversation."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ChatSendMessageSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {
                    "success": False,
                    "error": "Invalid message parameters.",
                    "details": serializer.errors
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        clean_message = serializer.validated_data['message']

        # 1. Persist the user message first so it is preserved even on LLM errors
        user_msg = ChatMessage.objects.create(
            conversation=conversation,
            sender_type=MessageSenderType.USER,
            content=clean_message
        )

        # 2. Auto-generate title if default
        if conversation.title == 'New Conversation':
            new_title = clean_message[:45].strip() + ("..." if len(clean_message) > 45 else "")
            conversation.title = new_title

        # 3. Retrieve limited recent conversation history window
        history_limit = getattr(settings, 'RAG_MAX_CONVERSATION_HISTORY', 10)
        recent_msgs = conversation.messages.exclude(id=user_msg.id).order_by('-created_at')[:history_limit]
        history = [{"role": m.sender_type.lower(), "content": m.content} for m in reversed(recent_msgs)]

        # 4. Generate grounded answer via RAGAnswerGenerationService
        result = RAGAnswerGenerationService.generate_answer(
            query=clean_message,
            user=request.user,
            conversation_history=history
        )

        if result.get('success'):
            assistant_msg = ChatMessage.objects.create(
                conversation=conversation,
                sender_type=MessageSenderType.ASSISTANT,
                content=result.get('answer', ''),
                grounded=result.get('grounded', False),
                insufficient_context=result.get('insufficient_context', False),
                sources=result.get('sources', []),
                model_name=result.get('model'),
                usage=result.get('usage', {})
            )

            conversation.last_message_at = timezone.now()
            conversation.save(update_fields=['title', 'last_message_at', 'updated_at'])

            return Response(
                {
                    "success": True,
                    "conversation_id": conversation.id,
                    "user_message": {
                        "id": user_msg.id,
                        "content": user_msg.content
                    },
                    "assistant_message": {
                        "id": assistant_msg.id,
                        "content": assistant_msg.content,
                        "grounded": assistant_msg.grounded,
                        "insufficient_context": assistant_msg.insufficient_context,
                        "sources": assistant_msg.sources,
                        "model_name": assistant_msg.model_name,
                        "usage": assistant_msg.usage
                    }
                },
                status=status.HTTP_200_OK
            )

        # 5. Handle LLM failure without saving a false assistant message
        error_code = result.get('error_code', 'LLM_ERROR')
        error_msg = result.get('error', 'Answer generation failed.')

        if error_code == 'RATE_LIMIT_EXCEEDED':
            status_code = status.HTTP_429_TOO_MANY_REQUESTS
        elif error_code == 'TIMEOUT':
            status_code = status.HTTP_504_GATEWAY_TIMEOUT
        elif error_code in ('MISSING_API_KEY', 'AUTH_FAILED', 'SDK_NOT_INSTALLED', 'VECTOR_STORE_UNAVAILABLE'):
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        elif error_code in ('EMPTY_RESPONSE', 'MODEL_NOT_FOUND'):
            status_code = status.HTTP_502_BAD_GATEWAY
        else:
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR

        return Response(
            {
                "success": False,
                "error": error_msg,
                "error_code": error_code,
                "conversation_id": conversation.id,
                "user_message": {
                    "id": user_msg.id,
                    "content": user_msg.content
                }
            },
            status=status_code
        )
