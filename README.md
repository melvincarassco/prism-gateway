# PrismGateway

An **OpenAI-compatible LLM Gateway** (`/v1/chat/completions`, sync & SSE streaming) with resilient fallback routing, per-target circuit breakers, tenant rate limiting, daily USD cost budgets, TTL response caching, and Prometheus observability.

---

## Architecture

```
Client SDK / App (/v1/chat/completions)
  │  X-Tenant-ID
  ▼
TenantPolicyEnforcer (Sliding-Window RPM + Daily USD Budget)
  │
  ▼
ResponseCache (SHA-256 Request-Keyed TTL Cache -> X-Cache: HIT|MISS)
  │
  ▼
GatewayRouter (Priority / Weighted Fallback Chain + Full-Jitter Backoff)
  ├── Primary Target  ──► CircuitBreaker (CLOSED / HALF_OPEN / OPEN) ──► Ollama / OpenAI
  └── Fallback Target ──► CircuitBreaker (CLOSED / HALF_OPEN / OPEN) ──► Backup Upstream
  │
  ▼
Prometheus /metrics + structlog JSON Logs + React Admin Console (:5173)
```

### Core Capabilities
- **Drop-In OpenAI Wire Contract**: Compatible with OpenAI SDKs via `base_url=http://localhost:8080/v1` (supports both `stream: false` and `stream: true` SSE).
- **Circuit Breakers & Jittered Retries**: Classifies `429`/`5xx`/timeouts as retryable and `400`/`401`/`403`/`404` as fatal; trips open after configurable failures and probes single-flight in `HALF_OPEN`.
- **Multi-Tenant Rate Limiting & Cost Budgets**: Per-tenant sliding-window RPM (`429` + `Retry-After`) and UTC daily USD spend caps (`402`).
- **Observability**: Exposes `prism_requests_total`, `prism_fallbacks_total`, `prism_provider_latency_seconds`, `prism_circuit_state`, `prism_tokens_total`, and `prism_cost_usd_total` at `/metrics`.

---

## Quickstart

```bash
# 1. Install Python dependencies
uv sync

# 2. Start the gateway API (:8080)
make dev-api

# 3. Start the React console (:5173)
cd frontend && npm install && npm run dev
```

### Run Tests, Linting & Type-Checking

```bash
make lint        # ruff check .
make typecheck   # mypy --strict backend
make test        # pytest with coverage (offline, respx-mocked upstreams)
```

### Docker Compose

```bash
docker compose up --build -d
```
