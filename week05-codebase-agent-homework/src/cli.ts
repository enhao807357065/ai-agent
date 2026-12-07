#!/usr/bin/env node
import { randomUUID } from "node:crypto";
import { spawn } from "node:child_process";
import { dirname } from "node:path";
import { Command } from "commander";
import { buildPlatform, executionContext, type Platform } from "./platform.js";
import { loadConfig } from "./config.js";
import { startAgentServer } from "./http/server.js";
import { renderContract } from "./contract.js";
import type { InvocationResult } from "./runtime.js";
import { runManagedAgent } from "./pi/agent-runner.js";
import { createHitlGateway } from "./hitl/client.js";
import { loadTasks } from "./tasks.js";
import { RunCheckpointStore, RunCheckpointError, workspaceDigest, type DurableRun } from "./checkpoint/run-checkpoint.js";
import { listTraces } from "./trace/collector.js";
import { startTraceServer } from "./trace/server.js";

const program = new Command();
program.name("codebase-agent").description("pi 0.87.1 Codebase Agent 工具运行时 CLI").version("2.0.0");
program.option("--config <path>", "平台配置文件", process.env.PLATFORM_CONFIG ?? "config/platform.yaml");
program.option("--dir <path>", "本次打开的仓库目录，覆盖 tasks.yaml 的 workspace 与 platform.yaml 的 sandbox.root");
program.option("--provider <provider>", "模型接入：gateway（默认，ai-agent/app）或 deepseek（原生 API）", process.env.MODEL_PROVIDER ?? "gateway");

program
  .command("tools")
  .description("发现并列出模型当前可见的工具")
  .action(async () => {
    await withPlatform(async (platform) => {
      const context = defaultContext(platform);
      print(platform.registry.snapshot(context, platform.policy).map((tool) => ({
        internal_name: tool.metadata.internalName,
        model_name: tool.modelName,
        risk: tool.metadata.risk,
        source: tool.metadata.source,
        requires_confirmation: tool.metadata.requiresConfirmation,
      })));
    });
  });

program
  .command("contract")
  .description("把模型的视角摊开：每件工具的字段、取值边界与语义规则，先对契约再谈实现")
  .option("--model-name <name>", "只看这一件工具，例如 read_file")
  .action(async (options) => {
    await withPlatform(async (platform) => {
      const context = defaultContext(platform);
      const visible = platform.registry.snapshot(context, platform.policy);
      const picked = options.modelName
        ? visible.filter((tool) => tool.metadata.internalName === options.modelName)
        : visible;
      if (picked.length === 0) throw new Error(`没有名为 ${options.modelName} 的可见工具，用 tools 命令看清单`);
      print(renderContract(picked));
      process.stdout.write(`共 ${picked.length} 件工具。这份清单就是模型收到的说明书：它能看见的只有这些。\n`);
    });
  });

program
  .command("tasks")
  .description("列出 config/tasks.yaml 里的任务类型：谁领活儿、领了之后打开哪个仓库")
  .action(async () => {
    await withPlatform(async (platform) => {
      print(loadTasks(platform.config.tasks.file).map((task) => ({
        id: task.id,
        display_name: task.displayName,
        match: task.match,
        workspace: task.workspace,
        script: task.script,
        deliverable: task.deliverable,
        test_command: task.testCommand ?? [],
        budget: task.budget,
        deny_write_extra: task.denyWriteExtra,
        allow_write_extra: task.allowWriteExtra,
        approval: {
          // 两个正交开关加一份名单，一眼能看出这类任务"过不过人、谁来裁定、谁能批"。
          gate: task.approval.gate ?? platform.config.hitl.gate,
          via: task.approval.via ?? (platform.config.hitl.mode === "http" ? "http" : "local"),
          approvers: task.approval.approvers ?? platform.config.hitl.approvers,
        },
      })));
    });
  });

program
  .command("agent")
  .description("运行受治理的 pi Agent Loop")
  .argument("[prompt]", "一句话目标：默认按 config/tasks.yaml 的关键词路由到一类任务")
  .option("--task <id>", "点名任务类型，跳过关键词路由")
  .option("--no-route", "不领任务，回到阶段二行为（仓库与测试命令取 platform.yaml）")
  .option("--user-id <id>", "用户 ID", "trainer-1")
  .option("--tenant-id <id>", "租户 ID", "tenant_a")
  .option("--roles <roles>", "逗号分隔角色", "maintainer")
  .option("--mode <mode>", "plan 或 execute", "execute")
  .option("--plan", "创建并持久化可执行 PlanStore DAG（不同于 --mode plan）")
  .option("--resume <run-id>", "恢复持久运行：approved 的冻结动作会被原子领取并执行一次；pending 保持等待，rejected/failed/executing 失败关闭")
  .option("--script <path>", "离线决策脚本 YAML，给了它就盖掉任务条目里配的那份")
  .option("--decider <mode>", "决策口径：real（默认，直连 DeepSeek；没设 DEEPSEEK_API_KEY 时按任务脚本降级并说破）/ auto（有离线脚本就离线）/ mock（只准离线）", "real")
  .option("--auto-approve <actor>", "自动审批：用这个身份立即批准需要人确认的动作；单子与审计照记（AUTO_APPROVED）")
  .action(async (prompt, options) => {
    if (!prompt && !options.resume) throw new Error("agent 需要 <prompt>，除非使用 --resume <run-id>");
    await withPlatform(
      async (platform) => {
        let checkpoint = options.resume ? new RunCheckpointStore(platform.store).load(options.resume) : undefined;
        let executedApproval: { toolCallId: string; toolName: string; args: Record<string, unknown>; result: { ok: boolean; code: string; content: unknown } } | undefined;
        if (checkpoint) {
          if (checkpoint.status === "waiting_approval" && checkpoint.pendingApprovalId) {
            const approval = platform.store.getApproval(checkpoint.pendingApprovalId);
            if (approval?.status === "approved") {
              const executed = await platform.runtime.executeApproval(checkpoint.pendingApprovalId);
              // A frozen action is consumed exactly once even when its business result is
              // TEST_FAILED. Persist that failure under the original toolCallId and let the
              // next model turn react; only an approval/protocol failure is fatal.
              if (!executed.ok && executed.code !== "TEST_FAILED") {
                throw new RunCheckpointError(executed.code, `Frozen approval could not execute: ${String(executed.content)}`);
              }
              executedApproval = {
                toolCallId: approval.tool_call_id,
                toolName: approval.tool_name,
                args: JSON.parse(approval.args_json) as Record<string, unknown>,
                result: { ok: executed.ok, code: executed.code, content: executed.content },
              };
              // The approval is bound to the original Pi toolCallId. Replay its exact,
              // audited result into history before continuing so the model does not emit
              // a second equivalent call (which would require a new approval).
              checkpoint = {
                ...checkpoint,
                messages: [
                  ...checkpoint.messages,
                  {
                    role: "toolResult",
                    toolCallId: approval.tool_call_id,
                    toolName: approval.tool_name,
                    isError: !executed.ok,
                    code: executed.code,
                    content: [{ type: "text", text: typeof executed.content === "string" ? executed.content : JSON.stringify(executed.content) }],
                  },
                ],
              };
            }
          }
          checkpoint = new RunCheckpointStore(platform.store).prepareResume(checkpoint);
          if (checkpoint.task !== (platform.config.task?.id ?? null)) throw new RunCheckpointError("RUN_TASK_MISMATCH", "Resume task does not match the original run.");
        }
        const routing = describeRouting(platform);
        if (routing) process.stdout.write(`${routing}\n`);
        const result = await runManagedAgent(platform, {
          prompt: checkpoint?.prompt ?? prompt!,
          userId: options.userId,
          tenantId: options.tenantId,
          roles: splitList(options.roles),
          mode: options.mode,
          scriptPath: options.script,
          decider: options.decider,
          runId: checkpoint?.id,
          resume: checkpoint ? {
            traceId: checkpoint.traceId,
            context: checkpoint.context,
            messages: checkpoint.messages as import("@earendil-works/pi-agent-core").AgentMessage[],
            activePlanId: checkpoint.activePlanId,
            scriptedResponseCursor: checkpoint.scriptedResponseCursor,
            codeRevision: checkpoint.codeRevision,
            executedApproval,
          } : undefined,
          durablePlan: checkpoint ? checkpoint.planningEnabled : Boolean(options.plan),
          onText: (delta) => process.stdout.write(delta),
          onDeciderSelected: (line) => process.stdout.write(`${line}\n`),
          onDeciderStep: (line) => process.stdout.write(`\n${line}\n`),
          onTurnTools: (line) => process.stdout.write(`${line}\n`),
          onDeliverable: (line) => process.stdout.write(`\n${line}\n`),
        });
        process.stdout.write("\n");
        print(result);
      },
      { task: options.task, goal: options.resume || options.route === false || options.task ? undefined : prompt },
      { autoApprove: options.autoApprove, roles: options.roles },
    );
  });

