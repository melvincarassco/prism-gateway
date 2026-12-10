from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TargetConfig(BaseModel):
    """Single upstream LLM provider target inside a routing policy."""

    name: str
    provider: Literal["ollama", "openai", "mock"]
    model: str
    base_url: str
    timeout_seconds: float = 30.0
    priority: int = 1
    weight: int = 100
    cost_per_1k_prompt_usd: float = 0.0
    cost_per_1k_completion_usd: float = 0.0


class RoutePolicy(BaseModel):
    """Maps a virtual model alias to an ordered or weighted list of targets."""

    alias: str
    strategy: Literal["priority", "weighted"] = "priority"
    targets: list[TargetConfig] = Field(min_length=1)


class RoutingTable(BaseModel):
    routes: list[RoutePolicy] = Field(default_factory=list)


class Settings(BaseSettings):
    """Application settings loaded from environment variables with PRISM_ prefix."""

    model_config = SettingsConfigDict(
        env_prefix="PRISM_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["dev", "prod", "test"] = "dev"
    log_level: str = "INFO"
    routes_file: Path = Path("routes.yaml")

    openai_api_key: str = ""
    anthropic_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    circuit_failure_threshold: int = 3
    circuit_cooldown_seconds: float = 30.0
    max_retries_per_target: int = 1
    cache_ttl_seconds: float = 60.0
    default_rpm_limit: int = 60
    default_daily_budget_usd: float = 5.0


def load_routing_table(path: Path) -> RoutingTable:
    """Load and validate routing policies from YAML."""
    if not path.exists():
        return RoutingTable(routes=[])
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return RoutingTable.model_validate(raw)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
