"""
GateVault Local Embedding Worker Management Command (Phase 2A - Zero-Budget Hybrid Architecture)

Runs locally on the developer's laptop to offload heavy SentenceTransformer embedding generation
from Render Free cloud web processes. Generates 384-dimensional cosine-normalized vectors using
sentence-transformers/all-MiniLM-L6-v2 and upserts them idempotently into ChromaDB.

Usage:
    python manage.py process_embeddings_worker [--batch-size 16] [--limit 100] [--retry-failed] [--dry-run]
"""

import sys
import time
import signal
import logging
from typing import List, Dict, Any, Optional

from django.core.management.base import BaseCommand
from django.utils import timezone
from django.db import transaction

from rag_assistant.models import (
    KnowledgeDocument,
    KnowledgeChunk,
    DocumentStatus,
    ProcessingStatus,
    EmbeddingStatus,
)
from rag_assistant.services.embedding_service import EmbeddingService
from rag_assistant.services.vector_store import VectorStoreService

logger = logging.getLogger('rag_assistant.worker')


class Command(BaseCommand):
    help = (
        "GateVault Local Embedding Worker: Generates all-MiniLM-L6-v2 embeddings locally "
        "for pending knowledge chunks and syncs them into ChromaDB."
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stop_requested = False

    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-size',
            type=int,
            default=16,
            help='Number of chunks to embed per PyTorch inference forward pass (default: 16, ideal for 8GB RAM).'
        )
        parser.add_argument(
            '--limit',
            type=int,
            default=0,
            help='Maximum number of chunks to process in this run (0 for unlimited, default: 0).'
        )
        parser.add_argument(
            '--document-id',
            type=int,
            default=None,
            help='Restrict processing to chunks belonging to a specific KnowledgeDocument ID.'
        )
        parser.add_argument(
            '--retry-failed',
            action='store_true',
            default=False,
            help='Include chunks and documents previously marked with FAILED embedding status.'
        )
        parser.add_argument(
            '--force',
            action='store_true',
            default=False,
            help='Force re-embedding of chunks even if already COMPLETED.'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            default=False,
            help='Inspect and report eligible pending documents and chunks without computing embeddings.'
        )
        parser.add_argument(
            '--continuous',
            action='store_true',
            default=False,
            help='Run worker continuously in a loop, polling for newly extracted chunks.'
        )
        parser.add_argument(
            '--poll-interval',
            type=int,
            default=10,
            help='Seconds to sleep between polling cycles when running in --continuous mode (default: 10).'
        )

    def handle(self, *args, **options):
        # Register graceful signal handlers for safe shutdown
        signal.signal(signal.SIGINT, self._handle_exit_signal)
        signal.signal(signal.SIGTERM, self._handle_exit_signal)

        batch_size = options['batch_size']
        limit = options['limit']
        doc_id = options['document_id']
        retry_failed = options['retry_failed']
        force = options['force']
        dry_run = options['dry_run']
        continuous = options['continuous']
        poll_interval = options['poll_interval']

        self.stdout.write(self.style.MIGRATE_HEADING("=" * 68))
        self.stdout.write(self.style.MIGRATE_HEADING("   GateVault Local Embedding Worker (Zero-Budget Architecture)   "))
        self.stdout.write(self.style.MIGRATE_HEADING("=" * 68))
        self.stdout.write(f"Model: {EmbeddingService.MODEL_NAME} (384 dimensions, cosine distance)")
        self.stdout.write(f"Batch size: {batch_size} | Retry failed: {retry_failed} | Dry-run: {dry_run}")
        if doc_id:
            self.stdout.write(f"Filter: Specific Document ID = {doc_id}")
        self.stdout.write("-" * 68)

        # Check local sentence-transformers availability
        if not dry_run and not EmbeddingService.is_local_model_available():
            self.stderr.write(self.style.ERROR(
                "ERROR: sentence-transformers is not available in this Python environment.\n"
                "Please run this command on your local Windows laptop where torch and "
                "sentence-transformers are installed."
            ))
            sys.exit(1)

        while not self.stop_requested:
            processed_count = self._run_single_pass(
                batch_size=batch_size,
                limit=limit,
                doc_id=doc_id,
                retry_failed=retry_failed,
                force=force,
                dry_run=dry_run
            )

            if not continuous or dry_run or self.stop_requested:
                break

            if processed_count == 0:
                self.stdout.write(f"No pending chunks. Sleeping for {poll_interval}s... (Ctrl+C to stop)")
                time.sleep(poll_interval)

        self.stdout.write(self.style.SUCCESS("\nEmbedding worker shutdown complete."))

    def _handle_exit_signal(self, signum, frame):
        self.stdout.write(self.style.WARNING("\n[SIGINT/SIGTERM] Stopping worker gracefully after current batch..."))
        self.stop_requested = True

    def _run_single_pass(
        self,
        batch_size: int,
        limit: int,
        doc_id: Optional[int],
        retry_failed: bool,
        force: bool,
        dry_run: bool
    ) -> int:
        """Executes a single processing pass across all eligible documents and chunks."""
        # 1. Query eligible active documents that have completed Phase 2 text extraction
        doc_qs = KnowledgeDocument.objects.filter(
            status=DocumentStatus.ACTIVE,
            processing_status=ProcessingStatus.COMPLETED
        )

        if doc_id:
            doc_qs = doc_qs.filter(id=doc_id)

        target_statuses = [EmbeddingStatus.PENDING]
        if retry_failed:
            target_statuses.append(EmbeddingStatus.FAILED)

        # 2. Query eligible chunks
        chunk_qs = KnowledgeChunk.objects.filter(
            document__in=doc_qs
        )
        if not force:
            chunk_qs = chunk_qs.filter(embedding_status__in=target_statuses)

        chunk_qs = chunk_qs.select_related('document').order_by('document_id', 'chunk_index')

        total_eligible = chunk_qs.count()
        if total_eligible == 0:
            return 0

        self.stdout.write(self.style.NOTICE(f"Found {total_eligible} eligible chunk(s) across matching active documents."))

        if dry_run:
            self._report_dry_run(chunk_qs)
            return total_eligible

        effective_limit = limit if limit > 0 else total_eligible
        chunks_to_process = list(chunk_qs[:effective_limit])
        processed_total = 0
        error_total = 0

        start_time = time.time()

        for start_idx in range(0, len(chunks_to_process), batch_size):
            if self.stop_requested:
                self.stdout.write(self.style.WARNING("Worker halt requested. Exiting batch loop."))
                break

            batch = chunks_to_process[start_idx:start_idx + batch_size]
            batch_num = (start_idx // batch_size) + 1
            total_batches = (len(chunks_to_process) + batch_size - 1) // batch_size

            self.stdout.write(f"Processing batch {batch_num}/{total_batches} ({len(batch)} chunks)...", ending=" ")

            success = self._process_chunk_batch(batch)
            if success:
                processed_total += len(batch)
                self.stdout.write(self.style.SUCCESS("DONE"))
            else:
                error_total += len(batch)
                self.stdout.write(self.style.ERROR("FAILED"))

        elapsed = time.time() - start_time
        self.stdout.write("-" * 68)
        self.stdout.write(self.style.SUCCESS(
            f"Pass summary: {processed_total} chunk(s) embedded in {elapsed:.2f}s "
            f"({(processed_total / elapsed):.1f} chunks/sec). Errors: {error_total}."
        ))

        # Re-calculate and update document-level embedding statuses
        affected_doc_ids = set(c.document_id for c in chunks_to_process[:processed_total])
        self._update_documents_status(affected_doc_ids)

        return processed_total

    def _process_chunk_batch(self, batch: List[KnowledgeChunk]) -> bool:
        """Processes a single batch of chunks: generates embeddings and upserts into ChromaDB."""
        try:
            texts = [c.chunk_text for c in batch]
            embeddings = EmbeddingService.embed_batch(texts)

            if len(embeddings) != len(batch):
                raise ValueError(f"Embedding count ({len(embeddings)}) != chunk count ({len(batch)})")

            # Prepare ChromaDB payloads
            ids = []
            documents = []
            metadatas = []

            for chunk, emb in zip(batch, embeddings):
                vector_id = chunk.vector_id or chunk.generate_vector_id()
                doc = chunk.document

                roles_list = doc.allowed_roles or []
                metadata = {
                    'document_id': int(doc.id),
                    'chunk_id': int(chunk.id),
                    'chunk_index': int(chunk.chunk_index),
                    'document_title': str(doc.title)[:200],
                    'document_category': str(doc.category),
                    'allowed_roles': ','.join(roles_list) if roles_list else '',
                    'role_admin': 1 if 'ADMIN' in roles_list else 0,
                    'role_guard': 1 if 'GUARD' in roles_list else 0,
                    'role_resident': 1 if 'RESIDENT' in roles_list else 0,
                    'page_number': int(chunk.page_number or 1),
                    'char_count': int(chunk.char_count or len(chunk.chunk_text)),
                    'created_at': chunk.created_at.isoformat() if chunk.created_at else ''
                }

                ids.append(vector_id)
                documents.append(chunk.chunk_text)
                metadatas.append(metadata)

            # Upsert into ChromaDB vector store
            VectorStoreService.upsert_chunks(
                ids=ids,
                embeddings=embeddings,
                documents=documents,
                metadatas=metadatas
            )

            # Update database records atomically
            now = timezone.now()
            with transaction.atomic():
                for chunk, vector_id in zip(batch, ids):
                    chunk.embedding_status = EmbeddingStatus.COMPLETED
                    chunk.embedding_model = EmbeddingService.MODEL_NAME
                    chunk.embedding_dimension = EmbeddingService.EXPECTED_DIMENSION
                    chunk.embedded_at = now
                    chunk.vector_id = vector_id
                    chunk.save(update_fields=[
                        'embedding_status',
                        'embedding_model',
                        'embedding_dimension',
                        'embedded_at',
                        'vector_id'
                    ])

            return True

        except Exception as exc:
            logger.error(f"Failed processing chunk batch: {str(exc)}", exc_info=True)
            now = timezone.now()
            # Mark chunks as failed so they can be identified and retried
            with transaction.atomic():
                for chunk in batch:
                    chunk.embedding_status = EmbeddingStatus.FAILED
                    chunk.save(update_fields=['embedding_status'])
            return False

    def _update_documents_status(self, document_ids: set):
        """Updates document-level embedding counts and completed statuses."""
        now = timezone.now()
        for doc_id in document_ids:
            try:
                doc = KnowledgeDocument.objects.get(id=doc_id)
                total = doc.chunks.count()
                completed = doc.chunks.filter(embedding_status=EmbeddingStatus.COMPLETED).count()
                failed = doc.chunks.filter(embedding_status=EmbeddingStatus.FAILED).count()

                doc.embedded_chunks = completed
                if completed == total and total > 0:
                    doc.embedding_status = EmbeddingStatus.COMPLETED
                    doc.embedding_completed_at = now
                    doc.embedding_error = ""
                elif failed > 0:
                    doc.embedding_status = EmbeddingStatus.PARTIAL if completed > 0 else EmbeddingStatus.FAILED
                else:
                    doc.embedding_status = EmbeddingStatus.PROCESSING

                doc.save(update_fields=['embedded_chunks', 'embedding_status', 'embedding_completed_at', 'embedding_error'])
            except Exception as e:
                logger.warning(f"Error updating status for document {doc_id}: {str(e)}")

    def _report_dry_run(self, chunk_qs):
        """Formats dry-run audit report of pending chunks."""
        self.stdout.write(self.style.MIGRATE_LABEL("\n[DRY RUN AUDIT PREVIEW]"))
        doc_map = {}
        for c in chunk_qs:
            doc_map.setdefault(c.document, []).append(c)

        for doc, chunks in doc_map.items():
            self.stdout.write(
                f"- Document #{doc.id}: '{doc.title}' ({doc.category}) | "
                f"Status: {doc.status} | Chunks to embed: {len(chunks)}"
            )
        self.stdout.write(self.style.NOTICE(f"\nDry-run complete. Total eligible: {chunk_qs.count()} chunks. (No changes made)"))
