import time

from backend.app.routing.circuit_breaker import CircuitBreaker, CircuitState


def test_circuit_breaker_trips_open_and_recovers() -> None:
    cb = CircuitBreaker(target_name="primary", failure_threshold=2, cooldown_seconds=0.05)
    assert cb.state == CircuitState.CLOSED
    assert cb.allow_request() is True

    cb.record_failure()
    assert cb.state == CircuitState.CLOSED

    cb.record_failure()
    assert cb.state == CircuitState.OPEN
    assert cb.allow_request() is False

    # Wait past cooldown -> transitions to HALF_OPEN and allows a single probe
    time.sleep(0.06)
    assert cb.state == CircuitState.HALF_OPEN
    assert cb.allow_request() is True
    assert cb.allow_request() is False  # second concurrent probe blocked

    # Probe succeeds -> returns to CLOSED
    cb.record_success()
    assert cb.state == CircuitState.CLOSED
    assert cb.snapshot().failure_count == 0


def test_half_open_failure_reopens_circuit() -> None:
    cb = CircuitBreaker(target_name="primary", failure_threshold=1, cooldown_seconds=0.02)
    cb.record_failure()
    assert cb.state == CircuitState.OPEN

    time.sleep(0.03)
    assert cb.allow_request() is True
    cb.record_failure()
    assert cb.state == CircuitState.OPEN
