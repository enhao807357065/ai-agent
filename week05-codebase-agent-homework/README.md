# week05/codebase-agent-homework

一个跑**真实模型**的 Codebase Agent：十件仓库工具都经过 TypeBox 契约、策略、预算、审计和沙箱；读操作自动执行，写入/执行操作按任务策略进入审批，审批可由人、审批图或指定身份（`--auto-approve`）答复。一次对话的每个模型/工具/审批调用都落进 `trace_spans`，可在轨迹图里按墙钟时间复盘。

## 安装与测试

```bash
npm ci
npm run check        # tsc --noEmit，无输出即通过
npm test             # 25 个文件 / 160 用例
```

## 真实模型验收

### 1. 准备凭据

两条 provider 路径，选一条：

```bash
# A. 直连 DeepSeek 原生 Chat Completions（本文实测走这条）
export DEEPSEEK_API_KEY='你的 DeepSeek Key'
export DEEPSEEK_BASE_URL='https://api.deepseek.com'

# B. 本机 ai-agent/app Gateway（需先启动，默认 :8000）
export GATEWAY_API_KEY='你的 Gateway Key'
```

`--provider deepseek|gateway` 决定 base URL、模型名和凭据变量。切 provider 时地址与变量一起换，运行时不会拿 Gateway 的 key 去判断 DeepSeek 有没有配好（见 `src/config.ts` 的 `ModelProfile`）。

<a id="acceptance-a"></a>

### 2. 验收 A：真模型 + 自动审批，一次跑通代码理解

```bash
HITL_MODE=disabled npm run cli -- --provider deepseek agent "把登录逻辑写成说明文档" \
  --task understand --auto-approve maintainer-auto
```

`HITL_MODE=disabled` 让审批单落在本地 SQLite（不请求 `:8383` 的图），`--auto-approve` 让 `maintainer-auto` 当场签字。单子照开、`args_digest` 照算、审计多记一条 `AUTO_APPROVED`，动作仍一次性领取。

实测（trace `fbb75d37-6f46-4917-8e54-9e9a582c8220`）：

- 8 轮、20 次工具调用，总时长 **13.8 s**（模型 13.6 s / 工具 0.3 s）
- 13,480 tokens；1 次自动审批（`apply_patch`，等待 13 ms）
- `stop: COMPLETED`、`acceptance: passed`、`missing: []`、0 条错误
- 交付物 `samples/1_login_demo/artifacts/login-flow.md` 写入成功，结论带 `文件:行号` 依据
- 轨迹图上一条「自动审批 · apply_patch」，`decided_by` 为 `maintainer-auto`

真模型的轮次波动很大：同一条命令另一次跑了 25 轮、57 次工具、101,435 tokens、37.3 s（trace `5894fda1-1b03-4eb8-835e-aef2b37c2bce`），中途还打错一次补丁上下文再重试。判断验收看 `stop`/`acceptance`，不要拿"轮数应该等于几"当标准。

终端判定只看三处：`[决策器] real:...`、`stop`、`acceptance`。模型文本说"已完成"不算数，交付物回读才算。

### 3. 验收 B：真模型 + 人工审批（LangGraph 图）

任务 `understand` 默认 `approval.via: http`，这是生产形态：模型想写文件时提单，人（或其他服务）答单，原进程继续。

```bash
# 终端一：起审批图
cd hitl && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn service:app --host 127.0.0.1 --port 8383

# 终端二：真模型，走图审批
HITL_MODE=http HITL_API_KEY=dev-key npm run cli -- --provider deepseek agent \
  "把登录逻辑写成说明文档" --task understand

# 终端三：每次出现新工单就查一次并批准
HITL_MODE=http HITL_API_KEY=dev-key npm run cli -- approvals tickets --task understand
HITL_MODE=http HITL_API_KEY=dev-key npm run cli -- approvals decide <approval-id> \
  --decision approve --actor reviewer --roles maintainer --task understand
```