const runs = program.command("runs").description("查看持久化 Agent Run 与恢复前状态");
runs.command("list").action(async () => {
  await withPlatform(async (platform) => print(platform.store.listRuns()));
});
runs.command("show").argument("<run-id>").action(async (id) => {
  await withPlatform(async (platform) => print(new RunCheckpointStore(platform.store).load(id)));
});

const approvals = program.command("approvals").description("查看与处理持久化审批");

/**
 * 审批这几条命令也必须能领同一类任务：口径（门口/裁定/名单）是按任务类型分的，
 * 答复那张单时如果不带 --task，问的就不是同一个审批人名单，等在那头的运行永远等不到。
 */
const taskOption = (command: Command) =>
  command.option("--task <id>", "按点名任务类型的审批口径（门口、裁定人、名单都来自它）");

taskOption(
  approvals
    .command("list")
    .option("--status <status>", "按状态过滤", "pending"),
).action(async (options) => {
  await withPlatform(async (platform) => print(platform.store.listApprovals(options.status)), { task: options.task });
});
taskOption(
  approvals
    .command("tickets")
    .description("列出审批图那边的工单（hitl.mode=http 才有内容）"),
).action(async (options) => {
  await withPlatform(async (platform) => {
    if (!platform.config.hitl.mode.startsWith("http")) {
      process.stdout.write("当前是本地审批模式：审批落在 approvals 表里，图那侧没有工单。\n");
      return;
    }
    print(await createHitlGateway(platform.config.hitl).listTickets());
  }, { task: options.task });
});
taskOption(
  approvals
    .command("decide")
    .argument("<approval-id>")
    .requiredOption("--decision <decision>", "approve 或 reject")
    .option("--actor <actor>", "审批人", process.env.USER ?? "operator")
    .option("--roles <roles>", "审批人持有的角色，逗号分隔", "maintainer")
    .option("--feedback <text>", "给人看的批注", ""),
).action(async (id, options) => {
  if (options.decision !== "approve" && options.decision !== "reject") {
    throw new Error("--decision 只能是 approve 或 reject");
  }
  await withPlatform(async (platform) => {
    if (!platform.config.hitl.mode.startsWith("http")) {
      print(platform.store.decideApproval(id, options.decision, options.actor));
      return;
    }
    // 挂在图上时，"能不能批"由图判：这里只把它的答复抄回本地那张执行授权单。
    const verdict = await createHitlGateway(platform.config.hitl).decide(id, {
      action: options.decision,
      actor: options.actor,
      roles: splitList(options.roles),
      feedback: options.feedback,
    });
    print(verdict);
    // HTTP 图是审批规则的权威；本地 approvals 表仍是不可变执行授权的账本。
    // 图给出终态后，把同一张、同一 id 的本地授权同步为可执行状态。
    if (verdict.status === "approved") {
      platform.store.decideApproval(id, "approve", verdict.decidedBy ?? options.actor);
      process.stdout.write(`图已批准。本地这张单可以用：approvals execute ${id}\n`);
    } else if (verdict.status === "rejected") {
      platform.store.decideApproval(id, "reject", verdict.decidedBy ?? options.actor);
    }
  }, { task: options.task });
});
taskOption(
  approvals
    .command("execute")
    .argument("<approval-id>"),
).action(async (id, options) => {
  await withPlatform(async (platform) => printInvocation(await platform.runtime.executeApproval(id)), { task: options.task });
});

program
  .command("audit")
  .description("查看工具审计记录；可追加同一 Trace 的 Plan 生命周期事件")
  .option("--trace-id <id>")
  .option("--include-plan", "同时打印 plan.created / step / evidence / revision / rejection 事件（需要 --trace-id）")
  .action(async (options) => {
    if (options.includePlan && !options.traceId) throw new Error("audit --include-plan 需要同时提供 --trace-id");
    await withPlatform(async (platform) => {
      const auditRecords = platform.store.listAudit(options.traceId);
      if (!options.includePlan) {
        print(auditRecords);
        return;
      }
      const planEvents = platform.store.getTrace(options.traceId)
        .filter((row) => String(row.event_type).startsWith("plan."));
      print({ trace_id: options.traceId, audit_records: auditRecords, plan_events: planEvents });
    });
  });

