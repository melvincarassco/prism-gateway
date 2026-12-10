from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from backend.app.core.config import TargetConfig
from backend.app.core.schemas import ChatCompletionRequest, UsageStats


class ProviderError(Exception):
    """Base error raised by an upstream LLM provider adapter."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class RetryableProviderError(ProviderError):
    """Transient error (429, 5xx, timeout, network) eligible for retry/fallback."""


class FatalProviderError(ProviderError):
    """Non-retryable client/auth error (400, 401, 403, 404)."""


@dataclass(frozen=True)
class ProviderResult:
    content: str
    usage: UsageStats
    finish_reason: Literal["stop", "length"] = "stop"


@runtime_checkable
class LLMProvider(Protocol):
    """Unified interface for upstream LLM providers."""

    async def complete(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> ProviderResult: ...

    def stream(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> AsyncIterator[str]: ...

    async def is_healthy(self, target: TargetConfig) -> bool: ...


def classify_http_error(status_code: int, body: str) -> ProviderError:
    """Map HTTP status codes into retryable vs fatal provider errors."""
    msg = f"Upstream HTTP {status_code}: {body[:200]}"
    if status_code == 429 or status_code >= 500:
        return RetryableProviderError(msg, status_code=status_code)
    return FatalProviderError(msg, status_code=status_code)