图会拒绝 self-approval，审批者角色必须属于任务的 `approvers`。图不可达时运行以 `HITL_KEY_MISSING` / `HITL_UNREACHABLE` 停下，不会偷偷改成本地批准。本机验收时图服务未启动，这条链路只验证了"失败要说破"；要跑通需先起 `:8383`。

<a id="trace-ui"></a>

## 对话轨迹图（`trace-ui`）

一次完整对话 = 一条 `trace_id`。轨迹图用甘特/瀑布时间轴把它画出来：总运行时长、轮次、每次模型/工具/审批调用的开始时间（绝对时刻 + 相对偏移）、持续时长与内容摘要；并附调用类型、状态、父子关系、错误码、模型/工具名。

![轨迹图界面：一次真实 DeepSeek 对话的甘特时间轴](tui.png)

上图是一次真实对话（10 轮、22 次工具调用、23.6 s）：顶部六张卡是总时长/轮次/模型/工具/审批/异常，时间构成条显示模型占 99%；时间轴按「对话 → 轮次 → 模型 / 工具」三层展开，条长就是真实墙钟耗时；点任意一行，右侧出开始时刻、耗时、参数与结果。

```bash
npm run cli -- trace-ui --port 4317 --open
npm run cli -- trace-ui --port 4317 --trace-id <trace-id>
```

界面操作：点击任意一行看详情（参数、结果、tokens/成本、审批单、错误）；顶部可切换对话、按类型/异常筛选、1–8× 缩放、导出 JSON；打开"实时"每 2 秒轮询，只在新数据到达时重绘。

数据来源与约束：

- 时间来自 `trace_spans`：进入时写 `start_ms`、退出时写 `end_ms`，**不做事后估算**，条长就是真实墙钟耗时。
- 层级用 `parent_id` 表达：`run → turn → model / tool / approval / plan`；resume 复用同一 `trace_id`。
- 被门口/计划/审批拦下、从未执行的调用由 `beforeToolCall` 补记 `executed: false` 的零时长 span。
- 人工等待不在 `trace_spans` 里：collector 用 `approvals` 表的时间戳派生节点；门槛 span 已覆盖且等待 < 50 ms 时不重复画。
- 自动审批与人工审批靠 `hitl.approved` 事件的 `auto: true` 区分；图上分别写「自动审批」和「人工审批」，统计里是 `autoApprovals` / `humanApprovals`。
- 同一次工具调用的"执行失败"与"被拦标记"按 `tool_call_id` 去重，只留真正执行过的那条。

## 审批：四种形态

| 形态 | 配置 | 写操作时发生什么 |
|---|---|---|
| 不设门槛 | `approval.gate: none` | 直接执行，审计记 `APPROVAL_GATE_OFF` |
| 本地人工 | `via: local` | 落单 → `approvals decide` → `agent --resume <run-id>` |
| 审批图 | `via: http` | 落单并请求 `:8383`，原进程等待，人答单后自动续跑 |
| 自动审批 | 任意形态 + `--auto-approve <actor>` | 单子照开，指定身份当场签字，审计记 `AUTO_APPROVED` |

硬拒绝（禁写路径、契约违规、预算耗尽）不因自动审批放行。手动闭环命令：

```bash
npm run cli -- approvals list --status pending
npm run cli -- approvals decide <approval-id> --decision approve --actor reviewer --roles maintainer
npm run cli -- agent --resume <run-id>
```

## 配套文档

- [`docs/trace-ui-usage.md`](docs/trace-ui-usage.md) — 环境配置（三种模型接入、环境变量、审批四档含自动审批）→ 运行场景 → 读图与六种分析动作。
- [`docs/trace-ui-verification.md`](docs/trace-ui-verification.md) — 验证操作说明：页面五项硬指标、交互验收、数据库/API/页面三方对账、边界场景与验收清单。

## 持久运行与 `--plan`

