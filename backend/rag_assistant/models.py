import os
import uuid
from django.db import models
from django.conf import settings
from .validators import sanitize_filename


def rag_document_upload_path(instance, filename):
    """
    Secure isolated path generator for uploaded knowledge base documents.
    Prevents path traversal, overwrites, and direct predictable file URL enumeration.
    Format: media/rag_documents/<category>/<uuid>_<sanitized_name>
    """
    clean_name = sanitize_filename(filename)
    unique_id = uuid.uuid4().hex[:12]
    cat_dir = instance.category.lower() if instance.category else 'general'
    return os.path.join('rag_documents', cat_dir, f"{unique_id}_{clean_name}")


def rag_version_upload_path(instance, filename):
    """
    Secure path generator for archived historical versions of knowledge documents.
    Format: media/rag_documents/versions/doc_<doc_id>/v<num>_<uuid>_<sanitized_name>
    """
    clean_name = sanitize_filename(filename)
    unique_id = uuid.uuid4().hex[:8]
    doc_id = instance.document_id or 'unknown'
    return os.path.join(
        'rag_documents', 
        'versions', 
        f"doc_{doc_id}", 
        f"v{instance.version_number}_{unique_id}_{clean_name}"
    )


class DocumentCategory(models.TextChoices):
    COMMUNITY_DELIVERY_POLICIES = 'COMMUNITY_DELIVERY_POLICIES', 'Community Delivery Policies'
    PARCEL_HANDLING_PROCEDURES = 'PARCEL_HANDLING_PROCEDURES', 'Parcel Handling Procedures'
    PARCEL_PICKUP_INSTRUCTIONS = 'PARCEL_PICKUP_INSTRUCTIONS', 'Parcel Pickup Instructions'
    SECURITY_GUARD_GUIDELINES = 'SECURITY_GUARD_GUIDELINES', 'Security Guard Guidelines'
    RESIDENT_USER_MANUAL = 'RESIDENT_USER_MANUAL', 'Resident User Manual'
    ADMINISTRATOR_GUIDELINES = 'ADMINISTRATOR_GUIDELINES', 'Administrator Guidelines'
    FREQUENTLY_ASKED_QUESTIONS = 'FREQUENTLY_ASKED_QUESTIONS', 'Frequently Asked Questions'
    EMERGENCY_PRIORITY_PROCEDURES = 'EMERGENCY_PRIORITY_PROCEDURES', 'Emergency and Priority Procedures'


# Default role associations for categories (customizable by Admin per document)
CATEGORY_DEFAULT_ROLES = {
    DocumentCategory.COMMUNITY_DELIVERY_POLICIES: ['ADMIN', 'GUARD', 'RESIDENT'],
    DocumentCategory.PARCEL_HANDLING_PROCEDURES: ['ADMIN', 'GUARD'],
    DocumentCategory.PARCEL_PICKUP_INSTRUCTIONS: ['ADMIN', 'GUARD', 'RESIDENT'],
    DocumentCategory.SECURITY_GUARD_GUIDELINES: ['ADMIN', 'GUARD'],
    DocumentCategory.RESIDENT_USER_MANUAL: ['ADMIN', 'RESIDENT'],
    DocumentCategory.ADMINISTRATOR_GUIDELINES: ['ADMIN'],
    DocumentCategory.FREQUENTLY_ASKED_QUESTIONS: ['ADMIN', 'GUARD', 'RESIDENT'],
    DocumentCategory.EMERGENCY_PRIORITY_PROCEDURES: ['ADMIN', 'GUARD', 'RESIDENT'],
}


class DocumentStatus(models.TextChoices):
    ACTIVE = 'ACTIVE', 'Active'
    INACTIVE = 'INACTIVE', 'Inactive'
    ARCHIVED = 'ARCHIVED', 'Archived'


class ProcessingStatus(models.TextChoices):
    UPLOADED = 'UPLOADED', 'Uploaded'
    PROCESSING = 'PROCESSING', 'Processing'
    COMPLETED = 'COMPLETED', 'Completed'
    FAILED = 'FAILED', 'Failed'
    OCR_REQUIRED = 'OCR_REQUIRED', 'OCR Required'
    READY_FOR_CHUNKING = 'READY_FOR_CHUNKING', 'Ready for Chunking'


class EmbeddingStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending'
    PROCESSING = 'PROCESSING', 'Processing'
    COMPLETED = 'COMPLETED', 'Completed'
    FAILED = 'FAILED', 'Failed'
    PARTIAL = 'PARTIAL', 'Partial'


class KnowledgeDocument(models.Model):
    """
    Primary Knowledge Base Document catalog for GateVault RAG system.
    Tracks uploaded community policies, SOPs, resident guides, and administrative manuals.
    """
    title = models.CharField(max_length=255, db_index=True)
    description = models.TextField(blank=True, default='')
    category = models.CharField(
        max_length=60, 
        choices=DocumentCategory.choices, 
        db_index=True
    )
    file = models.FileField(upload_to=rag_document_upload_path)
    file_type = models.CharField(
        max_length=10, 
        choices=[('PDF', 'PDF'), ('DOCX', 'DOCX'), ('TXT', 'TXT')],
        db_index=True
    )
    file_size = models.PositiveIntegerField(help_text="File size in bytes")
    original_filename = models.CharField(max_length=255, blank=True)
    file_hash = models.CharField(
        max_length=64, 
        blank=True, 
        db_index=True, 
        help_text="SHA-256 integrity checksum"
    )

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_knowledge_docs'
    )
    
    # Role-Based Access List: e.g. ['ADMIN', 'GUARD', 'RESIDENT']
    allowed_roles = models.JSONField(
        default=list,
        help_text="User roles permitted to view and query this document"
    )

    status = models.CharField(
        max_length=20,
        choices=DocumentStatus.choices,
        default=DocumentStatus.ACTIVE,
        db_index=True
    )
    
    processing_status = models.CharField(
        max_length=30,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.UPLOADED,
        db_index=True
    )
    processing_error = models.TextField(blank=True, default='')
    total_chunks = models.PositiveIntegerField(default=0)
    extracted_chars = models.PositiveIntegerField(default=0)
    page_count = models.PositiveIntegerField(default=1)
    cleaned_text_preview = models.TextField(blank=True, default='', help_text="Truncated safe preview of cleaned text")
    processed_at = models.DateTimeField(null=True, blank=True)

    # Phase 3: ChromaDB Vector Embeddings Tracking
    embedding_status = models.CharField(
        max_length=20,
        choices=EmbeddingStatus.choices,
        default=EmbeddingStatus.PENDING,
        db_index=True
    )
    embedded_chunks = models.PositiveIntegerField(default=0)
    embedding_error = models.TextField(blank=True, default='')
    embedding_completed_at = models.DateTimeField(null=True, blank=True)

    version_count = models.PositiveIntegerField(default=1)
    
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Knowledge Document'
        verbose_name_plural = 'Knowledge Documents'
        indexes = [
            models.Index(fields=['category', 'status']),
            models.Index(fields=['status', 'created_at']),
        ]

    def __str__(self):
        return f"{self.title} [{self.get_category_display()}] ({self.status})"

    def is_role_permitted(self, role: str) -> bool:
        """
        Check if a given GateVault role string is allowed access.
        Admins always have full access.
        """
        if role == 'ADMIN':
            return True
        return bool(self.allowed_roles and role in self.allowed_roles)

    @classmethod
    def get_default_roles_for_category(cls, category: str):
        return CATEGORY_DEFAULT_ROLES.get(category, ['ADMIN'])


class KnowledgeDocumentVersion(models.Model):
    """
    Historical version tracker for audited knowledge base updates.
    """
    document = models.ForeignKey(
        KnowledgeDocument,
        on_delete=models.CASCADE,
        related_name='versions'
    )
    version_number = models.PositiveIntegerField(default=1)
    file = models.FileField(upload_to=rag_version_upload_path)
    file_size = models.PositiveIntegerField()
    file_hash = models.CharField(max_length=64, blank=True)
    
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_knowledge_doc_versions'
    )
    
    processing_status = models.CharField(
        max_length=30,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.READY_FOR_CHUNKING
    )
    change_summary = models.CharField(max_length=255, blank=True, default='')

    class Meta:
        ordering = ['-version_number']
        unique_together = ('document', 'version_number')
        verbose_name = 'Knowledge Document Version'
        verbose_name_plural = 'Knowledge Document Versions'

    def __str__(self):
        return f"{self.document.title} - v{self.version_number}"


