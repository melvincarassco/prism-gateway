from collections.abc import AsyncIterator

import pytest

from backend.app.core.config import RoutePolicy, RoutingTable, Settings, TargetConfig
from backend.app.core.schemas import ChatCompletionRequest, ChatMessage, UsageStats
from backend.app.providers.base import LLMProvider, ProviderResult, RetryableProviderError
from backend.app.routing.circuit_breaker import CircuitState
from backend.app.routing.router import AllTargetsFailedError, GatewayRouter


class StubProvider(LLMProvider):
    def __init__(self, fail_targets: set[str] | None = None) -> None:
        self.fail_targets = fail_targets or set()
        self.calls: list[str] = []

    async def is_healthy(self, target: TargetConfig) -> bool:
        return target.name not in self.fail_targets

    async def complete(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> ProviderResult:
        self.calls.append(target.name)
        if target.name in self.fail_targets:
            raise RetryableProviderError("simulated 503", status_code=503)
        return ProviderResult(
            content=f"reply from {target.name}",
            usage=UsageStats(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    async def stream(
        self, target: TargetConfig, request: ChatCompletionRequest
    ) -> AsyncIterator[str]:
        self.calls.append(target.name)
        if target.name in self.fail_targets:
            raise RetryableProviderError("simulated stream 503", status_code=503)
        yield "hello "
        yield target.name


def _make_router(fail_targets: set[str]) -> tuple[GatewayRouter, StubProvider]:
    table = RoutingTable(
        routes=[
            RoutePolicy(
                alias="gpt-4o-mini",
                strategy="priority",
                targets=[
                    TargetConfig(
                        name="primary",
                        provider="mock",
                        model="m1",
                        base_url="http://p1",
                        priority=1,
                    ),
                    TargetConfig(
                        name="backup",
                        provider="mock",
                        model="m2",
                        base_url="http://p2",
                        priority=2,
                        cost_per_1k_prompt_usd=0.001,
                        cost_per_1k_completion_usd=0.002,
                    ),
                ],
            )
        ]
    )
    settings = Settings(
        circuit_failure_threshold=2,
        max_retries_per_target=1,
        cache_ttl_seconds=60.0,
    )
    stub = StubProvider(fail_targets=fail_targets)
    router = GatewayRouter(
        routing_table=table,
        providers={"mock": stub},
        settings=settings,
        backoff_base_seconds=0.001,
    )
    return router, stub


async def test_fallback_from_failing_primary_to_backup_and_cache() -> None:
    router, stub = _make_router(fail_targets={"primary"})
    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[ChatMessage(role="user", content="Explain circuit breakers")],
    )

    resp = await router.complete(req, tenant_id="acme")
    assert resp.choices[0].message.content == "reply from backup"
    assert resp.gateway is not None
    assert resp.gateway.fallback_triggered is True
    assert resp.gateway.target_used == "backup"
    assert resp.gateway.estimated_cost_usd > 0

    # Primary failed twice (1 initial + 1 retry) -> circuit is now OPEN
    circuits = {c.target_name: c for c in router.circuit_snapshots()}
    assert circuits["primary"].state == CircuitState.OPEN

    # Identical second request hits TTL cache without calling providers
    calls_before = len(stub.calls)
    cached_resp = await router.complete(req, tenant_id="acme")
    assert cached_resp.gateway is not None
    assert cached_resp.gateway.cache_hit is True
    assert len(stub.calls) == calls_before


async def test_all_targets_failed_raises_error() -> None:
    router, _ = _make_router(fail_targets={"primary", "backup"})
    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[ChatMessage(role="user", content="Fail everywhere")],
    )
    with pytest.raises(AllTargetsFailedError) as exc_info:
        await router.complete(req, tenant_id="acme")
    assert len(exc_info.value.attempts) >= 2
