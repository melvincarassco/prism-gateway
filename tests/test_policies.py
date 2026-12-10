import time

import pytest

from backend.app.core.schemas import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatMessage,
    Choice,
    ChoiceMessage,
)
from backend.app.policies.cache import ResponseCache
from backend.app.policies.rate_limiter import (
    BudgetExceededError,
    RateLimitExceededError,
    TenantPolicyEnforcer,
)


def test_rate_limiter_enforces_rpm_and_budget() -> None:
    enforcer = TenantPolicyEnforcer(rpm_limit=2, daily_budget_usd=0.01)
    enforcer.check_and_consume("acme")
    enforcer.check_and_consume("acme")

    with pytest.raises(RateLimitExceededError) as exc_info:
        enforcer.check_and_consume("acme")
    assert exc_info.value.retry_after_seconds > 0

    # Different tenant has independent window, but trips budget when spend >= limit
    enforcer.record_spend("beta", 0.02)
    with pytest.raises(BudgetExceededError):
        enforcer.check_and_consume("beta")


def test_response_cache_hit_and_expiry() -> None:
    cache = ResponseCache(ttl_seconds=0.05)
    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[ChatMessage(role="user", content="Hi")],
    )
    resp = ChatCompletionResponse(
        model="gpt-4o-mini",
        choices=[Choice(message=ChoiceMessage(content="Hello!"))],
    )

    assert cache.get(req) is None
    cache.set(req, resp)
    assert cache.get(req) is not None

    time.sleep(0.06)
    assert cache.get(req) is None
