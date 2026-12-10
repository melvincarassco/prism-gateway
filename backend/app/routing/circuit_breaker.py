import time
from enum import StrEnum

from pydantic import BaseModel

from backend.app.core.metrics import CIRCUIT_STATE


class CircuitState(StrEnum):
    CLOSED = "closed"
    HALF_OPEN = "half_open"
    OPEN = "open"


_STATE_TO_GAUGE = {
    CircuitState.CLOSED: 0.0,
    CircuitState.HALF_OPEN: 1.0,
    CircuitState.OPEN: 2.0,
}


class CircuitSnapshot(BaseModel):
    target_name: str
    state: CircuitState
    failure_count: int
    cooldown_remaining_seconds: float


class CircuitBreaker:
    """Per-target circuit breaker (CLOSED -> OPEN -> HALF_OPEN)."""

    def __init__(
        self,
        target_name: str,
        failure_threshold: int = 3,
        cooldown_seconds: float = 30.0,
    ) -> None:
        self.target_name = target_name
        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._opened_at: float | None = None
        self._half_open_in_flight = False
        self._emit_gauge()

    def _emit_gauge(self) -> None:
        CIRCUIT_STATE.labels(target_name=self.target_name).set(_STATE_TO_GAUGE[self._state])

    @property
    def state(self) -> CircuitState:
        if (
            self._state == CircuitState.OPEN
            and self._opened_at is not None
            and (time.monotonic() - self._opened_at) >= self._cooldown_seconds
        ):
            self._state = CircuitState.HALF_OPEN
            self._half_open_in_flight = False
            self._emit_gauge()
        return self._state

    def allow_request(self) -> bool:
        current = self.state
        if current == CircuitState.CLOSED:
            return True
        if current == CircuitState.HALF_OPEN and not self._half_open_in_flight:
            # Allow a single probe request while in HALF_OPEN
            self._half_open_in_flight = True
            return True
        return False

    def record_success(self) -> None:
        self._failure_count = 0
        self._opened_at = None
        self._half_open_in_flight = False
        if self._state != CircuitState.CLOSED:
            self._state = CircuitState.CLOSED
            self._emit_gauge()

    def record_failure(self) -> None:
        self._half_open_in_flight = False
        if self._state == CircuitState.HALF_OPEN:
            self._trip_open()
            return

        self._failure_count += 1
        if self._failure_count >= self._failure_threshold:
            self._trip_open()

    def _trip_open(self) -> None:
        self._state = CircuitState.OPEN
        self._opened_at = time.monotonic()
        self._emit_gauge()

    def reset(self) -> None:
        self.record_success()

    def snapshot(self) -> CircuitSnapshot:
        current = self.state
        remaining = 0.0
        if current == CircuitState.OPEN and self._opened_at is not None:
            remaining = max(0.0, self._cooldown_seconds - (time.monotonic() - self._opened_at))
        return CircuitSnapshot(
            target_name=self.target_name,
            state=current,
            failure_count=self._failure_count,
            cooldown_remaining_seconds=round(remaining, 2),
        )
