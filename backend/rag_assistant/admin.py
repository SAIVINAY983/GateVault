from django.contrib import admin
from .models import KnowledgeDocument, KnowledgeDocumentVersion, KnowledgeChunk


class KnowledgeDocumentVersionInline(admin.TabularInline):
    model = KnowledgeDocumentVersion
    extra = 0
    readonly_fields = ('version_number', 'file_size', 'file_hash', 'uploaded_at', 'uploaded_by')


class KnowledgeChunkInline(admin.TabularInline):
    model = KnowledgeChunk
    extra = 0
    fields = ('chunk_index', 'chunk_text', 'created_at')
    readonly_fields = ('created_at',)


@admin.register(KnowledgeDocument)
class KnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'category', 'file_type', 'file_size', 'status', 'processing_status', 'uploaded_by', 'created_at')
    list_filter = ('category', 'status', 'processing_status', 'file_type', 'created_at')
    search_fields = ('title', 'description', 'original_filename', 'file_hash')
    readonly_fields = ('file_size', 'file_hash', 'file_type', 'original_filename', 'created_at', 'updated_at')
    inlines = [KnowledgeDocumentVersionInline, KnowledgeChunkInline]


@admin.register(KnowledgeDocumentVersion)
class KnowledgeDocumentVersionAdmin(admin.ModelAdmin):
    list_display = ('id', 'document', 'version_number', 'file_size', 'uploaded_at', 'uploaded_by', 'processing_status')
    list_filter = ('processing_status', 'uploaded_at')
    search_fields = ('document__title', 'change_summary')


@admin.register(KnowledgeChunk)
class KnowledgeChunkAdmin(admin.ModelAdmin):
    list_display = ('id', 'document', 'chunk_index', 'created_at')
    list_filter = ('created_at',)
    search_fields = ('document__title', 'chunk_text')
