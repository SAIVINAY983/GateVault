import json
import logging
import math
import re
import time
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

import requests
from django.conf import settings

logger = logging.getLogger('rag_assistant.pinecone')

PINECONE_EXPECTED_DIMENSION = 384
PINECONE_MAX_METADATA_BYTES = 40960  # 40 KB per vector record limit
PINECONE_MAX_UPSERT_BATCH = 100
PINECONE_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
PINECONE_DISALLOWED_TEXT_KEYS = {'chunk_text', 'text', 'full_text', 'document_text', 'raw_text'}
SYNTHETIC_TEST_NAMESPACE = 'phase2c3_synthetic_test'
HOSTNAME_RE = re.compile(r'^[a-zA-Z0-9.-]+$')


class VectorStoreUnavailableError(RuntimeError):
    """Raised when the configured vector store backend is unavailable or unreachable."""
    pass


class PineconeError(VectorStoreUnavailableError):
    """Base exception for Pinecone REST adapter failures."""
    pass


class PineconeUnavailableError(PineconeError):
    """Raised when Pinecone REST API is unreachable, times out, or returns 5xx/429."""
    pass


class PineconeConfigurationError(PineconeError):
    """Raised when Pinecone configuration (API key, host, namespace) is missing or invalid."""
    pass


class PineconeValidationError(ValueError):
    """Raised when vectors, IDs, or metadata fail local pre-flight validation."""
    pass


class PineconeRequestError(PineconeError):
    """Raised for non-retryable 4xx Pinecone client errors (400, 404, 409)."""
    pass


def normalize_and_validate_index_host(raw_host: Optional[str]) -> str:
    """
    Validates and normalizes PINECONE_INDEX_HOST into an HTTPS base URL (no trailing slash).
    Rejects empty values, non-HTTPS schemes, credentials, query strings, paths, or invalid hostnames.
    """
    host = (raw_host or '').strip()
    if not host:
        raise PineconeConfigurationError("PINECONE_INDEX_HOST is required when VECTOR_STORE_BACKEND='pinecone'.")

    if '://' not in host:
        candidate = f"https://{host}"
    else:
        candidate = host

    parsed = urlparse(candidate)
    if parsed.scheme.lower() != 'https':
        raise PineconeConfigurationError("PINECONE_INDEX_HOST must use HTTPS.")
    if parsed.username or parsed.password:
        raise PineconeConfigurationError("PINECONE_INDEX_HOST must not contain embedded credentials.")
    if parsed.path not in ('', '/') or parsed.params or parsed.query or parsed.fragment:
        raise PineconeConfigurationError("PINECONE_INDEX_HOST must be a bare host without path, query, or fragment.")

    hostname = (parsed.hostname or '').strip().lower()
    if not hostname or '.' not in hostname or not HOSTNAME_RE.match(hostname):
        raise PineconeConfigurationError("PINECONE_INDEX_HOST contains an invalid hostname.")

    port_suffix = f":{parsed.port}" if parsed.port else ""
    return f"https://{hostname}{port_suffix}"


def validate_namespace(raw_namespace: Optional[str]) -> str:
    """Validates a Pinecone namespace identifier."""
    ns = (raw_namespace or '').strip()
    if not ns:
        raise PineconeConfigurationError("PINECONE_NAMESPACE must not be empty.")
    if len(ns) > 512 or any(ch.isspace() for ch in ns):
        raise PineconeConfigurationError("PINECONE_NAMESPACE contains invalid characters or exceeds length limit.")
    return ns


def validate_synthetic_test_namespace(raw_namespace: Optional[str]) -> str:
    """
    Fail-closed validator for synthetic Pinecone test operations.
    Requires an explicit 'phase2c3_synthetic_test' namespace and never falls back
    to settings.PINECONE_NAMESPACE or 'gatevault_knowledge'.
    """
    if raw_namespace is None or not isinstance(raw_namespace, str):
        raise PineconeConfigurationError(
            f"Synthetic test operations require explicit namespace '{SYNTHETIC_TEST_NAMESPACE}'."
        )
    ns = raw_namespace.strip()
    if not ns or ns != SYNTHETIC_TEST_NAMESPACE:
        raise PineconeConfigurationError(
            f"Synthetic test operations only allow namespace '{SYNTHETIC_TEST_NAMESPACE}', got '{ns or '<empty>'}'."
        )
    return ns


