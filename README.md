# CodeGuardian

**本地私有化的 AI 代码审查平台**：真正的 MCP 工具服务（官方 Python SDK + Streamable HTTP）产出确定性事实 → LangGraph 安全/质量双 Agent 并行分析 → 四段式报告 → SSE 流式返回。

代码只在本机流转，不调用外部 AI API。项目重点不仅是“让模型解释代码”，还包括**工具事实与模型判断分离、证据校验、有界并发调度和可重连事件流**。

仓库：<https://github.com/liuruiqi630/codeguardian>

> **最近更新**：MCP 工具层已升级为真正的 Model Context Protocol（官方 `mcp` Python SDK 1.12.0 / Streamable HTTP / JSON-RPC 2.0）；新增 `start.cmd` 一键启动脚本。

---

## 项目亮点

- **本地模型**：通过 Ollama 调用 `qwen2.5-coder:7b`，源码不离开本机。
- **工具定位**：Bandit + Ruff 提供规则、行号、级别；AST + Radon 提供函数结构与圈复杂度。
- **真正的 MCP 协议**：`mcp-server` 使用官方 `mcp` Python SDK 的 `FastMCP` 暴露 `lint_code` 工具；`api` 通过 MCP 客户端执行 `initialize → tools/list → tools/call`，而不是自定义 REST 调用。
- **双 Agent 并行审查**：`security` 与 `quality` 两个 LangGraph 节点并行执行，只看各自需要的证据包。
- **可校验的输出**：模型被要求输出 JSON；引用、行号、证据片段由程序二次校验，不合格条目丢弃并计入运行统计。
- **任务化 SSE**：先创建 `job_id` 再订阅事件；事件带 `seq`，SSE 帧带 `id`，断线后用 `Last-Event-ID` 只补发缺失事件。
- **有界并发**：`JobManager` 使用全局 FIFO 队列 + `asyncio.Semaphore`；队列满返回 `429 + Retry-After`。
- **可操作的前端**：支持排队位置、取消排队/运行中任务、断线重连提示和 429 友好提示。
- **完整验证脚本**：端到端冒烟测试 + 20 条工具层评测样本。
- **一键启动**：`start.cmd` 自动检查并启动 Docker Desktop、Ollama，构建服务、等待健康检查并打开页面。

---

## 系统架构

```text
┌──────────────────────── Windows 宿主机 ────────────────────────┐
│                                                                │
│   Ollama :11434                                                │
│   └── qwen2.5-coder:7b                                         │
│            ▲                                                   │
│            │ http://host.docker.internal:11434                 │
│   Docker Desktop (WSL2)                                        │
│   ┌────────────────────────────────────────────────────────┐   │
│   │  web  (nginx :80 → 宿主机 127.0.0.1:8080)              │   │
│   │    ├── React 静态资源                                  │   │
│   │    ├── /api/*     → api:8000                           │   │
│   │    └── /healthz   → api:8000                           │   │
│   │                                                        │   │
│   │  api  (FastAPI :8000)                                  │   │
│   │    ├── JobManager：FIFO 队列 / Semaphore / 事件历史    │   │
│   │    └── LangGraph：事实获取 → 并行双 Agent → 汇总        │   │
│   │              │                                         │   │
│   │  mcp-server (:8001)                                    │   │
│   │    ├── MCP /mcp（官方 Python SDK，Streamable HTTP）    │   │
│   │    │     └── tool: lint_code                             │   │
│   │    ├── REST /tools/lint（兼容/调试）                    │   │
│   │    └── Bandit + Ruff + AST + Radon                     │   │
│   └────────────────────────────────────────────────────────┘   │
│                                                                │
│   浏览器 ──▶ http://127.0.0.1:8080                             │
└────────────────────────────────────────────────────────────────┘
```

- `api` 通过官方 MCP 客户端（Streamable HTTP + JSON-RPC 2.0）调用 `mcp-server:8001/mcp` 的 `lint_code` 工具。
- `api` 通过 `host.docker.internal:11434` 调用宿主机 Ollama。
- `web` 将 React 与 API 放在同一个源下，生产模式无需 CORS。

