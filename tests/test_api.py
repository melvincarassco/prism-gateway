from fastapi.testclient import TestClient

from backend.app.api.main import create_app
from backend.app.core.config import RoutePolicy, RoutingTable, Settings, TargetConfig
from backend.app.routing.router import GatewayRouter
from tests.test_router_fallback import StubProvider


def _make_test_client(
    fail_targets: set[str] | None = None,
    rpm_limit: int = 10,
) -> TestClient:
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
                    ),
                ],
            )
        ]
    )
    settings = Settings(
        env="test",
        circuit_failure_threshold=2,
        max_retries_per_target=1,
        default_rpm_limit=rpm_limit,
        cache_ttl_seconds=60.0,
    )
    gw = GatewayRouter(
        routing_table=table,
        providers={"mock": StubProvider(fail_targets=fail_targets or set())},
        settings=settings,
        backoff_base_seconds=0.001,
    )
    return TestClient(create_app(gateway_router=gw, settings=settings))


def test_api_completions_failover_cache_and_admin() -> None:
    client = _make_test_client(fail_targets={"primary"})

    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").status_code == 200
    assert client.get("/metrics").status_code == 200
    assert client.get("/v1/models").json()["data"][0]["id"] == "gpt-4o-mini"

    # First call fails over from primary -> backup
    r1 = client.post(
        "/v1/chat/completions",
        headers={"X-Tenant-ID": "acme"},
        json={
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert r1.status_code == 200
    assert r1.headers["X-Cache"] == "MISS"
    assert r1.headers["X-Target-Used"] == "backup"
    assert r1.headers["X-Fallback-Triggered"] == "true"

    # Second identical call hits TTL cache
    r2 = client.post(
        "/v1/chat/completions",
        headers={"X-Tenant-ID": "acme"},
        json={
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "Hello"}],
        },
    )
    assert r2.status_code == 200
    assert r2.headers["X-Cache"] == "HIT"

    # Admin circuits shows primary is open, then reset brings it back to closed
    circuits = {c["target_name"]: c for c in client.get("/admin/circuits").json()}
    assert circuits["primary"]["state"] == "open"
    assert client.post("/admin/circuits/primary/reset").status_code == 200
    circuits_after = {c["target_name"]: c for c in client.get("/admin/circuits").json()}
    assert circuits_after["primary"]["state"] == "closed"


def test_api_streaming_and_rate_limit() -> None:
    client = _make_test_client(fail_targets=set(), rpm_limit=1)

    stream_resp = client.post(
        "/v1/chat/completions",
        headers={"X-Tenant-ID": "tenant-1"},
        json={
            "model": "gpt-4o-mini",
            "stream": True,
            "messages": [{"role": "user", "content": "Stream test"}],
        },
    )
    assert stream_resp.status_code == 200
    assert "chat.completion.chunk" in stream_resp.text
    assert "data: [DONE]" in stream_resp.text

    # Second request within 60s hits 429 rate limit
    limited = client.post(
        "/v1/chat/completions",
        headers={"X-Tenant-ID": "tenant-1"},
        json={
            "model": "gpt-4o-mini",
            "messages": [{"role": "user", "content": "Blocked"}],
        },
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers
