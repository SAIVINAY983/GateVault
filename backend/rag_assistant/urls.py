from django.urls import path
from .views import (
    KnowledgeDocumentListAPIView,
    KnowledgeDocumentUploadAPIView,
    KnowledgeDocumentDetailAPIView,
    KnowledgeDocumentDownloadAPIView,
    KnowledgeDocumentProcessAPIView,
    KnowledgeDocumentProcessingStatusAPIView,
    KnowledgeDocumentChunksAPIView,
    KnowledgeDocumentPreviewAPIView,
    DocumentCategoriesAPIView,
    KnowledgeBaseStatusAPIView,
    KnowledgeEmbeddingsGenerateAPIView,
    KnowledgeDocumentEmbedAPIView,
    KnowledgeDocumentEmbeddingStatusAPIView,
    KnowledgeEmbeddingsStatusAPIView,
    KnowledgeSemanticSearchAPIView,
    KnowledgeEmbeddingsReconciliationAPIView,
    LLMTestAPIView,
    RAGRetrieveAPIView,
    RAGAskAPIView,
    ChatConversationListCreateAPIView,
    ChatConversationDetailAPIView,
    ChatConversationArchiveAPIView,
    ChatMessageListCreateAPIView,
)

urlpatterns = [
    # Document management
    path('documents/', KnowledgeDocumentListAPIView.as_view(), name='rag-document-list'),
    path('documents/upload/', KnowledgeDocumentUploadAPIView.as_view(), name='rag-document-upload'),
    path('documents/<int:pk>/', KnowledgeDocumentDetailAPIView.as_view(), name='rag-document-detail'),
    path('documents/<int:pk>/download/', KnowledgeDocumentDownloadAPIView.as_view(), name='rag-document-download'),
    
    # Phase 2 Processing & Extraction
    path('documents/<int:pk>/process/', KnowledgeDocumentProcessAPIView.as_view(), name='rag-document-process'),
    path('documents/<int:pk>/processing-status/', KnowledgeDocumentProcessingStatusAPIView.as_view(), name='rag-document-status'),
    path('documents/<int:pk>/chunks/', KnowledgeDocumentChunksAPIView.as_view(), name='rag-document-chunks'),
    path('documents/<int:pk>/preview/', KnowledgeDocumentPreviewAPIView.as_view(), name='rag-document-preview'),

    # Phase 3 Embeddings & ChromaDB Vector Store
    path('embeddings/generate/', KnowledgeEmbeddingsGenerateAPIView.as_view(), name='rag-embeddings-generate'),
    path('documents/<int:pk>/embed/', KnowledgeDocumentEmbedAPIView.as_view(), name='rag-document-embed'),
    path('documents/<int:pk>/embedding-status/', KnowledgeDocumentEmbeddingStatusAPIView.as_view(), name='rag-document-embedding-status'),
    path('embeddings/status/', KnowledgeEmbeddingsStatusAPIView.as_view(), name='rag-embeddings-status'),
    path('embeddings/reconciliation/', KnowledgeEmbeddingsReconciliationAPIView.as_view(), name='rag-embeddings-reconciliation'),
    path('search/', KnowledgeSemanticSearchAPIView.as_view(), name='rag-semantic-search'),

    # Phase 4 Chunk 1: LLM Connectivity Test
    path('llm/test/', LLMTestAPIView.as_view(), name='rag-llm-test'),

    # Phase 4 Chunk 2: RAG Retrieval Pipeline
    path('retrieve/', RAGRetrieveAPIView.as_view(), name='rag-retrieve'),

    # Phase 4 Chunk 3: Grounded Answer Generation
    path('ask/', RAGAskAPIView.as_view(), name='rag-ask'),

    # Phase 4 Chunk 4: Secure Chat Backend & Conversation Management
    path('conversations/', ChatConversationListCreateAPIView.as_view(), name='rag-conversation-list'),
    path('conversations/<int:pk>/', ChatConversationDetailAPIView.as_view(), name='rag-conversation-detail'),
    path('conversations/<int:pk>/archive/', ChatConversationArchiveAPIView.as_view(), name='rag-conversation-archive'),
    path('conversations/<int:pk>/messages/', ChatMessageListCreateAPIView.as_view(), name='rag-conversation-messages'),

    # Metadata & Status
    path('categories/', DocumentCategoriesAPIView.as_view(), name='rag-categories'),
    path('knowledge-base/status/', KnowledgeBaseStatusAPIView.as_view(), name='rag-status'),
]
