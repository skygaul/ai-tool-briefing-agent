from __future__ import annotations

from ..config import Settings
from .base import LLM, LLMError, LLMResponse, ToolCall, Usage, assistant_msg, tool_msg, user_msg  # noqa: F401


def get_llm(settings: Settings) -> LLM:
    """LLM_PROVIDER 환경변수로 제공자를 고른다. 루프 코드는 제공자를 모른다."""
    if settings.provider == "gemini":
        from .gemini import GeminiLLM
        return GeminiLLM(settings.gemini_api_key, settings.fallback_model, extra_keys=settings.gemini_extra_keys)
    if settings.provider == "claude":
        from .claude import ClaudeLLM
        return ClaudeLLM()
    raise LLMError(f"알 수 없는 LLM_PROVIDER: {settings.provider}", fatal=True)