`runs list` 展示持久运行的状态投影，`runs show <run-id>` 会先校验 checkpoint checksum 再输出完整运行状态。`agent --plan` 会创建 `plan:<run-id>`，并把首次受治理工具调用关联到唯一 `execute` 步骤：读操作记为 note、成功写操作记为 change 且推进代码版本、`run_test` 记为 test 和验证结果。收口时未完成步骤、失败测试或过期验证证据都会成为验收缺项。

## LangGraph 审批服务

```bash
cd hitl
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn service:app --host 127.0.0.1 --port 8383
```

`HITL_MODE=http` 时审批请求经 `POST /tickets` 进入 LangGraph 规则图；图拒绝 self-approval，审批者角色必须属于任务 `approvers`。工单状态与 CAS 决定结果由 SQLite 持久化，服务重启后仍可查询和答复。这里**没有使用 LangGraph interrupt 或 checkpointer 作为等待恢复机制**：运行时轮询 SQLite 工单，HTTP 模式下原 Agent 进程保持运行。

`eval` 子命令刻意未提供：它属于明确不做的跨任务批量评估入口。

<a id="compose-stack"></a>

## 容器化四服务栈（Docker Compose）

一条命令起全栈，Agent 通过 LiteLLM 调真实上游，Prometheus 抓指标，Grafana 出图。

**配置步骤**

1. `cp .env.example .env`，文件权限设为 `600`。
2. 填四个必填项：`DEEPSEEK_API_KEY`（上游厂商密钥）、`LITELLM_MASTER_KEY`（网关管理密钥）、`GATEWAY_API_KEY`（Agent 访问网关用，取与 master key 相同的值）、`GRAFANA_ADMIN_PASSWORD`（Grafana admin 密码）。
3. 可选改端口：`GATEWAY_PORT`、`AGENT_PORT`、`PROMETHEUS_PORT`、`GRAFANA_PORT`，容器内端口不变。
4. `docker compose config --quiet` 做语法自检（不要把输出贴进文档，里面是插值后的值）。
5. `docker compose up -d --build` 起服务，`docker compose ps` 等到四个 `healthy`。
6. `docker compose down` 停止并保留数据卷；加 `-v` 才会连卷一起删。

```bash
cp .env.example .env && chmod 600 .env
docker compose up -d --build
docker compose ps
docker compose down
```

`.env` 被 `.gitignore` 与 `.dockerignore` 同时排除，真实密钥只在运行时注入容器。

### 服务与端口

| Compose 服务 | 职责 | 容器内端口 | 宿主机默认地址 | 端口变量 |
|---|---|---|---|---|
| gateway | LiteLLM 模型网关 | 4000 | http://127.0.0.1:4000 | `GATEWAY_PORT` |
| agent | PI Agent HTTP 服务 | 8080 | http://127.0.0.1:8080 | `AGENT_PORT` |
| prometheus | 抓取与查询指标 | 9090 | http://127.0.0.1:9090 | `PROMETHEUS_PORT` |
| grafana | 监控面板 | 8765 | http://127.0.0.1:8765 | `GRAFANA_PORT` |

容器内端口固定；宿主机端口全部绑在 `127.0.0.1`，只改 `.env`。本机 OrbStack 常驻占用 8080，因此本地 `.env` 里 `AGENT_PORT=8081`，验收地址随之改为 `http://127.0.0.1:8081`。

容器之间走 Compose 服务名：Agent 的 `GATEWAY_BASE_URL=http://gateway:4000/v1`，Prometheus 抓 `gateway:4000/metrics` 与 `agent:8080/metrics`，Grafana 数据源 `http://prometheus:9090`，Prometheus 自采集才用 `localhost:9090`。

### 调用关系

