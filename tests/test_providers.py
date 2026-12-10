import httpx
import pytest
import respx

from backend.app.core.config import TargetConfig
from backend.app.core.schemas import ChatCompletionRequest, ChatMessage
from backend.app.providers.base import FatalProviderError, RetryableProviderError
from backend.app.providers.ollama import OllamaProvider
from backend.app.providers.openai_compat import OpenAICompatProvider


@respx.mock
async def test_ollama_provider_complete_and_retryable_503() -> None:
    target = TargetConfig(
        name="ollama-test",
        provider="ollama",
        model="llama3.2:3b",
        base_url="http://ollama.local:11434",
    )
    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[ChatMessage(role="user", content="Ping")],
    )
    provider = OllamaProvider()

    respx.post("http://ollama.local:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {"content": "Pong"},
                "prompt_eval_count": 5,
                "eval_count": 2,
            },
        )
    )
    res = await provider.complete(target, req)
    assert res.content == "Pong"
    assert res.usage.total_tokens == 7

    respx.post("http://ollama.local:11434/api/chat").mock(
        return_value=httpx.Response(503, text="overloaded")
    )
    with pytest.raises(RetryableProviderError):
        await provider.complete(target, req)


@respx.mock
async def test_openai_provider_classifies_401_fatal_and_429_retryable() -> None:
    target = TargetConfig(
        name="openai-test",
        provider="openai",
        model="gpt-4o-mini",
        base_url="https://api.openai.com/v1",
    )
    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[ChatMessage(role="user", content="Hello")],
    )
    provider = OpenAICompatProvider(api_key="sk-test")

    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(401, text="invalid key")
    )
    with pytest.raises(FatalProviderError):
        await provider.complete(target, req)

    respx.post("https://api.openai.com/v1/chat/completions").mock(
        return_value=httpx.Response(429, text="rate limited")
    )
    with pytest.raises(RetryableProviderError):
        await provider.complete(target, req)
