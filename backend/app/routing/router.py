import asyncio
import random
import time
import uuid
from collections.abc import AsyncIterator

from backend.app.core.config import RoutePolicy, RoutingTable, Settings, TargetConfig
from backend.app.core.logging import get_logger, request_id_ctx, tenant_id_ctx
from backend.app.core.metrics import (
    COST_USD_TOTAL,
    FALLBACKS_TOTAL,
    PROVIDER_LATENCY_SECONDS,
    REQUESTS_TOTAL,
    TOKENS_TOTAL,
)
from backend.app.core.schemas import (
    AttemptRecord,
    ChatCompletionRequest,
    ChatCompletionResponse,
    Choice,
    ChoiceMessage,
    GatewayMetadata,
    UsageStats,
)
from backend.app.policies.cache import ResponseCache
from backend.app.policies.rate_limiter import TenantPolicyEnforcer
from backend.app.providers.base import (
    FatalProviderError,
    LLMProvider,
    RetryableProviderError,
)
from backend.app.routing.circuit_breaker import CircuitBreaker, CircuitSnapshot

logger = get_logger(__name__)


class RouteNotFoundError(KeyError):
    """Raised when a requested model alias is not defined in routes.yaml."""


class AllTargetsFailedError(RuntimeError):
    """Raised when every target in a fallback chain fails or has an open circuit."""

    def __init__(self, model_alias: str, attempts: list[AttemptRecord]) -> None:
        super().__init__(f"All targets failed for model alias '{model_alias}'.")
        self.model_alias = model_alias
        self.attempts = attempts


def compute_cost_usd(target: TargetConfig, usage: UsageStats) -> float:
    prompt_cost = (usage.prompt_tokens / 1000.0) * target.cost_per_1k_prompt_usd
    comp_cost = (usage.completion_tokens / 1000.0) * target.cost_per_1k_completion_usd
    return round(prompt_cost + comp_cost, 8)