---

## 技术栈

| 层 | 技术 |
|---|---|
| 前端 | React 18、TypeScript、Vite、Tailwind CSS、react-markdown、Shiki |
| API | FastAPI、Uvicorn、Pydantic、httpx |
| 任务编排 | LangGraph、LangChain Ollama |
| MCP | 官方 `mcp` Python SDK 1.12.0、JSON-RPC 2.0、Streamable HTTP |
| 静态分析 | Bandit、Ruff、标准库 `ast`、Radon |
| 模型 | Ollama / `qwen2.5-coder:7b`（可配置） |
| 部署 | Docker Compose、nginx、多阶段前端镜像 |

---

## 目录结构

```text
CodeGuardian/
├── main.py                    # FastAPI 路由、任务接入、SSE 输出、健康检查
├── jobs.py                    # JobManager：有界队列、信号量、任务事件、取消、TTL
├── agents.py                  # LangGraph：证据包、双 Agent、输出校验、报告汇总
├── mcp_server.py              # 真 MCP 服务（FastMCP / lint_code）+ 兼容 REST
├── smoke_test.py              # 端到端冒烟测试（含并发队列与事件序号断言）
├── start.ps1                  # 一键启动脚本：Docker / Ollama / 配置 / 健康检查 / 浏览器
├── start.cmd                  # start.ps1 的双击入口（绕过 PowerShell 执行策略）
├── evaluation/
│   ├── samples.json           # 20 条工具层评测样本
│   └── run_eval.py            # 工具层召回率评测
├── frontend/
│   ├── Dockerfile             # node:20-alpine 构建 → nginx:alpine 托管
│   ├── nginx.conf             # 静态资源 + SSE 反向代理（proxy_buffering off）
│   ├── package.json
│   ├── vite.config.ts
│   └── src/
│       ├── App.tsx            # 页面组合
│       ├── api/jobs.ts        # 任务 API + EventSource 订阅
│       ├── hooks/useReview.ts # 前端审查状态机：排队 / 运行 / 取消 / 重连
│       ├── types/events.ts    # 事件与任务快照类型
│       ├── components/        # 输入、时间线、报告、历史、状态徽标等组件
│       └── lib/               # localStorage 历史与代码高亮
├── docs/
│   └── CodeGuardian_面试问题与参考答案.docx  # 36 个面试问题与参考答案
├── Dockerfile                 # api / mcp-server 共用后端镜像
├── docker-compose.yml         # web / api / mcp-server 三服务编排
├── requirements.txt
├── .env.example
└── README.md
```

---

## 快速开始

### 前置条件（只需准备一次）

- Windows 10/11 + Docker Desktop（WSL2）
- 本机已安装 Ollama
- 已拉取模型：

```powershell
ollama pull qwen2.5-coder:7b
ollama list
```

> `api` 通过 `http://host.docker.internal:11434` 访问宿主机 Ollama。若 Docker Desktop 无法直连监听在 `127.0.0.1` 的 Ollama，可将宿主机 `OLLAMA_HOST` 设为 `0.0.0.0:11434` 并重启 Ollama；开放监听时请配合防火墙，只允许本机或 Docker 网段访问。

### 一键启动（推荐）

首次获取代码：

```powershell
git clone https://github.com/liuruiqi630/codeguardian.git
cd codeguardian
.\start.cmd
```

之后日常启动直接**双击 `start.cmd`**，或在 PowerShell 中执行：

```powershell
.\start.ps1
```

脚本会自动完成：

1. 检查 Docker 引擎；未运行则尝试启动 Docker Desktop，并等待引擎就绪；
2. 检查 Ollama；未运行则尝试启动，并等待 `11434` 就绪；
3. 检查模型（缺少时询问是否 `ollama pull`）；
4. 缺失 `.env` 时自动从 `.env.example` 复制；
5. 执行 `docker compose up -d --build`；
6. 等待 `/healthz` 的 `api`、`ollama`、`model_present` 全部正常；
7. 打开 `http://127.0.0.1:8080`。

可选参数：

