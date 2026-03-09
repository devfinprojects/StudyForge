"""
StudyForge — M13: AI Question Generator
========================================

Purpose:
    Generate questions, explanations, and study notes using LLM providers
    (local Ollama, OpenAI, Claude/Anthropic, Google Gemini).  Implements
    the provider-factory pattern so that all providers expose the same
    interface.  Handles prompt construction, JSON response parsing,
    retry logic with exponential backoff, and API-key encryption.

Features Implemented:
    - I21: AI Question Generation (from books / content / highlights)
    - I23: Explanation Generator (fill missing explanations)
    - I28: AI Study Notes Generator

Dependencies:
    - M06: question_manager (question type validation, insertion)
    - M02: settings_manager (provider config, API keys, quality setting)
    - M03: constants        (enums, retry params, Result dataclass)
    - M32: logger           (centralised logging)

Layer: Intelligence (Level 5)
"""

import json
import time
import hashlib
import traceback
import threading
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from abc import ABC, abstractmethod

# ---------------------------------------------------------------------------
# Optional provider SDKs — graceful degradation
# ---------------------------------------------------------------------------
try:
    import ollama as ollama_client
    OLLAMA_AVAILABLE = True
except ImportError:
    ollama_client = None
    OLLAMA_AVAILABLE = False

try:
    import openai as openai_lib
    OPENAI_AVAILABLE = True
except ImportError:
    openai_lib = None
    OPENAI_AVAILABLE = False

try:
    import anthropic as anthropic_lib
    ANTHROPIC_AVAILABLE = True
except ImportError:
    anthropic_lib = None
    ANTHROPIC_AVAILABLE = False

try:
    import google.generativeai as genai_lib
    GEMINI_AVAILABLE = True
except ImportError:
    genai_lib = None
    GEMINI_AVAILABLE = False

try:
    from cryptography.fernet import Fernet
    CRYPTO_AVAILABLE = True
except ImportError:
    Fernet = None
    CRYPTO_AVAILABLE = False

from config.constants import (
    QUESTION_TYPES,
    DIFFICULTY_LEVELS,
    SOURCE_TYPES,
    MAX_RETRIES,
    RETRY_BACKOFF,
    Result,
)
from tools.logger import AppLogger

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------
MODULE_NAME: str = "ai_question_generator"

MAX_TOKENS_PER_CHUNK: int = 4000
MAX_CHARS_PER_CHUNK: int = 12000  # ~4000 tokens ≈ 12000 chars
DEFAULT_TEMPERATURE: float = 0.7
DEFAULT_MAX_RESPONSE_TOKENS: int = 4096

QUALITY_SETTINGS: Dict[str, Dict[str, Any]] = {
    "fast": {
        "temperature": 0.8,
        "max_tokens": 2048,
        "detail_level": "concise",
    },
    "balanced": {
        "temperature": 0.7,
        "max_tokens": 4096,
        "detail_level": "moderate",
    },
    "thorough": {
        "temperature": 0.5,
        "max_tokens": 8192,
        "detail_level": "detailed",
    },
}

PROVIDER_NAMES: Dict[str, str] = {
    "local": "Ollama (Local)",
    "openai": "OpenAI",
    "claude": "Anthropic Claude",
    "gemini": "Google Gemini",
}

DEFAULT_MODELS: Dict[str, str] = {
    "local": "llama3",
    "openai": "gpt-3.5-turbo",
    "claude": "claude-3-haiku-20240307",
    "gemini": "gemini-2.5-flash",
}

# Machine-specific salt for API key encryption
_ENCRYPTION_SALT: bytes = b"studyforge_local_key_v1"


# ---------------------------------------------------------------------------
# AIGenConfig — configuration dataclass
# ---------------------------------------------------------------------------
@dataclass
class AIGenConfig:
    """
    Configuration for an AI generation request.

    Attributes:
        question_types: List of question type codes to generate.
        difficulty:     Target difficulty level.
        count:          Approximate number of questions to generate.
        quality:        fast / balanced / thorough.
        source_pages:   Optional page range tuple (start, end).
        highlights_only: If True, use only highlighted/annotated text.
    """
    question_types: List[str] = field(default_factory=lambda: [
        QUESTION_TYPES.MCQ, QUESTION_TYPES.TRUE_FALSE,
        QUESTION_TYPES.FILL_BLANK,
    ])
    difficulty: str = "medium"
    count: int = 10
    quality: str = "balanced"
    source_pages: Optional[Tuple[int, int]] = None
    highlights_only: bool = False


# ---------------------------------------------------------------------------
# QuestionDraft (shared with M12, re-declared for independence)
# ---------------------------------------------------------------------------
@dataclass
class QuestionDraft:
    """AI-generated question before user approval and DB insertion."""
    question_type: str = ""
    question_text: str = ""
    options: List[str] = field(default_factory=list)
    correct_answer: str = ""
    explanation: str = ""
    hint: str = ""
    difficulty: str = "medium"
    source_type: str = "ai_generated"
    source_content_id: Optional[int] = None
    source_book_id: Optional[int] = None
    source_page: Optional[int] = None
    confidence_score: float = 0.0


# ═══════════════════════════════════════════════════════════════════════════
# Abstract Base Provider
# ═══════════════════════════════════════════════════════════════════════════
class BaseProvider(ABC):
    """
    Abstract interface that every AI provider must implement.

    Subclasses handle connection, generation, and model listing
    for their specific SDK.
    """

    def __init__(self, logger: Optional[AppLogger] = None) -> None:
        self._logger = logger
        self._connected: bool = False
        self._model: str = ""

    def _log(self, level: str, func: str, msg: str,
             details: Optional[Dict[str, Any]] = None) -> None:
        if self._logger is not None:
            self._logger.log(level, MODULE_NAME, func, msg, details)

    @abstractmethod
    def connect(self, api_key: str = "", model: str = "") -> Result:
        """Verify provider is reachable and credentials are valid."""
        ...

    @abstractmethod
    def generate(self, prompt: str, model: str = "",
                 temperature: float = 0.7,
                 max_tokens: int = 4096) -> Result:
        """Send prompt and return raw response text."""
        ...

    @abstractmethod
    def available_models(self) -> Result:
        """Return list of available model names."""
        ...

    @property
    def is_connected(self) -> bool:
        return self._connected


