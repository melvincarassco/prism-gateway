import time
from collections import defaultdict, deque
from datetime import UTC, datetime

from pydantic import BaseModel


class RateLimitExceededError(Exception):
    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__(f"Rate limit exceeded. Retry after {retry_after_seconds:.1f}s.")
        self.retry_after_seconds = retry_after_seconds


class BudgetExceededError(Exception):
    def __init__(self, spent_usd: float, limit_usd: float) -> None:
        super().__init__(
            f"Daily USD budget exceeded (${spent_usd:.4f} >= ${limit_usd:.4f})."
        )
        self.spent_usd = spent_usd
        self.limit_usd = limit_usd


class TenantUsageSnapshot(BaseModel):
    tenant_id: str
    requests_last_minute: int
    rpm_limit: int
    daily_spend_usd: float
    daily_budget_usd: float


class TenantPolicyEnforcer:
    """Enforces per-tenant sliding-window RPM rate limits and daily USD cost budgets."""

    def __init__(self, rpm_limit: int = 60, daily_budget_usd: float = 5.0) -> None:
        self._rpm_limit = rpm_limit
        self._daily_budget_usd = daily_budget_usd
        self._windows: dict[str, deque[float]] = defaultdict(deque)
        self._spend: dict[tuple[str, str], float] = defaultdict(float)

    def _today_key(self) -> str:
        return datetime.now(UTC).strftime("%Y-%m-%d")

    def check_and_consume(self, tenant_id: str) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        window = self._windows[tenant_id]
        while window and window[0] <= cutoff:
            window.popleft()

        if len(window) >= self._rpm_limit:
            retry_after = max(0.1, 60.0 - (now - window[0]))
            raise RateLimitExceededError(retry_after_seconds=retry_after)

        today = self._today_key()
        spent = self._spend[(tenant_id, today)]
        if spent >= self._daily_budget_usd:
            raise BudgetExceededError(spent_usd=spent, limit_usd=self._daily_budget_usd)

        window.append(now)

    def record_spend(self, tenant_id: str, cost_usd: float) -> None:
        if cost_usd <= 0:
            return
        self._spend[(tenant_id, self._today_key())] += cost_usd

    def snapshot(self, tenant_id: str) -> TenantUsageSnapshot:
        now = time.monotonic()
        cutoff = now - 60.0
        window = self._windows[tenant_id]
        while window and window[0] <= cutoff:
            window.popleft()
        return TenantUsageSnapshot(
            tenant_id=tenant_id,
            requests_last_minute=len(window),
            rpm_limit=self._rpm_limit,
            daily_spend_usd=round(self._spend[(tenant_id, self._today_key())], 6),
            daily_budget_usd=self._daily_budget_usd,
        )

    def all_snapshots(self) -> list[TenantUsageSnapshot]:
        tenants = set(self._windows.keys()) | {t for t, _ in self._spend}
        return [self.snapshot(t) for t in sorted(tenants)]