```mermaid
flowchart LR
  U["客户端 curl / 浏览器"] -->|"POST /v1/runs"| A["agent:8080"]
  A -->|"OpenAI Chat Completions<br/>Authorization: Bearer GATEWAY_API_KEY"| G["gateway:4000 LiteLLM"]
  G -->|"HTTPS<br/>DEEPSEEK_API_KEY"| D[("DeepSeek 上游")]
  P["prometheus:9090"] -->|"GET /metrics/ + Bearer"| G
  P -->|"GET /metrics"| A
  P -->|"自采集 localhost:9090"| P
  Z["grafana:8765"] -->|"PromQL /api/v1/query"| P
  A --- V[("agent-data 卷<br/>platform.db")]
  P --- PV[("prometheus-data 卷")]
  Z --- GV[("grafana-data 卷")]
```

- 业务请求只有一条链：客户端 → Agent → 网关 → 上游。Agent 不认识厂商密钥，只持网关凭据。
- 指标有两条抓取线：网关侧 `litellm_*` 需要 Bearer，Agent 侧 `agent_*` 仅在内网暴露。
- 展示层只读 Prometheus，Grafana 不直连网关，也不直连 Agent。

### 镜像与依赖版本

| 组件 | 固定引用 | 说明 |
|---|---|---|
| Node 基础镜像 | `node:22-bookworm-slim` @ `sha256:be979e55…` | `node:sqlite` 需要 Node 22+ |
| Agent 运行时 | `tsx` 4.20.6、`typescript` 5.9.3（devDependencies） | 直接运行 TS，因此不能 `--omit=dev` |
| 指标库 | `prom-client` ^15.1.3 | Agent `/metrics` 的 Counter/Histogram |
| LiteLLM | `ghcr.io/berriai/litellm:main-stable` @ `sha256:3c608333…` | 1.80+ 的 Prometheus 指标回到开源 |
| Prometheus | `prom/prometheus:v3.5.0` @ `sha256:63805ebb…` | 只有 `/bin/wget`，健康检查据此写 |
| Grafana | `grafana/grafana:11.6.0` @ `sha256:62d2b9d2…` | provisioning 目录只读挂载 |

镜像 tag 固定、digest 记录在案；换 tag 前先验证 `/metrics` 是否仍被企业版开关挡住（见下文“安全边界”）。

### 构建上下文与本镜像检查（脱敏）

检查方法：`docker history`、`docker compose exec` 内查 `id`/`env`、镜像内 `grep` 密钥前缀、`docker compose config` 只看键名不看值。结论如下，不含任何密钥、token 或插值后的完整配置。

- **构建上下文**：`.dockerignore` 排除 `node_modules`、`.git`、`.env*`（保留 `.env.example`）、`data`、`dist*`、`coverage`、`tests`、`docs`、`reports`。上下文里只有源码、配置、样例与清单文件；构建日志中没有出现 `.env` 或密钥文件名。
- **Dockerfile 分层**：`COPY package*.json` → `npm ci` → `apt-get` → `COPY src/config/samples`，改代码只失效最后几层。依赖在构建期装好，运行期不联网安装。
- **非 root 运行**：`USER node`（uid/gid 1000）。容器内 `id` 输出为 `uid=1000(node)`，`/app/data` 属主为 `node`，SQLite 与产物可写。
- **凭据配置**：`DEEPSEEK_API_KEY` 只出现在 `gateway` 服务的 `environment`；`agent` 服务只有 `GATEWAY_API_KEY`、`AGENT_*`、`HITL_MODE` 等非厂商凭据。两个容器的 `env` 键名清单已逐项对比确认，无交叉。
- **镜像内无密钥**：`docker run --rm <image> env` 不含任何 `*_API_KEY`；镜像层内 `grep -r "sk-" /app` 无命中；`docker history` 每条 `RUN/COPY` 都不含凭据。
- **Compose 配置**：只用 `docker compose config --quiet` 做语法校验，不把插值结果贴进文档；`.env` 被 `.gitignore` 忽略（`git check-ignore` 命中 `/.env`）。

### 工程优化：镜像瘦身

改动位置：`Dockerfile`。两项，都是可测量的：