# ═══════════════════════════════════════════════════════════════════════════
# Local Provider — Ollama
# ═══════════════════════════════════════════════════════════════════════════
class LocalProvider(BaseProvider):
    """Ollama local LLM inference provider."""

    def connect(self, api_key: str = "", model: str = "") -> Result:
        self._log("DEBUG", "LocalProvider.connect", "Entered")
        if not OLLAMA_AVAILABLE:
            return Result(success=False,
                          error="ollama package not installed",
                          error_code="MISSING_PACKAGE")
        try:
            models = ollama_client.list()
            self._connected = True
            self._model = model or DEFAULT_MODELS["local"]
            model_names = []
            if isinstance(models, dict) and "models" in models:
                model_names = [m.get("name", "") for m in models["models"]]
            elif isinstance(models, list):
                model_names = [str(m) for m in models]
            self._log("INFO", "LocalProvider.connect",
                      f"Connected. Models: {len(model_names)}")
            return Result(success=True, data={"models": model_names})
        except Exception as exc:
            self._log("ERROR", "LocalProvider.connect", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Ollama connection failed: {exc}",
                          error_code="CONNECTION_FAILED")

    def generate(self, prompt: str, model: str = "",
                 temperature: float = 0.7,
                 max_tokens: int = 4096) -> Result:
        self._log("DEBUG", "LocalProvider.generate",
                  f"Entered | model={model or self._model}")
        if not self._connected:
            conn = self.connect(model=model)
            if not conn.success:
                return conn
        try:
            use_model = model or self._model
            response = ollama_client.generate(
                model=use_model,
                prompt=prompt,
                options={
                    "temperature": temperature,
                    "num_predict": max_tokens,
                },
            )
            text = ""
            if isinstance(response, dict):
                text = response.get("response", "")
            else:
                text = str(response)
            self._log("INFO", "LocalProvider.generate",
                      f"Response length: {len(text)} chars")
            return Result(success=True, data=text)
        except Exception as exc:
            self._log("ERROR", "LocalProvider.generate", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Ollama generation failed: {exc}",
                          error_code="GENERATION_FAILED")

    def available_models(self) -> Result:
        self._log("DEBUG", "LocalProvider.available_models", "Entered")
        if not OLLAMA_AVAILABLE:
            return Result(success=False, error="ollama not installed",
                          error_code="MISSING_PACKAGE")
        try:
            models = ollama_client.list()
            names = []
            if isinstance(models, dict) and "models" in models:
                names = [m.get("name", "") for m in models["models"]]
            elif isinstance(models, list):
                names = [str(m) for m in models]
            return Result(success=True, data=names)
        except Exception as exc:
            return Result(success=False,
                          error=f"Failed to list models: {exc}",
                          error_code="LIST_FAILED")