def validate_vector_values(values: Sequence[Any], expected_dim: int = PINECONE_EXPECTED_DIMENSION) -> List[float]:
    """
    Validates that a vector contains exactly `expected_dim` (384) finite numeric values.
    Rejects booleans, non-numeric items, NaN, and +/-Inf.
    """
    if values is None or isinstance(values, (str, bytes, dict)):
        raise PineconeValidationError("Embedding vector must be a numeric sequence.")

    vec_list = list(values)
    if len(vec_list) != expected_dim:
        raise PineconeValidationError(
            f"Vector dimension {len(vec_list)} does not match required {expected_dim} dimensions."
        )

    clean: List[float] = []
    for idx, val in enumerate(vec_list):
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise PineconeValidationError(f"Vector coordinate at index {idx} is not a valid number.")
        fval = float(val)
        if not math.isfinite(fval):
            raise PineconeValidationError(f"Vector coordinate at index {idx} is non-finite (NaN/Inf).")
        clean.append(fval)
    return clean


def validate_and_sanitize_metadata(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Validates Pinecone metadata constraints:
    - Must be a flat dict (no nested dicts).
    - No null (None) values.
    - Values must be str, int, finite float, bool, or list[str].
    - Disallows unrestricted chunk text fields (SQL KnowledgeChunk is canonical).
    - Serialized JSON must stay strictly <= 40,960 bytes (40 KB).
    """
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise PineconeValidationError("Pinecone metadata must be a dictionary.")

    cleaned: Dict[str, Any] = {}
    for key, val in metadata.items():
        if not isinstance(key, str) or not key.strip():
            raise PineconeValidationError("Pinecone metadata keys must be non-empty strings.")
        clean_key = key.strip()
        if clean_key.lower() in PINECONE_DISALLOWED_TEXT_KEYS:
            raise PineconeValidationError(
                f"Metadata key '{clean_key}' is disallowed in Pinecone; SQL KnowledgeChunk is canonical for text."
            )
        if val is None:
            raise PineconeValidationError(f"Metadata key '{clean_key}' cannot be null for Pinecone.")
        if isinstance(val, dict):
            raise PineconeValidationError(f"Metadata key '{clean_key}' cannot contain nested objects.")

        if isinstance(val, bool):
            cleaned[clean_key] = val
        elif isinstance(val, int):
            cleaned[clean_key] = val
        elif isinstance(val, float):
            if not math.isfinite(val):
                raise PineconeValidationError(f"Metadata key '{clean_key}' contains non-finite float.")
            cleaned[clean_key] = val
        elif isinstance(val, str):
            cleaned[clean_key] = val
        elif isinstance(val, list):
            if not all(isinstance(item, str) for item in val):
                raise PineconeValidationError(
                    f"Metadata key '{clean_key}' list must contain strings only."
                )
            cleaned[clean_key] = list(val)
        else:
            raise PineconeValidationError(
                f"Metadata key '{clean_key}' has unsupported type '{type(val).__name__}'."
            )

    encoded_size = len(json.dumps(cleaned, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
    if encoded_size > PINECONE_MAX_METADATA_BYTES:
        raise PineconeValidationError(
            f"Metadata payload size ({encoded_size} bytes) exceeds Pinecone 40 KB ({PINECONE_MAX_METADATA_BYTES} bytes) limit."
        )
    return cleaned


def translate_where_to_pinecone_filter(where: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """
    Translates GateVault's Chroma-style metadata filter dicts into Pinecone filter syntax.
    Examples:
      {'role_resident': 1} -> {'role_resident': {'$eq': 1}}
      {'$and': [{'role_guard': 1}, {'document_category': 'SOP'}]} ->
        {'$and': [{'role_guard': {'$eq': 1}}, {'document_category': {'$eq': 'SOP'}}]}
    """
    if not where:
        return None
    if not isinstance(where, dict):
        raise PineconeValidationError("Metadata filter must be a dictionary.")

    translated: Dict[str, Any] = {}
    for key, value in where.items():
        if key in ('$and', '$or'):
            if not isinstance(value, list) or not value:
                raise PineconeValidationError(f"Filter operator '{key}' must contain a non-empty list.")
            translated[key] = [translate_where_to_pinecone_filter(clause) for clause in value]
        elif isinstance(value, dict):
            # Already an operator dict such as {'$eq': 1} or {'$in': [...]}
            translated[key] = value
        else:
            if value is None:
                raise PineconeValidationError(f"Filter value for '{key}' cannot be null.")
            translated[key] = {'$eq': value}
    return translated


class PineconeVectorStoreAdapter:
    """
    Lightweight HTTPS REST adapter for Pinecone Serverless Vectors Data Plane API.

    Selected API Contract:
      - Pinecone Vectors Data Plane API (https://<INDEX_HOST>)
      - Endpoints: POST /vectors/upsert, POST /query, POST /vectors/delete,
        GET /vectors/fetch, GET /vectors/list, POST /describe_index_stats
      - Pinned API Version Header: X-Pinecone-Api-Version: 2025-10 (configurable)
      - Similarity metric: cosine (raw score preserved unclipped in [-1.0, 1.0])
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        index_host: Optional[str] = None,
        namespace: Optional[str] = None,
        api_version: Optional[str] = None,
        connect_timeout: Optional[float] = None,
        read_timeout: Optional[float] = None,
        max_retries: Optional[int] = None,
        session: Optional[requests.Session] = None,
        synthetic_test_mode: bool = False,
    ):
        raw_key = api_key if api_key is not None else getattr(settings, 'PINECONE_API_KEY', '')
        self._api_key = (raw_key or '').strip()
        if not self._api_key:
            raise PineconeConfigurationError("PINECONE_API_KEY is required when VECTOR_STORE_BACKEND='pinecone'.")

        raw_host = index_host if index_host is not None else getattr(settings, 'PINECONE_INDEX_HOST', '')
        self.base_url = normalize_and_validate_index_host(raw_host)

        self.synthetic_test_mode = bool(synthetic_test_mode)
        if self.synthetic_test_mode:
            self.default_namespace = validate_synthetic_test_namespace(namespace)
        else:
            raw_ns = namespace if namespace is not None else getattr(settings, 'PINECONE_NAMESPACE', 'gatevault_knowledge')
            self.default_namespace = validate_namespace(raw_ns)

        raw_ver = api_version if api_version is not None else getattr(settings, 'PINECONE_API_VERSION', '2025-10')
        self.api_version = (raw_ver or '2025-10').strip()

        self.connect_timeout = float(
            connect_timeout if connect_timeout is not None else getattr(settings, 'PINECONE_CONNECT_TIMEOUT', 5.0)
        )
        self.read_timeout = float(
            read_timeout if read_timeout is not None else getattr(settings, 'PINECONE_READ_TIMEOUT', 10.0)
        )
        self.max_retries = max(
            0, int(max_retries if max_retries is not None else getattr(settings, 'PINECONE_MAX_RETRIES', 2))
        )
        self._session = session or requests.Session()

    def __repr__(self) -> str:
        return f"<PineconeVectorStoreAdapter host={self.base_url} namespace={self.default_namespace}>"

    def _resolve_namespace(self, namespace: Optional[str] = None, synthetic_test: bool = False) -> str:
        """
        Resolves and validates the target namespace before any network request.
        Explicitly supplied namespaces take precedence over self.default_namespace.
        In synthetic test mode, fails closed unless namespace is explicitly
        'phase2c3_synthetic_test' (never falls back to configured defaults).
        """
        if synthetic_test:
            return validate_synthetic_test_namespace(namespace)
        if self.synthetic_test_mode:
            target = self.default_namespace if namespace is None else namespace
            return validate_synthetic_test_namespace(target)
        target = namespace if namespace is not None else self.default_namespace
        return validate_namespace(target)

    def _build_headers(self) -> Dict[str, str]:
        return {
            'Api-Key': self._api_key,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'X-Pinecone-Api-Version': self.api_version,
        }

    def _request(
        self,
        method: str,
        path: str,
        json_body: Optional[Dict[str, Any]] = None,
        params: Optional[Any] = None,
    ) -> Dict[str, Any]:
        url = f"{self.base_url}{path}"
        timeout = (self.connect_timeout, self.read_timeout)
        headers = self._build_headers()

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self._session.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=json_body,
                    params=params,
                    timeout=timeout,
                )
            except requests.Timeout as exc:
                last_exc = exc
                logger.warning(f"Pinecone request timeout on {method} {path} (attempt {attempt + 1}/{self.max_retries + 1}).")
                if attempt < self.max_retries:
                    time.sleep(0.2 * (2 ** attempt))
                    continue
                raise PineconeUnavailableError(f"Pinecone request timed out on {path}.") from exc
            except requests.RequestException as exc:
                last_exc = exc
                logger.warning(f"Pinecone network error on {method} {path} (attempt {attempt + 1}/{self.max_retries + 1}).")
                if attempt < self.max_retries:
                    time.sleep(0.2 * (2 ** attempt))
                    continue
                raise PineconeUnavailableError(f"Pinecone service unreachable on {path}.") from exc

            status_code = getattr(response, 'status_code', None)
            if not isinstance(status_code, int):
                raise PineconeUnavailableError(f"Malformed HTTP status from Pinecone on {path}.")

            if 200 <= status_code < 300:
                try:
                    data = response.json()
                except ValueError as exc:
                    raise PineconeUnavailableError(f"Malformed non-JSON response from Pinecone on {path}.") from exc
                if not isinstance(data, dict):
                    raise PineconeUnavailableError(f"Unexpected non-object JSON response from Pinecone on {path}.")
                return data

            if status_code in (401, 403):
                logger.error(f"Pinecone authentication/authorization failure (HTTP {status_code}) on {path}.")
                raise PineconeUnavailableError(
                    f"Pinecone authentication or permission error (HTTP {status_code})."
                )

            if status_code in PINECONE_RETRYABLE_STATUS_CODES:
                logger.warning(
                    f"Pinecone transient failure (HTTP {status_code}) on {method} {path} "
                    f"(attempt {attempt + 1}/{self.max_retries + 1})."
                )
                if attempt < self.max_retries:
                    time.sleep(0.2 * (2 ** attempt))
                    continue
                if status_code == 429:
                    raise PineconeUnavailableError("Pinecone rate limit or quota exceeded (HTTP 429).")
                raise PineconeUnavailableError(f"Pinecone service unavailable (HTTP {status_code}).")

            if status_code in (400, 404, 409):
                safe_msg = self._extract_safe_error_message(response)
                logger.error(f"Pinecone client error (HTTP {status_code}) on {path}: {safe_msg}")
                raise PineconeRequestError(f"Pinecone rejected request (HTTP {status_code}): {safe_msg}")

            logger.error(f"Unexpected Pinecone HTTP status {status_code} on {path}.")
            raise PineconeUnavailableError(f"Unexpected Pinecone response status (HTTP {status_code}).")

        raise PineconeUnavailableError("Pinecone request failed.") from last_exc

    @staticmethod
    def _extract_safe_error_message(response: requests.Response) -> str:
        """Extracts sanitized error text without ever exposing credentials or headers."""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                msg = payload.get('message') or payload.get('error') or payload.get('detail')
                if isinstance(msg, str) and msg.strip():
                    return msg.strip()[:250]
        except Exception:
            pass
        text = getattr(response, 'text', '') or ''
        return str(text).strip()[:200] or 'Request rejected by Pinecone.'

    def upsert_chunks(
        self,
        ids: List[str],
        embeddings: List[Sequence[float]],
        metadatas: Optional[List[Dict[str, Any]]] = None,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> int:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        if not ids:
            return 0
        meta_list = metadatas if metadatas is not None else [{} for _ in ids]
        if len(ids) != len(embeddings) or len(ids) != len(meta_list):
            raise PineconeValidationError("Length mismatch between ids, embeddings, and metadatas.")

        records: List[Dict[str, Any]] = []
        for vid, emb, meta in zip(ids, embeddings, meta_list):
            if not isinstance(vid, str) or not vid.strip():
                raise PineconeValidationError("Every vector ID must be a non-empty string.")
            clean_vec = validate_vector_values(emb, PINECONE_EXPECTED_DIMENSION)
            clean_meta = validate_and_sanitize_metadata(meta)
            records.append({
                'id': vid.strip(),
                'values': clean_vec,
                'metadata': clean_meta,
            })

        total_upserted = 0
        for start in range(0, len(records), PINECONE_MAX_UPSERT_BATCH):
            batch = records[start:start + PINECONE_MAX_UPSERT_BATCH]
            data = self._request(
                'POST',
                '/vectors/upsert',
                json_body={'vectors': batch, 'namespace': ns},
            )
            upserted = data.get('upsertedCount', len(batch))
            if not isinstance(upserted, int):
                raise PineconeUnavailableError("Malformed upsertedCount in Pinecone upsert response.")
            total_upserted += upserted

        return total_upserted

    def query_similarity(
        self,
        query_embedding: Sequence[float],
        n_results: int = 5,
        where: Optional[Dict[str, Any]] = None,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> List[Dict[str, Any]]:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        clean_vec = validate_vector_values(query_embedding, PINECONE_EXPECTED_DIMENSION)
        top_k = max(1, min(10000, int(n_results or 5)))

        payload: Dict[str, Any] = {
            'namespace': ns,
            'vector': clean_vec,
            'topK': top_k,
            'includeValues': False,
            'includeMetadata': True,
        }
        translated_filter = translate_where_to_pinecone_filter(where)
        if translated_filter:
            payload['filter'] = translated_filter

        data = self._request('POST', '/query', json_body=payload)
        matches = data.get('matches')
        if matches is None or not isinstance(matches, list):
            raise PineconeUnavailableError("Malformed Pinecone query response: 'matches' list missing.")

        structured_results: List[Dict[str, Any]] = []
        for match in matches:
            if not isinstance(match, dict) or not isinstance(match.get('id'), str):
                raise PineconeUnavailableError("Malformed match entry in Pinecone query response.")
            raw_score_val = match.get('score')
            if isinstance(raw_score_val, bool) or not isinstance(raw_score_val, (int, float)):
                raise PineconeUnavailableError("Malformed or missing score in Pinecone query response.")
            raw_score = float(raw_score_val)
            if not math.isfinite(raw_score):
                raise PineconeUnavailableError("Non-finite similarity score returned by Pinecone.")

            meta = match.get('metadata') or {}
            if not isinstance(meta, dict):
                raise PineconeUnavailableError("Malformed metadata in Pinecone query response.")

            roles_raw = meta.get('allowed_roles', '')
            if isinstance(roles_raw, list):
                roles_list = [str(r).strip() for r in roles_raw if str(r).strip()]
            elif isinstance(roles_raw, str) and roles_raw.strip():
                roles_list = [r.strip() for r in roles_raw.split(',') if r.strip()]
            else:
                roles_list = []

            structured_results.append({
                'vector_id': match['id'],
                'document_id': int(meta['document_id']) if meta.get('document_id') is not None else None,
                'chunk_id': int(meta['chunk_id']) if meta.get('chunk_id') is not None else None,
                'chunk_index': int(meta['chunk_index']) if meta.get('chunk_index') is not None else None,
                'document_title': meta.get('document_title', ''),
                'document_category': meta.get('document_category', ''),
                'allowed_roles': roles_list,
                'page_number': int(meta['page_number']) if meta.get('page_number') is not None else 1,
                # SQL KnowledgeChunk is the canonical source of chunk_text for Pinecone results
                'chunk_text': '',
                # Preserve exact unclipped Pinecone cosine similarity in [-1.0, 1.0]
                'similarity_score': raw_score,
                'raw_score': raw_score,
                'raw_distance': 1.0 - raw_score,
                'metadata': meta,
            })

        return structured_results

    def delete_by_document_id(
        self,
        document_id: int,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> int:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        self._request(
            'POST',
            '/vectors/delete',
            json_body={
                'namespace': ns,
                'filter': {'document_id': {'$eq': int(document_id)}},
            },
        )
        # Pinecone delete-by-filter returns {} without deleted count
        return 1

    def delete_vectors(
        self,
        vector_ids: List[str],
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> int:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        if not vector_ids:
            return 0
        clean_ids = [str(vid).strip() for vid in vector_ids if str(vid).strip()]
        if not clean_ids:
            return 0

        for start in range(0, len(clean_ids), 1000):
            batch_ids = clean_ids[start:start + 1000]
            self._request(
                'POST',
                '/vectors/delete',
                json_body={'namespace': ns, 'ids': batch_ids},
            )
        return len(clean_ids)

    def fetch_vectors(
        self,
        vector_ids: List[str],
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> Dict[str, Any]:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        if not vector_ids:
            return {}
        clean_ids = [str(vid).strip() for vid in vector_ids if str(vid).strip()]
        if not clean_ids:
            return {}

        fetched: Dict[str, Any] = {}
        for start in range(0, len(clean_ids), 100):
            batch_ids = clean_ids[start:start + 100]
            params: List[tuple] = [('ids', vid) for vid in batch_ids]
            params.append(('namespace', ns))
            data = self._request('GET', '/vectors/fetch', params=params)
            vectors_map = data.get('vectors')
            if vectors_map is None or not isinstance(vectors_map, dict):
                raise PineconeUnavailableError("Malformed Pinecone fetch response: 'vectors' dict missing.")
            fetched.update(vectors_map)
        return fetched

    def list_vector_ids(
        self,
        prefix: Optional[str] = None,
        limit: int = 100,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> List[str]:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        page_limit = max(1, min(100, int(limit or 100)))
        all_ids: List[str] = []
        pagination_token: Optional[str] = None

        while True:
            params: Dict[str, Any] = {'namespace': ns, 'limit': page_limit}
            if prefix:
                params['prefix'] = prefix
            if pagination_token:
                params['paginationToken'] = pagination_token

            data = self._request('GET', '/vectors/list', params=params)
            vectors_list = data.get('vectors', [])
            if not isinstance(vectors_list, list):
                raise PineconeUnavailableError("Malformed Pinecone list response: 'vectors' must be a list.")

            for entry in vectors_list:
                if isinstance(entry, dict) and isinstance(entry.get('id'), str):
                    all_ids.append(entry['id'])
                elif isinstance(entry, str):
                    all_ids.append(entry)

            pagination = data.get('pagination') or {}
            next_token = pagination.get('next') if isinstance(pagination, dict) else None
            if not next_token:
                break
            pagination_token = next_token

        return all_ids

    def describe_index_stats(
        self,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> Dict[str, Any]:
        ns = self._resolve_namespace(namespace, synthetic_test=synthetic_test)
        data = self._request('POST', '/describe_index_stats', json_body={})

        dim = data.get('dimension')
        if dim is not None and int(dim) != PINECONE_EXPECTED_DIMENSION:
            raise PineconeConfigurationError(
                f"Pinecone index dimension ({dim}) does not match expected {PINECONE_EXPECTED_DIMENSION}."
            )

        raw_metric = data.get('metric')
        if not isinstance(raw_metric, str) or not raw_metric.strip():
            raise PineconeConfigurationError(
                "Pinecone index stats response missing required 'metric' field."
            )
        normalized_metric = raw_metric.strip().lower()
        if normalized_metric != 'cosine':
            raise PineconeConfigurationError(
                f"Pinecone index metric ({raw_metric}) does not match required 'cosine'."
            )

        namespaces = data.get('namespaces') or {}
        ns_stats = namespaces.get(ns) or {}
        ns_count = int(ns_stats.get('vectorCount', 0)) if isinstance(ns_stats, dict) else 0
        total_count = int(data.get('totalVectorCount', ns_count))

        return {
            'status': 'OPERATIONAL',
            'backend': 'pinecone',
            'collection_name': ns,
            'namespace': ns,
            'index_host': self.base_url,
            'dimension': int(dim) if dim is not None else PINECONE_EXPECTED_DIMENSION,
            'distance_metric': normalized_metric,
            'namespace_vectors': ns_count,
            'total_vectors': ns_count,
            'index_total_vectors': total_count,
        }

    def health_check(
        self,
        namespace: Optional[str] = None,
        synthetic_test: bool = False,
    ) -> Dict[str, Any]:
        """Verifies index reachability, auth, 384-dimension, and cosine metric configuration."""
        return self.describe_index_stats(namespace=namespace, synthetic_test=synthetic_test)
