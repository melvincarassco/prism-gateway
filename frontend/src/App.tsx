import { FormEvent, useEffect, useState } from "react";
import { Activity, DollarSign, GitBranch, RefreshCw, Send, Zap } from "lucide-react";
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

export default function App() {
  const [tab, setTab] = useState<Tab>("playground");
  const [tenantId, setTenantId] = useState("acme");
  const [model, setModel] = useState("gpt-4o-mini");
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<ChatCompletionResponse | null>(null);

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
      if (r.length > 0 && !r.some((x) => x.alias === model)) {
        setModel(r[0].alias);
      }
    } catch {
      // Gateway might not be running yet
    }
  }

  useEffect(() => {
    void refreshAdmin();
  }, []);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!prompt.trim() || loading) return;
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
          <Zap size={20} color="#6366f1" />
          <span>PrismGateway</span>
          <span className="pill">OpenAI-Compatible LLM Router</span>
        </div>

        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <label className="muted">
            Tenant:
            <input
              className="input"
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
              className="select"
              value={model}
              onChange={(e) => setModel(e.target.value)}
            >
              {(routes.length > 0 ? routes : [{ alias: "gpt-4o-mini" }]).map((r) => (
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

          {error && (
            <div className="answer" style={{ borderColor: "var(--err)", color: "#fca5a5" }}>
              {error}
            </div>
          )}

          {response && (
            <>
              <div className="answer">{response.choices[0]?.message.content}</div>
              {response.gateway && (
                <div style={{ marginTop: 14 }}>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
                    <span className="pill">Target: {response.gateway.target_used}</span>
                    <span className="pill">Provider: {response.gateway.provider_used}</span>
                    <span className="pill">
                      Cache: {response.gateway.cache_hit ? "HIT" : "MISS"}
                    </span>
                    <span className="pill">
                      Fallback: {response.gateway.fallback_triggered ? "YES" : "NO"}
                    </span>
                    <span className="pill">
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
                          <td>{a.target_name}</td>
                          <td>{a.provider}</td>
                          <td>{a.model}</td>
                          <td>{a.success ? "OK" : "FAILED"}</td>
                          <td>{a.latency_ms}ms</td>
                          <td className="muted">{a.error ?? "-"}</td>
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
                  <td>{c.target_name}</td>
                  <td>
                    <span className={stateBadgeClass(c.state)}>{c.state.toUpperCase()}</span>
                  </td>
                  <td>{c.failure_count}</td>
                  <td>{c.cooldown_remaining_seconds}s</td>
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
                  <td>{r.alias}</td>
                  <td>{r.strategy}</td>
                  <td className="muted">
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
                  <td>{u.tenant_id}</td>
                  <td>
                    {u.requests_last_minute} / {u.rpm_limit}
                  </td>
                  <td>
                    ${u.daily_spend_usd.toFixed(6)} / ${u.daily_budget_usd.toFixed(2)}
                  </td>
                </tr>
              ))}
              {usage.length === 0 && (
                <tr>
                  <td colSpan={3} className="muted">
                    No tenant traffic recorded yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
