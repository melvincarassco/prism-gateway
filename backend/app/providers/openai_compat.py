import json
from collections.abc import AsyncIterator
from typing import Literal

import httpx

from backend.app.core.config import TargetConfig
from backend.app.core.schemas import ChatCompletionRequest, UsageStats
from backend.app.providers.base import (
    LLMProvider,
    ProviderResult,
    RetryableProviderError,
    classify_http_error,
)


class OpenAICompatProvider(LLMProvider):
    """Adapter for OpenAI and OpenAI-compatible /v1/chat/completions upstreams."""

    def __init__(self, api_key: str = "") -> None:
        self._api_key = api_key

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    async def is_healthy(self, target: TargetConfig) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(
                    f"{target.base_url.rstrip('/')}/models",
                    headers=self._headers(),
                )
                return resp.status_code == 200
        except Exception:
            return False

    async def complete(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> ProviderResult:
        payload = {
            "model": target.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "stream": False,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens

        url = f"{target.base_url.rstrip('/')}/chat/completions"
        try:
            async with httpx.AsyncClient(timeout=target.timeout_seconds) as client:
                resp = await client.post(url, json=payload, headers=self._headers())
        except httpx.HTTPError as exc:
            raise RetryableProviderError(f"Network/timeout error: {exc}") from exc

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)

        data = resp.json()
        choice = data["choices"][0]
        content = str(choice["message"]["content"])
        raw_usage = data.get("usage", {})
        usage = UsageStats(
            prompt_tokens=int(raw_usage.get("prompt_tokens", 0)),
            completion_tokens=int(raw_usage.get("completion_tokens", 0)),
            total_tokens=int(raw_usage.get("total_tokens", 0)),
        )
        finish: Literal["stop", "length"] = (
            "length" if choice.get("finish_reason") == "length" else "stop"
        )
        return ProviderResult(content=content, usage=usage, finish_reason=finish)

    async def stream(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> AsyncIterator[str]:
        payload = {
            "model": target.model,
            "messages": [m.model_dump() for m in request.messages],
            "temperature": request.temperature,
            "stream": True,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens

        url = f"{target.base_url.rstrip('/')}/chat/completions"
        try:
            async with (
                httpx.AsyncClient(timeout=target.timeout_seconds) as client,
                client.stream("POST", url, json=payload, headers=self._headers()) as resp,
            ):
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    raise classify_http_error(resp.status_code, body)

                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line.slice(5).strip() if hasattr(line, "slice") else line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    chunk = json.loads(data_str)
                    delta = chunk.get("choices", [{}])[0].get("delta", {}).get("content")
                    if delta:
                        yield str(delta)
        except httpx.HTTPError as exc:
            raise RetryableProviderError(f"Stream network/timeout error: {exc}") from exc