```powershell
.\start.ps1 -PullModel   # 模型缺失时自动下载，不弹出询问
.\start.ps1 -NoBrowser   # 不自动打开浏览器
```

> `start.cmd` 以 `-ExecutionPolicy Bypass` 调用 `powershell.exe`，无需手动修改系统 PowerShell 执行策略。
> 停止服务：`docker compose down`。

### 手动启动（脚本不可用时）

```powershell
# 可选：默认配置可直接启动；需要自定义模型/队列/超时等再复制
Copy-Item .env.example .env

# 构建并启动三个服务
docker compose up -d --build

# 查看状态
docker compose ps
```

打开：

```text
http://127.0.0.1:8080
```

健康检查：

```powershell
curl.exe -s http://127.0.0.1:8080/healthz
```

返回示例：

```json
{
  "api": "ok",
  "model": "qwen2.5-coder:7b",
  "ollama": "ok",
  "model_present": true,
  "queue": {
    "active": 0,
    "queue_depth": 0,
    "max_active": 1,
    "max_queue_size": 10,
    "total_jobs": 0
  }
}
```

---

## 配置项

`.env` 会被 `.gitignore` 忽略；配置模板见 [`.env.example`](.env.example)。

| 变量 | 默认 | 说明 |
|---|---:|---|
| `OLLAMA_MODEL` | `qwen2.5-coder:7b` | 模型名，必须与宿主机 `ollama list` 一致 |
| `OLLAMA_NUM_CTX` | `4096` | 模型上下文窗口 |
| `LLM_TIMEOUT` | `900` | 单次模型调用超时（秒） |
| `SCANNER` | `engines` | `engines`：Bandit + Ruff；`regex`：内置正则兜底 |
| `SCAN_TIMEOUT` | `20` | 单个扫描工具超时（秒） |
| `MCP_TIMEOUT` | `30` | `api` 的 MCP 客户端请求超时（秒） |
| `PIP_INDEX_URL` | 官方源 | 容器构建时 pip 索引源 |
| `NPM_REGISTRY` | `https://registry.npmmirror.com` | 前端构建 npm 源 |
| `MAX_ACTIVE_REVIEWS` | `1` | 同时执行的审查数（执行槽数量） |
| `MAX_QUEUE_SIZE` | `10` | 等待队列上限；不含正在运行的任务 |
| `RETRY_AFTER_SECONDS` | `5` | 队列满时返回的 `Retry-After` 秒数 |
| `JOB_TTL_SECONDS` | `600` | 任务结束后的状态/事件保留时间 |
| `EVENT_HISTORY_SIZE` | `200` | 每个任务保留的事件环形缓冲条数 |

`JOB_TTL_SECONDS` 是**任务结束后的记录保留时间**，不是模型执行超时；`LLM_TIMEOUT` 才控制模型调用超时。

---

## API

### 1. 创建任务（新前端使用）

```http
POST /api/review/jobs
Content-Type: application/json
```

请求体：

```json
{
  "code": "def login(user):\n    eval(user)",
  "base_code": null,
  "diff": null,
  "mode": "default"
}
```

字段：

- `code`：待审查代码，1～20000 字符；
- `base_code` / `diff`：可选，用于生成 diff，提高质量审查准确度；
- `mode`：`default` 或 `full`。

响应：

- `202 Accepted`：立即返回任务快照，不等待模型完成；
- `429 Too Many Requests`：等待队列已满，响应头带 `Retry-After`，响应体说明队列深度；
- `422 Unprocessable Entity`：输入校验失败。

```json
{
  "job_id": "4f2c...",
  "status": "queued",
  "queue_position": 1,
  "last_seq": 1
}
```

### 2. 查询任务状态

```http
GET /api/review/jobs/{job_id}
```

状态取值：

```text
queued → running → done / error / cancelled
```

返回字段包括：`job_id`、`status`、`queue_position`、`created_at`、`started_at`、`finished_at`、`elapsed_ms`、`error`、`last_seq`。

### 3. 订阅任务 SSE 事件

```http
GET /api/review/jobs/{job_id}/events
```

