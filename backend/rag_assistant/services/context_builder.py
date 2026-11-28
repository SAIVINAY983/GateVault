import logging
from typing import List, Dict, Any, Optional
from django.conf import settings

logger = logging.getLogger('rag_assistant.context_builder')


class ContextBuilder:
    """
    Context Preparation Service for GateVault RAG Assistant (Phase 4, Chunk 2).

    Responsibilities:
    - Accepts authorized retrieval results from RetrievalService.
    - Removes empty, whitespace-only, or duplicate chunks.
    - Preserves metadata (document titles, filenames, page numbers, chunk IDs, chunk indexes).
    - Enforces maximum context length constraints (character limit).
    - Aggregates unique source-to-chunk mappings with sorted page references.
    - Prepares normalized context structures ready for grounding in Chunk 3.
    """

    DEFAULT_MAX_CONTEXT_LENGTH = getattr(settings, 'RAG_MAX_CONTEXT_LENGTH', 4000)

    @classmethod
    def build_context(
        cls,
        retrieval_results: List[Dict[str, Any]],
        query: str,
        max_context_length: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Organizes retrieved chunks into the standardized internal context structure:
        {
            "query": "User question",
            "context": [
                {
                    "text": "Retrieved knowledge text",
                    "document_id": 12,
                    "document_title": "Parcel Pickup Policy",
                    "filename": "parcel_policy.pdf",
                    "page_number": 3,
                    "chunk_id": 45,
                    "chunk_index": 2,
                    "relevance_score": 0.85
                }
            ],
            "sources": [
                {
                    "document_id": 12,
                    "title": "Parcel Pickup Policy",
                    "page_numbers": [3]
                }
            ],
            "total_chunks": 1,
            "total_chars": 250
        }
        """
        max_chars = max_context_length or cls.DEFAULT_MAX_CONTEXT_LENGTH
        clean_query = (query or '').strip()

        context_items: List[Dict[str, Any]] = []
        sources_map: Dict[int, Dict[str, Any]] = {}
        seen_chunk_ids = set()
        seen_normalized_texts = set()
        accumulated_chars = 0

        for r in retrieval_results:
            raw_text = r.get('chunk_text') or r.get('text') or ''
            clean_text = raw_text.strip()

            # 1. Skip empty content
            if not clean_text:
                continue

            # 2. Skip duplicate chunks by chunk_id if present
            chunk_id = r.get('chunk_id')
            if chunk_id is not None:
                if chunk_id in seen_chunk_ids:
                    continue
                seen_chunk_ids.add(chunk_id)

            # 3. Skip duplicate or identical normalized text
            normalized_text = " ".join(clean_text.split()).lower()
            if normalized_text in seen_normalized_texts:
                continue
            seen_normalized_texts.add(normalized_text)

            # 4. Check context length limit
            chunk_len = len(clean_text)
            if accumulated_chars + chunk_len > max_chars:
                if context_items:
                    # Context limit reached; do not include additional chunks
                    logger.debug(
                        f"Context length limit ({max_chars} chars) reached with {len(context_items)} chunks."
                    )
                    break
                else:
                    # Truncate first chunk if it exceeds the entire max_chars budget
                    clean_text = clean_text[:max_chars].rstrip() + "..."
                    chunk_len = len(clean_text)

            accumulated_chars += chunk_len

            doc_id = r.get('document_id')
            doc_title = r.get('document_title') or r.get('title') or 'Untitled Document'
            filename = r.get('original_filename') or r.get('filename') or ''
            page_num = r.get('page_number', 1)
            chunk_idx = r.get('chunk_index', 0)
            score = r.get('similarity_score') if r.get('similarity_score') is not None else r.get('relevance_score')

            context_items.append({
                "text": clean_text,
                "document_id": doc_id,
                "document_title": doc_title,
                "filename": filename,
                "page_number": int(page_num) if page_num else 1,
                "chunk_id": int(chunk_id) if chunk_id is not None else None,
                "chunk_index": int(chunk_idx) if chunk_idx is not None else 0,
                "relevance_score": round(float(score), 4) if score is not None else None
            })

            # 5. Aggregate sources
            if doc_id is not None:
                if doc_id not in sources_map:
                    sources_map[doc_id] = {
                        "document_id": doc_id,
                        "title": doc_title,
                        "document_title": doc_title,
                        "filename": filename,
                        "page_numbers": set(),
                        "chunk_ids": set()
                    }
                if page_num:
                    sources_map[doc_id]["page_numbers"].add(int(page_num))
                if chunk_id is not None:
                    sources_map[doc_id]["chunk_ids"].add(int(chunk_id))

        # Sort sources and pages deterministically
        sources_list = []
        for doc_id in sorted(sources_map.keys()):
            s = sources_map[doc_id]
            sources_list.append({
                "document_id": s["document_id"],
                "document_title": s.get("document_title") or s["title"],
                "title": s["title"],
                "filename": s.get("filename", ""),
                "page_numbers": sorted(list(s["page_numbers"])),
                "chunk_ids": sorted(list(s["chunk_ids"]))
            })

        return {
            "query": clean_query,
            "context": context_items,
            "sources": sources_list,
            "total_chunks": len(context_items),
            "total_chars": accumulated_chars
        }

    @classmethod
    def to_api_response(cls, built_context: Dict[str, Any]) -> Dict[str, Any]:
        """
        Converts internal built context into user-facing POST /api/rag/retrieve/ response format:
        {
            "success": True,
            "query": "What is the parcel pickup policy?",
            "retrieved_count": 2,
            "results": [
                {
                    "text": "Relevant document content...",
                    "document_title": "Parcel Pickup Policy",
                    "filename": "parcel_policy.pdf",
                    "page_number": 3,
                    "chunk_id": 45,
                    "relevance_score": 0.85
                }
            ],
            "sources": [
                {
                    "title": "Parcel Pickup Policy",
                    "pages": [3]
                }
            ]
        }
        """
        results = []
        for item in built_context.get("context", []):
            results.append({
                "text": item.get("text", ""),
                "document_title": item.get("document_title", ""),
                "filename": item.get("filename", ""),
                "page_number": item.get("page_number", 1),
                "chunk_id": item.get("chunk_id"),
                "relevance_score": item.get("relevance_score")
            })

        sources = []
        for src in built_context.get("sources", []):
            sources.append({
                "title": src.get("title", ""),
                "pages": src.get("page_numbers", [])
            })

        return {
            "success": True,
            "query": built_context.get("query", ""),
            "retrieved_count": len(results),
            "results": results,
            "sources": sources
        }