program
  .command("trace")
  .description("查看一次 Agent Run 的 Trace")
  .argument("<trace-id>")
  .action(async (traceId) => {
    await withPlatform(async (platform) => print(platform.store.getTrace(traceId)));
  });

program
  .command("trace-ui")
  .description("启动对话轨迹图：用瀑布时间轴看一次完整对话的轮次、模型与工具调用")
  .option("--port <port>", "监听端口（0 = 随机空闲端口）", "4317")
  .option("--host <host>", "监听地址", "127.0.0.1")
  .option("--trace-id <id>", "启动后默认展示这条 Trace")
  .option("--open", "启动后用系统浏览器打开")
  .action(async (options) => {
    const { config, dir, provider } = program.opts();
    if (provider !== "gateway" && provider !== "deepseek") {
      throw new Error(`MODEL_PROVIDER_UNKNOWN: --provider 只能是 gateway / deepseek，收到 ${String(provider)}`);
    }
    const port = Number(options.port);
    if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error(`PORT_INVALID: 端口不合法：${String(options.port)}`);
    const platform = await buildPlatform({ configPath: config, workspace: dir, provider });
    try {
      const server = await startTraceServer({ store: platform.store, host: options.host, port });
      const url = options.traceId ? `${server.url}?trace=${encodeURIComponent(options.traceId)}` : server.url;
      process.stdout.write(`轨迹图已启动：${url}\n`);
      const traces = listTraces(platform.store).slice(0, 10);
      if (traces.length === 0) {
        process.stdout.write("当前库里还没有 span。先跑一次：npm run agent -- \"把登录逻辑写成说明文档\"\n");
      } else {
        process.stdout.write("可选对话（最新在前）：\n");
        for (const trace of traces) {
          process.stdout.write(`  ${trace.traceId}  ${trace.stats.turns} 轮  ${trace.title}\n`);
        }
      }
      process.stdout.write("Ctrl+C 停止服务。\n");
      if (options.open) openBrowser(url);
      await waitForSignal();
      await server.close();
    } finally {
      await platform.close();
    }
  });

program
  .command("serve")
  .description("以 HTTP 服务运行 Agent：POST /v1/runs 入队执行，GET /v1/runs/{id} 查终态，GET /metrics 出指标")
  .option("--host <host>", "监听地址（容器内用 0.0.0.0）", process.env.AGENT_HOST ?? "0.0.0.0")
  .option("--port <port>", "监听端口", process.env.AGENT_PORT ?? "8080")
  .option("--task <id>", "固定任务类型：HTTP 请求的 input 作为该类任务的目标；不给则按 input 关键词路由", process.env.AGENT_TASK)
  .option("--auto-approve <actor>", "自动审批身份（写操作当场签字，审批单与审计照记）", process.env.AUTO_APPROVE_ACTOR ?? "service-auto")
  .action(async (options) => {
    const { config, provider } = program.opts();
    if (provider !== "gateway") {
      throw new Error(`PROVIDER_UNSUPPORTED: serve 只走 gateway，收到 ${String(provider)}`);
    }
    const port = Number(options.port);
    if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error(`PORT_INVALID: 端口不合法：${String(options.port)}`);
    // 运行台账与 Agent 治理数据落同一个目录，命名卷一挂两用。
    const dataDir = dirname(loadConfig(config, undefined, "gateway").runtime.database);
    const server = await startAgentServer({
      host: options.host,
      port,
      configPath: config,
      task: options.task,
      autoApproveActor: options.autoApprove,
      dataDir,
    });
    process.stdout.write(`Agent HTTP 服务已启动：${server.url}\n`);
    process.stdout.write(`  GET  /health          健康检查\n  POST /v1/runs         异步提交（202 + run_id）\n  GET  /v1/runs/{id}    查询终态\n  GET  /metrics         Prometheus 指标\n`);
    await waitForSignal();
    process.stdout.write("正在停止 Agent HTTP 服务…\n");
    await server.close();
  });

program
  .command("invoke")
  .description("绕过模型但不绕过 Runtime，便于确定性验收")
  .argument("<model-tool-name>")
  .argument("<json-args>")
  .option("--task <id>", "按点名任务类型的口径跑（工作区、测试命令、禁写名单都来自它）")
  .action(async (modelName, rawArgs, options) => {
    await withPlatform(async (platform) => {
      const routing = describeRouting(platform);
      if (routing) process.stdout.write(`${routing}\n`);
      const context = defaultContext(platform);
      const result = await platform.runtime.invoke({
        context,
        toolCallId: randomUUID(),
        modelName,
        args: parseObject(rawArgs),
      });
      printInvocation(result, context.traceId);
      process.stdout.write(`用 audit --trace-id ${context.traceId} 看这次调用的审计与 Trace\n`);
    }, { task: options.task });
  });