- 首次订阅没有 `Last-Event-ID`，从事件历史开始重放，然后持续接收实时事件；
- SSE 帧带 `id: <seq>`；浏览器 `EventSource` 会自动记住，并在断线重连时发送 `Last-Event-ID`；
- 也支持手动指定游标：

```http
GET /api/review/jobs/{job_id}/events?last_event_id=3
```

- 只重放 `seq > last_event_id` 的事件；
- 新接口断开连接不会取消任务，任务继续运行，之后可重连；
- 订阅同一任务支持多个客户端；
- 如果游标早于环形缓冲最早事件，后端返回 `event_history_expired` 错误事件。

### 4. 取消任务

```http
DELETE /api/review/jobs/{job_id}
```

- 排队中的任务：直接从等待队列移除，立即变为 `cancelled`；
- 运行中的任务：取消后台 `asyncio.Task`，属于尽力取消；
- 完成后队列中后面的任务会自动前移，并通过 `queued` 事件收到新的 `queue_position`。

### 5. 兼容旧接口

| 接口 | 说明 |
|---|---|
| `POST /api/review/stream` | 旧版 SSE 接口：一次 POST 返回流式事件；内部同样经过队列；**客户端断开即取消任务** |
| `POST /api/review` | 旧版非流式接口：等待任务完成，返回 `{model, report, job_id}` |

新前端只使用 `/api/review/jobs` 相关接口；旧接口保留用于兼容和脚本调用。

### 6. 健康检查

```http
GET /healthz
```

返回 `api`、`ollama`、`model_present` 以及 `queue` 统计。

---

## MCP 服务（真正的 Model Context Protocol）

`mcp_server.py` 现在使用官方 Python SDK `mcp==1.12.0` 的 `FastMCP`，对外提供真正的 MCP 协议服务，而不仅是同名 HTTP 接口。

### 协议与端点

| 项 | 值 |
|---|---|
| 协议 | Model Context Protocol（JSON-RPC 2.0） |
| 传输 | Streamable HTTP |
| 容器内端点 | `http://mcp-server:8001/mcp` |
| 宿主机调试端点 | `http://127.0.0.1:8001/mcp` |
| 当前 SDK 协商的协议版本 | `2025-06-18` |
| MCP 工具名 | `lint_code` |
| 输入参数 | `{"code": "Python 源码字符串"}` |
| 输出 | `lint_issues`、`summary`、`tools_status`、`structure` |

MCP 工具返回的结果放在 `CallToolResult.structuredContent` 中，同时附带 TextContent 形式的 JSON。

### MCP 客户端流程

[agents.py](agents.py) 的 `fetch_mcp_facts` 节点通过官方 MCP 客户端调用工具：

```python
async with streamablehttp_client(MCP_SERVER_URL) as (read_stream, write_stream, _):
    async with ClientSession(read_stream, write_stream) as session:
        await session.initialize()          # MCP 握手
        tools = await session.list_tools()  # tools/list：确认 lint_code 存在
        result = await session.call_tool("lint_code", {"code": code})
        data = result.structuredContent     # 结构化结果
```

实际调用顺序：

```text
api 容器
  → streamablehttp_client("http://mcp-server:8001/mcp")
  → initialize（JSON-RPC 2.0 能力协商）
  → tools/list（发现 lint_code 工具的 inputSchema）
  → tools/call（name=lint_code, arguments={code}）
  → mcp-server：Bandit + Ruff + AST + Radon
  → structuredContent
```

`MCP_SERVER_URL` 由 `docker-compose.yml` 注入，默认值是 `http://mcp-server:8001/mcp`；`MCP_TIMEOUT` 默认 30 秒。`api` 与 `mcp-server` 仍可通过普通网络调用，但 LangGraph 节点不再走旧的 `POST /tools/lint`。

### 兼容 REST 入口

`mcp_server.py` 中仍保留：

- `POST /tools/lint`：与 MCP `lint_code` 共用 `_lint_code_impl()`，用于旧脚本、冒烟测试和 `evaluation/run_eval.py`；
- `GET /health`：Docker Compose 健康检查。

这两个是兼容/调试入口，不是 MCP 协议的替代品。