class GatewayRouter:
    """Executes fallback routing, retries with jitter, circuit breaking, caching, and telemetry."""

    def __init__(
        self,
        routing_table: RoutingTable,
        providers: dict[str, LLMProvider],
        settings: Settings,
        policy_enforcer: TenantPolicyEnforcer | None = None,
        cache: ResponseCache | None = None,
        backoff_base_seconds: float = 0.05,
    ) -> None:
        self._routes: dict[str, RoutePolicy] = {r.alias: r for r in routing_table.routes}
        self._providers = providers
        self._settings = settings
        self._policy = policy_enforcer or TenantPolicyEnforcer(
            rpm_limit=settings.default_rpm_limit,
            daily_budget_usd=settings.default_daily_budget_usd,
        )
        self._cache = cache or ResponseCache(ttl_seconds=settings.cache_ttl_seconds)
        self._backoff_base = backoff_base_seconds
        self._circuits: dict[str, CircuitBreaker] = {}

        for route in routing_table.routes:
            for target in route.targets:
                if target.name not in self._circuits:
                    self._circuits[target.name] = CircuitBreaker(
                        target_name=target.name,
                        failure_threshold=settings.circuit_failure_threshold,
                        cooldown_seconds=settings.circuit_cooldown_seconds,
                    )

    @property
    def policy_enforcer(self) -> TenantPolicyEnforcer:
        return self._policy

    def list_routes(self) -> list[RoutePolicy]:
        return list(self._routes.values())

    def circuit_snapshots(self) -> list[CircuitSnapshot]:
        return [cb.snapshot() for cb in self._circuits.values()]

    def reset_circuit(self, target_name: str) -> bool:
        cb = self._circuits.get(target_name)
        if cb is None:
            return False
        cb.reset()
        return True

    def _ordered_targets(self, policy: RoutePolicy) -> list[TargetConfig]:
        if policy.strategy == "weighted":
            pool = list(policy.targets)
            ordered: list[TargetConfig] = []
            while pool:
                weights = [max(t.weight, 1) for t in pool]
                chosen = random.choices(pool, weights=weights, k=1)[0]
                ordered.append(chosen)
                pool.remove(chosen)
            return ordered
        return sorted(policy.targets, key=lambda t: t.priority)

    async def complete(
        self, request: ChatCompletionRequest, tenant_id: str = "default"
    ) -> ChatCompletionResponse:
        req_id = str(uuid.uuid4())
        request_id_ctx.set(req_id)
        tenant_id_ctx.set(tenant_id)

        policy = self._routes.get(request.model)
        if policy is None:
            raise RouteNotFoundError(f"Unknown model alias: {request.model}")

        self._policy.check_and_consume(tenant_id)

        if not request.stream and (cached := self._cache.get(request)) is not None:
            REQUESTS_TOTAL.labels(
                model_alias=request.model,
                provider=cached.gateway.provider_used if cached.gateway else "cache",
                status="cache_hit",
            ).inc()
            meta = (
                cached.gateway.model_copy(update={"request_id": req_id, "cache_hit": True})
                if cached.gateway
                else None
            )
            return cached.model_copy(update={"gateway": meta})

        targets = self._ordered_targets(policy)
        attempts: list[AttemptRecord] = []
        primary_name = targets[0].name

        for target in targets:
            cb = self._circuits[target.name]
            if not cb.allow_request():
                attempts.append(
                    AttemptRecord(
                        target_name=target.name,
                        provider=target.provider,
                        model=target.model,
                        success=False,
                        latency_ms=0.0,
                        error="circuit_open",
                    )
                )
                continue

            provider = self._providers.get(target.provider)
            if provider is None:
                attempts.append(
                    AttemptRecord(
                        target_name=target.name,
                        provider=target.provider,
                        model=target.model,
                        success=False,
                        latency_ms=0.0,
                        error=f"unregistered_provider:{target.provider}",
                    )
                )
                continue

            max_tries = 1 + self._settings.max_retries_per_target
            for attempt_idx in range(max_tries):
                t0 = time.perf_counter()
                try:
                    result = await provider.complete(target=target, request=request)
                    latency_sec = time.perf_counter() - t0
                    cb.record_success()
                    PROVIDER_LATENCY_SECONDS.labels(
                        provider=target.provider, target_name=target.name
                    ).observe(latency_sec)

                    attempts.append(
                        AttemptRecord(
                            target_name=target.name,
                            provider=target.provider,
                            model=target.model,
                            success=True,
                            latency_ms=round(latency_sec * 1000, 2),
                        )
                    )

                    fallback_triggered = target.name != primary_name
                    if fallback_triggered:
                        FALLBACKS_TOTAL.labels(
                            model_alias=request.model,
                            from_target=primary_name,
                            to_target=target.name,
                        ).inc()

                    cost_usd = compute_cost_usd(target, result.usage)
                    self._policy.record_spend(tenant_id, cost_usd)
                    TOKENS_TOTAL.labels(tenant_id=tenant_id, token_type="prompt").inc(
                        result.usage.prompt_tokens
                    )
                    TOKENS_TOTAL.labels(tenant_id=tenant_id, token_type="completion").inc(
                        result.usage.completion_tokens
                    )
                    COST_USD_TOTAL.labels(tenant_id=tenant_id).inc(cost_usd)
                    REQUESTS_TOTAL.labels(
                        model_alias=request.model, provider=target.provider, status="ok"
                    ).inc()

                    response = ChatCompletionResponse(
                        model=request.model,
                        choices=[
                            Choice(
                                message=ChoiceMessage(content=result.content),
                                finish_reason=result.finish_reason,
                            )
                        ],
                        usage=result.usage,
                        gateway=GatewayMetadata(
                            request_id=req_id,
                            target_used=target.name,
                            provider_used=target.provider,
                            fallback_triggered=fallback_triggered,
                            cache_hit=False,
                            estimated_cost_usd=cost_usd,
                            attempts=attempts,
                        ),
                    )
                    self._cache.set(request, response)
                    return response

                except FatalProviderError as exc:
                    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                    attempts.append(
                        AttemptRecord(
                            target_name=target.name,
                            provider=target.provider,
                            model=target.model,
                            success=False,
                            latency_ms=latency_ms,
                            error=str(exc),
                        )
                    )
                    # Fatal errors (e.g. 401/400) move immediately to the next fallback target
                    break

                except RetryableProviderError as exc:
                    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                    cb.record_failure()
                    attempts.append(
                        AttemptRecord(
                            target_name=target.name,
                            provider=target.provider,
                            model=target.model,
                            success=False,
                            latency_ms=latency_ms,
                            error=str(exc),
                        )
                    )
                    if attempt_idx + 1 < max_tries and cb.allow_request():
                        delay = random.uniform(0.0, self._backoff_base * (2**attempt_idx))
                        await asyncio.sleep(delay)
                    else:
                        break

        REQUESTS_TOTAL.labels(
            model_alias=request.model, provider="none", status="failed"
        ).inc()
        logger.error("all_targets_failed", model=request.model, attempts=len(attempts))
        raise AllTargetsFailedError(model_alias=request.model, attempts=attempts)

    async def stream(
        self, request: ChatCompletionRequest, tenant_id: str = "default"
    ) -> AsyncIterator[tuple[str, TargetConfig]]:
        """Stream tokens from the first healthy target, falling back if setup/stream fails."""
        req_id = str(uuid.uuid4())
        request_id_ctx.set(req_id)
        tenant_id_ctx.set(tenant_id)

        policy = self._routes.get(request.model)
        if policy is None:
            raise RouteNotFoundError(f"Unknown model alias: {request.model}")

        self._policy.check_and_consume(tenant_id)

        targets = self._ordered_targets(policy)
        attempts: list[AttemptRecord] = []

        for target in targets:
            cb = self._circuits[target.name]
            if not cb.allow_request():
                attempts.append(
                    AttemptRecord(
                        target_name=target.name,
                        provider=target.provider,
                        model=target.model,
                        success=False,
                        latency_ms=0.0,
                        error="circuit_open",
                    )
                )
                continue

            provider = self._providers.get(target.provider)
            if provider is None:
                continue

            t0 = time.perf_counter()
            yielded_any = False
            try:
                async for token in provider.stream(target=target, request=request):
                    yielded_any = True
                    yield token, target
                cb.record_success()
                REQUESTS_TOTAL.labels(
                    model_alias=request.model, provider=target.provider, status="stream_ok"
                ).inc()
                return
            except (RetryableProviderError, FatalProviderError) as exc:
                latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                if isinstance(exc, RetryableProviderError):
                    cb.record_failure()
                attempts.append(
                    AttemptRecord(
                        target_name=target.name,
                        provider=target.provider,
                        model=target.model,
                        success=False,
                        latency_ms=latency_ms,
                        error=str(exc),
                    )
                )
                if yielded_any:
                    # Cannot cleanly switch providers mid-stream once tokens were sent
                    raise AllTargetsFailedError(
                        model_alias=request.model, attempts=attempts
                    ) from exc

        raise AllTargetsFailedError(model_alias=request.model, attempts=attempts)
