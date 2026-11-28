"""
GateVault RAG Assistant - Gemini LLM Integration Service (Phase 4, Chunk 1)
Integrates official Google GenAI Python SDK (`google-genai`) with configurable
model selection, thread-safe singleton client caching, and robust error handling.
"""

import logging
import threading
from typing import Dict, Any, Optional, Tuple
from django.conf import settings

try:
    from google import genai
    from google.genai import types, errors
except ImportError:
    genai = None
    types = None
    errors = None

logger = logging.getLogger('rag_assistant.llm')


class LLMServiceError(Exception):
    """Base exception for LLM service operations."""
    def __init__(self, message: str, error_code: str = 'LLM_ERROR', status_code: int = 500):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class LLMConfigurationError(LLMServiceError):
    """Raised when required LLM configuration is missing or invalid."""
    def __init__(self, message: str, error_code: str = 'CONFIG_ERROR'):
        super().__init__(message, error_code=error_code, status_code=503)


class GeminiLLMService:
    """
    Enterprise-grade integration service for Google Gemini API.
    Maintains a thread-safe singleton Client instance and translates
    API outcomes into standardized, secure result dictionaries.
    """

    DEFAULT_MODEL = 'gemini-3.1-flash-lite'
    DEFAULT_TIMEOUT_SECONDS = 30
    DEFAULT_TEMPERATURE = 0.7
    MAX_PROMPT_LENGTH = 32000

    _client: Optional[Any] = None
    _lock = threading.RLock()
    _custom_client: Optional[Any] = None
    _custom_api_key: Optional[str] = None
    _custom_model: Optional[str] = None

    @classmethod
    def get_api_key(cls) -> str:
        """Retrieves configured Gemini API key from settings or test overrides."""
        if cls._custom_api_key is not None:
            return cls._custom_api_key.strip()
        return getattr(settings, 'GEMINI_API_KEY', '').strip()

    @classmethod
    def get_model_name(cls) -> str:
        """Retrieves configured Gemini model name from settings or test overrides."""
        if cls._custom_model is not None:
            return cls._custom_model.strip()
        configured = getattr(settings, 'GEMINI_MODEL', '').strip()
        return configured or cls.DEFAULT_MODEL

    @classmethod
    def get_timeout_seconds(cls) -> int:
        """Retrieves request timeout in seconds."""
        return getattr(settings, 'GEMINI_REQUEST_TIMEOUT', cls.DEFAULT_TIMEOUT_SECONDS)

    @classmethod
    def validate_configuration(cls) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Validates whether LLM prerequisites are satisfied without throwing.
        Returns (is_valid, error_message, error_code).
        """
        if genai is None:
            return False, "Google GenAI SDK (google-genai) is not installed.", "SDK_NOT_INSTALLED"

        api_key = cls.get_api_key()
        if not api_key:
            return False, "Gemini API key is not configured in backend environment.", "MISSING_API_KEY"

        model = cls.get_model_name()
        if not model:
            return False, "Gemini model is not configured.", "MISSING_MODEL"

        return True, None, None

    @classmethod
    def set_custom_client(cls, client: Optional[Any]):
        """Injects a custom/mock Gemini client for testing."""
        with cls._lock:
            cls._custom_client = client
            cls._client = client

    @classmethod
    def set_custom_api_key(cls, api_key: Optional[str]):
        """Sets temporary API key override for testing."""
        with cls._lock:
            cls._custom_api_key = api_key
            cls._client = None

    @classmethod
    def set_custom_model(cls, model_name: Optional[str]):
        """Sets temporary model name override for testing."""
        with cls._lock:
            cls._custom_model = model_name

    @classmethod
    def reset_client(cls):
        """Resets cached client and test overrides."""
        with cls._lock:
            cls._client = None
            cls._custom_client = None
            cls._custom_api_key = None
            cls._custom_model = None

    @classmethod
    def get_client(cls) -> Any:
        """
        Thread-safe singleton accessor for google-genai Client.
        Validates configuration before instantiation.
        """
        if cls._custom_client is not None:
            return cls._custom_client

        if cls._client is None:
            with cls._lock:
                if cls._client is None:
                    is_valid, err_msg, err_code = cls.validate_configuration()
                    if not is_valid:
                        raise LLMConfigurationError(err_msg, error_code=err_code)

                    api_key = cls.get_api_key()
                    logger.info("Initializing Google GenAI Client with configured API key...")
                    cls._client = genai.Client(api_key=api_key)

        return cls._client

    @classmethod
    def generate_text(
        cls,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = DEFAULT_TEMPERATURE,
        max_output_tokens: Optional[int] = None,
        model: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Submits prompt to Gemini LLM and returns structured result dictionary.

        Returns standardized format:
        On Success:
        {
            'success': True,
            'text': str,
            'model': str,
            'finish_reason': str,
            'usage': {
                'prompt_tokens': int,
                'completion_tokens': int,
                'total_tokens': int
            }
        }

        On Failure:
        {
            'success': False,
            'error': str,
            'error_code': str,
            'model': str
        }
        """
        target_model = model or cls.get_model_name()

        # 1. Prompt validation
        if not prompt or not prompt.strip():
            return {
                'success': False,
                'error': 'Prompt cannot be empty.',
                'error_code': 'EMPTY_PROMPT',
                'model': target_model
            }

        clean_prompt = prompt.strip()
        if len(clean_prompt) > cls.MAX_PROMPT_LENGTH:
            return {
                'success': False,
                'error': f'Prompt length ({len(clean_prompt)}) exceeds maximum limit of {cls.MAX_PROMPT_LENGTH} characters.',
                'error_code': 'PROMPT_TOO_LONG',
                'model': target_model
            }

        # 2. Configuration validation
        is_valid, err_msg, err_code = cls.validate_configuration()
        if not is_valid:
            logger.warning(f"LLM generation rejected: {err_msg} [{err_code}]")
            return {
                'success': False,
                'error': err_msg,
                'error_code': err_code,
                'model': target_model
            }

        # 3. Client retrieval
        try:
            client = cls.get_client()
        except LLMConfigurationError as ce:
            return {
                'success': False,
                'error': ce.message,
                'error_code': ce.error_code,
                'model': target_model
            }
        except Exception as e:
            logger.error(f"Unexpected error creating Gemini client: {str(e)}", exc_info=True)
            return {
                'success': False,
                'error': 'Failed to initialize AI client.',
                'error_code': 'CLIENT_INIT_FAILED',
                'model': target_model
            }

        # 4. Generate content config
        config_kwargs: Dict[str, Any] = {
            'temperature': max(0.0, min(2.0, float(temperature)))
        }
        if max_output_tokens is not None and max_output_tokens > 0:
            config_kwargs['max_output_tokens'] = int(max_output_tokens)
        if system_instruction and system_instruction.strip():
            config_kwargs['system_instruction'] = system_instruction.strip()

        gen_config = types.GenerateContentConfig(**config_kwargs) if types else None

        # 5. Call API with comprehensive error mapping
        try:
            logger.info(f"Submitting prompt to Gemini model '{target_model}' (prompt_length={len(clean_prompt)})")
            response = client.models.generate_content(
                model=target_model,
                contents=clean_prompt,
                config=gen_config
            )

            # 6. Evaluate response content
            generated_text = getattr(response, 'text', None)
            candidates = getattr(response, 'candidates', None) or []
            finish_reason = 'STOP'
            if candidates and hasattr(candidates[0], 'finish_reason'):
                finish_reason = str(candidates[0].finish_reason)

            # Check for empty response
            if not generated_text or not generated_text.strip():
                logger.warning(f"Gemini returned empty text for model '{target_model}' (finish_reason={finish_reason})")
                return {
                    'success': False,
                    'error': f'Model returned an empty response (finish reason: {finish_reason}).',
                    'error_code': 'EMPTY_RESPONSE',
                    'finish_reason': finish_reason,
                    'model': target_model
                }

            # Extract token usage metadata if available
            usage_dict = {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0}
            usage_meta = getattr(response, 'usage_metadata', None)
            if usage_meta:
                usage_dict = {
                    'prompt_tokens': getattr(usage_meta, 'prompt_token_count', 0) or 0,
                    'completion_tokens': getattr(usage_meta, 'candidates_token_count', 0) or 0,
                    'total_tokens': getattr(usage_meta, 'total_token_count', 0) or 0
                }

            logger.info(f"Successfully generated response from Gemini '{target_model}' (len={len(generated_text)})")
            return {
                'success': True,
                'text': generated_text.strip(),
                'model': target_model,
                'finish_reason': finish_reason,
                'usage': usage_dict
            }

        except Exception as exc:
            return cls._handle_api_exception(exc, target_model)

    @classmethod
    def _handle_api_exception(cls, exc: Exception, model: str) -> Dict[str, Any]:
        """
        Translates raw SDK exceptions into safe, sanitized error responses without leaking credentials.
        """
        exc_str = str(exc)
        exc_name = type(exc).__name__

        # APIError check from google.genai.errors
        code = getattr(exc, 'code', None)
        status_code = getattr(exc, 'status_code', None) or code

        # 1. Authentication / Permission errors (HTTP 400 with API_KEY_INVALID, 401, 403)
        if (
            status_code in (401, 403) or 
            'API_KEY_INVALID' in exc_str or 
            'PERMISSION_DENIED' in exc_str or 
            'Forbidden' in exc_str or
            'API key not valid' in exc_str
        ):
            logger.error(f"Gemini API authentication failed for model '{model}': status={status_code}")
            return {
                'success': False,
                'error': 'Gemini API authentication failed. Please verify the configured API key.',
                'error_code': 'AUTH_FAILED',
                'model': model
            }

        # 2. Rate limits and quota exhaustion (HTTP 429 / RESOURCE_EXHAUSTED)
        if status_code == 429 or 'RESOURCE_EXHAUSTED' in exc_str or 'quota' in exc_str.lower() or 'rate limit' in exc_str.lower():
            logger.warning(f"Gemini API rate limit or quota exceeded for model '{model}'")
            return {
                'success': False,
                'error': 'Gemini API rate limit or quota exceeded. Please try again shortly.',
                'error_code': 'RATE_LIMIT_EXCEEDED',
                'model': model
            }

        # 3. Model Not Found / Unsupported Model (HTTP 404 / NOT_FOUND)
        if status_code == 404 or 'NOT_FOUND' in exc_str or 'is not found' in exc_str or 'unsupported' in exc_str.lower():
            logger.error(f"Configured Gemini model '{model}' not found or unsupported")
            return {
                'success': False,
                'error': f"The requested Gemini model '{model}' is not available or unsupported for this account.",
                'error_code': 'MODEL_NOT_FOUND',
                'model': model
            }

        # 4. Timeout errors
        if 'timeout' in exc_str.lower() or 'timed out' in exc_str.lower() or isinstance(exc, TimeoutError):
            logger.warning(f"Gemini API request timed out for model '{model}'")
            return {
                'success': False,
                'error': 'Gemini API request timed out. Please try again.',
                'error_code': 'TIMEOUT',
                'model': model
            }

        # 5. Network / Connectivity failures
        if (
            'connect' in exc_str.lower() or 
            'network' in exc_str.lower() or 
            isinstance(exc, (ConnectionError, OSError)) or
            'getaddrinfo' in exc_str.lower()
        ):
            logger.error(f"Network error connecting to Gemini API service: {exc_name}")
            return {
                'success': False,
                'error': 'Network connection to Gemini API service failed. Please check network connectivity.',
                'error_code': 'NETWORK_ERROR',
                'model': model
            }

        # 6. General fallback
        logger.error(f"Unhandled Gemini API error [{exc_name}]: {exc_str[:200]}", exc_info=True)
        return {
            'success': False,
            'error': 'An unexpected error occurred during AI text generation.',
            'error_code': 'API_ERROR',
            'model': model
        }
