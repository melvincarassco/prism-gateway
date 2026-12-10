import time
import uuid
from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str


class ChatCompletionRequest(BaseModel):
    """OpenAI-compatible /v1/chat/completions request payload."""

    model: str = Field(..., min_length=1)
    messages: list[ChatMessage] = Field(..., min_length=1)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    stream: bool = False


class UsageStats(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class ChoiceMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    content: str


class Choice(BaseModel):
    index: int = 0
    message: ChoiceMessage
    finish_reason: Literal["stop", "length", "error"] = "stop"


class AttemptRecord(BaseModel):
    target_name: str
    provider: str
    model: str
    success: bool
    latency_ms: float
    error: str | None = None


class GatewayMetadata(BaseModel):
    """Gateway routing & cost telemetry attached to responses."""

    request_id: str
    target_used: str
    provider_used: str
    fallback_triggered: bool
    cache_hit: bool
    estimated_cost_usd: float
    attempts: list[AttemptRecord] = Field(default_factory=list)


class ChatCompletionResponse(BaseModel):
    """OpenAI-compatible chat completion response enriched with gateway metadata."""

    id: str = Field(default_factory=lambda: f"chatcmpl-{uuid.uuid4().hex[:24]}")
    object: Literal["chat.completion"] = "chat.completion"
    created: int = Field(default_factory=lambda: int(time.time()))
    model: str
    choices: list[Choice]
    usage: UsageStats = Field(default_factory=UsageStats)
    gateway: GatewayMetadata | None = None


class DeltaContent(BaseModel):
    role: Literal["assistant"] | None = None
    content: str | None = None


class StreamChoice(BaseModel):
    index: int = 0
    delta: DeltaContent
    finish_reason: Literal["stop", "length"] | None = None


class StreamChunk(BaseModel):
    """OpenAI-compatible SSE streaming chunk."""

    id: str
    object: Literal["chat.completion.chunk"] = "chat.completion.chunk"
    created: int
    model: str
    choices: list[StreamChoice]
