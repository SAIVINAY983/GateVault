import os
import hashlib
import logging
import threading
from typing import List, Optional
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from django.conf import settings

logger = logging.getLogger('rag_assistant.onnx_engine')

EXPECTED_MODEL_SHA256 = "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"
EXPECTED_TOKENIZER_SHA256 = "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"


def compute_file_sha256(filepath: str) -> str:
    """Calculates lowercase SHA-256 hex digest of a local file."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest().lower()


class ONNXAssetMissingError(RuntimeError):
    """Raised when an ONNX model or tokenizer asset file is not found on disk."""
    pass


class ONNXAssetIntegrityError(RuntimeError):
    """Raised when an ONNX asset file fails SHA-256 checksum verification."""
    pass


class ONNXEmbeddingError(RuntimeError):
    """Raised when ONNX inference or post-processing fails."""
    pass


class ONNXEmbeddingEngine:
    """
    Production-hardened, zero-PyTorch embedding inference engine for GateVault.
    Uses official sentence-transformers/all-MiniLM-L6-v2 FP32 ONNX model and
    the standalone Rust tokenizers package on CPUExecutionProvider.
    Produces 384-dimensional cosine-normalized vector embeddings.
    """

    EXPECTED_DIMENSION: int = 384
    MAX_SEQUENCE_LENGTH: int = 128

    _session: Optional[ort.InferenceSession] = None
    _tokenizer: Optional[Tokenizer] = None
    _lock = threading.Lock()
    _inference_lock = threading.Lock()
    _init_count: int = 0

    @classmethod
    def get_default_model_path(cls) -> str:
        return getattr(
            settings,
            'RAG_ONNX_MODEL_PATH',
            str(settings.BASE_DIR / 'rag_assistant' / 'model_assets' / 'model.onnx')
        )

    @classmethod
    def get_default_tokenizer_path(cls) -> str:
        return getattr(
            settings,
            'RAG_ONNX_TOKENIZER_PATH',
            str(settings.BASE_DIR / 'rag_assistant' / 'model_assets' / 'tokenizer.json')
        )

    @classmethod
    def initialize_session(
        cls, 
        model_path: Optional[str] = None, 
        tokenizer_path: Optional[str] = None
    ) -> None:
        """
        Thread-safe lazy singleton initialization with double-checked locking.
        Verifies asset existence and SHA-256 integrity before loading sessions.
        """
        if cls._session is not None and cls._tokenizer is not None:
            return

        with cls._lock:
            if cls._session is not None and cls._tokenizer is not None:
                return

            m_path = model_path or cls.get_default_model_path()
            t_path = tokenizer_path or cls.get_default_tokenizer_path()

            # 1. Existence Check
            if not os.path.exists(m_path):
                msg = f"ONNX model file missing at path: {m_path}"
                logger.critical(msg)
                raise ONNXAssetMissingError(msg)

            if not os.path.exists(t_path):
                msg = f"ONNX tokenizer file missing at path: {t_path}"
                logger.critical(msg)
                raise ONNXAssetMissingError(msg)

            # 2. Checksum Verification
            actual_m_hash = compute_file_sha256(m_path)
            if actual_m_hash != EXPECTED_MODEL_SHA256:
                msg = (
                    f"ONNX model SHA-256 checksum mismatch for {m_path}. "
                    f"Expected: {EXPECTED_MODEL_SHA256}, Actual: {actual_m_hash}"
                )
                logger.critical(msg)
                raise ONNXAssetIntegrityError(msg)

            actual_t_hash = compute_file_sha256(t_path)
            if actual_t_hash != EXPECTED_TOKENIZER_SHA256:
                msg = (
                    f"Tokenizer SHA-256 checksum mismatch for {t_path}. "
                    f"Expected: {EXPECTED_TOKENIZER_SHA256}, Actual: {actual_t_hash}"
                )
                logger.critical(msg)
                raise ONNXAssetIntegrityError(msg)

            # 3. Load Standalone Rust Tokenizer
            try:
                tokenizer = Tokenizer.from_file(t_path)
                tokenizer.enable_truncation(max_length=cls.MAX_SEQUENCE_LENGTH)
                tokenizer.enable_padding(length=None, pad_id=0, pad_token="[PAD]")
            except Exception as exc:
                msg = f"Failed to initialize Rust tokenizer from {t_path}: {exc}"
                logger.critical(msg)
                raise ONNXEmbeddingError(msg) from exc

            # 4. Load ONNX Runtime Inference Session (Strict Single Thread for Render Memory Safety)
            try:
                sess_options = ort.SessionOptions()
                sess_options.intra_op_num_threads = 1
                sess_options.inter_op_num_threads = 1
                sess_options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
                sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

                session = ort.InferenceSession(
                    m_path, 
                    sess_options, 
                    providers=['CPUExecutionProvider']
                )
            except Exception as exc:
                msg = f"Failed to initialize ONNX Runtime session from {m_path}: {exc}"
                logger.critical(msg)
                raise ONNXEmbeddingError(msg) from exc

            cls._tokenizer = tokenizer
            cls._session = session
            cls._init_count += 1
            logger.info(
                f"Successfully initialized ONNXEmbeddingEngine singleton (init_count={cls._init_count}) "
                f"from {m_path} (FP32, 384-dim, max_seq=128)"
            )

    @classmethod
    def reset_engine(cls) -> None:
        """Resets engine state for testing."""
        with cls._lock:
            cls._session = None
            cls._tokenizer = None
            cls._init_count = 0

    @classmethod
    def _mean_pool_and_normalize(
        cls, 
        token_embeddings: np.ndarray, 
        attention_mask: np.ndarray
    ) -> np.ndarray:
        """
        Exact benchmarked mean-pooling and L2 normalization:
        1. Mask padding tokens.
        2. Average over sequence length (axis 1).
        3. L2 normalize each vector to unit length (norm = 1.0).
        """
        mask_expanded = np.expand_dims(attention_mask, -1).astype(np.float32)
        sum_embeddings = np.sum(token_embeddings * mask_expanded, axis=1)
        sum_mask = np.clip(mask_expanded.sum(axis=1), a_min=1e-9, a_max=None)
        pooled = sum_embeddings / sum_mask

        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        norms = np.clip(norms, a_min=1e-12, a_max=None)
        normalized = pooled / norms
        return normalized

    @classmethod
    def embed_text(cls, text: str) -> List[float]:
        """
        Generates a 384-dimensional normalized vector embedding for a single text.
        Rejects empty or whitespace-only inputs.
        """
        clean_text = str(text or '').strip()
        if not clean_text:
            raise ValueError("Cannot generate embedding for empty or whitespace-only text.")

        cls.initialize_session()

        try:
            encoding = cls._tokenizer.encode(clean_text)
            input_ids = np.array([encoding.ids], dtype=np.int64)
            attention_mask = np.array([encoding.attention_mask], dtype=np.int64)
            token_type_ids = np.array([encoding.type_ids], dtype=np.int64)

            feed = {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
                "token_type_ids": token_type_ids
            }

            with cls._inference_lock:
                outputs = cls._session.run(None, feed)

            token_embeddings = outputs[0]
            vector = cls._mean_pool_and_normalize(token_embeddings, attention_mask)[0]

            if len(vector) != cls.EXPECTED_DIMENSION:
                raise ONNXEmbeddingError(
                    f"Generated dimension {len(vector)} does not match expected {cls.EXPECTED_DIMENSION}."
                )

            if not np.all(np.isfinite(vector)):
                raise ONNXEmbeddingError("Generated embedding contains non-finite values (NaN/Inf).")

            return vector.tolist()

        except Exception as exc:
            if isinstance(exc, (ValueError, ONNXAssetMissingError, ONNXAssetIntegrityError)):
                raise
            logger.error(f"ONNX inference failure on single query: {exc}")
            raise ONNXEmbeddingError(f"ONNX embedding generation failed: {exc}") from exc

    @classmethod
    def embed_batch(cls, texts: List[str]) -> List[List[float]]:
        """
        Generates normalized vector embeddings for a batch of strings in a single ONNX forward pass.
        Rejects empty inputs.
        """
        if not texts:
            return []

        cleaned_texts: List[str] = []
        for i, t in enumerate(texts):
            clean_str = str(t or '').strip()
            if not clean_str:
                raise ValueError(f"Batch item at index {i} is empty or whitespace-only.")
            cleaned_texts.append(clean_str)

        cls.initialize_session()

        try:
            encodings = cls._tokenizer.encode_batch(cleaned_texts)
            input_ids = np.array([enc.ids for enc in encodings], dtype=np.int64)
            attention_mask = np.array([enc.attention_mask for enc in encodings], dtype=np.int64)
            token_type_ids = np.array([enc.type_ids for enc in encodings], dtype=np.int64)

            feed = {
                "input_ids": input_ids,
                "attention_mask": attention_mask,
                "token_type_ids": token_type_ids
            }

            with cls._inference_lock:
                outputs = cls._session.run(None, feed)

            token_embeddings = outputs[0]
            vectors = cls._mean_pool_and_normalize(token_embeddings, attention_mask)

            results: List[List[float]] = []
            for v in vectors:
                if len(v) != cls.EXPECTED_DIMENSION:
                    raise ONNXEmbeddingError(
                        f"Generated dimension {len(v)} does not match expected {cls.EXPECTED_DIMENSION}."
                    )
                if not np.all(np.isfinite(v)):
                    raise ONNXEmbeddingError("Generated batch embedding contains non-finite values (NaN/Inf).")
                results.append(v.tolist())

            return results

        except Exception as exc:
            if isinstance(exc, (ValueError, ONNXAssetMissingError, ONNXAssetIntegrityError)):
                raise
            logger.error(f"ONNX inference failure on batch: {exc}")
            raise ONNXEmbeddingError(f"ONNX batch embedding generation failed: {exc}") from exc
