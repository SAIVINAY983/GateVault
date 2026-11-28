from rest_framework import serializers
from django.conf import settings
from django.db import transaction
from .models import (
    KnowledgeDocument, 
    KnowledgeDocumentVersion, 
    KnowledgeChunk, 
    DocumentCategory, 
    DocumentStatus,
    ProcessingStatus,
    CATEGORY_DEFAULT_ROLES,
    ChatConversation,
    ChatMessage,
    ConversationStatus,
    MessageSenderType,
)
from .validators import validate_knowledge_document_file, sanitize_filename


class KnowledgeDocumentVersionSerializer(serializers.ModelSerializer):
    uploaded_by_username = serializers.CharField(source='uploaded_by.username', read_only=True)

    class Meta:
        model = KnowledgeDocumentVersion
        fields = [
            'id',
            'version_number',
            'file_size',
            'file_hash',
            'uploaded_at',
            'uploaded_by_username',
            'processing_status',
            'change_summary',
        ]
        read_only_fields = fields


class KnowledgeChunkSerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeChunk
        fields = [
            'id',
            'chunk_index',
            'page_number',
            'token_count',
            'char_count',
            'chunk_text',
            'metadata',
            'embedding_status',
            'embedding_model',
            'embedding_dimension',
            'embedded_at',
            'vector_id',
            'created_at',
        ]
        read_only_fields = fields


class KnowledgeDocumentSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(source='get_category_display', read_only=True)
    uploaded_by_username = serializers.CharField(source='uploaded_by.username', read_only=True)
    file_url = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = KnowledgeDocument
        fields = [
            'id',
            'title',
            'description',
            'category',
            'category_display',
            'file_type',
            'file_size',
            'original_filename',
            'file_hash',
            'uploaded_by_username',
            'allowed_roles',
            'status',
            'processing_status',
            'processing_error',
            'total_chunks',
            'extracted_chars',
            'page_count',
            'cleaned_text_preview',
            'processed_at',
            'embedding_status',
            'embedded_chunks',
            'embedding_error',
            'embedding_completed_at',
            'version_count',
            'created_at',
            'updated_at',
            'file_url',
            'download_url',
        ]
        read_only_fields = [
            'id', 
            'file_type', 
            'file_size', 
            'original_filename', 
            'file_hash', 
            'uploaded_by_username', 
            'processing_error',
            'total_chunks',
            'extracted_chars',
            'page_count',
            'cleaned_text_preview',
            'processed_at',
            'embedding_status',
            'embedded_chunks',
            'embedding_error',
            'embedding_completed_at',
            'version_count', 
            'created_at', 
            'updated_at',
            'file_url',
            'download_url',
        ]

    def get_file_url(self, obj):
        # We route file access via the authenticated download endpoint to prevent direct unauthorized access
        return f"/api/rag/documents/{obj.id}/download/"

    def get_download_url(self, obj):
        return f"/api/rag/documents/{obj.id}/download/"


class KnowledgeDocumentUploadSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255, required=True)
    description = serializers.CharField(required=False, allow_blank=True, default='')
    category = serializers.ChoiceField(choices=DocumentCategory.choices, required=True)
    allowed_roles = serializers.ListField(
        child=serializers.ChoiceField(choices=['ADMIN', 'GUARD', 'RESIDENT']),
        required=False,
        default=list
    )
    file = serializers.FileField(required=True)

    def validate_title(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Document title cannot be blank.")
        return cleaned

    def validate_allowed_roles(self, value):
        valid_roles = {'ADMIN', 'GUARD', 'RESIDENT'}
        cleaned = list(set(value))
        # Ensure 'ADMIN' is always permitted
        if 'ADMIN' not in cleaned:
            cleaned.append('ADMIN')
        for r in cleaned:
            if r not in valid_roles:
                raise serializers.ValidationError(f"Invalid role '{r}'. Valid roles are: ADMIN, GUARD, RESIDENT.")
        return cleaned

    def validate_file(self, value):
        # Deep inspection and integrity validation
        validated_meta = validate_knowledge_document_file(value)
        # Attach validated metadata to the file instance for use in create()
        value._validated_meta = validated_meta
        return value

    def create(self, validated_data):
        file_obj = validated_data['file']
        meta = getattr(file_obj, '_validated_meta', {})
        user = self.context['request'].user
        category = validated_data['category']

        allowed_roles = validated_data.get('allowed_roles') or []
        if not allowed_roles:
            allowed_roles = KnowledgeDocument.get_default_roles_for_category(category)

        with transaction.atomic():
            document = KnowledgeDocument.objects.create(
                title=validated_data['title'],
                description=validated_data.get('description', ''),
                category=category,
                file=file_obj,
                file_type=meta.get('format', 'TXT'),
                file_size=meta.get('size', file_obj.size),
                original_filename=meta.get('sanitized_name', sanitize_filename(file_obj.name)),
                file_hash=meta.get('hash', ''),
                uploaded_by=user,
                allowed_roles=allowed_roles,
                status=DocumentStatus.ACTIVE,
                processing_status=ProcessingStatus.READY_FOR_CHUNKING,
                version_count=1
            )

            # Create initial version snapshot
            KnowledgeDocumentVersion.objects.create(
                document=document,
                version_number=1,
                file=document.file,
                file_size=document.file_size,
                file_hash=document.file_hash,
                uploaded_by=user,
                processing_status=ProcessingStatus.READY_FOR_CHUNKING,
                change_summary="Initial document upload"
            )

        return document


class KnowledgeDocumentUpdateSerializer(serializers.ModelSerializer):
    """
    Allows updating metadata and optionally replacing the document file (which triggers version increment).
    """
    file = serializers.FileField(required=False, write_only=True)
    change_summary = serializers.CharField(max_length=255, required=False, write_only=True, default='Updated metadata')

    class Meta:
        model = KnowledgeDocument
        fields = [
            'title',
            'description',
            'category',
            'allowed_roles',
            'status',
            'file',
            'change_summary',
        ]

    def validate_title(self, value):
        cleaned = value.strip()
        if not cleaned:
            raise serializers.ValidationError("Document title cannot be blank.")
        return cleaned

    def validate_allowed_roles(self, value):
        valid_roles = {'ADMIN', 'GUARD', 'RESIDENT'}
        cleaned = list(set(value))
        if 'ADMIN' not in cleaned:
            cleaned.append('ADMIN')
        for r in cleaned:
            if r not in valid_roles:
                raise serializers.ValidationError(f"Invalid role '{r}'. Valid roles are: ADMIN, GUARD, RESIDENT.")
        return cleaned

    def validate_file(self, value):
        if value:
            validated_meta = validate_knowledge_document_file(value)
            value._validated_meta = validated_meta
        return value

    def update(self, instance, validated_data):
        new_file = validated_data.pop('file', None)
        change_summary = validated_data.pop('change_summary', 'Document updated')
        user = self.context['request'].user

        with transaction.atomic():
            for attr, val in validated_data.items():
                setattr(instance, attr, val)

            if new_file:
                meta = getattr(new_file, '_validated_meta', {})
                instance.file = new_file
                instance.file_type = meta.get('format', 'TXT')
                instance.file_size = meta.get('size', new_file.size)
                instance.original_filename = meta.get('sanitized_name', sanitize_filename(new_file.name))
                instance.file_hash = meta.get('hash', '')
                instance.version_count += 1
                instance.processing_status = ProcessingStatus.READY_FOR_CHUNKING

                KnowledgeDocumentVersion.objects.create(
                    document=instance,
                    version_number=instance.version_count,
                    file=instance.file,
                    file_size=instance.file_size,
                    file_hash=instance.file_hash,
                    uploaded_by=user,
                    processing_status=ProcessingStatus.READY_FOR_CHUNKING,
                    change_summary=change_summary
                )

            instance.save()

        return instance


class SemanticSearchQuerySerializer(serializers.Serializer):
    """
    Serializer for semantic knowledge search queries.
    Validates query string, bounds top_k, and validates optional category filter.
    """
    query = serializers.CharField(
        max_length=1000, 
        min_length=2, 
        required=True,
        error_messages={
            'blank': 'Search query cannot be empty.',
            'min_length': 'Search query must be at least 2 characters long.',
            'max_length': 'Search query cannot exceed 1,000 characters.'
        }
    )
    top_k = serializers.IntegerField(
        default=5, 
        min_value=1, 
        max_value=30, 
        required=False
    )
    category = serializers.ChoiceField(
        choices=DocumentCategory.choices, 
        required=False, 
        allow_null=True
    )
    min_similarity = serializers.FloatField(
        default=0.0, 
        min_value=0.0, 
        max_value=1.0, 
        required=False
    )


class LLMTestPromptSerializer(serializers.Serializer):
    """
    Serializer for LLM connectivity test requests (Phase 4, Chunk 1).
    Validates message prompt presence and bounds length.
    """
    message = serializers.CharField(
        max_length=4000,
        min_length=1,
        required=True,
        trim_whitespace=True,
        error_messages={
            'blank': 'Message prompt cannot be empty.',
            'required': 'Message field is required.',
            'max_length': 'Message cannot exceed 4,000 characters.'
        }
    )


class RAGRetrieveQuerySerializer(serializers.Serializer):
    """
    Serializer for RAG retrieval requests (Phase 4, Chunk 2).
    Validates query text bounds and optional top_k.
    Ignores and rejects any user-supplied role overrides.
    """
    query = serializers.CharField(
        max_length=1000,
        min_length=1,
        required=True,
        trim_whitespace=True,
        error_messages={
            'blank': 'Search query cannot be empty or whitespace-only.',
            'required': 'Query field is required.',
            'max_length': 'Search query cannot exceed 1,000 characters.'
        }
    )
    top_k = serializers.IntegerField(
        default=5,
        min_value=1,
        max_value=30,
        required=False
    )


class RAGAskQuerySerializer(serializers.Serializer):
    """
    Serializer for RAG question/answer-generation requests (Phase 4, Chunk 3).
    Validates question query text bounds (1-1,000 characters).
    Ignores and rejects any user-supplied role overrides.
    """
    query = serializers.CharField(
        max_length=1000,
        min_length=1,
        required=True,
        trim_whitespace=True,
        error_messages={
            'blank': 'Question query cannot be empty or whitespace-only.',
            'required': 'Query field is required.',
            'max_length': 'Question query cannot exceed 1,000 characters.'
        }
    )
    top_k = serializers.IntegerField(
        default=5,
        min_value=1,
        max_value=30,
        required=False
    )


class ChatConversationSerializer(serializers.ModelSerializer):
    """
    Serializer for ChatConversation metadata (Phase 4, Chunk 4).
    Omits message bodies for fast paginated listing.
    """
    messages_count = serializers.IntegerField(source='messages.count', read_only=True)

    class Meta:
        model = ChatConversation
        fields = [
            'id',
            'title',
            'status',
            'messages_count',
            'created_at',
            'updated_at',
            'last_message_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'last_message_at', 'messages_count']


class ChatConversationCreateSerializer(serializers.Serializer):
    """
    Serializer for creating a new ChatConversation session.
    Title is optional; defaults to 'New Conversation'.
    """
    title = serializers.CharField(
        max_length=255,
        required=False,
        default='New Conversation',
        allow_blank=True,
        trim_whitespace=True
    )


class ChatMessageSerializer(serializers.ModelSerializer):
    """
    Serializer for ChatMessage details including source citations.
    """
    class Meta:
        model = ChatMessage
        fields = [
            'id',
            'sender_type',
            'content',
            'grounded',
            'insufficient_context',
            'sources',
            'model_name',
            'usage',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class ChatSendMessageSerializer(serializers.Serializer):
    """
    Serializer for posting a new user message to a conversation.
    """
    message = serializers.CharField(
        max_length=getattr(settings, 'RAG_MAX_MESSAGE_LENGTH', 1000),
        min_length=1,
        required=True,
        trim_whitespace=True,
        error_messages={
            'blank': 'Message cannot be empty or whitespace-only.',
            'required': 'Message field is required.',
            'max_length': f'Message cannot exceed {getattr(settings, "RAG_MAX_MESSAGE_LENGTH", 1000)} characters.'
        }
    )
