# AI Agent 学习项目

从零构建 AI Agent 的实践项目，覆盖 LLM 调用、Agent 循环、流式服务、结构化输出、持久化等核心能力。

## 第六章作业：容器化交付与可观测（Week 06）

> 代码：[`week05-codebase-agent-homework/`](week05-codebase-agent-homework/)，说明：[`README.md`](week05-codebase-agent-homework/README.md)。
>
> 在第五章的 Codebase Agent 上补齐四容器交付栈：LiteLLM 网关、Agent HTTP 服务、Prometheus、Grafana。一条 `docker compose up -d --build` 起全栈，Agent 只持网关凭据，厂商密钥只注入 gateway。
>
> - **重点 · 部署入口** —— [容器化四服务栈（Docker Compose）](week05-codebase-agent-homework/README.md#compose-stack)：配置步骤、端口表、调用关系图、`up -d --build` 起停命令。
> - **重点 · 端到端验收** —— 四容器 healthy、四探针 200、真实 run `completed`、网关与 Agent 两侧计数同步增长、看板四面板非零：[验收命令与实际结果](week05-codebase-agent-homework/README.md#验收命令与实际结果)。
> - **重点 · 可复现交付** —— 调用关系图、依赖版本表、配置步骤、脱敏检查结论、镜像瘦身 1.58 GB → 950 MB：[检查结论](week05-codebase-agent-homework/README.md#构建上下文与本镜像检查脱敏) / [工程优化](week05-codebase-agent-homework/README.md#工程优化镜像瘦身)。

## 第五章作业：Codebase Agent 与对话轨迹图（Week 05）

> 代码：[`week05-codebase-agent-homework/`](week05-codebase-agent-homework/)，说明：[`README.md`](week05-codebase-agent-homework/README.md)。
>
> 真模型驱动的仓库 Agent：工具调用走契约、策略、预算与审计，写操作按策略审批，全过程落 `trace_spans`。
>
> - **重点 · 验收 A：真模型 + 自动审批** —— [命令与实测账本](week05-codebase-agent-homework/README.md#acceptance-a)：8 轮、20 次工具、13.8 s、`COMPLETED` / `passed`。
> - **重点 · 对话轨迹图** —— [启动与读图](week05-codebase-agent-homework/README.md#trace-ui)：一次对话的甘特时间轴，条长即真实耗时。

## 第四章作业：项目长期记忆与局部同步 RAG（Week 04）

> 作业代码位于 [`week04-homework/`](week04-homework/)，完整说明见：[`week04-homework/homework.md`](week04-homework/homework.md)。
>
> - **第一部分：Pi + OKF**：验证项目长期记忆的初始化、跨会话检索、测试入口维护与回写。
> - **第二部分：LlamaIndex 双路 RAG**：使用本地 BGE + Milvus Lite 建立向量检索，使用 BM25 建立关键词检索，通过 RRF 融合结果并由 DeepSeek 基于证据回答；支持根据 `corpus/` 的手工修改执行文档级局部同步。
>
> RAG 首次初始化、局部同步和查询命令，以及截图和引用证据说明，都已整理在上述作业文档中。

## 第三章作业：Guarded Coding Harness（Week 03）

> 作业代码位于项目根目录下的 [`week03-homework/`](week03-homework/)。完整运行说明、真实模型运行记录、审计记录、Checkpoint 恢复与验收证据见：[`GUARDED_HARNESS_RUNBOOK.md`](week03-homework/GUARDED_HARNESS_RUNBOOK.md)。

## 作业二：工具调用治理（Week 02）

> 作业代码放在项目根目录下的 `week02/`，为便于学习和验收，Demo 与测试文件并列存放：

```text
week02/
├── tool_governance_demo.py
└── test_tool_governance.py
```

| 文件 | 内容 |
|---|---|
| `week02/tool_governance_demo.py` | 工具调用治理 Demo：Pydantic 参数校验、权限与高风险审批绑定、审批一次性消费、转账前置校验、超时与非幂等写操作不重试、账号/敏感字段脱敏、最小审计记录。 |
| `week02/test_tool_governance.py` | 作业二的自动化验收测试：覆盖转账参数校验、余额不足、单笔限额、审批参数绑定、超时不重试，以及确认状态与结果脱敏的可观测性。 |

### 运行作业二

先进入本仓库目录：

```bash
cd /path/to/ai-agent
conda run -n ai-agent python -m pytest week02/test_tool_governance.py -v -k "transfer"
```

预期：5 个转账验收测试全部通过。超时测试使用 `45000`：它大于慢调用阈值 `40000`、但不超过业务限额 `50000`，因此会进入 Handler 并在 `2s` Runtime 超时后返回 `TIMEOUT_UNKNOWN`；转账是非幂等写操作，不会自动重试。

如需查看确认状态和脱敏结果，在同一仓库目录执行：

```bash
cd /path/to/ai-agent
conda run -n ai-agent python -m pytest week02/test_tool_governance.py -v -s -k "audit_and_confirm"
```

输出会显示未审批的高风险转账先返回 `CONFIRM / APPROVAL_REQUIRED`，成功结果中的账号显示为类似 `ACC-A-****3456` 的脱敏格式。审计记录默认只保留参数名而非参数值，避免存储原始账号等敏感信息。

## 快速开始

### 环境准备

```bash
# 克隆项目
git clone https://github.com/enhao807357065/ai-agent.git
cd ai-agent

# 创建环境
conda create -n ai-agent python=3.12 -y
conda activate ai-agent

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
# 编辑 .env 填入你的 API Key 和数据库配置（参考 .env.example 中的注释）
```

### 数据库初始化

```bash
# MySQL 8.0+，创建数据库
mysql -u root -p -e "CREATE DATABASE ai_agent DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_unicode_ci;"
```

### 启动服务

```bash
# 启动（自动建表）
uvicorn app.main:app --host 0.0.0.0 --port 8000

# 验证服务启动成功
curl -s http://localhost:8000/health
# → {"status": "healthy", ...}
```

### 快速验证

**命令行验证：**

```bash
BASE_URL=http://localhost:8000/v1

# 非流式调用（最简单的验证方式）
curl -s -X POST $BASE_URL/runs \
  -H "Content-Type: application/json" \
  -d '{
    "messages": [{"role": "user", "content": "用一句话解释什么是Agent"}],
    "stream": false
  }' | python3 -m json.tool

# 流式调用（两步：创建 → 订阅 SSE）
RUN_ID=$(curl -s -X POST $BASE_URL/runs \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "hello"}]}' | python3 -c "import sys,json;print(json.load(sys.stdin)['run_id'])")

curl -s -N "$BASE_URL/runs/$RUN_ID/stream?last_event_id=1"
```

**网页端验证：**

浏览器打开 http://localhost:8000 即可进入 Web UI，支持：
- 实时流式对话（逐字输出）
- 底部 Settings 栏切换 System Prompt 版本（通用助手 / 编程助手 / Agent 架构师）
- 多轮会话管理（左侧 Session 列表）

> 更多 curl 示例请参考 [docs/curl-examples.md](docs/curl-examples.md)

### 作为统一 LLM Gateway 使用

Gateway 对外提供一套**厂商无关的 Pydantic HTTP/SSE 契约**。以下三个历史路径是同一个 Gateway 契约的路径别名，**不再分别模拟 OpenAI Chat / Responses / Anthropic 的响应格式**：

```text
POST /v1/chat/completions
POST /v1/responses
POST /v1/messages
GET  /v1/models
```

调用方只传逻辑模型名，例如 `chat-default`；不会传入或看到真实的 `provider / upstream model`。Gateway 内部由 Adapter 封装 TAL AI、DeepSeek Anthropic API、DeepSeek Responses API 等协议差异。

#### 非流式调用

```bash
curl -sS http://localhost:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "chat-default",
    "messages": [
      {"role": "user", "content": "用一句话解释什么是 LLM Gateway"}
    ],
    "stream": false,
    "max_tokens": 256
  }' | python3 -m json.tool
```

成功时返回统一结构：

```json
{
  "id": "gwresp_...",
  "object": "gateway.response",
  "created": 0,
  "model": "chat-default",
  "content": "...",
  "tool_calls": [],
  "finish_reason": "stop",
  "usage": {"input_tokens": 0, "output_tokens": 0}
}
```

#### 流式调用

```bash
curl -sS -N http://localhost:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "chat-default",
    "messages": [{"role": "user", "content": "你好"}],
    "stream": true,
    "max_tokens": 256
  }'
```

SSE `data:` 内是 Gateway 自有事件：

```text
gateway.text.delta
gateway.tool_call.completed
gateway.completed
gateway.error
```

> 客户端必须以 `gateway.completed` 作为成功完成信号；收到 `gateway.error` 时，当前响应失败，不能将此前的增量内容当作可持久化或可执行的最终结果。

---

#### 检索端点（Embedding / Rerank）

检索侧同样是逻辑模型名入口，物理模型、凭据、超时、重试、限流、健康检查全部留在 Gateway 内：

```text
POST /v1/embeddings   逻辑名 embedding-default → 物理 text-embedding-v4
POST /v1/rerank       逻辑名 rerank-default    → 物理 qwen3-rerank
```

```bash
curl -sS http://localhost:8000/v1/embeddings -H 'Content-Type: application/json' -d '{
  "model": "embedding-default",
  "input": ["风急天高猿啸哀", "渚清沙白鸟飞回"],
  "dimension": 1024
}'

curl -sS http://localhost:8000/v1/rerank -H 'Content-Type: application/json' -d '{
  "model": "rerank-default",
  "query": "什么是文本排序模型",
  "documents": ["文本排序模型广泛用于搜索引擎", "量子计算是计算科学的前沿", "预训练语言模型带来新进展"],
  "top_n": 2
}'
```

返回沿用各自生态的习惯形状：`/v1/embeddings` 是 OpenAI 的 `object/data[]/model/usage`，`/v1/rerank` 是 Cohere 风格的 `results[index, relevance_score]`——`index` 指回请求里 `documents` 的下标。

三个约束值得记住：

- **`dimension` 是索引契约**。不传时用 target 声明的默认维度；显式传入但与 target 声明不一致时直接返回 400，不会静默返回另一个维度的向量。索引版本必须由响应回显的 `model + dimensions` 构成。
- **上游 4xx 报 502**。凭据无权限、模型名不存在都属于 Gateway 配置问题，对外统一是 `upstream_request_error`，不会被误报成调用方的 `invalid_request`。
- **两个前缀不同源**。embedding 在 `/openai-compatible/v1/` 下，rerank 在 `/v1/` 下，无法由单一 `TALAI_BASE_URL` 推导，因此 rerank 单独配 `TALAI_RERANK_URL`。

单请求上限：embedding 64 段文本，rerank 100 篇文档；超限返回 422 而不是让上游含糊报错。

> 检索目标的 `input_cost_per_million` / `output_cost_per_million` 目前是占位 `0`，只参与候选排序，不构成任何计费依据，真实单价待平台侧确认后回填。

---

### Gateway 路由与故障转移

Gateway 的路由依据是**能力匹配、业务优先级、成本和健康状态**，不是模型名称、参数量或“看起来最强”。

```text
GatewayRequest
  → 从 stream / tools / response_format 提取能力需求
  → Routing Policy 限定当前 logical model 的候选 target 池
  → Target Registry 过滤能力、Token 限制、开关、预算、Circuit Open target
  → priority → estimated_cost → health 字典序排序
  → 调用最优候选；仅对可恢复错误尝试下一个候选
```

`.env` 中两类配置职责不同：

| 配置 | 描述 |
|---|---|
| `GATEWAY_TARGET_REGISTRY` | 真实目标的 provider、模型、能力、优先级、价格、Token 限制与启用状态 |
| `GATEWAY_ROUTING_POLICIES` | 逻辑模型可以使用哪些 target、额外能力约束、候选排序方式与预算上限 |

当前支持的核心 capability：

```text
chat / streaming / tool_calling / json_object / json_schema / reasoning
```

例如请求携带 `tools` 和 `stream=true` 时，只会选择同时声明 `tool_calling`、`streaming` 的 target。`json_schema` 请求只会选择声明 `json_schema` 的 target。

可恢复的 `ConnectionError`、超时、429、5xx 会记录 target 失败；连续失败达到 `GATEWAY_CIRCUIT_FAILURE_THRESHOLD`（默认 3）后，该 target 进入 Circuit Open 状态 `GATEWAY_CIRCUIT_OPEN_SECONDS`（默认 60 秒），不再参与候选选择。成功调用会恢复健康状态。

流式请求仅在**第一个文本或工具调用事件之前**允许切换候选；一旦输出已经开始，绝不 fallback，避免重复或混杂内容。

---

### Structured Output

#### `json_object`

`json_object` 仅要求模型返回一个 JSON object，不约束字段名、必填字段、类型或嵌套结构。建议在 prompt 中明确要求 JSON：

```json
{
  "response_format": {"type": "json_object"}
}
```

#### `json_schema`

`json_schema` 同时要求：

1. 候选 target 声明 `json_schema` capability；
2. Gateway 在请求上游前校验调用方提供的 JSON Schema；
3. 上游完成后，Gateway 对完整 `content` 执行 `json.loads` 与 Draft 2020-12 JSON Schema 校验。

示例：

```bash
curl -sS http://localhost:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "model": "chat-default",
    "messages": [
      {"role": "system", "content": "Return only JSON matching the requested schema."},
      {"role": "user", "content": "介绍你自己"}
    ],
    "max_tokens": 256,
    "response_format": {
      "type": "json_schema",
      "json_schema": {
        "name": "assistant_identity",
        "schema": {
          "type": "object",
          "additionalProperties": false,
          "properties": {
            "name": {"type": "string"},
            "is_ai": {"type": "boolean"}
          },
          "required": ["name", "is_ai"]
        }
      }
    }
  }' | python3 -m json.tool
```

| 场景 | 非流式语义 | 流式语义 |
|---|---|---|
| 调用方 Schema 非法 | `422 structured_output_schema_invalid`，不会请求上游 | 同左，SSE 启动前返回 HTTP 422 |
| 上游输出不是 JSON / 不符合 Schema | `502 structured_output_invalid` | 先前的 delta **可能已经发送**；末尾发送 `gateway.error`，不会发送 `gateway.completed` |

因此，对于需要严格机器执行、落库或触发外部副作用的 `json_schema` 请求，推荐：

```text
stream=false
```

如果采用 `stream=true`，客户端应先缓存 `gateway.text.delta`，只在收到 `gateway.completed` 后再解析、落库或执行；收到 `gateway.error` 时必须丢弃缓存。

---

### Gateway 错误契约

非流式错误统一为：

```json
{
  "object": "gateway.error",
  "error": {
    "code": "...",
    "message": "...",
    "retryable": false
  }
}
```

常见错误码：

| HTTP | code | 含义 |
|---:|---|---|
| 400 | `invalid_model` | 逻辑模型不存在或路由策略无效 |
| 422 | `invalid_request` | Gateway 请求字段或 JSON body 校验失败 |
| 422 | `capability_unavailable` | 没有 target 满足本次能力要求 |
| 422 | `structured_output_schema_invalid` | 调用方提供的 JSON Schema 非法 |
| 500 | `gateway_configuration_error` | 网关自身的 provider/凭证/连接配置错误 |
| 502 | `structured_output_invalid` | 上游完整输出未满足要求的 JSON Schema |
| 503 | `upstream_unavailable` | 所有能力兼容 target 当前不可用 |

公开错误不会泄露 API key、上游 endpoint、provider 原始异常或真实模型名；这些信息仅进入服务端结构化日志。

---

## 项目结构

```
ai-agent/
├── app/                        # Agent 服务端（FastAPI）
│   ├── main.py                 # 应用入口 & 生命周期管理
│   ├── api/
│   │   └── gateway.py          # 统一 LLM Gateway HTTP/SSE 路由
│   ├── adapters/
│   │   ├── __init__.py         # Adapter 工厂（根据 LLM_PROVIDER 创建模型）
│   │   ├── talai_adapter.py    # TAL AI 网关适配器（OpenAI Chat 兼容格式）
│   │   ├── deepseek_adapter.py # DeepSeek Anthropic API 适配器
│   │   └── deepseek_responses_adapter.py  # DeepSeek Responses API 适配器
│   ├── core/
│   │   ├── config.py           # 配置管理（环境变量 + .env）
│   │   ├── system_prompts.py   # System Prompt 版本管理（Jinja2 模板）
│   │   ├── database.py         # SQLAlchemy async engine & session
│   │   └── logging_config.py   # structlog 结构化日志配置
│   ├── models/
│   │   ├── db_models.py        # ORM 模型（runs/messages/checkpoints）
│   │   ├── events.py           # SSE 事件协议定义
│   │   ├── schemas.py          # Agent 请求/响应 DTO
│   │   ├── gateway.py          # Gateway HTTP/SSE 契约
│   │   ├── capabilities.py     # Target 能力、路由策略与健康领域模型
│   │   └── streaming.py        # 流式模型抽象接口
│   └── services/
│       ├── gateway_model_router.py  # 能力兼容候选调用与受限 fallback
│       ├── gateway_candidate_selector.py # 能力/成本/健康候选选择
│       ├── target_health_registry.py # 进程内 Circuit Breaker
│       ├── gateway_structured_output_validator.py # JSON Schema 本地校验
│       ├── agent_loop.py       # Agent Loop 核心引擎（重试、日志、checkpoint）
│       ├── db_service.py       # 数据库持久化 CRUD
│       ├── rate_limiter.py     # 滑动窗口限流器（RPM/TPM）
│       └── run_store.py        # 内存运行时状态管理（SSE 事件流）
├── week01/                     # 第一周：Agent 基础能力
│   ├── chat_responses.py       # OpenAI Chat/Responses API 基础调用
│   ├── 1-1/                    # Agent Loop 基础
│   ├── 1-2/                    # 模型适配器 + Mini Agent
│   ├── 1-3/                    # 流式服务（SSE）
│   ├── 1-4/                    # Prompt 模板引擎
│   └── 1-5/                    # 结构化输出与字段校验
├── week02/                     # 第二周：Tool Runtime
│   ├── 2-1/                    # 类型化 Tool 定义、注册、消息契约与订单查询示例
│   │   ├── execution_context.py
│   │   ├── tool_definition.py
│   │   ├── tool_runtime.py
│   │   ├── tool_messages.py
│   │   ├── order_schemas.py
│   │   └── search_order_tool.py
│   └── 2-2/                    # v3：版本化 Registry、Run Snapshot 与受控调用链
│       └── mini_agent_loop.py  # 单文件、离线可运行的教学 Demo
├── docs/
│   └── curl-examples.md        # 完整 API curl 请求示例
├── .env.example                # 环境变量模板
├── requirements.txt            # Python 依赖
└── .gitignore
```

---

## 架构设计

### 核心流程

```
Client → POST /v1/runs → 创建 RunState（内存） + 持久化（MySQL）
                        → 启动 asyncio.Task 执行 Agent Loop
                        → 返回 run_id

Client → GET /v1/runs/{id}/stream → SSE 订阅事件流
                                   → text.delta / tool.calling / tool.result / run.completed

Agent Loop（每轮 Turn）:
    1. 在进程内调用 GatewayModelRouter（逻辑模型 → 能力/优先级/成本/健康路由）
    2. Router 处理 Circuit Breaker 与首个有效输出前的候选 fallback
    3. 若有 tool_calls → 执行工具 → 结果追加到 messages
    4. 保存 checkpoint 到 MySQL
    5. 若 finish_reason=stop → 结束

> `/v1/runs` 不通过 `localhost` HTTP 调用 Gateway endpoint。`routes.py` 与
> `gateway.py` 是两个外部入口，二者在进程内复用 `GatewayModelRouter`：前者把
> Gateway 标准事件转换为可持久化、可重连的 `RunEvent`，后者编码为 Gateway HTTP/SSE 契约。
>
> Run 中保存的 `model` 是逻辑模型名（如 `chat-default`），而不是 provider 或真实上游模型名。
> 每个 Agent Turn 都会按最新的 target 健康状态重新选择候选；这使熔断能够跨 Turn 生效。
```

### Run 的模型调用参数

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---:|---|
| `model` | `string` | `chat-default` | Gateway 逻辑模型名 |
| `max_tokens` | `int` | `4096` | 单次 Agent Turn 的最大输出 token |
| `response_format` | `object` | `null` | 可选 Gateway `json_object` / `json_schema` 结构化输出 |

`response_format.type=json_schema` 时，Gateway 会先校验 Schema，随后在模型输出完成时执行本地 JSON Schema 校验。流式 Run 的文本 delta 可能先发送；只有最终 `run.completed` 才表示该 Turn 的结构化输出通过验证，失败会以 `run.failed` 结束，不应执行或持久化该次结构化结果。由于 schema 约束的是最终文本，`json_schema` 不能和 Agent `tools` 同时使用。

---

### 分层设计

| 层 | 目录 | 职责 |
|----|------|------|
| Router | `app/api/` | HTTP 路由、参数校验、SSE 推流 |
| DTO | `app/models/schemas.py` | 请求/响应数据结构（Pydantic） |
| Service | `app/services/` | 业务逻辑（Agent Loop、运行时状态） |
| Repository | `app/services/db_service.py` | 数据库 CRUD |
| Model | `app/models/db_models.py` | ORM 表定义 |
| Adapter | `app/adapters/` | 外部 LLM 服务封装 |
| Core | `app/core/` | 配置、日志、数据库连接等基础设施 |

### 持久化策略

- **内存 RunStore**：管活跃 Run 的实时状态（SSE 事件流、Task 句柄、流式 delta）
- **MySQL**：管历史记录（Run/Messages/Checkpoints），服务重启后可恢复
- **读取策略**：内存优先，fallback DB
- **设计原则**：不使用数据库外键约束，关联关系仅在 ORM 层声明
- **模型限流**：按 Gateway **逻辑模型名**独立维护 RPM/TPM 滑动窗口；Gateway HTTP 与每个 Agent Turn 共用同一限流器。

---

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/v1/runs` | 创建 Run（支持续对话） |
| GET | `/v1/runs/{id}/stream` | SSE 事件流订阅 |
| GET | `/v1/runs/{id}` | 获取 Run 详情 |
| GET | `/v1/runs/{id}/messages` | 获取完整对话历史 |
| GET | `/v1/runs/{id}/checkpoints` | 获取检查点列表 |
| POST | `/v1/runs/{id}/cancel` | 取消 Run |
| POST | `/v1/runs/{id}/resume` | 从 DB 恢复并继续执行 |
| GET | `/v1/runs` | 列出最近的 Run |
| GET | `/v1/system-prompts` | 获取 System Prompt 版本列表 |
| GET | `/v1/system-prompts/{id}` | 获取指定 Prompt 详情 |
| POST | `/v1/system-prompts/{id}/render` | Jinja2 渲染指定 Prompt |
| GET | `/v1/rate-limits` | 查询限流状态 |
| GET | `/v1/models` | Gateway 逻辑模型列表 |
| POST | `/v1/chat/completions` | 统一 Gateway 调用路径别名 |
| POST | `/v1/responses` | 统一 Gateway 调用路径别名 |
| POST | `/v1/messages` | 统一 Gateway 调用路径别名 |
| GET | `/health` | 健康检查 |

---

## 配置说明

通过 `.env` 文件配置，支持 3 种 LLM Provider 切换：

```bash
# Provider 选择（三选一）
LLM_PROVIDER=talai              # TAL AI 网关（OpenAI Chat 兼容）
LLM_PROVIDER=deepseek           # DeepSeek Anthropic API
LLM_PROVIDER=deepseek_responses # DeepSeek Responses API
```

详细配置项参考 [.env.example](.env.example)。

---

## 各模块说明

### app/ — Agent 服务端

完整的 Agent-as-a-Service 实现：
- **Agent Loop**：支持多轮工具调用、指数退避重试、结构化日志、checkpoint 持久化
- **SSE 流式输出**：实时推送 text delta、工具调用、执行结果
- **断点恢复**：服务重启后从 MySQL checkpoint 恢复 Run 继续执行
- **多轮对话**：同一 run_id 可追加消息，保持上下文
- **限流保护**：滑动窗口 RPM/TPM 限流，超限返回 429
- **System Prompt 管理**：Jinja2 模板引擎，支持变量注入和版本切换

### week01/ — Agent 基础能力

| 模块 | 内容 |
|------|------|
| 1-1 | Agent Loop 基础：用户输入 → LLM 决策 → 工具调用 → 循环 |
| 1-2 | 适配器模式封装多 LLM 后端（DeepSeek / OpenAI） |
| 1-3 | FastAPI SSE 流式推理 + EventSource 断开重连 |
| 1-4 | Jinja2 Prompt 模板：StrictUndefined + SHA256 指纹 |
| 1-5 | Pydantic model_validator 字段约束 + responses.parse |

### week02/2-1 — 类型化 Tool Runtime

这一节实现了一个独立的 Tool Runtime 学习骨架：把 LLM 的 Tool Calling 从“模型输出一段 JSON 后直接执行”拆为**工具声明、运行时上下文、注册表、消息契约和业务工具**五部分。

```text
LLM Tool Call（不可信 arguments_json）
        │
        ▼
ToolRuntime.execute（待逐步实现）
  ├── 从 registry 解析 ToolDefinition
  ├── input_model.model_validate() 校验参数
  ├── 检查 ExecutionContext 中的权限 / 租户 / 审批
  ├── 执行 handler（timeout / retry / trace）
  ├── output_model.model_validate() 验收结果
  └── ToolResultMessage 序列化为模型可消费的 tool message
```

#### 目录与职责

| 文件 | 职责 |
|------|------|
| `execution_context.py` | 服务端注入的可信身份上下文；`ToolInput` / `ToolOutput` 基类；统一 `ToolError` 和 `ToolResult` |
| `tool_definition.py` | 不可变的 `ToolDefinition`：名称、说明、Pydantic 输入输出模型、handler、权限、风险、超时和重试等元数据 |
| `tool_runtime.py` | Tool 注册表；`register()` 返回可幂等卸载的 `dispose()`；按调用者权限筛选可暴露给模型的工具 |
| `tool_messages.py` | 严格校验模型 Tool Call，并将成功结果或安全错误转换为 `role="tool"` 消息 |
| `order_schemas.py` | 订单查询的输入、输出 Pydantic 契约及跨字段校验 |
| `search_order_tool.py` | `search_orders` 只读工具和 `DemoOrderService`；演示内部订单 DTO 到 Tool Output 的显式映射 |

#### Pydantic 在 Tool 契约中的角色

`BaseModel` 是内部契约的唯一事实来源；JSON Schema 只是把输入契约投影给不同模型厂商。

| 方法 | 用途 |
|------|------|
| `input_model.model_json_schema()` | 生成 Function Calling 的 `parameters` JSON Schema，告诉模型允许传哪些参数 |
| `input_model.model_validate(raw_arguments)` | 在服务端校验并解析 LLM 的不可信参数；拒绝未知字段、错误类型和不满足约束的值 |
| `output_model.model_validate(raw_output)` | 验收 handler 返回的结果，阻止内部 DTO、额外字段或不符合对外契约的数据直接进入模型上下文 |
| `output.model_dump_json()` | 把已验证的输出序列化为 Tool Message / HTTP 响应可用的 JSON 文本 |

例如，`DemoOrderService` 的内部记录使用 `created_at`（带时区的 datetime 字符串）和 `amount_cents`；`search_orders` 必须显式将它映射为 `OrderSummary`。`ToolOutput(extra="forbid")` 会拒绝未声明字段，防止内部字段被静默丢弃或意外泄露。

#### 权限边界

`ExecutionContext` 必须由服务端可信身份系统创建，而不是来自 LLM 的 Tool arguments。当前示例中，单个 `ToolDefinition.permission` 表示工具要求的一条 capability，`ExecutionContext.permission` 是当前身份持有的 capability 集合：

```python
allowed = tool.permission in ctx.permission
```

`model_tools()` 仅负责隐藏当前身份无权调用的工具，以减少 token 和误调用；真正的 `execute()` 实现后仍必须复用同样的权限检查，不能因为模型看不到工具就跳过执行层鉴权。

当前代码是单权限教学版本。演进到多权限工具时，可将字段改为 `required_permissions: frozenset[Permission]`，并用 `required_permissions.issubset(ctx.permissions)` 表达默认的 **ALL / AND** 语义。无论单权限还是多权限，`order:refund` 这类 scope 都只说明“具备退款动作能力”；实际执行仍要检查订单所属 tenant、订单状态、退款额度和高风险操作审批。

#### 运行示例

先安装项目依赖并配置 `.env`。当前 `search_order_tool.py` 会先运行本地订单 Tool 的 Pydantic 输入输出映射，然后创建 OpenAI 客户端调用 LLM，因此完整执行需要 `TALAI_BASE_URL` 与 `TALAI_API_KEY`：

```bash
cd week02/2-1
python3.12 search_order_tool.py
```

本地 Tool 部分会查询 `user_id="262789"` 的 pending 订单，并输出经过 `SearchOrdersOutput` 验收的 JSON；金额字段使用最小货币单位 `amount_cents`。

---

### week02/2-2 — v3：版本化 Tool Runtime、Snapshot 与风险治理

`week02/2-2/mini_agent_loop.py` 是不依赖 API Key 或真实 LLM 的单文件教学 Demo。它用 `FakePlanner` 模拟 LLM 生成的、因此必须被视为**不可信输入**的 `ToolCall`，重点练习完整的服务端 Tool Runtime 调用链。

```text
Agent Run 创建
  → ToolRegistry.snapshot(routes, route_revision)
      → 校验路由的 (tool_name, version) 是否已注册且当前可用
      → 冻结为只读 ToolSnapshot：tool_name → 服务端选定的 ToolDefinition
  → FakePlanner / LLM 生成 ToolCall（不带 version）
  → ToolRuntime.invoke(snapshot, call, ctx)
      1. 从 Snapshot 查找工具
      2. 实时检查 family 与 version kill switch
      3. Pydantic 校验输入
      4. 校验可信 ExecutionContext 的权限
      5. high risk 检查精确 tool_call_id 的审批
      6. timeout 内运行 handler；仅幂等工具允许 timeout retry
      7. Pydantic 校验 handler 输出
      8. 记录最小化脱敏审计事件
  → 返回 ToolResultMessage，作为 role="tool" 消息写回 Agent history
```

#### Registry、Snapshot 与开关语义

| 概念 | 数据形状 | 作用 |
|---|---|---|
| Registry | `(name, version) → ToolDefinition` | 全局、可变的多版本工具仓库 |
| Route | `name → version` | 服务端为一次新 Run 选择版本；LLM 不可指定版本 |
| ToolSnapshot | `name → ToolDefinition`（只读） | 固定本次 Run 看见且应调用的版本，避免路由更新造成调用版本漂移 |
| Family kill switch | `name → enabled` | 事故时关闭该工具的所有版本 |
| Version kill switch | `(name, version) → enabled` | 只停止故障版本，例如停止 v1 同时保留 v2 |

Runtime 在执行前会再次检查开关。因此 Snapshot 冻结的是“**执行哪个版本**”，不是“**永远可以执行**”：已经创建的旧 Snapshot 也会在 `get_weather@v1` 被停用后返回 `TOOL_DISABLED`。

`register()` 中的 `dict.setdefault()` 不会覆盖既有开关：已有 family 被关闭时，注册 v3 不会重新启用 family；新 v3 仅会获得自己的默认 version eligibility。由于实际可执行条件是 `family_enabled and version_enabled`，family 仍关闭时 v3 也无法被调用。生产发布流程通常还会让新版本默认 `version_enabled=False`，再由灰度/发布控制面显式放量。

#### 两个模拟工具与风险策略

| Tool | 版本 | 权限 | risk | 幂等性 | 运行策略 |
|---|---|---|---|---|---|
| `get_weather` | v1 / v2 | `weather:read` | `low` | 是 | 参数与权限通过后直接执行；timeout 可重试一次 |
| `create_order` | v1 | `order:write` | `high` | 是（由业务幂等键保障） | 参数、权限通过后先返回 `APPROVAL_REQUIRED`；确认后以**相同 ToolCall**恢复 |

`risk` 是影响等级，不是权限替代品。`order:write` 表示调用者具备创建订单的能力；`risk="high"` 则要求用户对**这一笔**调用明确确认。Demo 的 `approved_call_ids` 绑定精确 `tool_call_id`；生产环境还应绑定用户、租户、工具版本、规范化参数哈希、过期时间与一次性重放状态。

#### 运行与验证

```bash
cd ~/work/py/ai-agent/week02/2-2
python3.12 mini_agent_loop.py
```

脚本完全离线，使用内存订单服务，运行时会打印 Provider Tool Schema、v1/v2 Snapshot、每个 `ToolCall` 与 `ToolResultMessage`、脱敏审计事件，并通过 `assert` 验证：

- Snapshot 的版本冻结；
- 旧版本实时停用不影响新版本；
- Pydantic 拒绝额外参数；
- Runtime 执行层拒绝无权限调用；
- high-risk 订单必须先审批，审批后复用原始 ToolCall 执行；
- 审计日志不保存原始参数值。

---

## 技术栈

| 组件 | 选型 |
|------|------|
| LLM | DeepSeek V4 (via OpenAI 兼容网关 / Anthropic API / Responses API) |
| SDK | OpenAI Python SDK + Anthropic Python SDK |
| Web 框架 | FastAPI + Uvicorn |
| 数据库 | MySQL 8.0 + SQLAlchemy 2.0 (async) |
| DB 驱动 | aiomysql |
| 结构化输出 | Pydantic V2 + jsonschema (Draft 2020-12) |
| 日志 | structlog (JSON) |
| 限流 | 滑动窗口（内存实现，RPM/TPM 双维度） |
| 重试 | tenacity |
| 模板引擎 | Jinja2 |
| 运行时 | Python 3.12 / asyncio |