// 配置写错、任务名点错这类错误要念得出来，不要把 Node 的未捕获堆栈甩给人：
// 第一行就是错什么、下一步改哪儿。
await program.parseAsync().catch((error: unknown) => {
  process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
  process.exitCode = 1;
});

function defaultContext(platform?: Platform) {
  return executionContext({
    traceId: randomUUID(),
    requestId: randomUUID(),
    userId: "trainer-1",
    tenantId: "tenant_a",
    roles: ["maintainer"],
    workspace: platform?.config.sandbox.root,
  });
}

async function withPlatform(
  work: (platform: Platform) => Promise<void>,
  taskSelector: { task?: string; goal?: string } = {},
  runtimeOptions: { autoApprove?: string; roles?: string } = {},
) {
  const { config, dir, provider } = program.opts();
  if (provider !== "gateway" && provider !== "deepseek") {
    throw new Error(`MODEL_PROVIDER_UNKNOWN: --provider 只能是 gateway / deepseek，收到 ${String(provider)}`);
  }
  // 自动审批身份：命令行 > 环境变量；角色沿用本次运行的角色，缺省 maintainer。
  const autoApproveActor = runtimeOptions.autoApprove ?? process.env.AUTO_APPROVE_ACTOR;
  const autoApprove = autoApproveActor
    ? { actor: autoApproveActor, roles: splitList(runtimeOptions.roles ?? "maintainer") }
    : undefined;
  const platform = await buildPlatform({ configPath: config, workspace: dir, provider, ...taskSelector, autoApprove });
  try {
    await work(platform);
  } finally {
    await platform.close();
  }
}

/** 领了任务就把这次的口径念一遍：仓库、交付物、审批三件（门口/裁定/名单）都是任务条目说了算。 */
function describeRouting(platform: Platform): string | undefined {
  const task = platform.config.task;
  if (!task) return undefined;
  const hitl = platform.config.hitl;
  const gate = hitl.gate.mode === "none" ? "none" : hitl.gate.tools.length > 0 ? `[${hitl.gate.tools.join(", ")}]` : "auto";
  return (
    `任务类型=${task.id}（${task.displayName}） · 仓库=${platform.config.sandbox.root}` +
    ` · 交付物=${task.deliverable ?? "未声明"}` +
    ` · 审批门口=${gate} · 由谁裁定=${hitl.mode === "http" ? "LangGraph 图" : "本地表"}` +
    ` · 名单=${hitl.approvers.join(", ") || "(空)"}`
  );
}

/** 服务要一直活到用户按 Ctrl+C：这里只把信号收敛成一个 resolve，清理交给调用方的 finally。 */
function waitForSignal(): Promise<void> {
  return new Promise((resolve) => {
    const stop = (): void => {
      process.off("SIGINT", stop);
      process.off("SIGTERM", stop);
      resolve();
    };
    process.once("SIGINT", stop);
    process.once("SIGTERM", stop);
  });
}

function openBrowser(url: string): void {
  const command = process.platform === "darwin" ? "open" : process.platform === "win32" ? "cmd" : "xdg-open";
  const args = process.platform === "win32" ? ["/c", "start", "", url] : [url];
  try {
    spawn(command, args, { stdio: "ignore", detached: true }).unref();
  } catch {
    // 打不开浏览器不是错误：URL 已经打印出来了。
  }
}

function splitList(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

function parseObject(value: string): Record<string, unknown> {
  const parsed = JSON.parse(value);
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("参数必须是 JSON 对象");
  return parsed;
}

function print(value: unknown): void {
  process.stdout.write(`${JSON.stringify(value, null, 2)}\n`);
}

function printInvocation(result: InvocationResult, traceId?: string): void {
  const approval = result.approvalId ? ` · approval=${result.approvalId}` : "";
  const header = `${result.ok ? "OK" : result.action} · ${result.code}${approval}${traceId ? ` · trace=${traceId}` : ""}`;
  const body = typeof result.content === "string" ? result.content : JSON.stringify(result.content, null, 2);
  process.stdout.write(`${header}\n${body}\n`);
}
