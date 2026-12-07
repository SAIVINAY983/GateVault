import re
import logging
from typing import List, Dict, Any, Optional
from django.conf import settings

from .retrieval_service import RetrievalService
from .context_builder import ContextBuilder
from .llm_service import GeminiLLMService
from .vector_store import VectorStoreUnavailableError
from ..prompts.grounded_answer_prompt import (
    GROUNDED_SYSTEM_INSTRUCTION,
    format_reference_context,
    build_user_prompt
)

logger = logging.getLogger('rag_assistant.answer_generation')


class RAGAnswerGenerationService:
    """
    Orchestration service for context engineering and grounded answer generation (Phase 4, Chunk 3).

    Pipeline:
    1. Validates user question and authenticated user.
    2. Calls RetrievalService with server-enforced role-based access control.
    3. If 0 authorized chunks found: returns safe insufficient_context response without invoking Gemini.
    4. Builds and deduplicates context using ContextBuilder.
    5. Formats reference blocks with stable source markers ([S1], [S2], ...).
    6. Calls GeminiLLMService with GROUNDED_SYSTEM_INSTRUCTION and conservative temperature.
    7. Validates LLM answer, scans for referenced source markers, and strictly matches against
       authoritative backend retrieval metadata (discards any hallucinations or invalid citations).
    8. Returns structured response with answer, verified sources, grounding flag, and token usage.
    """

    DEFAULT_TEMPERATURE = getattr(settings, 'RAG_TEMPERATURE', 0.2)
    DEFAULT_MAX_OUTPUT_TOKENS = getattr(settings, 'RAG_MAX_OUTPUT_TOKENS', 1024)
    INSUFFICIENT_CONTEXT_MESSAGE = "I couldn't find sufficient information about this in the available GateVault knowledge documents."

    @classmethod
    def generate_answer(
        cls,
        query: str,
        user,
        top_k: Optional[int] = None,
        temperature: Optional[float] = None,
        max_output_tokens: Optional[int] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> Dict[str, Any]:
        """
        Main entry point for grounded answer generation.
        Supports optional recent conversation history for multi-turn sessions (Chunk 4).
        """
        clean_query = (query or '').strip()
        if not clean_query:
            return {
                'success': False,
                'error': 'Query cannot be empty.',
                'error_code': 'EMPTY_QUERY',
                'query': clean_query
            }

        # 1. Retrieve authorized knowledge chunks
        try:
            min_thresh = getattr(settings, 'RAG_MIN_RELEVANCE_THRESHOLD', 0.3)
            retrieval_response = RetrievalService.search(
                query=clean_query,
                user=user,
                top_k=top_k or getattr(settings, 'RAG_RETRIEVAL_TOP_K', 5),
                min_similarity=min_thresh
            )
        except VectorStoreUnavailableError as e:
            logger.error(f"Vector store unavailable during answer generation: {str(e)}")
            return {
                'success': False,
                'error': 'Knowledge vector store is temporarily unavailable. Please try again later.',
                'error_code': 'VECTOR_STORE_UNAVAILABLE',
                'query': clean_query
            }
        except Exception as e:
            logger.error(f"Retrieval error during answer generation: {str(e)}", exc_info=True)
            return {
                'success': False,
                'error': f"Failed to retrieve knowledge documents: {str(e)}",
                'error_code': 'RETRIEVAL_ERROR',
                'query': clean_query
            }

        raw_results = retrieval_response.get('results', [])

        # 2. Check for insufficient context before calling Gemini
        if not raw_results:
            logger.info(f"Zero authorized chunks found for query '{clean_query[:50]}'. Skipping Gemini call.")
            return {
                'success': True,
                'query': clean_query,
                'answer': cls.INSUFFICIENT_CONTEXT_MESSAGE,
                'grounded': False,
                'insufficient_context': True,
                'sources': [],
                'model': None,
                'usage': {}
            }

        # 3. Build deduplicated context
        built_context = ContextBuilder.build_context(
            retrieval_results=raw_results,
            query=clean_query
        )
        context_items = built_context.get('context', [])
        all_retrieved_sources = built_context.get('sources', [])

        if not context_items:
            return {
                'success': True,
                'query': clean_query,
                'answer': cls.INSUFFICIENT_CONTEXT_MESSAGE,
                'grounded': False,
                'insufficient_context': True,
                'sources': [],
                'model': None,
                'usage': {}
            }

        # 4. Format prompt with stable source markers [S1], [S2]
        formatted_context, marker_map = format_reference_context(context_items)
        user_prompt = build_user_prompt(
            query=clean_query,
            formatted_context=formatted_context,
            conversation_history=conversation_history
        )

        # 5. Invoke Gemini LLM Service
        eff_temperature = temperature if temperature is not None else cls.DEFAULT_TEMPERATURE
        eff_max_tokens = max_output_tokens if max_output_tokens is not None else cls.DEFAULT_MAX_OUTPUT_TOKENS

        llm_result = GeminiLLMService.generate_text(
            prompt=user_prompt,
            system_instruction=GROUNDED_SYSTEM_INSTRUCTION,
            temperature=eff_temperature,
            max_output_tokens=eff_max_tokens
        )

        if not llm_result.get('success'):
            logger.warning(
                f"Gemini LLM generation failed: {llm_result.get('error')} [{llm_result.get('error_code')}]"
            )
            return {
                'success': False,
                'error': llm_result.get('error', 'Answer generation failed.'),
                'error_code': llm_result.get('error_code', 'LLM_ERROR'),
                'query': clean_query,
                'model': llm_result.get('model')
            }

        raw_answer = llm_result.get('text', '').strip()
        if not raw_answer:
            return {
                'success': False,
                'error': 'Gemini returned an empty response.',
                'error_code': 'EMPTY_RESPONSE',
                'query': clean_query,
                'model': llm_result.get('model')
            }

        # 6. Validate source citations against backend retrieval metadata
        referenced_sources = cls._extract_and_validate_sources(
            answer_text=raw_answer,
            marker_map=marker_map,
            all_sources=all_retrieved_sources
        )

        # 7. Check if LLM signaled insufficient context in its answer text
        is_insufficient = cls._check_if_answer_is_insufficient(raw_answer)

        return {
            'success': True,
            'query': clean_query,
            'answer': raw_answer,
            'grounded': not is_insufficient,
            'insufficient_context': is_insufficient,
            'sources': [] if is_insufficient else referenced_sources,
            'model': llm_result.get('model'),
            'usage': llm_result.get('usage', {})
        }

    @classmethod
    def _extract_and_validate_sources(
        cls,
        answer_text: Any,
        marker_map: Dict[str, Dict[str, Any]],
        all_sources: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Scans answer_text for source markers [S1], [S2] etc.
        Validates them against the authoritative marker_map.
        Returns grouped, validated sources:
        [
            {
                "document_id": 12,
                "document_title": "Resident Parcel Pickup Policy",
                "filename": "parcel_policy.pdf",
                "page_numbers": [2],
                "chunk_ids": [41]
            }
        ]
        """
        clean_text = str(answer_text or '')
        cited_markers = set(re.findall(r'\[S\d+\]', clean_text))
        valid_cited_items = []

        for marker in cited_markers:
            if marker in marker_map:
                valid_cited_items.append(marker_map[marker])

        # If LLM explicitly cited valid markers, filter sources to only those cited
        if valid_cited_items:
            sources_by_doc: Dict[int, Dict[str, Any]] = {}
            for item in valid_cited_items:
                doc_id = item.get('document_id')
                if doc_id is None:
                    continue
                if doc_id not in sources_by_doc:
                    sources_by_doc[doc_id] = {
                        'document_id': doc_id,
                        'document_title': item.get('document_title') or 'Community Knowledge Document',
                        'filename': item.get('filename') or '',
                        'page_numbers': set(),
                        'chunk_ids': set()
                    }
                if item.get('page_number'):
                    sources_by_doc[doc_id]['page_numbers'].add(int(item['page_number']))
                if item.get('chunk_id'):
                    sources_by_doc[doc_id]['chunk_ids'].add(int(item['chunk_id']))

            validated_sources = []
            for doc_id in sorted(sources_by_doc.keys()):
                s = sources_by_doc[doc_id]
                validated_sources.append({
                    'document_id': s['document_id'],
                    'document_title': s['document_title'],
                    'filename': s['filename'],
                    'page_numbers': sorted(list(s['page_numbers'])),
                    'chunk_ids': sorted(list(s['chunk_ids']))
                })
            return validated_sources

        # If no explicit [S#] markers were cited, return all verified sources that grounded the prompt
        validated_sources = []
        for s in all_sources:
            validated_sources.append({
                'document_id': s.get('document_id'),
                'document_title': s.get('document_title') or s.get('title') or 'Community Knowledge Document',
                'filename': s.get('filename') or '',
                'page_numbers': s.get('page_numbers') or [],
                'chunk_ids': s.get('chunk_ids') or []
            })
        return validated_sources

    @classmethod
    def _check_if_answer_is_insufficient(cls, answer: str) -> bool:
        """
        Detects if the generated answer indicates insufficient context.
        """
        insufficient_phrases = [
            "could not find sufficient information",
            "couldn't find sufficient information",
            "not enough information",
            "does not contain enough information",
            "insufficient information is available",
            "no information is available",
            "information is not provided",
            "unable to find any information"
        ]
        lower_ans = answer.lower()
        return any(phrase in lower_ans for phrase in insufficient_phrases)
