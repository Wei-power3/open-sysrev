"""Provider-agnostic LLM adapter, versioned prompt registry, response cache (Phase 1).

No pipeline stage calls a model yet; screening and extraction (later phases) will use
:class:`LLMClient`.
"""

from open_sysrev.llm.cache import ResponseCache, cache_key
from open_sysrev.llm.client import (
    DEFAULT_MODEL,
    DEFAULT_PARAMS,
    MODEL_ENV,
    LLMClient,
    LLMResult,
    StructuredOutputError,
    StructuredResult,
    default_model,
)
from open_sysrev.llm.fake import FakeProvider
from open_sysrev.llm.litellm_provider import LiteLLMProvider
from open_sysrev.llm.prompts import Prompt, PromptError, PromptRegistry, parse_prompt
from open_sysrev.llm.types import LLMRequest, LLMResponse, Message, Provider, ProviderError

__all__ = [
    "DEFAULT_MODEL",
    "DEFAULT_PARAMS",
    "MODEL_ENV",
    "FakeProvider",
    "LLMClient",
    "LLMRequest",
    "LLMResponse",
    "LLMResult",
    "LiteLLMProvider",
    "Message",
    "Prompt",
    "PromptError",
    "PromptRegistry",
    "Provider",
    "ProviderError",
    "ResponseCache",
    "StructuredOutputError",
    "StructuredResult",
    "cache_key",
    "default_model",
    "parse_prompt",
]
