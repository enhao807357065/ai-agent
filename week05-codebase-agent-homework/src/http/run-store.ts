import { mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { DatabaseSync } from "node:sqlite";

/**
 * HTTP 层的运行台账。
 *
 * 只记 HTTP 契约要看的字段（tenant/input/status/output/error/trace_id），
 * 与 checkpoint 的 `runs` 表刻意分开：那张表带 checksum，语义是"可恢复的治理运行"，
 * 挪用会把两种生命周期搅在一起。容器重启后 GET /v1/runs/{id} 仍要能答，所以落 SQLite 而不是内存 Map。
 */
export type HttpRunStatus = "queued" | "running" | "completed" | "failed";

export interface HttpRun {
  run_id: string;
  tenant: string;
  input: string;
  status: HttpRunStatus;
  output: string | null;
  error: string | null;
  trace_id: string | null;
  created_at: string;
  updated_at: string;
}

export class HttpRunStore {
  private readonly db: DatabaseSync;

  constructor(path: string) {
    mkdirSync(dirname(path), { recursive: true });
    this.db = new DatabaseSync(path);
    // WAL + busy_timeout：执行器写审计/轨迹的同时，HTTP 层还在读写这张表。
    this.db.exec("PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;");
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS http_runs (
        run_id TEXT PRIMARY KEY,
        tenant TEXT NOT NULL,
        input TEXT NOT NULL,
        status TEXT NOT NULL,
        output TEXT,
        error TEXT,
        trace_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_http_runs_status ON http_runs(status, updated_at DESC);
    `);
  }

  create(input: { runId: string; tenant: string; prompt: string }): HttpRun {
    const now = new Date().toISOString();
    this.db
      .prepare("INSERT INTO http_runs (run_id, tenant, input, status, created_at, updated_at) VALUES (?, ?, ?, 'queued', ?, ?)")
      .run(input.runId, input.tenant, input.prompt, now, now);
    return this.get(input.runId)!;
  }

  markRunning(runId: string): void {
    this.db.prepare("UPDATE http_runs SET status = 'running', updated_at = ? WHERE run_id = ?").run(new Date().toISOString(), runId);
  }

  finish(runId: string, result: { status: "completed" | "failed"; output?: string; error?: string; traceId?: string }): void {
    this.db
      .prepare("UPDATE http_runs SET status = ?, output = ?, error = ?, trace_id = ?, updated_at = ? WHERE run_id = ?")
      .run(result.status, result.output ?? null, result.error ?? null, result.traceId ?? null, new Date().toISOString(), runId);
  }

  get(runId: string): HttpRun | undefined {
    const row = this.db.prepare("SELECT * FROM http_runs WHERE run_id = ?").get(runId) as Record<string, unknown> | undefined;
    if (!row) return undefined;
    return {
      run_id: String(row.run_id),
      tenant: String(row.tenant),
      input: String(row.input),
      status: String(row.status) as HttpRunStatus,
      output: row.output === null ? null : String(row.output),
      error: row.error === null ? null : String(row.error),
      trace_id: row.trace_id === null ? null : String(row.trace_id),
      created_at: String(row.created_at),
      updated_at: String(row.updated_at),
    };
  }

  countByStatus(status: HttpRunStatus): number {
    const row = this.db.prepare("SELECT COUNT(*) AS n FROM http_runs WHERE status = ?").get(status) as { n: number };
    return Number(row.n);
  }

  close(): void {
    this.db.close();
  }
}