### 用 MCP 客户端验证

```python
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    async with streamablehttp_client("http://127.0.0.1:8001/mcp") as (read, write, _):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            tools = await session.list_tools()
            result = await session.call_tool("lint_code", {"code": "def f(x):\n    return x\n"})
            print(init.serverInfo.name, [t.name for t in tools.tools], result.structuredContent)

asyncio.run(main())
```

`mcp_server` 的 `FastMCP` 以 `json_response=True` 返回 JSON-RPC 响应；MCP 会话管理器在 FastAPI 的 `lifespan` 中启动，挂载的子应用路径是 `/mcp`。

---

## 任务事件协议

新任务接口的 SSE 帧格式：

```text
id: 4
data: {"type":"node","node":"security","job_id":"...","seq":4,"elapsed_ms":12345,...}

```

典型事件序列（`security` 与 `quality` 并行，顺序可能互换）：

```text
queued → started → node(fetch_mcp) → node(security) → node(quality) → report → done
```

| type | 含义 | 关键字段 |
|---|---|---|
| `queued` | 进入队列或排队位置更新 | `job_id`、`queue_position`、`message` |
| `started` | 任务真正开始执行 | `model`、`job_id`、`queue_wait_ms` |
| `node` | LangGraph 某个节点完成 | `node`、`kind`、`message`、`content`、`elapsed_ms` |
| `report` | 最终报告 | `content`（Markdown） |
| `error` | 错误 | `message`、可选的 `code`（如 `event_history_expired`） |
| `cancelled` | 任务已取消 | `message` |
| `done` | 任务结束 | `status`、`elapsed_ms` |

每个事件带 `seq` 和 `job_id`；每条 `node`/`report` 事件带 `elapsed_ms`。无事件时约每 15 秒发送 `: ping` 注释帧，避免反向代理或浏览器判定连接空闲。

---

## 并发控制与可靠性（P1 / P2 / P3）

### P1：有界任务调度

`jobs.py` 中的 `JobManager` 是项目自定义类，负责：

```text
JobManager
├── _waiting: deque            全局 FIFO 等待队列
├── _cond: asyncio.Condition   调度器等待/唤醒
├── _slots: asyncio.Semaphore  执行槽（并发上限）
├── _jobs: dict[str, Job]      任务表
├── _dispatch_loop()           调度循环
├── _run_job()                 执行任务
└── _cleanup_loop()            TTL 清理
```

- **FIFO 队列**决定排队顺序；
- **执行槽**决定同时执行几个任务；
- 默认 `MAX_ACTIVE_REVIEWS=1`、`MAX_QUEUE_SIZE=10`：最多 1 个运行中 + 10 个等待中，第 12 个返回 `429 + Retry-After`；
- 所有审查入口（新任务接口、旧流式接口、旧非流式接口）共用同一个队列；
- `JobManager` 不依赖 FastAPI 或 LangGraph，真正的审查逻辑由 `main.py` 以 `runner` 回调传入。

### P2：事件序号与断线重连

- `Job.publish()` 为每个事件分配递增 `seq`，写入环形 `history`，广播给 `subscribers`；
- SSE 输出 `id: <seq>`；`EventSource` 重连自动携带 `Last-Event-ID`；
- 后端支持 `Last-Event-ID` 请求头或 `?last_event_id=N`；
- 事件历史默认保存 200 条；若游标早于缓冲最早事件，返回 `event_history_expired`；
- 新接口断开连接不取消任务；旧 `/api/review/stream` 保留断开即取消语义。

### P3：前端任务化

- `useReview.ts` 改为 `POST /api/review/jobs` + `EventSource`；
- 显示 `queued` 状态和当前排队位置；
- 等待队列前移时通过新的 `queued` 事件实时更新位置；
- 支持“取消排队”“取消审查”；
- 429 时显示 `Retry-After` 重试提示；
- 断线时显示“连接中断，正在重连…”，由 `EventSource` 自动重连，后端按 `Last-Event-ID` 补发缺失事件。

---

## 审查流水线

