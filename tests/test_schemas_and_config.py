from pathlib import Path

from backend.app.core.config import Settings, load_routing_table
from backend.app.core.schemas import ChatCompletionRequest, ChatMessage


def test_load_default_routes_yaml() -> None:
    table = load_routing_table(Path("routes.yaml"))
    assert len(table.routes) >= 2
    aliases = {r.alias for r in table.routes}
    assert "gpt-4o-mini" in aliases
    primary = table.routes[0].targets[0]
    assert primary.priority == 1


def test_missing_routes_file_returns_empty_table(tmp_path: Path) -> None:
    table = load_routing_table(tmp_path / "does_not_exist.yaml")
    assert table.routes == []


def test_openai_compatible_request_validation() -> None:
    req = ChatCompletionRequest(
        model="gpt-4o-mini",
        messages=[ChatMessage(role="user", content="Hello gateway")],
    )
    assert req.stream is False
    assert req.temperature == 0.2


def test_settings_defaults() -> None:
    s = Settings()
    assert s.circuit_failure_threshold == 3
    assert s.default_rpm_limit == 60
