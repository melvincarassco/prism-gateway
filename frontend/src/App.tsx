import { FormEvent, useEffect, useState } from "react";
import { Activity, ArrowRight, DollarSign, GitBranch, RefreshCw, Send, Zap } from "lucide-react";
import {
  fetchCircuits,
  fetchRoutes,
  fetchUsage,
  resetCircuit,
  sendChatCompletion,
} from "./api";
import type {
  ChatCompletionResponse,
  CircuitSnapshot,
  RoutePolicy,
  TenantUsageSnapshot,
} from "./types";

type Tab = "playground" | "circuits" | "usage";

const DEMO_ROUTES: RoutePolicy[] = [
  {
    alias: "gpt-4o-mini",
    strategy: "priority",
    targets: [
      { name: "ollama-primary", provider: "ollama", model: "llama3.2:3b", priority: 1, weight: 100 },
      { name: "openai-backup", provider: "openai", model: "gpt-4o-mini", priority: 2, weight: 100 },
    ],
  },
  {
    alias: "local-fast",
    strategy: "priority",
    targets: [
      { name: "ollama-llama3", provider: "ollama", model: "llama3.2:3b", priority: 1, weight: 100 },
    ],
  },
];

const DEMO_CIRCUITS: CircuitSnapshot[] = [
  { target_name: "ollama-primary", state: "closed", failure_count: 0, cooldown_remaining_seconds: 0 },
  { target_name: "openai-backup", state: "closed", failure_count: 0, cooldown_remaining_seconds: 0 },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("playground");
  const [tenantId, setTenantId] = useState("acme");
  const [model, setModel] = useState("gpt-4o-mini");
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<ChatCompletionResponse | null>(null);
  const [demoMode, setDemoMode] = useState(false);

  const [circuits, setCircuits] = useState<CircuitSnapshot[]>([]);
  const [routes, setRoutes] = useState<RoutePolicy[]>([]);
  const [usage, setUsage] = useState<TenantUsageSnapshot[]>([]);

  async function refreshAdmin() {
    try {
      const [c, r, u] = await Promise.all([
        fetchCircuits(),
        fetchRoutes(),
        fetchUsage(),
      ]);
      setCircuits(c);
      setRoutes(r);
      setUsage(u);
      setDemoMode(false);
      if (r.length > 0 && !r.some((x) => x.alias === model)) {
        setModel(r[0].alias);
      }
    } catch {
      setDemoMode(true);
      setRoutes(DEMO_ROUTES);
      setCircuits((prev) => (prev.length ? prev : DEMO_CIRCUITS));
      setUsage((prev) =>
        prev.length
          ? prev
          : [{ tenant_id: "acme", requests_last_minute: 2, rpm_limit: 60, daily_spend_usd: 0.00042, daily_budget_usd: 5.0 }]
      );
    }
  }

  useEffect(() => {
    void refreshAdmin();
  }, []);

  function runDemoScenario(scenario: "normal" | "failover" | "cache") {
    if (scenario === "failover") {
      setPrompt("Simulate primary 503 outage -> automatic failover");
      setCircuits([
        { target_name: "ollama-primary", state: "open", failure_count: 3, cooldown_remaining_seconds: 28.4 },
        { target_name: "openai-backup", state: "closed", failure_count: 0, cooldown_remaining_seconds: 0 },
      ]);
      setResponse({
        id: "chatcmpl-demo-failover",
        model,
        choices: [
          {
            index: 0,
            message: {
              role: "assistant",
              content:
                "Primary target 'ollama-primary' returned HTTP 503 twice and tripped its circuit OPEN. PrismGateway automatically failed over to 'openai-backup' with zero dropped client requests.",
            },
          },
        ],
        usage: { prompt_tokens: 42, completion_tokens: 34, total_tokens: 76 },
        gateway: {
          request_id: "demo-req-503",
          target_used: "openai-backup",
          provider_used: "openai",
          fallback_triggered: true,
          cache_hit: false,
          estimated_cost_usd: 0.000027,
          attempts: [
            { target_name: "ollama-primary", provider: "ollama", model: "llama3.2:3b", success: false, latency_ms: 412.5, error: "Upstream HTTP 503: overloaded" },
            { target_name: "ollama-primary", provider: "ollama", model: "llama3.2:3b", success: false, latency_ms: 398.1, error: "Upstream HTTP 503: overloaded" },
            { target_name: "openai-backup", provider: "openai", model: "gpt-4o-mini", success: true, latency_ms: 284.2 },
          ],
        },
      });
      return;
    }

    if (scenario === "cache") {
      setPrompt("Explain circuit breakers in 1 sentence");
      setResponse({
        id: "chatcmpl-demo-cache",
        model,
        choices: [
          {
            index: 0,
            message: {
              role: "assistant",
              content:
                "A circuit breaker detects repeated upstream failures, trips OPEN to fail fast, and probes recovery in HALF_OPEN after a cooldown.",
            },
          },
        ],
        usage: { prompt_tokens: 18, completion_tokens: 24, total_tokens: 42 },
        gateway: {
          request_id: "demo-req-cache",
          target_used: "ollama-primary",
          provider_used: "ollama",
          fallback_triggered: false,
          cache_hit: true,
          estimated_cost_usd: 0,
          attempts: [],
        },
      });
      return;
    }

    setPrompt("Summarize why jittered backoff prevents retry storms");
    setResponse({
      id: "chatcmpl-demo-ok",
      model,
      choices: [
        {
          index: 0,
          message: {
            role: "assistant",
            content:
              "Full-jitter exponential backoff spreads retries randomly across time so recovering LLM upstreams are not slammed simultaneously.",
          },
        },
      ],
      usage: { prompt_tokens: 20, completion_tokens: 22, total_tokens: 42 },
      gateway: {
        request_id: "demo-req-ok",
        target_used: "ollama-primary",
        provider_used: "ollama",
        fallback_triggered: false,
        cache_hit: false,
        estimated_cost_usd: 0,
        attempts: [
          { target_name: "ollama-primary", provider: "ollama", model: "llama3.2:3b", success: true, latency_ms: 192.4 },
        ],
      },
    });
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!prompt.trim() || loading) return;
    if (demoMode) {
      runDemoScenario("normal");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await sendChatCompletion(model, prompt, tenantId);
      setResponse(res);
      await refreshAdmin();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleReset(targetName: string) {
    if (demoMode) {
      setCircuits((prev) =>
        prev.map((c) =>
          c.target_name === targetName
            ? { ...c, state: "closed", failure_count: 0, cooldown_remaining_seconds: 0 }
            : c
        )
      );
      return;
    }
    await resetCircuit(targetName);
    await refreshAdmin();
  }

  function stateBadgeClass(state: CircuitSnapshot["state"]) {
    if (state === "closed") return "pill pill-ok";
    if (state === "half_open") return "pill pill-warn";
    return "pill pill-err";
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <Zap size={20} color="#0f766e" />
          <span>PrismGateway</span>
          <span className="pill">OpenAI-Compatible LLM Router</span>
          {demoMode && <span className="pill">Interactive Demo Mode</span>}
        </div>

        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <label className="muted">
            Tenant:
            <input
              className="input mono"
              style={{ marginLeft: 6, width: 120 }}
              value={tenantId}
              onChange={(e) => setTenantId(e.target.value)}
            />
          </label>
          <button className="btn-ghost" onClick={() => void refreshAdmin()}>
            <RefreshCw size={14} />
          </button>
        </div>
      </header>

      <div className="flow-strip">
        <span className="flow-node">1. /v1/chat/completions</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">2. RPM & Budget Gate</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">3. SHA-256 TTL Cache</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">4. Circuit Breaker + Fallback</span>
        <ArrowRight size={14} className="muted" />
        <span className="flow-node">5. Prometheus /metrics</span>
      </div>

      <nav className="tabs">
        <button
          className={`tab ${tab === "playground" ? "active" : ""}`}
          onClick={() => setTab("playground")}
        >
          <Send size={15} /> Playground
        </button>
        <button
          className={`tab ${tab === "circuits" ? "active" : ""}`}
          onClick={() => setTab("circuits")}
        >
          <GitBranch size={15} /> Circuits & Routes
        </button>
        <button
          className={`tab ${tab === "usage" ? "active" : ""}`}
          onClick={() => setTab("usage")}
        >
          <DollarSign size={15} /> Tenant Usage
        </button>
      </nav>

      {tab === "playground" && (
        <section className="card">
          <form onSubmit={handleSubmit} style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <select
              className="select mono"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            >
              {(routes.length > 0 ? routes : DEMO_ROUTES).map((r) => (
                <option key={r.alias} value={r.alias}>
                  {r.alias}
                </option>
              ))}
            </select>
            <input
              className="input"
              style={{ flex: 1, minWidth: 240 }}
              placeholder="Send a prompt through the fallback router..."
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
            />
            <button className="btn" type="submit" disabled={loading}>
              <Activity size={15} /> {loading ? "Routing..." : "Send"}
            </button>
          </form>

          <div className="preset-row">
            <button type="button" className="preset-btn" onClick={() => runDemoScenario("normal")}>
              Example: Normal Primary Route
            </button>
            <button type="button" className="preset-btn" onClick={() => runDemoScenario("failover")}>
              Example: 503 Outage Failover + Circuit Trip
            </button>
            <button type="button" className="preset-btn" onClick={() => runDemoScenario("cache")}>
              Example: TTL Cache HIT (0ms upstream)
            </button>
          </div>

          {error && <div className="answer">{error}</div>}

          {response && (
            <>
              <div className="answer">{response.choices[0]?.message.content}</div>
              {response.gateway && (
                <div style={{ marginTop: 14 }}>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
                    <span className="pill mono">Target: {response.gateway.target_used}</span>
                    <span className="pill mono">Provider: {response.gateway.provider_used}</span>
                    <span className="pill mono">
                      Cache: {response.gateway.cache_hit ? "HIT" : "MISS"}
                    </span>
                    <span className={response.gateway.fallback_triggered ? "pill pill-warn mono" : "pill mono"}>
                      Fallback: {response.gateway.fallback_triggered ? "YES" : "NO"}
                    </span>
                    <span className="pill mono">
                      Cost: ${response.gateway.estimated_cost_usd.toFixed(6)}
                    </span>
                  </div>

                  <table className="table">
                    <thead>
                      <tr>
                        <th>Target</th>
                        <th>Provider</th>
                        <th>Model</th>
                        <th>Status</th>
                        <th>Latency</th>
                        <th>Error</th>
                      </tr>
                    </thead>
                    <tbody>
                      {response.gateway.attempts.map((a, idx) => (
                        <tr key={`${a.target_name}-${idx}`}>
                          <td className="mono">{a.target_name}</td>
                          <td className="mono">{a.provider}</td>
                          <td className="mono">{a.model}</td>
                          <td>
                            <span className={a.success ? "pill pill-ok" : "pill pill-err"}>
                              {a.success ? "OK" : "FAILED"}
                            </span>
                          </td>
                          <td className="mono">{a.latency_ms}ms</td>
                          <td className="muted mono">{a.error ?? "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </section>
      )}

      {tab === "circuits" && (
        <section className="card">
          <h3 style={{ marginTop: 0 }}>Circuit Breakers</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Target</th>
                <th>State</th>
                <th>Failures</th>
                <th>Cooldown</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {circuits.map((c) => (
                <tr key={c.target_name}>
                  <td className="mono">{c.target_name}</td>
                  <td>
                    <span className={stateBadgeClass(c.state)}>{c.state.toUpperCase()}</span>
                  </td>
                  <td>{c.failure_count}</td>
                  <td className="mono">{c.cooldown_remaining_seconds}s</td>
                  <td>
                    <button className="btn-ghost" onClick={() => void handleReset(c.target_name)}>
                      Reset
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3 style={{ marginTop: 24 }}>Routing Policies</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Alias</th>
                <th>Strategy</th>
                <th>Targets</th>
              </tr>
            </thead>
            <tbody>
              {routes.map((r) => (
                <tr key={r.alias}>
                  <td className="mono">{r.alias}</td>
                  <td>{r.strategy}</td>
                  <td className="muted mono">
                    {r.targets.map((t) => `${t.name} (${t.provider}/${t.model})`).join(" -> ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {tab === "usage" && (
        <section className="card">
          <h3 style={{ marginTop: 0 }}>Tenant Rate Limits & Daily Cost Budgets</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Tenant</th>
                <th>RPM Used / Limit</th>
                <th>Daily Spend / Budget (USD)</th>
              </tr>
            </thead>
            <tbody>
              {usage.map((u) => (
                <tr key={u.tenant_id}>
                  <td className="mono">{u.tenant_id}</td>
                  <td className="mono">
                    {u.requests_last_minute} / {u.rpm_limit}
                  </td>
                  <td className="mono">
                    ${u.daily_spend_usd.toFixed(6)} / ${u.daily_budget_usd.toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
