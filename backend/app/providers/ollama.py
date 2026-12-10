import json
from collections.abc import AsyncIterator

import httpx

from backend.app.core.config import TargetConfig
from backend.app.core.schemas import ChatCompletionRequest, UsageStats
from backend.app.providers.base import (
    LLMProvider,
    ProviderResult,
    RetryableProviderError,
    classify_http_error,
)


class OllamaProvider(LLMProvider):
    """Adapter for local Ollama /api/chat endpoint."""

    async def is_healthy(self, target: TargetConfig) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(f"{target.base_url.rstrip('/')}/api/tags")
                return resp.status_code == 200
        except Exception:
            return False

    async def complete(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> ProviderResult:
        options: dict[str, object] = {"temperature": request.temperature}
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens

        payload = {
            "model": target.model,
            "messages": [m.model_dump() for m in request.messages],
            "options": options,
            "stream": False,
        }
        url = f"{target.base_url.rstrip('/')}/api/chat"
        try:
            async with httpx.AsyncClient(timeout=target.timeout_seconds) as client:
                resp = await client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise RetryableProviderError(f"Ollama network/timeout error: {exc}") from exc

        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)

        data = resp.json()
        content = str(data.get("message", {}).get("content", ""))
        prompt_tok = int(data.get("prompt_eval_count", 0))
        comp_tok = int(data.get("eval_count", 0))
        usage = UsageStats(
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=prompt_tok + comp_tok,
        )
        return ProviderResult(content=content, usage=usage, finish_reason="stop")

    async def stream(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> AsyncIterator[str]:
        options: dict[str, object] = {"temperature": request.temperature}
        if request.max_tokens is not None:
            options["num_predict"] = request.max_tokens

        payload = {
            "model": target.model,
            "messages": [m.model_dump() for m in request.messages],
            "options": options,
            "stream": True,
        }
        url = f"{target.base_url.rstrip('/')}/api/chat"
        try:
            async with (
                httpx.AsyncClient(timeout=target.timeout_seconds) as client,
                client.stream("POST", url, json=payload) as resp,
            ):
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", errors="replace")
                    raise classify_http_error(resp.status_code, body)

                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    event = json.loads(line)
                    token = event.get("message", {}).get("content", "")
                    if token:
                        yield str(token)
                    if event.get("done"):
                        break
        except httpx.HTTPError as exc:
            raise RetryableProviderError(f"Ollama stream error: {exc}") from exc
