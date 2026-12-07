import { Counter, Gauge, Histogram, Registry, collectDefaultMetrics } from "prom-client";

/**
 * HTTP 服务自己的 Prometheus 指标。
 *
 * 命名对齐作业参考口径：agent_runs_total{status,tenant} + agent_run_duration_ms{tenant}。
 * 计数器只在终态写一次（completed/failed）——入队就计数会让 status 标签永远停在 queued。
 */
export const registry = new Registry();
collectDefaultMetrics({ register: registry });

export const runsTotal = new Counter({
  name: "agent_runs_total",
  help: "Agent run count by terminal status and tenant",
  labelNames: ["status", "tenant"] as const,
  registers: [registry],
});

export const runDuration = new Histogram({
  name: "agent_run_duration_ms",
  help: "End-to-end agent run duration in milliseconds",
  labelNames: ["tenant"] as const,
  buckets: [500, 1000, 2500, 5000, 10000, 20000, 40000, 60000, 120000],
  registers: [registry],
});

export const queueDepth = new Gauge({
  name: "agent_runs_queued",
  help: "Runs waiting in the in-process serial queue",
  registers: [registry],
});

export const inFlight = new Gauge({
  name: "agent_runs_running",
  help: "Runs currently executing (max 1 by design)",
  registers: [registry],
});

export async function renderMetrics(): Promise<{ body: string; contentType: string }> {
  return { body: await registry.metrics(), contentType: registry.contentType };
}
