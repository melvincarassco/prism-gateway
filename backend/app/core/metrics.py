from prometheus_client import Counter, Gauge, Histogram

REQUESTS_TOTAL = Counter(
    "prism_requests_total",
    "Total gateway requests processed",
    labelnames=("model_alias", "provider", "status"),
)

FALLBACKS_TOTAL = Counter(
    "prism_fallbacks_total",
    "Total number of requests that fell back from primary to a backup target",
    labelnames=("model_alias", "from_target", "to_target"),
)

PROVIDER_LATENCY_SECONDS = Histogram(
    "prism_provider_latency_seconds",
    "Upstream LLM provider latency in seconds",
    labelnames=("provider", "target_name"),
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

CIRCUIT_STATE = Gauge(
    "prism_circuit_state",
    "Circuit breaker state (0=closed, 1=half_open, 2=open)",
    labelnames=("target_name",),
)

TOKENS_TOTAL = Counter(
    "prism_tokens_total",
    "Total tokens processed per tenant and token type",
    labelnames=("tenant_id", "token_type"),
)

COST_USD_TOTAL = Counter(
    "prism_cost_usd_total",
    "Estimated cumulative USD spend per tenant",
    labelnames=("tenant_id",),
)