```text
START
  │
fetch_mcp_facts
  │  通过真正的 MCP 协议调用工具 lint_code（/mcp，Streamable HTTP）
  │  Bandit + Ruff + AST/Radon
  │  生成安全证据包 + 结构指标
  │
  ├── security_agent ──┐
  └── quality_agent  ──┤  并行调用 Ollama
                        │
                     aggregator
                        │
                       END
```

### 四段式报告

| 段落 | 内容 | 可信度 |
|---|---|---|
| 一、确定性事实 | Bandit / Ruff 原始命中 + 结构指标（AST / Radon） | 高（工具产出） |
| 二、模型解释 | 针对命中项的影响与修法 | 中（经证据校验） |
| 三、模型推测 | 模型额外发现，附证据与置信度 | 低（仅供参考） |
| 四、运行统计 | 工具状态、token 预算、校验丢弃数等 | — |

### 模型如何减少对源码的暴露

- **安全 Agent**：只接收安全命中项周围 ±5 行上下文包，不接收完整源码；相邻窗口会合并；命中行用 `>` 标出。
- **质量 Agent**：只接收 diff、函数签名、复杂度指标与质量类工具命中，不接收函数体。
- 上下文按 token 预算自适应收缩，不会静默截断。
- 模型不直接调用工具：MCP 客户端（initialize / tools/list / tools/call）与 Ollama 的调用时序由 Python/LangGraph 控制。

### 输出校验

模型被要求输出 JSON，程序验证：

1. `ref` 必须对应真实命中项（支持 `B608` / `bandit:B608`）；
2. `extra[].line` 必须在合法行号范围内；
3. `extra[].evidence` 必须能在该行找到（相似度 ≥ 0.6）；
4. 未通过条目被丢弃并计入“校验丢弃”；
5. 要求每个安全命中项都给出结论；漏答会触发一次覆盖率追问，仍缺则显示“模型未表态”，不编造理由；
6. 跨类别重复告警会进行确定性去重。

---

## 测试与验证

在项目根目录执行（无需本地 Python 环境）：

```powershell
# 端到端冒烟：静态引擎、输出校验、有界队列、事件序号、SSE、输入校验
docker compose run --rm --no-deps -v "${PWD}:/app" api python smoke_test.py

# 工具层召回率评测（20 条样本）
docker compose run --rm --no-deps -v "${PWD}:/app" api python evaluation/run_eval.py
```

当前验证结果：

- 端到端冒烟测试全部通过，包含 **10 项有界队列/事件断言** 和 **6 项真正 MCP 协议断言**：
  - FIFO 队列位置、队列满 `QueueFullError`、取消排队、取消后队列前移；
  - 执行槽并发上限、任务完成、队列清空；
  - 事件序号连续递增、发布广播给订阅者、队列位置更新推送；
  - 真实 MCP 客户端完成 `initialize`、`tools/list` 发现 `lint_code`、`tools/call` 返回结构化扫描结果并命中 B608。
- MCP 协议实测：
  - `serverInfo.name = CodeGuardian`；
  - 协商 `protocolVersion = 2025-06-18`；
  - `tools/list` 返回 `lint_code`，输入 schema 必填 `code`；
  - `tools/call` 返回 `structuredContent`，键为 `lint_issues`、`summary`、`tools_status`、`structure`。
- 工具层召回率：**20 / 20 = 100%**。
- 真实 API 验证过：
  - 第 12 个并发任务返回 `429 + Retry-After: 5`；
  - SSE 的 `id` 与事件 `seq` 一致；
  - 断开连接后任务仍为 `running`，带 `Last-Event-ID` 重连只补发缺失事件；
  - 经 nginx 8080 入口完整任务流正常；
  - 前端 `npm run build`（`tsc --noEmit && vite build`）通过。

---

## 前端开发

```powershell
cd frontend
npm install
npm run dev
```

打开 `http://127.0.0.1:5173`。Vite 会把 `/api` 与 `/healthz` 代理到 `http://127.0.0.1:8000`，因此需要先在后台启动 API / MCP 服务：

```powershell
docker compose up -d api mcp-server
```

生产构建由 Compose 的 `web` 服务完成：

