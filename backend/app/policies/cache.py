import hashlib
import json
import time
from dataclasses import dataclass

from backend.app.core.schemas import ChatCompletionRequest, ChatCompletionResponse


@dataclass
class _CacheEntry:
    response: ChatCompletionResponse
    expires_at: float


class ResponseCache:
    """In-memory SHA-256 request-keyed TTL cache for non-streaming completions."""

    def __init__(self, ttl_seconds: float = 60.0) -> None:
        self._ttl = ttl_seconds
        self._store: dict[str, _CacheEntry] = {}

    @staticmethod
    def build_key(request: ChatCompletionRequest) -> str:
        canonical = json.dumps(
            {
                "model": request.model,
                "messages": [m.model_dump() for m in request.messages],
                "temperature": request.temperature,
                "max_tokens": request.max_tokens,
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get(self, request: ChatCompletionRequest) -> ChatCompletionResponse | None:
        if self._ttl <= 0:
            return None
        key = self.build_key(request)
        entry = self._store.get(key)
        if entry is None:
            return None
        if time.monotonic() >= entry.expires_at:
            self._store.pop(key, None)
            return None
        return entry.response

    def set(self, request: ChatCompletionRequest, response: ChatCompletionResponse) -> None:
        if self._ttl <= 0:
            return
        key = self.build_key(request)
        self._store[key] = _CacheEntry(
            response=response,
            expires_at=time.monotonic() + self._ttl,
        )
