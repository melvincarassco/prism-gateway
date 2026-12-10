import type {
  ChatCompletionResponse,
  CircuitSnapshot,
  RoutePolicy,
  TenantUsageSnapshot,
} from "./types";

export async function sendChatCompletion(
  model: string,
  prompt: string,
  tenantId: string
): Promise<ChatCompletionResponse> {
  const res = await fetch("/v1/chat/completions", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Tenant-ID": tenantId,
    },
    body: JSON.stringify({
      model,
      messages: [{ role: "user", content: prompt }],
    }),
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HTTP ${res.status}: ${text}`);
  }
  return res.json() as Promise<ChatCompletionResponse>;
}

export async function fetchCircuits(): Promise<CircuitSnapshot[]> {
  const res = await fetch("/admin/circuits");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<CircuitSnapshot[]>;
}

export async function resetCircuit(targetName: string): Promise<void> {
  const res = await fetch(`/admin/circuits/${encodeURIComponent(targetName)}/reset`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
}

export async function fetchRoutes(): Promise<RoutePolicy[]> {
  const res = await fetch("/admin/routes");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<RoutePolicy[]>;
}

export async function fetchUsage(): Promise<TenantUsageSnapshot[]> {
  const res = await fetch("/admin/usage");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json() as Promise<TenantUsageSnapshot[]>;
}
