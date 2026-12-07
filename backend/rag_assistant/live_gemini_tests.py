"""
Optional Live Google Gemini Integration Tests (Phase 2C.3I).

These tests are intentionally placed outside Django's default `test*.py` discovery
pattern and gated by `RUN_LIVE_GEMINI_TESTS=True` so normal deterministic
regression runs (`manage.py test`, `manage.py test rag_assistant`) never make
live external Gemini API calls.

Run explicitly (no-network skip check):
    .\\venv\\Scripts\\python.exe manage.py test rag_assistant.live_gemini_tests

Run live against external Gemini API:
    $env:RUN_LIVE_GEMINI_TESTS="True"; .\\venv\\Scripts\\python.exe manage.py test rag_assistant.live_gemini_tests
"""

import os
import unittest

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from .models import DocumentCategory, DocumentStatus, EmbeddingStatus, KnowledgeChunk, KnowledgeDocument, ProcessingStatus
from .services.embedding_service import EmbeddingService
from .services.llm_service import GeminiLLMService
from .services.vector_store import VectorStoreService

User = get_user_model()


def _live_gemini_opted_in() -> bool:
    return os.environ.get('RUN_LIVE_GEMINI_TESTS', '').strip().lower() in ('1', 'true', 'yes')


def _get_configured_gemini_key() -> str:
    return (os.getenv('GEMINI_API_KEY') or getattr(settings, 'GEMINI_API_KEY', '') or '').strip()


def _has_genuine_gemini_key(key: str) -> bool:
    return bool(key) and not key.startswith('your_') and len(key) >= 30


@tag('live_gemini')
@unittest.skipUnless(
    _live_gemini_opted_in(),
    "Live Gemini integration tests are opt-in. Set RUN_LIVE_GEMINI_TESTS=True to run.",
)
class GeminiLLMServiceLiveIntegrationTestCase(APITestCase):
    """Explicit opt-in live test for GeminiLLMService.generate_text."""

    def setUp(self):
        GeminiLLMService.reset_client()

    def tearDown(self):
        GeminiLLMService.reset_client()

    def test_14_real_api_call_if_configured(self):
        """14. Live Gemini API test if a genuine GEMINI_API_KEY is configured and opted in."""
        real_key = _get_configured_gemini_key()
        if not _has_genuine_gemini_key(real_key):
            self.skipTest("No genuine GEMINI_API_KEY found in environment. Live Gemini call skipped.")

        result = GeminiLLMService.generate_text(
            prompt="Respond in exactly three words: 'GateVault RAG online'",
            temperature=0.0,
        )
        if result['success']:
            self.assertIn("online", result['text'].lower())
        else:
            self.fail(
                "[EXTERNAL_GEMINI_INTEGRATION_FAILURE] Live Gemini LLM call failed "
                f"(error_code={result.get('error_code')}): {result.get('error', 'External error')}"
            )


@tag('live_gemini')
@unittest.skipUnless(
    _live_gemini_opted_in(),
    "Live Gemini integration tests are opt-in. Set RUN_LIVE_GEMINI_TESTS=True to run.",
)
class RAGAskLiveGeminiIntegrationTestCase(APITestCase):
    """Explicit opt-in live end-to-end test for POST /api/rag/ask/ with real Gemini API."""

    @classmethod
    def setUpClass(cls):
        import chromadb
        VectorStoreService.set_custom_client(chromadb.EphemeralClient())
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        VectorStoreService.set_custom_client(None)
        super().tearDownClass()

    def setUp(self):
        GeminiLLMService.reset_client()
        self.admin = User.objects.create_user(
            username='admin_live_ask', email='admin_live_ask@test.com', password='Password123!', role='ADMIN'
        )
        self.resident = User.objects.create_user(
            username='res_live_ask', email='res_live_ask@test.com', password='Password123!', role='RESIDENT'
        )
        if hasattr(self.resident, 'resident_profile'):
            self.resident.resident_profile.approval_status = 'APPROVED'
            self.resident.resident_profile.save()

        self.resident_doc = KnowledgeDocument.objects.create(
            title="Resident Locker Collection Instructions",
            category=DocumentCategory.PARCEL_PICKUP_INSTRUCTIONS,
            file_type="TXT",
            file_size=150,
            original_filename="pickup_guide.txt",
            uploaded_by=self.admin,
            allowed_roles=['ADMIN', 'GUARD', 'RESIDENT'],
            status=DocumentStatus.ACTIVE,
            processing_status=ProcessingStatus.COMPLETED,
        )
        self.resident_chunk = KnowledgeChunk.objects.create(
            document=self.resident_doc,
            chunk_index=0,
            chunk_text="Residents can open the smart parcel locker using their 6-digit pickup OTP.",
            char_count=78,
            page_number=1,
            embedding_status=EmbeddingStatus.COMPLETED,
        )
        EmbeddingService.embed_document_chunks(self.resident_doc, force_reembed=True)

    def tearDown(self):
        GeminiLLMService.reset_client()
        VectorStoreService.delete_by_document_id(self.resident_doc.id)

    def test_15_real_gemini_api_call_if_configured(self):
        """15. Live Gemini API test for /api/rag/ask/ if a genuine GEMINI_API_KEY is configured and opted in."""
        real_key = _get_configured_gemini_key()
        if not _has_genuine_gemini_key(real_key):
            self.skipTest("No genuine GEMINI_API_KEY found in environment. Live Gemini call skipped.")

        self.client.force_authenticate(user=self.resident)
        response = self.client.post(
            '/api/rag/ask/',
            {'query': 'How can a resident open the smart parcel locker?'},
            format='json',
        )
        if response.status_code != status.HTTP_200_OK:
            self.fail(
                f"[EXTERNAL_GEMINI_INTEGRATION_FAILURE] Live Gemini /api/rag/ask/ returned "
                f"HTTP {response.status_code} (error_code={response.data.get('error_code')})."
            )
        self.assertTrue(response.data['success'])
