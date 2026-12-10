export interface AttemptRecord {
  target_name: string;
  provider: string;
  model: string;
  success: boolean;
  latency_ms: number;
  error?: string | null;
}

export interface GatewayMetadata {
  request_id: string;
  target_used: string;
  provider_used: string;
  fallback_triggered: boolean;
  cache_hit: boolean;
  estimated_cost_usd: number;
  attempts: AttemptRecord[];
}

export interface ChatCompletionResponse {
  id: string;
  model: string;
  choices: { index: number; message: { role: string; content: string } }[];
  usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
  gateway?: GatewayMetadata | null;
}

export interface CircuitSnapshot {
  target_name: string;
  state: "closed" | "half_open" | "open";
  failure_count: number;
  cooldown_remaining_seconds: number;
}

export interface RoutePolicy {
  alias: string;
  strategy: string;
  targets: {
    name: string;
    provider: string;
    model: string;
    priority: number;
    weight: number;
  }[];
}

export interface TenantUsageSnapshot {
  tenant_id: string;
  requests_last_minute: number;
  rpm_limit: number;
  daily_spend_usd: number;
  daily_budget_usd: number;
}