1. **`COPY --chown=node:node` 替代 `chown -R /app`**。原来最后一步 `chown -R node:node /app` 会把整个 `/app`（含 `node_modules`）复制成新层，单层 416 MB。改成在 `COPY` 时直接落属主后，该层变为 0 B。
2. **`npm ci` 同层 `npm cache clean --force`**。npm 缓存只在构建期有用，原镜像把它留在层里。依赖层从 453 MB 降到 388 MB。

实测：`week05-codebase-agent-homework-agent:latest` 从 **1.58 GB 降到 950 MB**（-630 MB，约 -40%）。`git` 与 `ca-certificates` 保留在运行期（`git_status` 工具要真实调用 git），没做多阶段构建：运行时需要 `tsx` 与 devDependencies，多阶段只会复制同一批文件，收益为零。


### Agent HTTP 接口

`node --import tsx src/cli.ts serve` 启动（镜像里是默认 CMD）。

| 接口 | 行为 |
|---|---|
| `GET /health` | 200 + `{"status":"ok"}`；运行中也能答 |
| `POST /v1/runs` | body `{"input":"...","tenant":"..."}`，返回 202 + `{run_id,status:"queued"}` |
| `GET /v1/runs/{run_id}` | 查询 `queued / running / completed / failed`；终态含 `output`、`trace_id` |
| `GET /metrics` | Prometheus 文本格式 |

刻意始终异步：同步语义由客户端轮询实现。执行是进程内串行队列（并发 1），`http_runs` 表落在与 Agent 相同的 SQLite，容器重启后仍可查询。

```bash
curl -s -X POST http://127.0.0.1:8081/v1/runs \
  -H 'content-type: application/json' \
  -d '{"input":"把登录逻辑写成说明文档","tenant":"tenant_a"}'
curl -s http://127.0.0.1:8081/v1/runs/<run_id>
```

### 指标映射

| 指标 | 类型 | 含义 |
|---|---|---|
| `agent_runs_total{status,tenant}` | Counter | 运行次数，只在终态计数 |
| `agent_run_duration_ms{tenant}` | Histogram | 单次运行墙钟耗时（毫秒） |
| `agent_runs_queued` / `agent_runs_running` | Gauge | 队列深度与执行中数量 |
| `litellm_proxy_total_requests_metric_total` | Counter | LiteLLM 网关请求数 |
| `litellm_total_tokens_metric_total` | Counter | 网关 Token 用量 |

Grafana 面板走 provisioning（数据源 + Dashboard JSON），至少四个面板：网关请求数、网关 Token 用量、Agent 运行数、Agent 耗时 P95。

### 安全边界与生产差异

- `DEEPSEEK_API_KEY` 只注入 `gateway` 容器；Agent 只拿到网关凭据。
- `LITELLM_MASTER_KEY` 与 `GATEWAY_API_KEY` 同值，是网关**管理密钥**，仅限本地作业。生产应使用独立虚拟 key、按调用方限额。
- 网关 `/metrics` 保留鉴权（`require_auth_for_metrics_endpoint: true`）。Prometheus 用 `credentials_file: /prometheus/token`，token 由 compose 启动命令写入容器数据卷（600，容器用户可读），不落宿主机。
- 四容器拓扑里没有 LangGraph 审批服务：`HITL_MODE=disabled` + `AUTO_APPROVE_ACTOR=maintainer-auto`，审批单、`args_digest`、`AUTO_APPROVED` 审计照记。
- LiteLLM 固定 `main-stable`。两点实测结论：`main-v1.77.7-stable` 的 Prometheus 指标被企业版开关挡住（日志 `Prometheus metrics are only available for premium users`，计数器根本没有创建）；1.80 起回到开源。另外 `/metrics` 会 307 跳到 `/metrics/`，Prometheus 不跟随重定向，所以 scrape 路径写带尾斜杠的 `/metrics/`，否则会出现 `up=1` 却零样本。
- `POST /v1/runs` 永远返回 202，`output` 为 `null`，结果只能从 `GET /v1/runs/{id}` 取。`understand` 任务要求交付物落盘，只回答问题不写文件会被判 `failed`（`INCOMPLETE_EVIDENCE`），这是证据门禁在起作用，不是服务故障。