class KnowledgeChunk(models.Model):
    """
    Foundation storage for document text chunks.
    Prepared for Phase 2 chunking and Phase 3 vector embeddings.
    Embeddings are NOT stored in Phase 1.
    """
    document = models.ForeignKey(
        KnowledgeDocument,
        on_delete=models.CASCADE,
        related_name='chunks'
    )
    document_version = models.ForeignKey(
        KnowledgeDocumentVersion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chunks'
    )
    chunk_text = models.TextField()
    chunk_index = models.PositiveIntegerField(default=0)
    page_number = models.IntegerField(null=True, blank=True, help_text="1-based page number (for PDFs)")
    token_count = models.PositiveIntegerField(default=0, help_text="Estimated token count")
    char_count = models.PositiveIntegerField(default=0, help_text="Character length of chunk")
    metadata = models.JSONField(default=dict, blank=True)

    # Phase 3: ChromaDB Vector Embeddings Tracking
    embedding_status = models.CharField(
        max_length=20,
        choices=EmbeddingStatus.choices,
        default=EmbeddingStatus.PENDING,
        db_index=True
    )
    embedding_model = models.CharField(max_length=100, default='all-MiniLM-L6-v2', blank=True)
    embedding_dimension = models.PositiveIntegerField(default=384, null=True, blank=True)
    embedded_at = models.DateTimeField(null=True, blank=True)
    vector_id = models.CharField(max_length=120, blank=True, null=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['document', 'chunk_index']
        unique_together = ('document', 'chunk_index')
        verbose_name = 'Knowledge Chunk'
        verbose_name_plural = 'Knowledge Chunks'
        indexes = [
            models.Index(fields=['document', 'chunk_index']),
            models.Index(fields=['document', 'page_number']),
            models.Index(fields=['document', 'embedding_status']),
            models.Index(fields=['vector_id']),
        ]

    def __str__(self):
        return f"Chunk {self.chunk_index} of {self.document.title}"

    def generate_vector_id(self) -> str:
        """Returns deterministic ChromaDB vector identifier: document_<doc_id>_chunk_<chunk_index>"""
        return f"document_{self.document_id}_chunk_{self.chunk_index}"


class ConversationStatus(models.TextChoices):
    ACTIVE = 'ACTIVE', 'Active'
    ARCHIVED = 'ARCHIVED', 'Archived'


class MessageSenderType(models.TextChoices):
    USER = 'USER', 'User'
    ASSISTANT = 'ASSISTANT', 'Assistant'


class ChatConversation(models.Model):
    """
    RAG Assistant Conversation session (Phase 4, Chunk 4).
    Enforces strict single-user ownership. Never accessible across users (even Admins).
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='rag_conversations',
        db_index=True
    )
    title = models.CharField(max_length=255, default='New Conversation', db_index=True)
    status = models.CharField(
        max_length=20,
        choices=ConversationStatus.choices,
        default=ConversationStatus.ACTIVE,
        db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)

    class Meta:
        ordering = ['-updated_at']
        verbose_name = 'Chat Conversation'
        verbose_name_plural = 'Chat Conversations'
        indexes = [
            models.Index(fields=['user', '-updated_at']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f"Conversation #{self.id} ({self.title}) - User: {self.user_id}"


class ChatMessage(models.Model):
    """
    Individual chat message within a ChatConversation session (Phase 4, Chunk 4).
    Persists user queries and grounded assistant answers with citations.
    """
    conversation = models.ForeignKey(
        ChatConversation,
        on_delete=models.CASCADE,
        related_name='messages',
        db_index=True
    )
    sender_type = models.CharField(
        max_length=15,
        choices=MessageSenderType.choices,
        db_index=True
    )
    content = models.TextField()
    grounded = models.BooleanField(default=False)
    insufficient_context = models.BooleanField(default=False)
    sources = models.JSONField(default=list, blank=True)
    model_name = models.CharField(max_length=100, null=True, blank=True)
    usage = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['created_at']
        verbose_name = 'Chat Message'
        verbose_name_plural = 'Chat Messages'
        indexes = [
            models.Index(fields=['conversation', 'created_at']),
        ]

    def __str__(self):
        return f"Message #{self.id} [{self.sender_type}] in Conv #{self.conversation_id}"