# ═══════════════════════════════════════════════════════════════════════════
# OpenAI Provider
# ═══════════════════════════════════════════════════════════════════════════
class OpenAIProvider(BaseProvider):
    """OpenAI API provider (GPT models)."""

    def __init__(self, logger: Optional[AppLogger] = None) -> None:
        super().__init__(logger)
        self._client = None

    def connect(self, api_key: str = "", model: str = "") -> Result:
        self._log("DEBUG", "OpenAIProvider.connect", "Entered")
        if not OPENAI_AVAILABLE:
            return Result(success=False,
                          error="openai package not installed",
                          error_code="MISSING_PACKAGE")
        if not api_key:
            return Result(success=False,
                          error="API key required for OpenAI",
                          error_code="MISSING_API_KEY")
        try:
            self._client = openai_lib.OpenAI(api_key=api_key)
            test = self._client.models.list()
            self._connected = True
            self._model = model or DEFAULT_MODELS["openai"]
            self._log("INFO", "OpenAIProvider.connect", "Connected")
            return Result(success=True, data={"status": "connected"})
        except Exception as exc:
            self._log("ERROR", "OpenAIProvider.connect", f"Failed: {exc}")
            return Result(success=False,
                          error=f"OpenAI connection failed: {exc}",
                          error_code="CONNECTION_FAILED")

    def generate(self, prompt: str, model: str = "",
                 temperature: float = 0.7,
                 max_tokens: int = 4096) -> Result:
        self._log("DEBUG", "OpenAIProvider.generate", "Entered")
        if not self._connected or self._client is None:
            return Result(success=False, error="Not connected",
                          error_code="NOT_CONNECTED")
        try:
            use_model = model or self._model
            response = self._client.chat.completions.create(
                model=use_model,
                messages=[
                    {"role": "system",
                     "content": "You are an expert educational content "
                                "creator. Always respond with valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            text = response.choices[0].message.content or ""
            self._log("INFO", "OpenAIProvider.generate",
                      f"Response: {len(text)} chars")
            return Result(success=True, data=text)
        except Exception as exc:
            self._log("ERROR", "OpenAIProvider.generate", f"Failed: {exc}")
            return Result(success=False,
                          error=f"OpenAI generation failed: {exc}",
                          error_code="GENERATION_FAILED")

    def available_models(self) -> Result:
        self._log("DEBUG", "OpenAIProvider.available_models", "Entered")
        if not self._connected or self._client is None:
            return Result(success=False, error="Not connected",
                          error_code="NOT_CONNECTED")
        try:
            models = self._client.models.list()
            names = sorted([m.id for m in models.data
                            if "gpt" in m.id.lower()])
            return Result(success=True, data=names)
        except Exception as exc:
            return Result(success=False,
                          error=f"Failed to list models: {exc}",
                          error_code="LIST_FAILED")


# ═══════════════════════════════════════════════════════════════════════════
# Anthropic Claude Provider
# ═══════════════════════════════════════════════════════════════════════════
class ClaudeProvider(BaseProvider):
    """Anthropic Claude API provider."""

    def __init__(self, logger: Optional[AppLogger] = None) -> None:
        super().__init__(logger)
        self._client = None

    def connect(self, api_key: str = "", model: str = "") -> Result:
        self._log("DEBUG", "ClaudeProvider.connect", "Entered")
        if not ANTHROPIC_AVAILABLE:
            return Result(success=False,
                          error="anthropic package not installed",
                          error_code="MISSING_PACKAGE")
        if not api_key:
            return Result(success=False,
                          error="API key required for Claude",
                          error_code="MISSING_API_KEY")
        try:
            self._client = anthropic_lib.Anthropic(api_key=api_key)
            self._connected = True
            self._model = model or DEFAULT_MODELS["claude"]
            self._log("INFO", "ClaudeProvider.connect", "Connected")
            return Result(success=True, data={"status": "connected"})
        except Exception as exc:
            self._log("ERROR", "ClaudeProvider.connect", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Claude connection failed: {exc}",
                          error_code="CONNECTION_FAILED")

    def generate(self, prompt: str, model: str = "",
                 temperature: float = 0.7,
                 max_tokens: int = 4096) -> Result:
        self._log("DEBUG", "ClaudeProvider.generate", "Entered")
        if not self._connected or self._client is None:
            return Result(success=False, error="Not connected",
                          error_code="NOT_CONNECTED")
        try:
            use_model = model or self._model
            response = self._client.messages.create(
                model=use_model,
                max_tokens=max_tokens,
                temperature=temperature,
                messages=[{"role": "user", "content": prompt}],
                system="You are an expert educational content creator. "
                       "Always respond with valid JSON.",
            )
            text = ""
            if hasattr(response, "content") and response.content:
                for block in response.content:
                    if hasattr(block, "text"):
                        text += block.text
            self._log("INFO", "ClaudeProvider.generate",
                      f"Response: {len(text)} chars")
            return Result(success=True, data=text)
        except Exception as exc:
            self._log("ERROR", "ClaudeProvider.generate", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Claude generation failed: {exc}",
                          error_code="GENERATION_FAILED")

    def available_models(self) -> Result:
        self._log("DEBUG", "ClaudeProvider.available_models", "Entered")
        models = [
            "claude-3-opus-20240229",
            "claude-3-sonnet-20240229",
            "claude-3-haiku-20240307",
            "claude-3-5-sonnet-20241022",
        ]
        return Result(success=True, data=models)


# ═══════════════════════════════════════════════════════════════════════════
# Google Gemini Provider
# ═══════════════════════════════════════════════════════════════════════════
class GeminiProvider(BaseProvider):
    """Google Gemini / Generative AI provider."""

    def __init__(self, logger: Optional[AppLogger] = None) -> None:
        super().__init__(logger)
        self._gen_model = None

    def connect(self, api_key: str = "", model: str = "") -> Result:
        self._log("DEBUG", "GeminiProvider.connect", "Entered")
        if not GEMINI_AVAILABLE:
            return Result(success=False,
                          error="google-generativeai package not installed",
                          error_code="MISSING_PACKAGE")
        if not api_key:
            return Result(success=False,
                          error="API key required for Gemini",
                          error_code="MISSING_API_KEY")
        try:
            genai_lib.configure(api_key=api_key)
            use_model = model or DEFAULT_MODELS["gemini"]
            self._gen_model = genai_lib.GenerativeModel(use_model)
            # Quick test
            test = self._gen_model.generate_content("Say OK")
            self._connected = True
            self._model = use_model
            self._log("INFO", "GeminiProvider.connect", "Connected")
            return Result(success=True, data={"status": "connected"})
        except Exception as exc:
            self._log("ERROR", "GeminiProvider.connect", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Gemini connection failed: {exc}",
                          error_code="CONNECTION_FAILED")

    def generate(self, prompt: str, model: str = "",
                 temperature: float = 0.7,
                 max_tokens: int = 4096) -> Result:
        self._log("DEBUG", "GeminiProvider.generate", "Entered")
        if not self._connected or self._gen_model is None:
            return Result(success=False, error="Not connected",
                          error_code="NOT_CONNECTED")
        try:
            gen_config = genai_lib.types.GenerationConfig(
                temperature=temperature,
                max_output_tokens=max_tokens,
            )
            response = self._gen_model.generate_content(
                prompt, generation_config=gen_config)
            text = response.text if hasattr(response, "text") else ""
            self._log("INFO", "GeminiProvider.generate",
                      f"Response: {len(text)} chars")
            return Result(success=True, data=text)
        except Exception as exc:
            self._log("ERROR", "GeminiProvider.generate", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Gemini generation failed: {exc}",
                          error_code="GENERATION_FAILED")

    def available_models(self) -> Result:
        self._log("DEBUG", "GeminiProvider.available_models", "Entered")
        if not GEMINI_AVAILABLE:
            return Result(success=False, error="google-generativeai not installed",
                          error_code="MISSING_PACKAGE")
        try:
            models = genai_lib.list_models()
            names = [m.name.replace("models/", "")
                     for m in models
                     if "generateContent" in (m.supported_generation_methods or [])]
            return Result(success=True, data=names)
        except Exception as exc:
            return Result(success=False,
                          error=f"Failed to list models: {exc}",
                          error_code="LIST_FAILED")


# ═══════════════════════════════════════════════════════════════════════════
# Provider Factory
# ═══════════════════════════════════════════════════════════════════════════
def provider_factory(
    provider_name: str,
    logger: Optional[AppLogger] = None,
) -> Optional[BaseProvider]:
    """
    Instantiate the correct provider class for *provider_name*.

    Args:
        provider_name: One of 'local', 'openai', 'claude', 'gemini'.
        logger: Optional AppLogger instance.

    Returns:
        BaseProvider subclass instance, or None for 'off' / unknown.
    """
    mapping: Dict[str, type] = {
        "local": LocalProvider,
        "openai": OpenAIProvider,
        "claude": ClaudeProvider,
        "gemini": GeminiProvider,
    }
    cls = mapping.get(provider_name)
    if cls is None:
        return None
    return cls(logger=logger)


# ═══════════════════════════════════════════════════════════════════════════
# API Key Encryption Helpers
# ═══════════════════════════════════════════════════════════════════════════
class KeyEncryptor:
    """
    Encrypt / decrypt API keys using Fernet symmetric encryption.

    The encryption key is derived deterministically from a machine-
    specific identifier combined with a salt, so the encrypted value
    is only meaningful on the same machine.
    """

    _fernet: Any = None
    _initialised: bool = False

    @classmethod
    def _init(cls) -> bool:
        if cls._initialised:
            return cls._fernet is not None
        cls._initialised = True
        if not CRYPTO_AVAILABLE:
            return False
        try:
            import platform
            import base64
            machine_id = (platform.node() + platform.machine()
                          + platform.system()).encode("utf-8")
            raw = hashlib.sha256(machine_id + _ENCRYPTION_SALT).digest()
            key = base64.urlsafe_b64encode(raw)
            cls._fernet = Fernet(key)
            return True
        except Exception:
            return False

    @classmethod
    def encrypt(cls, plain_text: str) -> str:
        """Encrypt *plain_text* and return base64 token string."""
        if not plain_text:
            return ""
        if not cls._init() or cls._fernet is None:
            return plain_text  # fallback: store as-is
        try:
            return cls._fernet.encrypt(plain_text.encode("utf-8")).decode("utf-8")
        except Exception:
            return plain_text

    @classmethod
    def decrypt(cls, cipher_text: str) -> str:
        """Decrypt *cipher_text* and return original plain string."""
        if not cipher_text:
            return ""
        if not cls._init() or cls._fernet is None:
            return cipher_text
        try:
            return cls._fernet.decrypt(cipher_text.encode("utf-8")).decode("utf-8")
        except Exception:
            return cipher_text


# ═══════════════════════════════════════════════════════════════════════════
# AIQuestionGenerator — main public class
# ═══════════════════════════════════════════════════════════════════════════
class AIQuestionGenerator:
    """
    Orchestrates AI-powered question generation across all providers.

    Handles text chunking, prompt construction, response parsing,
    retry logic, and deduplication.  Delegates actual LLM calls to
    the pluggable BaseProvider subclasses.
    """

    def __init__(
        self,
        settings_manager=None,
        logger: Optional[AppLogger] = None,
    ) -> None:
        """
        Initialise the generator.

        Args:
            settings_manager: M02 SettingsManager instance for reading
                provider config, API keys, quality settings.
            logger: Optional AppLogger.
        """
        self._settings = settings_manager
        self._logger = logger
        self._provider: Optional[BaseProvider] = None
        self._provider_name: str = "off"
        self._model: str = ""
        self._lock = threading.Lock()
        self._log("DEBUG", "__init__", "AIQuestionGenerator initialised")

    # ------------------------------------------------------------------ #
    # Internal helpers                                                     #
    # ------------------------------------------------------------------ #

    def _log(self, level: str, func: str, msg: str,
             details: Optional[Dict[str, Any]] = None) -> None:
        if self._logger is not None:
            self._logger.log(level, MODULE_NAME, func, msg, details)

    def _get_setting(self, key: str, default: Any = "") -> Any:
        """Read a setting, returning *default* when settings_manager is None."""
        if self._settings is None:
            return default
        try:
            return self._settings.get_setting(key)
        except Exception:
            return default

    def _ensure_provider(self) -> Result:
        """Lazy-initialise the configured provider if not already done."""
        with self._lock:
            if self._provider is not None and self._provider.is_connected:
                return Result(success=True)

            name = str(self._get_setting("ai_provider", "off")).lower()
            if name == "off":
                return Result(success=False,
                              error="AI provider is disabled (set to 'off')",
                              error_code="AI_DISABLED")

            model = str(self._get_setting("ai_model", ""))
            encrypted_key = str(self._get_setting("ai_api_key_encrypted", ""))
            api_key = KeyEncryptor.decrypt(encrypted_key) if encrypted_key else ""

            provider = provider_factory(name, self._logger)
            if provider is None:
                return Result(success=False,
                              error=f"Unknown AI provider: {name}",
                              error_code="UNKNOWN_PROVIDER")

            conn = provider.connect(api_key=api_key, model=model)
            if not conn.success:
                return conn

            self._provider = provider
            self._provider_name = name
            self._model = model or DEFAULT_MODELS.get(name, "")
            self._log("INFO", "_ensure_provider",
                      f"Provider ready: {name} / {self._model}")
            return Result(success=True)

    def _call_with_retry(
        self,
        prompt: str,
        temperature: float = 0.7,
        max_tokens: int = 4096,
    ) -> Result:
        """
        Call the provider's generate() with exponential-backoff retry.

        Retries up to MAX_RETRIES times with delays from RETRY_BACKOFF.
        """
        backoff = RETRY_BACKOFF if isinstance(RETRY_BACKOFF, list) else [1, 2, 4]
        last_error = ""

        for attempt in range(MAX_RETRIES):
            result = self._provider.generate(
                prompt=prompt,
                model=self._model,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            if result.success:
                return result

            last_error = result.error or "Unknown error"
            self._log("WARNING", "_call_with_retry",
                      f"Attempt {attempt + 1}/{MAX_RETRIES} failed: "
                      f"{last_error}")

            # Check for rate-limiting
            if "rate" in last_error.lower() or "429" in last_error:
                wait = backoff[attempt] if attempt < len(backoff) else backoff[-1]
                wait *= 2  # extra wait for rate limits
            else:
                wait = backoff[attempt] if attempt < len(backoff) else backoff[-1]

            if attempt < MAX_RETRIES - 1:
                time.sleep(wait)

        return Result(success=False,
                      error=f"All {MAX_RETRIES} attempts failed: {last_error}",
                      error_code="MAX_RETRIES_EXCEEDED")

    # ================================================================== #
    # PUBLIC API                                                           #
    # ================================================================== #

    def connect_provider(
        self,
        provider: str,
        model: str,
        api_key: str,
    ) -> Result:
        """
        Test connectivity to a specific provider / model / key combo.

        Does NOT persist settings — just validates the connection.

        Args:
            provider: Provider name (local / openai / claude / gemini).
            model: Model identifier string.
            api_key: Plain-text API key (empty for local).

        Returns:
            Result(success=True) on successful connection.
        """
        self._log("DEBUG", "connect_provider",
                  f"Entered | provider={provider} model={model}")
        try:
            p = provider_factory(provider, self._logger)
            if p is None:
                return Result(success=False,
                              error=f"Unknown provider: {provider}",
                              error_code="UNKNOWN_PROVIDER")
            return p.connect(api_key=api_key, model=model)
        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "connect_provider", f"Failed: {exc}",
                      {"traceback": tb})
            return Result(success=False,
                          error=f"Connection test failed: {exc}",
                          error_code="CONNECTION_FAILED")

    def get_available_models(self, provider: str) -> Result:
        """
        List models available from *provider*.

        Args:
            provider: Provider name string.

        Returns:
            Result(data=List[str]) — model name list.
        """
        self._log("DEBUG", "get_available_models",
                  f"Entered | provider={provider}")
        try:
            api_key = ""
            encrypted = str(self._get_setting("ai_api_key_encrypted", ""))
            if encrypted:
                api_key = KeyEncryptor.decrypt(encrypted)

            p = provider_factory(provider, self._logger)
            if p is None:
                return Result(success=False,
                              error=f"Unknown provider: {provider}",
                              error_code="UNKNOWN_PROVIDER")

            if provider != "local":
                conn = p.connect(api_key=api_key, model="")
                if not conn.success:
                    return conn

            return p.available_models()
        except Exception as exc:
            self._log("ERROR", "get_available_models", f"Failed: {exc}")
            return Result(success=False,
                          error=f"Model listing failed: {exc}",
                          error_code="LIST_FAILED")

    # ------------------------------------------------------------------ #

    def generate_from_content(
        self,
        content_blocks: List[Dict[str, Any]],
        config: Optional[AIGenConfig] = None,
    ) -> Result:
        """
        Generate questions from content blocks using AI.

        Args:
            content_blocks: List of dicts with 'content_text' and
                optional 'id', 'subtopic_id', 'page_number'.
            config: AIGenConfig (uses defaults if None).

        Returns:
            Result(data=List[QuestionDraft]) on success.
        """
        self._log("DEBUG", "generate_from_content",
                  f"Entered | blocks={len(content_blocks)}")
        try:
            prov = self._ensure_provider()
            if not prov.success:
                return prov

            if config is None:
                config = AIGenConfig()

            text = "\n\n".join(
                b.get("content_text", "").strip()
                for b in content_blocks
                if b.get("content_text", "").strip()
            )
            if not text:
                return Result(success=False,
                              error="No text content in blocks",
                              error_code="EMPTY_CONTENT")

            chunks = self._chunk_text(text)
            quality = QUALITY_SETTINGS.get(
                config.quality, QUALITY_SETTINGS["balanced"])

            all_drafts: List[QuestionDraft] = []
            per_chunk = max(1, config.count // max(len(chunks), 1))
            warnings: List[str] = []

            for i, chunk in enumerate(chunks):
                prompt = self.build_prompt(chunk, config, per_chunk)
                result = self._call_with_retry(
                    prompt=prompt,
                    temperature=quality["temperature"],
                    max_tokens=quality["max_tokens"],
                )
                if not result.success:
                    warnings.append(
                        f"Chunk {i + 1}/{len(chunks)} failed: {result.error}")
                    continue

                parsed = self.parse_ai_response(result.data or "")
                if parsed.success and parsed.data:
                    for draft in parsed.data:
                        draft.source_type = SOURCE_TYPES.AI_GENERATED
                        self._assign_source_from_blocks(
                            draft, content_blocks, chunk)
                    all_drafts.extend(parsed.data)
                else:
                    warnings.append(
                        f"Chunk {i + 1}: parse failed — {parsed.error}")

            all_drafts = self._deduplicate_drafts(all_drafts)
            self._log("INFO", "generate_from_content",
                      f"Generated {len(all_drafts)} questions "
                      f"from {len(chunks)} chunks")
            return Result(success=True, data=all_drafts, warnings=warnings)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "generate_from_content",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"AI generation failed: {exc}",
                          error_code="GENERATION_ERROR")

    # ------------------------------------------------------------------ #

    def generate_from_book(
        self,
        book_id: int,
        config: Optional[AIGenConfig] = None,
        book_reader_engine=None,
    ) -> Result:
        """
        Generate questions from a library book (Feature I21).

        Extracts text from the specified book (full, page range, or
        highlights only) and passes it through generate_from_content.

        Args:
            book_id: library_books.id
            config: AIGenConfig (with optional source_pages / highlights_only).
            book_reader_engine: M10 instance for page/text extraction.

        Returns:
            Result(data=List[QuestionDraft]).
        """
        self._log("DEBUG", "generate_from_book",
                  f"Entered | book_id={book_id}")
        try:
            if book_reader_engine is None:
                return Result(success=False,
                              error="Book reader engine not provided",
                              error_code="MISSING_DEPENDENCY")

            if config is None:
                config = AIGenConfig()

            # Get book info
            book = book_reader_engine.get_book(book_id)
            if book is None:
                return Result(success=False,
                              error=f"Book {book_id} not found",
                              error_code="NOT_FOUND")

            # Extract text pages
            content_blocks: List[Dict[str, Any]] = []
            total_pages = book.get("total_pages", 0)

            if config.source_pages:
                start_pg, end_pg = config.source_pages
                start_pg = max(1, start_pg)
                end_pg = min(total_pages, end_pg)
            else:
                start_pg, end_pg = 1, total_pages

            try:
                import fitz
                file_path = book.get("file_path", "")
                pdf_doc = fitz.open(file_path)
                for pg_num in range(start_pg - 1, min(end_pg, len(pdf_doc))):
                    page = pdf_doc[pg_num]
                    text = page.get_text("text")
                    if text and text.strip():
                        content_blocks.append({
                            "content_text": text.strip(),
                            "id": None,
                            "subtopic_id": None,
                            "page_number": pg_num + 1,
                        })
                pdf_doc.close()
            except Exception as exc:
                self._log("WARNING", "generate_from_book",
                          f"PDF extraction error: {exc}")
                return Result(success=False,
                              error=f"Could not extract book text: {exc}",
                              error_code="EXTRACTION_FAILED")

            if not content_blocks:
                return Result(success=False,
                              error="No text extracted from book",
                              error_code="EMPTY_CONTENT")

            # Attach book source to results
            result = self.generate_from_content(content_blocks, config)
            if result.success and result.data:
                for draft in result.data:
                    draft.source_book_id = book_id

            return result

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "generate_from_book",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Book generation failed: {exc}",
                          error_code="GENERATION_ERROR")

    # ------------------------------------------------------------------ #

    def generate_from_highlights(
        self,
        book_id: int,
        config: Optional[AIGenConfig] = None,
        book_reader_engine=None,
    ) -> Result:
        """
        Generate questions from highlighted annotations (Feature I20).

        Args:
            book_id: library_books.id
            config: AIGenConfig.
            book_reader_engine: M10 instance.

        Returns:
            Result(data=List[QuestionDraft]).
        """
        self._log("DEBUG", "generate_from_highlights",
                  f"Entered | book_id={book_id}")
        try:
            if book_reader_engine is None:
                return Result(success=False,
                              error="Book reader engine not provided",
                              error_code="MISSING_DEPENDENCY")

            if config is None:
                config = AIGenConfig()

            # Get all highlight annotations
            annotations = book_reader_engine.get_annotations(book_id, page=None)
            if not isinstance(annotations, list):
                annotations = []

            highlights = [a for a in annotations
                          if a.get("annotation_type") == "highlight"
                          and a.get("content", "").strip()]

            if not highlights:
                return Result(success=False,
                              error="No highlights found in this book",
                              error_code="NO_HIGHLIGHTS")

            content_blocks = [
                {
                    "content_text": h.get("content", ""),
                    "id": h.get("id"),
                    "subtopic_id": None,
                    "page_number": h.get("page_number"),
                }
                for h in highlights
            ]

            result = self.generate_from_content(content_blocks, config)
            if result.success and result.data:
                for draft in result.data:
                    draft.source_book_id = book_id

            return result

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "generate_from_highlights",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Highlight generation failed: {exc}",
                          error_code="GENERATION_ERROR")

    # ------------------------------------------------------------------ #

    def generate_explanations(
        self,
        question_ids: List[int],
        question_manager=None,
    ) -> Result:
        """
        Generate explanations for questions that lack them (Feature I23).

        Args:
            question_ids: List of question IDs needing explanations.
            question_manager: M06 QuestionManager instance.

        Returns:
            Result(data={"updated": int, "failed": int}).
        """
        self._log("DEBUG", "generate_explanations",
                  f"Entered | {len(question_ids)} questions")
        try:
            prov = self._ensure_provider()
            if not prov.success:
                return prov

            if question_manager is None:
                return Result(success=False,
                              error="Question manager not provided",
                              error_code="MISSING_DEPENDENCY")

            quality = QUALITY_SETTINGS.get(
                str(self._get_setting("ai_quality", "balanced")),
                QUALITY_SETTINGS["balanced"])

            updated = 0
            failed = 0

            for qid in question_ids:
                q = question_manager.get_question(qid)
                if q is None:
                    failed += 1
                    continue

                prompt = (
                    f"Explain why the correct answer to this question is "
                    f"what it is.\n\n"
                    f"Question: {q.get('question_text', '')}\n"
                    f"Correct Answer: {q.get('correct_answer', '')}\n\n"
                    f"Provide a clear, concise explanation in 2-4 sentences. "
                    f"Respond with plain text only, no JSON."
                )

                result = self._call_with_retry(
                    prompt=prompt,
                    temperature=quality["temperature"],
                    max_tokens=512,
                )
                if result.success and result.data:
                    explanation = str(result.data).strip()
                    # Strip any JSON wrapping if the model ignores instructions
                    explanation = self._clean_plain_text(explanation)
                    if explanation:
                        update_result = question_manager.update_question(
                            qid, explanation=explanation)
                        if update_result.success:
                            updated += 1
                        else:
                            failed += 1
                    else:
                        failed += 1
                else:
                    failed += 1

            self._log("INFO", "generate_explanations",
                      f"Updated {updated}, failed {failed}")
            return Result(success=True,
                          data={"updated": updated, "failed": failed})

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "generate_explanations",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Explanation generation failed: {exc}",
                          error_code="GENERATION_ERROR")

    # ------------------------------------------------------------------ #

    def generate_study_notes(
        self,
        subtopic_id: int,
        knowledge_manager=None,
    ) -> Result:
        """
        Generate AI study notes for a subtopic (Feature I28).

        Args:
            subtopic_id: subtopics.id
            knowledge_manager: M05 KnowledgeManager instance.

        Returns:
            Result(data=notes_text: str).
        """
        self._log("DEBUG", "generate_study_notes",
                  f"Entered | subtopic_id={subtopic_id}")
        try:
            prov = self._ensure_provider()
            if not prov.success:
                return prov

            if knowledge_manager is None:
                return Result(success=False,
                              error="Knowledge manager not provided",
                              error_code="MISSING_DEPENDENCY")

            # Gather subtopic content
            blocks = knowledge_manager.get_content_blocks(subtopic_id)
            if not blocks:
                return Result(success=False,
                              error="No content found for this subtopic",
                              error_code="EMPTY_CONTENT")

            text = "\n\n".join(
                b.get("content_text", "").strip()
                for b in blocks
                if b.get("content_text", "").strip()
            )

            quality = QUALITY_SETTINGS.get(
                str(self._get_setting("ai_quality", "balanced")),
                QUALITY_SETTINGS["balanced"])

            prompt = (
                f"Generate concise study notes from the following content. "
                f"Include:\n"
                f"- Key points (bulleted)\n"
                f"- Important definitions\n"
                f"- Relationships between concepts\n"
                f"- Summary at the end\n\n"
                f"Content:\n{text[:MAX_CHARS_PER_CHUNK]}\n\n"
                f"Respond with well-formatted study notes in plain text."
            )

            result = self._call_with_retry(
                prompt=prompt,
                temperature=quality["temperature"],
                max_tokens=quality["max_tokens"],
            )

            if not result.success:
                return result

            notes = self._clean_plain_text(str(result.data or ""))
            if not notes:
                return Result(success=False,
                              error="AI returned empty notes",
                              error_code="EMPTY_RESPONSE")

            self._log("INFO", "generate_study_notes",
                      f"Generated {len(notes)} chars of study notes")
            return Result(success=True, data=notes)

        except Exception as exc:
            tb = traceback.format_exc()
            self._log("ERROR", "generate_study_notes",
                      f"Failed: {exc}", {"traceback": tb})
            return Result(success=False,
                          error=f"Study notes generation failed: {exc}",
                          error_code="GENERATION_ERROR")

    # ================================================================== #
    # Prompt Construction & Response Parsing                               #
    # ================================================================== #

    def build_prompt(
        self,
        text: str,
        config: AIGenConfig,
        count_override: Optional[int] = None,
    ) -> str:
        """
        Construct a structured prompt for question generation.

        Args:
            text:           Source text chunk.
            config:         AIGenConfig with types, difficulty, quality.
            count_override: Override the count from config (per-chunk).

        Returns:
            Formatted prompt string.
        """
        self._log("DEBUG", "build_prompt", "Entered")
        count = count_override if count_override is not None else config.count

        type_names = []
        for t in config.question_types:
            if t == QUESTION_TYPES.MCQ:
                type_names.append("multiple choice (MCQ with 4 options)")
            elif t == QUESTION_TYPES.TRUE_FALSE:
                type_names.append("true/false")
            elif t == QUESTION_TYPES.FILL_BLANK:
                type_names.append("fill in the blank")
            elif t == QUESTION_TYPES.SHORT_ANSWER:
                type_names.append("short answer")
            elif t == QUESTION_TYPES.MATCH:
                type_names.append("match the following")

        types_str = ", ".join(type_names) if type_names else "multiple choice"
        quality_detail = QUALITY_SETTINGS.get(
            config.quality, QUALITY_SETTINGS["balanced"])["detail_level"]

        prompt = f"""Generate exactly {count} educational questions from the following text.

Question types to generate: {types_str}
Difficulty level: {config.difficulty}
Detail level: {quality_detail}

IMPORTANT: Respond ONLY with a valid JSON array. Each element must have these fields:
- "question_type": one of "mcq", "true_false", "fill_blank", "short_answer"
- "question_text": the full question string
- "options": array of 4 option strings (for MCQ only, empty array [] for others)
- "correct_answer": the correct answer text
- "explanation": why this is the correct answer (2-3 sentences)
- "hint": a helpful hint for the student
- "difficulty": "{config.difficulty}"

For MCQ: correct_answer must exactly match one of the options.
For true_false: correct_answer must be "True" or "False".
For fill_blank: include "___" in question_text where the blank goes.

SOURCE TEXT:
{text}

Respond with ONLY the JSON array, no other text:"""

        return prompt

    def parse_ai_response(self, response: str) -> Result:
        """
        Parse the raw AI response into a list of QuestionDraft objects.

        Handles common AI quirks: markdown code fences, trailing commas,
        partial responses, nested objects.

        Args:
            response: Raw text from the AI provider.

        Returns:
            Result(data=List[QuestionDraft]) on success.
        """
        self._log("DEBUG", "parse_ai_response",
                  f"Entered | response length={len(response)}")
        if not response or not response.strip():
            return Result(success=False,
                          error="Empty response from AI",
                          error_code="EMPTY_RESPONSE")

        # Strip markdown code fences
        cleaned = response.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            # Remove first line (```json or ```) and last line (```)
            start = 1
            end = len(lines)
            for i in range(len(lines) - 1, -1, -1):
                if lines[i].strip() == "```":
                    end = i
                    break
            cleaned = "\n".join(lines[start:end])

        # Find JSON array boundaries
        arr_start = cleaned.find("[")
        arr_end = cleaned.rfind("]")
        if arr_start != -1 and arr_end != -1 and arr_end > arr_start:
            cleaned = cleaned[arr_start:arr_end + 1]

        # Remove trailing commas before ] (common LLM mistake)
        cleaned = self._fix_json_trailing_commas(cleaned)

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            self._log("WARNING", "parse_ai_response",
                      f"JSON parse failed: {exc}")
            # Attempt line-by-line object extraction
            data = self._extract_json_objects(cleaned)
            if not data:
                return Result(success=False,
                              error=f"Invalid JSON response: {exc}",
                              error_code="INVALID_JSON")

        if not isinstance(data, list):
            data = [data]

        drafts: List[QuestionDraft] = []
        for i, item in enumerate(data):
            if not isinstance(item, dict):
                continue
            draft = self._dict_to_draft(item)
            if draft is not None:
                drafts.append(draft)

        if not drafts:
            return Result(success=False,
                          error="No valid questions parsed from response",
                          error_code="NO_VALID_QUESTIONS")

        self._log("INFO", "parse_ai_response",
                  f"Parsed {len(drafts)} valid questions from "
                  f"{len(data)} items")
        return Result(success=True, data=drafts)

    # ================================================================== #
    # PRIVATE — text & response processing                                 #
    # ================================================================== #

    @staticmethod
    def _chunk_text(text: str) -> List[str]:
        """Split *text* into chunks of at most MAX_CHARS_PER_CHUNK chars."""
        if len(text) <= MAX_CHARS_PER_CHUNK:
            return [text]

        chunks: List[str] = []
        paragraphs = text.split("\n\n")
        current: List[str] = []
        current_len = 0

        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            if current_len + len(para) + 2 > MAX_CHARS_PER_CHUNK:
                if current:
                    chunks.append("\n\n".join(current))
                # If single paragraph exceeds limit, force-split
                if len(para) > MAX_CHARS_PER_CHUNK:
                    for start in range(0, len(para), MAX_CHARS_PER_CHUNK):
                        chunks.append(para[start:start + MAX_CHARS_PER_CHUNK])
                    current = []
                    current_len = 0
                else:
                    current = [para]
                    current_len = len(para)
            else:
                current.append(para)
                current_len += len(para) + 2

        if current:
            chunks.append("\n\n".join(current))

        return chunks if chunks else [text[:MAX_CHARS_PER_CHUNK]]

    @staticmethod
    def _fix_json_trailing_commas(text: str) -> str:
        """Remove trailing commas before ] or } in JSON text."""
        text = text.replace(",]", "]")
        text = text.replace(",}", "}")
        import re
        text = re.sub(r",\s*]", "]", text)
        text = re.sub(r",\s*}", "}", text)
        return text

    @staticmethod
    def _extract_json_objects(text: str) -> List[Dict]:
        """Attempt to extract individual JSON objects from malformed response."""
        objects: List[Dict] = []
        depth = 0
        start = -1

        for i, ch in enumerate(text):
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and start >= 0:
                    try:
                        obj = json.loads(text[start:i + 1])
                        if isinstance(obj, dict):
                            objects.append(obj)
                    except json.JSONDecodeError:
                        pass
                    start = -1

        return objects

    def _dict_to_draft(self, item: Dict[str, Any]) -> Optional[QuestionDraft]:
        """Validate and convert a parsed dict into a QuestionDraft."""
        q_text = str(item.get("question_text", "")).strip()
        q_type = str(item.get("question_type", "")).strip().lower()
        correct = str(item.get("correct_answer", "")).strip()

        if not q_text or not correct:
            return None

        # Normalise type
        type_map = {
            "mcq": QUESTION_TYPES.MCQ,
            "multiple_choice": QUESTION_TYPES.MCQ,
            "multiple choice": QUESTION_TYPES.MCQ,
            "true_false": QUESTION_TYPES.TRUE_FALSE,
            "true/false": QUESTION_TYPES.TRUE_FALSE,
            "truefalse": QUESTION_TYPES.TRUE_FALSE,
            "fill_blank": QUESTION_TYPES.FILL_BLANK,
            "fill_in_the_blank": QUESTION_TYPES.FILL_BLANK,
            "fill in the blank": QUESTION_TYPES.FILL_BLANK,
            "short_answer": QUESTION_TYPES.SHORT_ANSWER,
            "short answer": QUESTION_TYPES.SHORT_ANSWER,
            "match": QUESTION_TYPES.MATCH,
        }
        q_type = type_map.get(q_type, q_type)

        valid_types = {
            QUESTION_TYPES.MCQ, QUESTION_TYPES.TRUE_FALSE,
            QUESTION_TYPES.FILL_BLANK, QUESTION_TYPES.SHORT_ANSWER,
            QUESTION_TYPES.MATCH,
        }
        if q_type not in valid_types:
            q_type = QUESTION_TYPES.MCQ

        # Options
        raw_options = item.get("options", [])
        options: List[str] = []
        if isinstance(raw_options, list):
            options = [str(o).strip() for o in raw_options if str(o).strip()]

        # MCQ validation
        if q_type == QUESTION_TYPES.MCQ:
            if len(options) < 2:
                return None
            # Ensure correct answer is among options
            if correct not in options:
                options_lower = [o.lower() for o in options]
                if correct.lower() in options_lower:
                    idx = options_lower.index(correct.lower())
                    correct = options[idx]
                else:
                    if len(options) >= 4:
                        options[0] = correct
                    else:
                        options.insert(0, correct)

        # True/False validation
        if q_type == QUESTION_TYPES.TRUE_FALSE:
            if correct.lower() not in ("true", "false"):
                correct = "True"
            correct = correct.capitalize()
            options = ["True", "False"]

        # Difficulty
        diff = str(item.get("difficulty", "medium")).lower()
        if diff not in (DIFFICULTY_LEVELS.EASY, DIFFICULTY_LEVELS.MEDIUM,
                        DIFFICULTY_LEVELS.HARD):
            diff = DIFFICULTY_LEVELS.MEDIUM

        explanation = str(item.get("explanation", "")).strip()
        hint = str(item.get("hint", "")).strip()

        return QuestionDraft(
            question_type=q_type,
            question_text=q_text,
            options=options,
            correct_answer=correct,
            explanation=explanation,
            hint=hint,
            difficulty=diff,
            source_type=SOURCE_TYPES.AI_GENERATED,
            confidence_score=0.75,
        )

    @staticmethod
    def _clean_plain_text(text: str) -> str:
        """Strip markdown fences and whitespace from plain-text responses."""
        cleaned = text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.split("\n")
            start = 1
            end = len(lines)
            for i in range(len(lines) - 1, -1, -1):
                if lines[i].strip() == "```":
                    end = i
                    break
            cleaned = "\n".join(lines[start:end]).strip()
        return cleaned

    @staticmethod
    def _assign_source_from_blocks(
        draft: QuestionDraft,
        blocks: List[Dict[str, Any]],
        chunk: str,
    ) -> None:
        """Best-effort assignment of source block metadata to draft."""
        for b in blocks:
            b_text = b.get("content_text", "")
            if not b_text:
                continue
            # Check if any substantial part of this block appears in chunk
            preview = b_text[:100]
            if preview in chunk:
                draft.source_content_id = b.get("id")
                draft.source_page = b.get("page_number")
                return

    @staticmethod
    def _deduplicate_drafts(
        drafts: List[QuestionDraft],
    ) -> List[QuestionDraft]:
        """Remove drafts with identical normalised question text."""
        import re as _re
        seen: set = set()
        unique: List[QuestionDraft] = []
        for d in drafts:
            norm = _re.sub(r"\s+", " ", d.question_text.lower().strip())
            h = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]
            if h not in seen:
                seen.add(h)
                unique.append(d)
        return unique