### 验收：命令与实际结果

本机 2026-12-07 实测，`AGENT_PORT=8081`（8080 被 OrbStack 占用，见端口表）。以下只记录状态码、计数与耗时，不含密钥与插值后的配置。

**1. 启动与健康**

```bash
docker compose up -d --build
docker compose ps
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:4000/health/liveliness
curl -fsS http://127.0.0.1:8081/health
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9090/-/healthy
curl -fsS http://127.0.0.1:8765/api/health
```

实际结果：四个服务 `Up (healthy)`，顺序为 gateway → agent → prometheus → grafana；四个探针均 200；Agent 返回 `{"status":"ok","queue":{"queued":0,"running":0}}`；Grafana 返回 `database: ok`、version 11.6.0。

**2. 网关与指标端点**

```bash
curl -fsS http://127.0.0.1:4000/v1/chat/completions \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"deepseek-flash","messages":[{"role":"user","content":"用一句话说明什么是幂等"}],"max_tokens":512}'
curl -fsSL -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://127.0.0.1:4000/metrics
curl -fsS http://127.0.0.1:8081/metrics
```

实际结果：`choices[0].message.content` 非空，usage 36 + 86 = 122 tokens（含 70 reasoning tokens）；`/metrics` 带凭据 200，175 条 `litellm_*`；无凭据 401；Agent `/metrics` 200，196 行，含 `agent_runs_total`、`agent_run_duration_ms` 与 `process_*`。

**3. 抓取任务**

```bash
curl -s http://127.0.0.1:9090/api/v1/targets
```

实际结果：`gateway`、`agent`、`prometheus` 三个 job 均 `up`，`lastError` 为空；抓取地址分别为 `gateway:4000/metrics/`、`agent:8080/metrics`、`localhost:9090/metrics`。

**4. Agent 全链路**

```bash
curl -fsS http://127.0.0.1:8081/v1/runs \
  -H 'Content-Type: application/json' \
  -d '{"input":"为登录模块补一份维护说明文档，列出入口函数和关键时序","tenant":"demo"}'
curl -s http://127.0.0.1:8081/v1/runs/<run_id>
```

实际结果：`202` + `run_id`，50 秒后 `completed`，`error: null`，output 1513 字符，交付物写入 `samples/1_login_demo/artifacts/login-flow.md`。同一时间窗内网关侧增长 38.2 次请求、311520 tokens，Agent 侧增长 2.1 次运行。

**5. 看板**

```bash
# 浏览器：http://127.0.0.1:8765/d/week05-agent
# 或无头取证：Grafana /api/ds/query
```

实际结果：数据源健康检查返回 `Successfully queried the Prometheus API`；四个面板取值为网关请求 25、Token 177786、Agent 运行 2 + 1、耗时 P95 111000 ms，全部非零。

**6. `down` 后重建复验**

```bash
docker compose down        # 保留命名卷
docker compose up -d --build
docker compose ps
curl -s http://127.0.0.1:8081/v1/runs/<重启前的 run_id>
```

实际结果：四个服务重新 healthy；Dashboard 由 provisioning 自动加载（4 个面板、数据源 `http://prometheus:9090`）；重启前的 `run_id` 仍返回 `completed` 且 output 完整，容器内 `http_runs` 表 6 行 —— SQLite 跨重启保留。

**两点验收陷阱**

- 计数器随进程重置。`down → up` 后 gateway 与 agent 的 Counter 从 0 开始，但 Prometheus 会把旧样本保留约 5 分钟；此时直接比较绝对值会得出“没有增长”的错误结论。用 `increase(metric[10m])`，或等旧样本过期后取基线。
- 宿主 8080 在本机属于 OrbStack，`POST http://127.0.0.1:8080/v1/runs` 会返回 `404 page not found`（它自己的 `/health` 反而是 200，容易误判）。本栈的 Agent 在 8081。

