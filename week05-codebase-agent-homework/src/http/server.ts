import { randomUUID } from "node:crypto";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { buildPlatform } from "../platform.js";
import { runManagedAgent } from "../pi/agent-runner.js";
import { inFlight, queueDepth, renderMetrics, runDuration, runsTotal } from "./metrics.js";
import { HttpRunStore, type HttpRun } from "./run-store.js";

export interface AgentServerOptions {
  host: string;
  port: number;
  configPath: string;
  /** 任务类型固定为这一类；不给时按 input 关键词路由（任务知识仍然只住在 tasks.yaml）。 */
  task?: string;
  autoApproveActor: string;
  dataDir: string;
  /** 单次运行失败时错误文本的上限，避免把整段堆栈塞进 SQLite。 */
  maxErrorChars?: number;
}

interface QueuedRun {
  runId: string;
  tenant: string;
  prompt: string;
}

const DEFAULT_MAX_BODY_BYTES = 1024 * 1024;

/**
 * 把 CLI Agent 包成一个最小的 HTTP 服务：
 * POST /v1/runs 入队即返回 202，GET /v1/runs/{id} 查终态，GET /metrics 出 Prometheus 文本。
 *
 * 执行模型刻意简单：进程内串行队列，并发 1。Agent 运行本身受既有轮次/token/时长预算约束，
 * HTTP 层只负责排队、记账和把运行结果映回 HTTP 状态。
 */
export async function startAgentServer(options: AgentServerOptions): Promise<{ url: string; close(): Promise<void> }> {
  const store = new HttpRunStore(`${options.dataDir}/platform.db`);
  const queue: QueuedRun[] = [];
  let draining = false;
  let closing = false;
  let current: Promise<void> | undefined;

  const server = createServer((req, res) => {
    void handle(req, res).catch((error: unknown) => {
      const message = error instanceof Error ? error.message : String(error);
      if (!res.headersSent) json(res, 500, { error: { code: "INTERNAL", message: message.slice(0, 500) } });
      else res.end();
    });
  });

  async function handle(req: IncomingMessage, res: ServerResponse): Promise<void> {
    const url = new URL(req.url ?? "/", `http://${req.headers.host ?? "localhost"}`);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    if (req.method === "GET" && path === "/health") {
      json(res, 200, {
        status: "ok",
        queue: { queued: queue.length, running: draining ? 1 : 0 },
      });
      return;
    }

    if (req.method === "GET" && path === "/metrics") {
      const { body, contentType } = await renderMetrics();
      res.writeHead(200, { "content-type": contentType });
      res.end(body);
      return;
    }

    if (req.method === "POST" && path === "/v1/runs") {
      const body = await readJson(req);
      const prompt = typeof body.input === "string" ? body.input.trim() : "";
      const tenant = typeof body.tenant === "string" && body.tenant.trim() ? body.tenant.trim() : "default";
      if (!prompt) {
        json(res, 400, { error: { code: "INPUT_REQUIRED", message: "input 必须是非空字符串" } });
        return;
      }
      const runId = randomUUID();
      const record = store.create({ runId, tenant, prompt });
      queue.push({ runId, tenant, prompt });
      queueDepth.set(queue.length);
      void pump();
      json(res, 202, { run_id: record.run_id, status: record.status, output: null, trace_id: null });
      return;
    }

    const runMatch = /^\/v1\/runs\/([0-9a-fA-F-]+)$/.exec(path);
    if (req.method === "GET" && runMatch) {
      const record = store.get(runMatch[1]);
      if (!record) {
        json(res, 404, { error: { code: "RUN_NOT_FOUND", message: `没有这个 run：${runMatch[1]}` } });
        return;
      }
      json(res, 200, toResponse(record));
      return;
    }

    json(res, 404, { error: { code: "NOT_FOUND", message: `${req.method} ${path} 没有对应路由` } });
  }

  async function pump(): Promise<void> {
    if (draining) return;
    draining = true;
    try {
      while (queue.length > 0 && !closing) {
        const job = queue.shift()!;
        queueDepth.set(queue.length);
        inFlight.set(1);
        current = execute(job);
        await current;
        inFlight.set(0);
      }
    } finally {
      draining = false;
      inFlight.set(0);
      queueDepth.set(queue.length);
    }
  }

  async function execute(job: QueuedRun): Promise<void> {
    const started = Date.now();
    store.markRunning(job.runId);
    try {
      // 每次运行独立装配：任务、工作区、预算与审批口径都从配置文件现读，避免跨请求串状态。
      const platform = await buildPlatform({
        configPath: options.configPath,
        provider: "gateway",
        task: options.task,
        goal: options.task ? undefined : job.prompt,
        autoApprove: { actor: options.autoApproveActor, roles: ["maintainer"] },
      });
      try {
        const result = await runManagedAgent(platform, {
          prompt: job.prompt,
          userId: "http-client",
          tenantId: job.tenant,
          roles: ["maintainer"],
          agentName: "codebase-agent",
          mode: "execute",
          decider: "real",
        });
        const completed = result.stop.code === "COMPLETED";
        const output = result.final_answer || JSON.stringify({ stop: result.stop, acceptance: result.acceptance });
        store.finish(job.runId, {
          status: completed ? "completed" : "failed",
          output,
          error: completed ? undefined : `${result.stop.code}: ${result.stop.reason}`.slice(0, options.maxErrorChars ?? 2000),
          traceId: result.trace_id,
        });
        runsTotal.inc({ status: completed ? "completed" : "failed", tenant: job.tenant });
      } finally {
        await platform.close();
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      store.finish(job.runId, { status: "failed", error: message.slice(0, options.maxErrorChars ?? 2000) });
      runsTotal.inc({ status: "failed", tenant: job.tenant });
    } finally {
      runDuration.observe({ tenant: job.tenant }, Date.now() - started);
    }
  }

  await new Promise<void>((resolve, reject) => {
    server.once("error", reject);
    server.listen(options.port, options.host, () => {
      server.off("error", reject);
      resolve();
    });
  });

  return {
    url: `http://${options.host}:${options.port}`,
    async close() {
      closing = true;
      await new Promise<void>((resolve) => server.close(() => resolve()));
      // 让正在跑的一次运行收口（受原有预算约束），不要正好在写 SQLite 时被切断。
      await current?.catch(() => undefined);
      store.close();
    },
  };
}

function toResponse(record: HttpRun): Record<string, unknown> {
  return {
    run_id: record.run_id,
    tenant: record.tenant,
    status: record.status,
    output: record.output,
    error: record.error,
    trace_id: record.trace_id,
    created_at: record.created_at,
    updated_at: record.updated_at,
  };
}

function json(res: ServerResponse, status: number, payload: unknown): void {
  const body = JSON.stringify(payload);
  res.writeHead(status, { "content-type": "application/json; charset=utf-8", "content-length": Buffer.byteLength(body) });
  res.end(body);
}

async function readJson(req: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of req) {
    const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
    size += buffer.length;
    if (size > DEFAULT_MAX_BODY_BYTES) throw new Error("BODY_TOO_LARGE: 请求体超过 1MB");
    chunks.push(buffer);
  }
  if (chunks.length === 0) return {};
  const raw = Buffer.concat(chunks).toString("utf8").trim();
  if (!raw) return {};
  const parsed = JSON.parse(raw) as unknown;
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error("BODY_INVALID: 需要 JSON 对象");
  return parsed as Record<string, unknown>;
}