```powershell
docker compose up -d --build web
```

---

## 已知限制与后续演进

| 项 | 当前状态 |
|---|---|
| 队列 / 任务状态 / 事件历史 | 单个 api 进程内存保存；重启丢失 |
| 多 api 副本共享队列 | 不支持；每个进程各自持有一个 JobManager |
| 事件历史 | 进程内环形缓冲，不是持久化事件存储 |
| 任务历史 | 前端只保留最近 10 条在 localStorage，服务端 TTL 默认 600 秒 |
| 模型并发 | 单机 7B 模型是主要瓶颈；默认只开 1 个执行槽 |
| 鉴权 / 多租户 | 未实现；端口只绑定 `127.0.0.1`，不要直接暴露到公网 |
| MCP 服务权限 | `mcp-server:8001/mcp` 仅用于内部容器调用，无鉴权；不要直接暴露到公网 |
| 质量审查深度 | 无 diff 时只能基于结构指标做“体检”，不能替代完整代码评审 |
| 证据校验 | 只能校验证据“存在”，不能保证模型结论一定正确；需人工复核 |

如果后续需要支持多机/多副本，演进方向是：将任务队列与事件历史外置到 Redis Streams / 数据库，API 无状态化，worker 独立扩容，将 Ollama 或模型服务拆到 GPU 节点并按并发槽扩容。**当前项目刻意停留在单机可控并发的实现，便于阅读、演示和在普通笔记本上运行。**

---

## 安全与隐私

- 源码只在本地 Docker 网络与宿主机 Ollama 之间流转，不调用外部 AI API。
- `.env`、`node_modules/`、`frontend/dist/`、`__pycache__/` 已在 `.gitignore` 中排除。
- 三个服务端口默认只发布到 `127.0.0.1`；如需局域网访问，请自行增加鉴权、TLS 与限流。
- 若为了让容器访问 Ollama 而将 `OLLAMA_HOST` 设为 `0.0.0.0:11434`，请确保 Windows 防火墙只允许本机/Docker 相关网段访问 11434。

---

## 更新记录

- **真正 MCP 协议**：`mcp_server` 改用官方 `mcp` Python SDK（Streamable HTTP / JSON-RPC 2.0），提供 `lint_code` MCP 工具；`agents.py` 通过 MCP 客户端完成 `initialize → tools/list → tools/call`；旧 REST `/tools/lint` 保留为兼容/调试入口。
- **一键启动**：新增 `start.ps1` 与 `start.cmd`，自动检查 Docker / Ollama、准备 `.env`、构建服务、等待健康检查并打开页面。
- **并发治理（P1 / P2 / P3）**：有界 FIFO 队列 + 执行信号量 + `429 + Retry-After`；事件 `seq`、环形历史与 `Last-Event-ID` 重连；前端任务化、排队位置、取消和断线重连提示。
- **任务化 SSE**：任务状态查询、队列位置推送、多订阅者与断开不取消任务（新接口）。
- **证据可信度**：MCP 工具事实与模型解释分层；四段式报告、输出校验与覆盖率约束。

---

## 面试资料

- [CodeGuardian 面试问题与参考答案（Word）](docs/CodeGuardian_面试问题与参考答案.docx)：6 个分类、36 个高频问题及参考答案，附关键数字速记与回答红线。

---

## 常见问题

| 现象 | 排查方向 |
|---|---|
| `healthz` 中 `ollama: unreachable` | Ollama 未启动，或容器无法访问宿主机 11434 |
| `model_present: false` | 模型名不一致，或模型尚未下载完成 |
| 报告出现 MCP 调用失败 | `docker compose ps` 查看 mcp-server 是否 healthy |
| SSE 进度不更新 | 确认 nginx 的 `/api/` 仍配置 `proxy_buffering off` |
| 首次请求很慢 | 模型加载 + CPU 推理，属于正常现象；默认单次审查约 20～45 秒 |
| 任务返回 429 | 等待队列已满，按 `Retry-After` 后重试，或提高 `MAX_ACTIVE_REVIEWS` / `MAX_QUEUE_SIZE`（需结合机器内存与推理能力） |
