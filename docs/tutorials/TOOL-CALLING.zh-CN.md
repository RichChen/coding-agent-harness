# Tool / Function Calling 协议与循环

这份讲义回答一个具体问题：**模型说“我要调用这个工具”之后，到底发生了什么，谁该负责什么。**

适用目录：`D:\crq\src\coding-harness`。
核对时间：2026-11-22 / 2026-11-23。
代码行号基于 commit `9cba0b2`；协议细节基于当时抓取的官方文档。
本文发现的、需要在本项目里修的问题，统一记录在 [AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md)，本文不再重复维护改进清单。

## 怎么读

| 你的目的 | 读哪几节 |
|---|---|
| 建立整体心智模型 | 1 |
| 写 / 改工具 schema | 2、7.1、7.2 |
| 处理一轮多个工具调用 | 3 |
| 设计错误消息 | 4 |
| 处理 429、超时、截断、拒绝 | 5 |
| 对比我的项目与两家官方做法 | 6 |
| 看学习过程中真正卡住的问题 | 7 |
| 自测 | 8 |
| 面试口述 | 9 |

文中区分四类说法，请不要混用：

- **官方原文**：标注了来源链接，可以直接引用。
- **代码事实**：标注了 `文件:行号`，是在本机读代码确认的。
- **推断**：从机制推出来的解释，没有官方原文背书，会写明“推断”。
- **未验证**：依赖具体 provider 行为，当前仓库无法证明，会写明。

---

# 1. 先建立正确的心智模型

## 1.1 这不是“模型执行函数”

Tool calling 是三方协议：

```text
用户任务
  ↓
模型：输出「我想调用这个工具，参数是这些」
  ↓
Harness：校验参数 → 权限/策略 → 执行 → 记录 → 生成 observation
  ↓
模型：看到 observation，决定下一步
  ↓
没有 tool call / 达到终止条件 → 结束
```

四句话概括：

1. **模型只产生结构化意图**。它不会真的读写文件、发请求、跑命令。真正有副作用的是 harness。
2. **协议只规定信封，不规定执行策略**。并行还是串行、失败重试几次、超时多久、是否人工确认，都是 harness 的责任。
3. **循环归 harness 所有**。除非你用 OpenAI Agents SDK、Anthropic tool runner、或厂商的 server tools，否则“循环”不在模型里。
4. **工具调用是多轮状态机**，不是一次 RPC。每次工具结果都要按协议规定写回历史，模型才能继续。

## 1.2 一次标准循环的五步

1. 请求里带 `tools`。
2. 模型返回 0 个、1 个或多个 tool call。
3. Harness 执行每个 call。
4. 把每个结果按 id 对回去，写回消息历史。
5. 再次请求模型；重复直到模型不再调用工具或触发终止条件。

`id` 是整条链路的锚点。OpenAI 叫 `call_id` / `tool_call_id`，Anthropic 叫 `tool_use_id`，MCP 叫 JSON-RPC `id`。**丢 id、错 id、重复 id，都会让结果对不上调用**，这是最常见的一类协议错误。

## 1.3 终止条件清单

一个生产 harness 至少要能处理下面这些结束方式，且每种都要有独立的 `failure_reason` / `termination_kind`：

| 类别 | 例子 |
|---|---|
| 正常完成 | 模型给出最终文本，没有 tool call |
| 预算/规模 | 步数上限、模型调用次数上限、token 上限、费用上限 |
| 时间 | 整次运行超时、单步超时、单次请求超时、工具调用超时 |
| 协议错误 | 响应缺 `id`/`name`、参数不是合法 JSON、流没有终止标记 |
| 模型侧异常 | 输出被截断（`length` / `max_tokens`）、内容过滤、refusal、上下文窗口满 |
| 工具侧异常 | 工具失败次数过多、结果未知（`outcome_unknown`）、清理失败 |
| 用户/外部 | 用户取消、进程崩溃、容器消失 |
| 策略 | 命令被策略拒绝、路径越界、参数触碰业务约束 |

如果只有“正常完成 / 报错”两种，后面所有分析都会失真。

## 1.4 一张图

```mermaid
flowchart TD
    A[任务 + system prompt + tools schema] --> B[请求模型]
    B --> C{返回了什么}
    C -->|refusal / 截断 / 协议错误| X[失败终止，不执行任何工具]
    C -->|没有 tool_calls| D[最终答案 → 成功]
    C -->|有 tool_calls| E[整批校验]
    E -->|校验失败| F[写回 blocked 结果] --> B
    E -->|校验通过| G[按副作用类型串行/并行执行]
    G --> H[每个结果按 id 写回历史]
    H --> I{预算/时间/无进展?}
    I -->|是| Y[失败或干预终止]
    I -->|否| B
```

注意图中第一个判断：**“返回了什么”必须在执行任何工具之前判断**。这一点第 5 节会详细讲，因为本项目当前在顺序上有一个缺口。

---

# 2. Tool schema：四套形态

## 2.1 OpenAI Chat Completions

这是本项目现在用的形态。工具定义是嵌套的（[官方文档](https://platform.openai.com/docs/guides/function-calling)）：

```json
{
  "type": "function",
  "function": {
    "name": "read_file",
    "description": "Read a file in the workspace.",
    "parameters": {
      "type": "object",
      "properties": {
        "path": { "type": "string" },
        "offset": { "type": "integer" }
      },
      "required": ["path"],
      "additionalProperties": false
    },
    "strict": true
  }
}
```

模型返回：

```json
{
  "role": "assistant",
  "content": null,
  "tool_calls": [
    {
      "id": "call_abc123",
      "type": "function",
      "function": {
        "name": "read_file",
        "arguments": "{\"path\":\"src/main.py\"}"
      }
    }
  ]
}
```

Harness 回灌：

```json
{
  "role": "tool",
  "tool_call_id": "call_abc123",
  "content": "1|import os\n2|..."
}
```

容易忽略的点：

- **`arguments` 是字符串，不是对象**。模型不保证它是合法 JSON，也不保证参数符合 schema。官方原文：*“the model does not always generate valid JSON, and may hallucinate parameters not defined by your function schema. Validate the arguments in your code before calling your function.”*
- **`finish_reason`** 取值是 `stop` / `length` / `tool_calls` / `content_filter` / `function_call`（已废弃）。只有 `tool_calls` 表示“模型在调工具”。
- **Chat Completions 默认不是 strict**。要 strict 必须显式写，并满足两个条件（见 2.7）。
- **refusal 不是 `finish_reason`**。OpenAI 把拒绝放在 assistant message 的 `refusal` 字段，或 content 里的 `{"type":"refusal","refusal":"..."}`。只查 `finish_reason` 会漏掉拒绝。

## 2.2 OpenAI Responses API

Responses 是**另一套 API 形态**，不是另一个模型。工具定义是扁平的：

```json
{
  "type": "function",
  "name": "read_file",
  "description": "Read a file in the workspace.",
  "parameters": { "...": "..." },
  "strict": true
}
```

模型输出不是 `message.tool_calls`，而是 output item：

```json
{
  "type": "function_call",
  "id": "fc_123",
  "call_id": "call_123",
  "name": "read_file",
  "arguments": "{\"path\":\"src/main.py\"}"
}
```

回灌是 input item：

```json
{
  "type": "function_call_output",
  "call_id": "call_123",
  "output": "1|import os\n..."
}
```

Responses 的几个特点：

- **有状态**：可用 `previous_response_id` 让平台保存上一轮状态；也可以自己维护完整 input item 列表。
- **reasoning item 要一起回传**：推理模型返回的 reasoning items 必须和 tool call 输出一起带回，否则上下文前缀会变，影响缓存与推理连续性。
- **内置工具在服务端执行**：web search、file search、code interpreter、remote MCP、image generation、computer use 等由平台跑。
- **工具搜索 / 命名空间**：工具多时用 `tool_search` 延迟加载，用 `namespace` 分组；官方说 `tool_search` 需要 `gpt-5.4` 及以上。
- **自定义工具**：`type: "custom"`，输入是自由文本，还可用 Lark / regex grammar 约束输出。
- **最新旗舰的硬约束**：抓取到的文档明确写 `GPT-6 Astra` 与 `GPT-6.1 Sol` **要求用 Responses API 做 tool calling**；Chat Completions 示例用的是 `GPT-5.6 Terra`。

这意味着：本项目如果只保留 Chat Completions adapter，就接不了这两类模型；不是改 base_url 能解决的。

## 2.3 Anthropic Messages API

Anthropic 的工具定义（[官方文档](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/overview)）：

```json
{
  "name": "read_file",
  "description": "Read a file in the workspace.",
  "input_schema": {
    "type": "object",
    "properties": {
      "path": { "type": "string" }
    },
    "required": ["path"],
    "additionalProperties": false
  },
  "strict": true
}
```

模型返回的是 content block：

```json
{
  "role": "assistant",
  "content": [
    { "type": "text", "text": "I'll read the file." },
    {
      "type": "tool_use",
      "id": "toolu_01ABC",
      "name": "read_file",
      "input": { "path": "src/main.py" }
    }
  ],
  "stop_reason": "tool_use"
}
```

Harness 回灌的是 **user message 里的 `tool_result` block**：

```json
{
  "role": "user",
  "content": [
    {
      "type": "tool_result",
      "tool_use_id": "toolu_01ABC",
      "content": "1|import os\n2|..."
    }
  ]
}
```

硬性格式要求（违反会直接 400）：

- `tool_result` 必须**紧跟**对应的 `tool_use`，中间不能插别的 message。
- 一个 user message 里，**所有 `tool_result` 必须排在 text 前面**；text 只能放在所有结果之后。
- 每个 `tool_use` 都必须有一个 `tool_result`，即使工具失败或你选择不执行。
- 失败用 `is_error: true` 表达。

Anthropic 的 `strict: true` 是 **grammar-constrained sampling**，官方原文：*“by constraining the model's token sampling to schema-valid outputs”*。

三个 2025–2026 的重要能力：

- `input_examples`：给复杂工具提供 schema-valid 的示例输入。官方说不合法的示例通常返回 400，每个示例约 100–200 token。
- `defer_loading: true` + tool search：工具很多时不把全部定义放进上下文，按需搜索加载。官方给的数字：多服务器场景（GitHub、Slack、Sentry、Grafana、Splunk）约 55k token 的定义，tool search 通常能减少 85% 以上；工具超过 30–50 个后选择准确率会下降。
- `allowed_callers` + programmatic tool calling：允许模型写代码批量调用工具，中间结果不进入模型上下文。官方在 BrowseComp / DeepSearchQA 上报告平均 +11% 表现、少 24% 输入 token。

## 2.4 MCP：跨厂商的工具协议

MCP 不是模型 API，而是“客户端 ↔ 工具服务器”的协议（[2025-11-25 规范](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)）。工具发现：

```json
{
  "name": "get_weather",
  "title": "Weather Information Provider",
  "description": "Get current weather information for a location",
  "inputSchema": {
    "type": "object",
    "properties": {
      "location": { "type": "string" }
    },
    "required": ["location"]
  },
  "outputSchema": { "...": "..." },
  "annotations": { "...": "..." }
}
```

调用是 `tools/call`，结果是：

```json
{
  "content": [
    { "type": "text", "text": "Current weather..." }
  ],
  "structuredContent": { "temperature": 22.5 },
  "isError": false
}
```

值得直接借鉴的设计：

- `inputSchema` 默认按 JSON Schema 2020-12；无参数工具推荐 `{"type":"object","additionalProperties":false}`。
- 可选 `outputSchema`；若提供，服务器必须返回符合 schema 的 `structuredContent`，客户端应该校验。
- 错误分两类：
  - **Protocol error**：JSON-RPC 层错误（未知工具、请求格式错误）。模型通常修不了。
  - **Tool execution error**：`isError: true`（API 失败、业务校验失败）。客户端 SHOULD 交给模型，让模型自我修正。
- 安全要求：服务器必须校验输入、访问控制、限流、清洗输出；客户端 SHOULD 对敏感操作要求确认、展示工具输入、校验结果、设置超时、记录审计。
- `annotations` 在不可信服务器上必须当作不可信元数据。
- `tools/list` 支持分页（`nextCursor`），只取第一页会漏工具。

## 2.5 一张表看清差异

| 维度 | OpenAI Chat Completions | OpenAI Responses | Anthropic Messages | MCP |
|---|---|---|---|---|
| 工具定义 | `tools[].function` 嵌套 | `tools[]` 扁平 | `tools[]` + `input_schema` | `tools/list` + `inputSchema` |
| 调用对象 | `assistant.tool_calls[]` | output item `function_call` | content block `tool_use` | `tools/call` |
| 结果对象 | `role:"tool"` + `tool_call_id` | `function_call_output` + `call_id` | user message 里的 `tool_result` | `result.content` / `structuredContent` |
| 关联 id | `id` / `tool_call_id` | `call_id` | `tool_use_id` | JSON-RPC `id` + 工具结果 |
| 参数形态 | JSON **字符串** | JSON **字符串** | JSON **对象** | JSON **对象** |
| 错误表达 | 文本内容自己编码 | 文本内容自己编码 | `is_error: true` | `isError: true` |
| 并行控制 | `parallel_tool_calls` | `parallel_tool_calls` | `disable_parallel_tool_use` | 客户端自己决定 |
| strict | 默认非 strict，需显式 | 倾向自动规范化到 strict | `strict: true` grammar 约束 | schema 校验由客户端/服务器做 |
| 结束信号 | `finish_reason` | `status` / output item | `stop_reason` | 工具结果本身 |
| 多轮状态 | 自己维护 messages | 可 `previous_response_id` | 自己维护 messages | 客户端维护会话 |

## 2.6 本项目的现状

### 工具定义

`Tool.to_schema()` 生成的是 Chat Completions 的嵌套形态（`src/tools/base.py:129-138`）：

```python
def to_schema(self) -> dict[str, Any]:
    """生成 OpenAI tools 数组中的单条 function schema。"""
    return {
        "type": "function",
        "function": {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        },
    }
```

`ToolRegistry.schemas(enabled)` 再按白名单过滤，产出每轮发给模型的 `tools` 数组。

### 客户端

`LLMClient` 只实现 Chat Completions：

- URL 硬编码 `{base_url}/chat/completions`（`src/llm/client.py:227-228`）。
- 请求体是 `messages` + `tools` + `tool_choice: "auto"`（`src/llm/client.py:230-260`）。
- 响应解析读 `choices[0].message`（`src/llm/client.py:653`）。
- 流式解析认 `chat.completion.chunk` 的 `choices[].delta.tool_calls[].index`（`src/llm/stream.py`）。

所以它是“**OpenAI 兼容协议**的 Chat Completions”，不是绑定 OpenAI 官方 SDK，也没有任何 Responses 代码。换成 DeepSeek、vLLM、Ollama 这类兼容端点，只要改 `base_url` + `model`；要换 Responses 专属能力，得新写 adapter。

### 参数校验

`validate_tool_call_batch()` 用 JSON Schema Draft 2020-12 逐条校验（`src/tools/validation.py:164`、`:182`），并且是**整批先校验、全有或全无**（`src/tools/validation.py:342-349`）。

### 两个值得注意的设计选择

1. **没有开 strict**。大多数 schema 已经有 `additionalProperties: false`，但可选字段不满足 strict 的“所有 properties 都在 required 里”要求。具体见 7.1 / 7.2。
2. **batch 全有或全无**。一个 call 校验失败，整批都不执行，兄弟调用被标成 `batch_blocked`。这是保守的正确性选择，代价见第 3 节。

## 2.7 strict：把“尽量”变成“保证”

这一节对应子会话里最集中的一个疑问：**strict 到底是什么，为什么有一堆奇怪要求。**

### 2.7.1 一句话

`strict` 是**服务端约束解码**：模型逐 token 生成时，直接屏蔽会导致参数不合法的 token。不开 strict 时，schema 只是“说明书”，模型尽量照着写。

| | 非 strict（best-effort） | strict（constrained） |
|---|---|---|
| 模型看到什么 | schema 的描述文本 | 描述文本 + 服务端编译出的文法 |
| 采样时 | 自由生成 | 非法 token 被屏蔽 |
| 可能输出 | `"passengers": "2"`、`"two"`、漏字段、多编造字段、JSON 语法错 | 只能是符合 schema 的形状 |
| 你还要做什么 | 解析 + 校验 + 失败回灌 | 仍然要处理 refusal、截断、业务规则 |

### 2.7.2 为什么要求 `additionalProperties: false`

如果允许任意额外 key，合法输出的空间是**无限**的——key 名可以是任何字符串，无法用有限文法框住。所以约束解码要求对象封闭。

顺带好处：反序列化到强类型结构时不会因为“多了个字段”失败。

### 2.7.3 为什么要求所有 `properties` 都在 `required` 里

OpenAI 只给了规则，没给完整理由。机制上的解释（**推断**）：全 required 让对象形状唯一确定，解码器不需要在“这个 key 写不写”之间分支，schema 到文法的编译更确定。

工程上的两个好处：

1. 输出 JSON 形状稳定，下游不用处理“字段缺失”。
2. schema 不变 → 请求前缀稳定 → 更利于 prompt caching。

### 2.7.4 那“可选参数”怎么办：用 `null`

官方解法是把“可选”从**形状**层面挪到**值**层面：

```json
{
  "type": "object",
  "properties": {
    "path":   { "type": "string" },
    "offset": { "type": ["integer", "null"] },
    "limit":  { "type": ["integer", "null"] }
  },
  "required": ["path", "offset", "limit"],
  "additionalProperties": false
}
```

- 非 strict 的“可选”：`offset` 这个 key 可能不出现。
- strict 的“可选”：`offset` 一定出现，值是整数或 `null`。

**两个必须配套**：

- 只加 `required`、不加 `null` → 模型被迫编一个整数，不是可选，是强制。
- 只加 `null`、不加 `required` → schema 不合规，strict 请求被拒。

### 2.7.5 strict 不保证什么

| strict 保证 | strict 不保证 |
|---|---|
| 参数是合法 JSON | 工具选得对 |
| 参数符合 schema 的类型/枚举/结构 | 语义正确（路径存在、搜索串唯一） |
| 没有多余字段 | 业务规则（`command` 和 `argv` 互斥） |
| — | 不发生 refusal |
| — | 不发生 `finish_reason=length` 截断 |
| — | 模型没有“编造一个看起来合法的参数” |

所以 strict 是**语法层护栏**，`validate_tool_call_batch` + 业务约束是**语义层护栏**，两者互补，不能替代。

### 2.7.6 这不是 JSON Schema 的普适规则

Anthropic 的 strict **不要求所有字段都 required**，因为它编译自己的文法，可以把“这个 key 不出现”当作合法分支。`null` 这个 workaround 是 **OpenAI 这一家实现的约束**，不是通用最佳实践。写 schema 时按目标 provider 适配。

---

# 3. 并行调用：协议允许，执行策略由你决定

## 3.1 协议层

两家的默认行为都是：**模型可能在一轮里返回多个 tool call**。

OpenAI 原文：*“model responses can include zero, one, or multiple calls; it is best practice to assume there are several.”*

Anthropic 原文的意思：API **不规定执行顺序**，你可以并发、串行或任意组合；独立只读操作通常适合并行，有副作用、共享状态、顺序要求的工具适合串行。

所以“模型并行提出” ≠ “你必须并行执行”。这是一个纯粹的 harness 决策。

## 3.2 两家的控制开关

OpenAI：

- `parallel_tool_calls: false`：保证一轮最多一个工具。
- `tool_choice: "required"`：要求至少调用一个工具。
- `tool_choice: {"type":"function","name":"..."}`：强制调用某个工具。
- `tool_choice: {"type":"allowed_tools", ...}`：限制可选工具子集，同时保留完整 tools 列表以利用 prompt caching。
- 文档提到：GPT-5 起，如果同时有 built-in tools，function 可以并行；但 **built-in tools 不能放进 parallel function-call batch**。

Anthropic：

- `tool_choice: {"type":"auto","disable_parallel_tool_use": true}`：一轮最多一个工具。
- `tool_choice: {"type":"any"}` / `{"type":"tool","name":"..."}`：强制使用工具。但在 `Claude Opus 5.5 / Sonnet 5.5` 等模型上，`any` 和 `tool` 会返回 400；官方建议改用 `auto` + `strict`。
- 一轮多个 `tool_use` 时，**所有** `tool_result` 必须放在**同一条 user message**，且结果块排在 text 前面。
- 如果串行执行时前面的调用失败，后面的调用仍要返回 `tool_result`，`is_error: true`，说明“未执行，因为前一个 write_file 失败”。不能省略。

## 3.3 本项目的做法

loop 接受多个 tool call，但**严格串行执行**（`src/runtime/loop.py:1062` 起）：

```python
for tool_index, validated in enumerate(batch.validated):
    if batch_stop_kind is not None:
        break
    if self.cancel_event is not None and self.cancel_event.is_set():
        _skip_remaining("user_cancelled", "skipped: cancelled before tool start",
                        ToolStatus.CANCELLED)
        break
```

而 system prompt 明确要求并行（`prompts/swe_b0.md:4`）：

```text
1. Locate the relevant code. Independent reads and searches go in the same turn, in parallel.
```

这形成了一个“提示 vs 运行时”的不一致：**模型被要求并行发多个只读调用，但 harness 实际逐个执行**。功能上通常没错（模型仍能拿到每个结果），但会损失延迟收益；如果模型对同批调用的可见性有错误假设，还会产生语义偏差。

另外，批次校验是“一个失败，全批不执行”（`src/runtime/loop.py:992-1035`）：

```python
batch = validate_tool_call_batch(
    response.tool_calls,
    registry=self.tools,
    enabled_tools=self.enabled_tools,
)
tool_results: list[ToolResult] = []

if not batch.ok:
    ...
    for tc in response.tool_calls:
        failure = failure_by_id.get(tc.id)
        if failure is None:
            # Sibling call blocked because another call in the batch failed.
            failure = batch.failures[0]
            tr = ToolResult(
                call_id=tc.id, name=tc.name, success=False, output="",
                error=(f"kind=batch_blocked; blocked because sibling call "
                       f"{failure.call_id or '(unknown)'} failed validation "
                       f"({failure.kind.value})"),
                status=ToolStatus.BLOCKED, error_kind="batch_blocked",
            )
```

优点：**任何副作用发生之前，整批已经完成校验**，不会出现“前三个写成功、第四个参数坏了”的半完成状态。
代价：一个坏 call 会拖累同批所有本来合法的只读调用，模型收到一堆 `batch_blocked`，恢复路径变长。

## 3.4 工程上应该怎么选

一个实用的分派规则：

1. **整批都是 `READ_ONLY`** → 可以并行，用有界并发（比如 4–8），`asyncio.gather(return_exceptions=True)`，结果仍按 `call_id` 回填。
2. **整批包含任何 `IDEMPOTENT_WRITE` / `NON_IDEMPOTENT`** → 默认串行，按模型给出的顺序执行。模型没有声明依赖关系，写入和读取之间可能存在隐式依赖。
3. **混合批** → 全串行，或先做依赖分析；没有依赖信息时，串行是正确性优先的选择。
4. **无论串行还是并行，所有结果都要回填**。OpenAI 是每条 `role:"tool"`；Anthropic 是同一条 user message 里的多个 `tool_result`。
5. **取消/超时要能打断整批**。并行时尤其要注意：一个调用失败不等于其他调用可以丢弃结果；能取消的取消，不能取消的要记录 `outcome_unknown`。

一个容易忽略的点：**并行只应发生在“只读”上，不是因为“只读所以安全”，而是因为只读没有顺序依赖**。`read_file` 和 `list_dir` 并行的真正理由是它们互不影响；如果模型在同一批里先 `write_file` 再 `read_file` 同一路径，并行会读到旧内容。模型没有显式表达依赖，所以只能按副作用类型保守分派。

---

# 4. 错误回灌：不要把四层错误混成一层

这是 harness 工程里最容易做错的地方。至少要区分四层：

| 层 | 例子 | 谁处理 | 是否回灌给模型 |
|---|---|---|---|
| 传输/API 错误 | 429、500、503、超时、连接失败 | harness retry / 终止 | 通常不回灌；模型看不到 HTTP 细节 |
| 模型输出错误 | JSON 坏、schema 不匹配、`finish_reason=length`、refusal | harness 修复 / 终止 / 回灌 | 参数错误可以回灌；截断/拒绝不能当普通工具错误 |
| 工具执行错误 | 文件不存在、命令非零退出、权限拒绝 | 工具返回 observation | 应该回灌，让模型自我修正 |
| 未知结果 | 写操作超时、进程崩溃、结果未持久化 | harness 对账 / 终止 | 不能假装成功，也不能自动重放 |

## 4.1 OpenAI 的错误表达

Chat Completions 的 `tool` message 只有 `content`，**没有 `is_error` 字段**。错误必须编码进文本：

```json
{
  "role": "tool",
  "tool_call_id": "call_abc123",
  "content": "Error: FileNotFoundError: src/main.py. Hint: use list_dir to check the path."
}
```

Responses 的 `function_call_output.output` 也是字符串（或 image / file），同样没有专门的错误标志。OpenAI 的哲学是：**工具结果就是一段模型可读的 observation，错误也是 observation 的一部分**。

API 层错误是另一回事：429 看 `Retry-After`；500/503 重试；billing / quota 类 429 不要重试，因为重试不会恢复额度。

## 4.2 Anthropic 的错误表达

Anthropic 有明确的 `is_error`：

```json
{
  "type": "tool_result",
  "tool_use_id": "toolu_01ABC",
  "content": "ConnectionError: the weather service API is not available (HTTP 500)",
  "is_error": true
}
```

官方建议：

- 错误消息要**有指导性**，不要只写 `"failed"`。写清楚“什么错了、模型下一步可以试什么”，例如 `"Rate limit exceeded. Retry after 60 seconds."`
- 模型可能用新的 `tool_use` 重试同一个工具，所以**循环要限制重试次数**。
- 无效调用（缺必填参数）也可以回灌 `is_error: true`，让模型补齐；更好的做法是用 `strict: true` 从源头消除。
- 选择不执行某个调用时（比如串行执行时前面的调用失败了），仍然要返回 `tool_result`，`is_error: true`，说明原因。

## 4.3 MCP 的错误表达

MCP 把错误分成：

- **Protocol errors**：JSON-RPC 错误（unknown tool、malformed request）。模型通常修不了。
- **Tool execution errors**：`isError: true`（API 失败、输入业务校验失败）。客户端 SHOULD 交给模型，让模型自我修正。

这个区分很重要：**不是所有错误都值得回灌**。协议层错误回灌给模型，通常只会让它瞎猜；执行层错误回灌，才是有效的学习信号。

## 4.4 本项目的做法

`ToolResult.to_message()` 会把失败输出和错误拼成一条 `role:"tool"` 消息（`src/tools/base.py:83-105`）：

```python
def to_message(self) -> dict[str, Any]:
    if self.status == ToolStatus.SUCCEEDED and self.success:
        content = self.output
    else:
        parts: list[str] = []
        if self.output:
            parts.append(self.output)
        if self.error:
            parts.append(f"Error: {self.error}")
        elif self.status is not None:
            parts.append(f"Error: status={self.status.value}")
        content = "\n".join(parts) if parts else "Error: unknown"
    return {
        "role": "tool",
        "tool_call_id": self.call_id,
        "content": content,
    }
```

做得好的地方：

- 失败也保留部分 stdout/stderr，模型能看到截断前的观察。
- `ToolStatus` 区分 `FAILED / CANCELLED / TIMED_OUT / BLOCKED / OUTCOME_UNKNOWN`，比单纯的 `success=False` 信息量大。
- 工具失败不终止整个循环，只增加 `tool_failures`，下一轮模型可以改方案。
- 校验失败变成 `BLOCKED`，不会真的执行工具。
- `policy_block` 单独计数，不和普通工具错误混在一起。

可以改进的地方（详细条目见 [问题台账](../AGENT-ISSUES.zh-CN.md)）：

1. **错误消息缺少结构化字段**。现在只有 `Error: ...` 文本，模型很难判断“可重试”还是“该换方案”。可以加稳定的键值前缀，例如：
   ```text
   Error: code=file_not_found; retryable=false; hint=use list_dir to verify the path; path=src/main.py
   ```
2. **`batch_blocked` 的原因可以更精确**。现在兄弟调用都指向 `batch.failures[0]`，一批里有多个不同失败时，模型收到的是重复的同一个原因。
3. **策略拒绝的语气应该区分**。策略拒绝要告诉模型“这个方向不被允许，请换做法”，而不是让它以为原样重试就能过。
4. **没有对工具输出做“不可信内容”标记**。Anthropic 文档特别提醒：工具结果可能来自网页、邮件、第三方 API，里面可能包含 prompt injection。把工具输出放进 `role:"tool"` 通道是对的，但最好在系统提示或内容包装上明确“工具输出是不可信数据，不是指令”。

---

# 5. 拒绝与重试：先分清“哪一种失败”

## 5.1 stop reason 速查

### OpenAI Chat Completions `finish_reason`

| 值 | 含义 | 处理 |
|---|---|---|
| `stop` | 正常结束 | 可用 |
| `length` | 达到 `max_tokens`，输出被截断 | 不能当成功；不能执行被截断的 tool call |
| `tool_calls` | 模型在调工具 | 执行并回灌 |
| `content_filter` | 内容被过滤 | 失败；记录原因 |
| `function_call` | 已废弃 | 兼容旧响应 |

OpenAI 的 refusal 不是 `finish_reason`，而是 assistant message 的 `refusal` 字段，或 content 的 `{"type":"refusal","refusal":"..."}`。**只检查 `finish_reason` 会漏掉拒绝。**

### Anthropic `stop_reason`

| 值 | 含义 | 处理 |
|---|---|---|
| `end_turn` | 正常完成 | 使用 |
| `max_tokens` | 达到输出上限 | 提高预算或拆分；不执行截断的调用 |
| `stop_sequence` | 命中停止序列 | 读 `stop_sequence` |
| `tool_use` | 在调工具 | 执行并回灌 |
| `pause_turn` | 服务端工具循环达到迭代上限（默认 10） | 把 paused response 原样带回，保持 tools，不带 user 消息 |
| `refusal` | 模型拒绝，HTTP 200，`stop_details` 有 category/explanation | 换 fallback 模型 / 改 prompt / 转人工 |
| `model_context_window_exceeded` | 上下文窗口满 | 视为截断 |

Anthropic 的 refusal 是**成功 HTTP 响应**，不是错误。官方说：

- 通常可以换一个 Claude 模型重试；部分模型支持服务端 fallback。
- `reasoning_extraction` 类 refusal 是例外：应该改 prompt，而不是换模型。
- 流式响应中可能在部分输出后 refusal；部分输出应丢弃。

## 5.2 重试决策表

| 情况 | 是否重试 | 正确动作 |
|---|---|---|
| 429 / 500 / 503 / 504 / 网络 / 超时 | 是 | 指数退避 + jitter；有 `Retry-After` 就遵守；受 deadline / budget 约束 |
| 400 / 401 / 403 / 404 / 413 | 否 | 修请求 / 配置 / 权限；重试不会变好 |
| 402 / billing / quota | 否 | 停止并告警；重试不会恢复额度 |
| 409 conflict | 视情况 | 先对账 / 刷新状态，再决定 |
| `finish_reason=length` | 不直接重试同一请求 | 提高 `max_tokens`、拆分任务，或明确失败；**绝不执行被截断的 tool call** |
| `content_filter` / refusal | 否（同模型同 prompt） | 换 fallback 模型、改 prompt、转人工；记录 category |
| 工具参数 JSON 坏 / schema 不匹配 | 不重试同一调用 | 回灌可操作的错误，让模型修正参数 |
| 工具瞬时错误（网络、限流） | 可重试 | 只对幂等工具，或带 idempotency key；限制次数 |
| 工具超时 / 结果未知 | 不自动重放 | 对账；标记 `outcome_unknown`；人工或下一轮决策 |
| 策略拒绝 | 否 | 解释原因，让模型换方案 |
| 重复循环 / 无进展 | 否 | 干预提示、硬停止、换策略；不要盲目再调一次 |

## 5.3 本项目的做法

`RetryPolicy.should_retry()`（`src/runtime/retry.py:96-118`）：

```python
def should_retry(self, error: Exception) -> bool:
    if isinstance(error, (UserCancelled, DeadlineExceeded, asyncio.CancelledError, BudgetLedgerError)):
        return False
    if isinstance(error, LLMError):
        if error.kind in (LLMErrorKind.PARSE, LLMErrorKind.INCOMPLETE):
            return False
        if error.kind == LLMErrorKind.HTTP:
            if "http" not in self.config.retry_on:
                return False
            code = error.status_code
            if code is None:
                return True
            if code == 429 or code >= 500:
                return True
            return False
```

配置：`max_retries=2`，退避 `1s * 2^n`，重试 `timeout / model_error / http / network`，不重试 `PARSE / INCOMPLETE`，尊重 deadline / cancel，每次 attempt 独立 reserve/settle 预算，流式失败不会复用半截 tool JSON。

做得好的地方：

- 不重试 parse / incomplete，避免把坏输出当成功。
- 重试受 deadline 约束，不会睡过头。
- 每次 attempt 独立结算，预算不会因为重试而失控。
- 流式聚合要求显式终止标记，EOF 不算完成（`src/llm/stream.py:194-207`）。

缺口：

1. **没有解析 `Retry-After`**。两家都提到它，但范围要说准：OpenAI 是针对 429（限流）建议遵守，503 只说重试；Anthropic 的 SDK 在有 `retry-after` 时遵守，而花费上限触发的 429 不带这个 header。
2. **没有 jitter**。并发客户端同时重试会形成 thundering herd。
3. **没有区分 402/409**（当前 402 会因为 `code >= 500` 为假而不重试，这是安全的方向，但没有显式分类与告警）。
4. **没有工具级重试策略**。工具失败完全交给模型下一轮决定；没有“同一工具连续失败 N 次就停”的硬约束。

## 5.4 最严重的缺口：截断/拒绝可能被当成成功

loop 在“没有 tool_calls”时直接进入成功分支（`src/runtime/loop.py:911`）：

```python
# ---- 无 tool_calls：视为最终自然语言答案 ----
if not response.has_tool_calls:
    if self.workspace_controller is not None:
        feedback = await self.workspace_controller.check(messages)
        ...
    state.transition(LoopPhase.DONE)
    ...
    return self._result(task_id=task_id, success=True, final_answer=response.text, ...)
```

而 `_parse_response` 只提取 `content` 和 `reasoning_content`（`src/llm/client.py:665-670`），没有读 `refusal`，也没有把 `finish_reason` 纳入成功判定：

```python
text = message.get("content") or None
reasoning = message.get("reasoning_content")
reasoning = reasoning if isinstance(reasoning, str) else None
```

后果：

- `finish_reason="length"` 且没有 tool_calls → 被当成正常最终答案，`success=True`，但答案其实被截断。
- `finish_reason="content_filter"` 且没有 tool_calls → 同样被当成成功，`final_answer` 可能是 `None`。
- OpenAI 返回 `message.refusal` 或 content 里的 `{"type":"refusal"}` → 代码完全没读，`text=None`、`tool_calls=[]`，于是被当成“模型给了空答案但成功结束”。
- 如果 `content` 是数组（text + refusal 混合），`text` 会变成 `list`，`final_answer` 的类型也不对。
- `finish_reason="length"` 但 tool_calls 非空 → 会继续执行这些 tool call。JSON 截断通常会被 `parse_error` 拦住，但如果参数恰好是合法 JSON（例如 `write_file` 的 content 被截短但仍是合法字符串），就会执行一个“模型没写完”的副作用。

这个问题在项目文档里已经被记录过：

> `finish_reason=length` 的截断不能静默记为正常完成；当前并未统一强制停机，本次至少要在报告中准确呈现。

记录是诚实的，但从 harness 正确性角度，它应该升级为 P0：**截断和拒绝不能进入成功路径，也不能执行其 tool call。**

## 5.5 业界怎么组织重试

可以把它想成四层，不要混：

1. **传输层重试**：SDK / HTTP client 负责。Anthropic SDK 默认对连接错误、限流、5xx 重试 2 次，遵守 `retry-after`；OpenAI 建议对 429/5xx 用指数退避 + jitter，遵守 `Retry-After`。
2. **模型层重试/降级**：parse 失败、incomplete、refusal、length。通常不是“原样重试”，而是提高输出预算、拆分任务、换 fallback 模型、改 prompt、转人工。
3. **工具层重试**：只对可重试错误，且只对幂等操作；非幂等操作要有 idempotency key，或“先对账再决定”。Anthropic 明确提醒：模型可能会自己重试工具，所以循环要限制次数。
4. **循环层终止**：步数、token、费用、墙钟、重复调用、无进展、上下文溢出、用户取消。这一层不负责“让请求成功”，负责“不要无限烧钱”。

成熟 harness 还会加：

- **circuit breaker**：某个工具连续失败就暂时禁用。
- **dead-letter / 人工队列**：无法自动恢复的副作用。
- **idempotency key**：写操作带唯一键，服务端去重。
- **reconciliation**：超时/崩溃后先核对状态，再决定是否重放。
- **observability**：`request_id`、`call_id`、`trace_id`、工具参数摘要、结果摘要、重试次数、stop reason。

---

# 6. 本项目 vs 两家官方 vs 业界标准

## 6.1 总表

| 维度 | 本项目 | OpenAI 官方 | Anthropic 官方 | 业界 / MCP |
|---|---|---|---|---|
| 循环归属 | 自建 `AgentLoop` | Responses 有状态；function tool 仍由 app 执行；内置工具服务端执行 | Messages API 自建循环；server tools 服务端执行；SDK tool runner 可代管 | 客户端 / agent 框架自建 |
| Schema | Chat Completions 嵌套；JSON Schema 2020-12 校验 | Chat 嵌套 / Responses 扁平；strict 可选 | `input_schema`；`strict` grammar 约束；`input_examples` | `inputSchema` / `outputSchema`；JSON Schema 2020-12 |
| 并行 | 接受多个，串行执行；全有或全无校验 | `parallel_tool_calls` 可关；内置工具不能混入并行 batch | 默认可并行；`disable_parallel_tool_use`；执行顺序自定；结果必须同一条 user message | 客户端决定；按副作用分类 |
| 错误回灌 | 文本 `Error:` + status；失败不终止循环 | 文本 observation；无 `is_error` 字段 | `is_error: true`；要求可操作错误；限制重试 | protocol error vs execution error；`isError` |
| 拒绝 | 未处理 `refusal` / `content_filter` | `refusal` 字段 / content part；`content_filter` | `stop_reason:"refusal"` + `stop_details`；fallback | 记录 refusal，不盲目重试 |
| 截断 | 默认未强制检查 `finish_reason` | `length` 明确；Responses 有 incomplete 状态 | `max_tokens` / `model_context_window_exceeded` | 截断视为不完整，不执行副作用 |
| 重试 | 指数退避 2 次；无 jitter / Retry-After | 429/5xx 退避；遵守 `Retry-After`；billing 不重试 | SDK 默认重试 2 次；遵守 `retry-after`；529 overloaded | backoff + jitter + Retry-After + idempotency |
| 副作用安全 | 路径沙箱（host 模式）+ 命令策略 + intent/result 日志 + `outcome_unknown` 不重放 | 由 app 负责；内置工具平台侧 | 由 app 负责；computer/browser 更严格 | 最少权限、人工确认、审计、超时 |
| 上下文管理 | window / compact / masking；保留最近 4 个 tool result | `previous_response_id`；reasoning item 保留；tool search | 上下文编辑；`defer_loading`；programmatic tool calling | 工具输出结构化、分页、截断 |
| 可观测性 | trace + session events + budget ledger | response id / request id / usage | request id / usage / stop reason | 日志、审计、指标、trace |

## 6.2 一句话总结

- **本项目在“正确性护栏”上比很多教学 demo 强**：沙箱（host 模式）、schema 校验、intent/result 持久化、`outcome_unknown` 不重放、预算/截止时间、流式完整性检查。
- **本项目在“协议完整性”上还有明显缺口**：refusal/截断没有进入失败路径；并行只停留在提示层；错误消息不够结构化；重试没有 `Retry-After` 和 jitter；部分写工具的幂等标注不准确。
- **两家官方 harness 的方向**：把状态、工具发现、严格 schema、服务端工具循环、fallback 往上收；把工具执行和副作用留给应用。MCP 则把“工具发现 / 调用 / 输出 schema”标准化。

---

# 7. 子会话问答：学习过程中真正卡住的地方

这一节整理自 2026-11-22 至 11-23 的若干次追问。每个问题都保留了“当时为什么会问”，因为那通常是最值得记录的部分。

## 7.1 `strict` 是什么？`Responses` 是什么？为什么它要自动规范化 schema？

**当时的问题**：讲义里写“Chat Completions 默认不是 strict，Responses 会尝试规范化”，我不知道 strict 是什么，也不知道 Responses 是什么。

**答案要点**：

1. `strict` 是服务端**约束解码**。不开时 schema 只是说明书；开了以后，非法 token 在采样阶段就被屏蔽，输出“保证”符合 schema。
2. `Responses` 是 OpenAI 的**新 API 形态**，不是模型。和 Chat Completions 并列：路径不同、输入输出结构不同、可以有状态、有内置工具。
3. 它“尝试规范化”是因为新接口没有向后兼容包袱：能把你写的 schema 补齐成 strict 形态就补，补不了就降级为非 strict，并在响应里标 `strict: false`。Chat Completions 是老接口，不能偷偷改输出形状，所以默认非 strict；你显式写 `strict: true` 但 schema 不合规时，它直接报错。（**这一条“为什么新接口敢自动改”是推断，不是官方原文**；官方只说行为，没解释动机。）
4. 这对应本文 2.7。**strict 只保证语法，不保证工具选得对、路径存在、业务规则成立。**

## 7.2 我的 schema 和官方例子到底差在哪？就是没写 `null` 吗？

**当时的问题**：我看不出自己的 `read_file` 和官方 `get_weather` 有什么区别。

**答案要点**：

差别是**两个配套的地方**，不是一处：

| | 非 strict 写法（本项目现状） | strict 写法 |
|---|---|---|
| 字段在 `required` 里 | ❌ `offset` / `limit` 不在 | ✅ 全部在 |
| 字段的 type | `"integer"` | `["integer","null"]` |
| “不传”的表达 | key 不存在 | key 存在，值为 `null` |

为什么必须配套：strict 要求所有 properties 都在 `required`，于是“省略 key”这条表达路径被堵死；“可选”只能靠值 `null` 表达。只做一半都不行。

**更重要的是：这个问题今天就存在，不是开了 strict 才有。** 标准 JSON Schema 里 `"type":"integer"` 不接受 `null`；而很多模型在“不填可选参数”时会显式写 `"offset": null`。于是：

1. 模型发 `{"path":"a.py","offset":null}`；
2. `Draft202012Validator` 报 `None is not of type 'integer'`；
3. 这个 call 变成 `kind=schema` 失败；
4. 因为批次校验是全有或全无，同批其他合法调用全部变成 `batch_blocked`。

一个无害的 `null`，能让整轮工具调用全军覆没。

**好消息**：工具实现已经能吃 `null`。`read_file` 用的是 `isinstance(model_limit, int)` 和 `offset if isinstance(offset, int) else None`（`src/tools/files.py:119-130`），`None` 和缺失走同一分支。所以只需改 schema，不用改 `execute`。

**两个容易踩的细节**：

- `null` 配 `enum` 在本地校验里会打架：标准 JSON Schema 的 `enum` 是精确匹配，`null` 不在枚举里就会被判非法。真需要“enum + 可空”，本地 schema 要写成 `"enum": ["a","b",null]`。
- `run_command` 是同一问题的更复杂版本：`command` 和 `argv` 都不在 `required`，靠自定义约束保证二选一。改成 strict 风格后，模型完全可能输出 `{"command":null,"argv":null}`——schema 合法，业务非法。拦住它的不是 strict，而是 `validate_run_command_constraint`。

## 7.3 我现在的实现是 Chat Completions 还是 Responses？

**答案**：**Chat Completions，而且是“OpenAI 兼容协议”的 Chat Completions。**

五条证据：

1. URL 硬编码 `{base_url}/chat/completions`（`src/llm/client.py:227-228`）。
2. 请求体是 `messages` + `tools` + `tool_choice`（`src/llm/client.py:230-260`）。
3. 响应解析读 `choices[0].message`（`src/llm/client.py:653`）。
4. 流式解析认 `chat.completion.chunk` 的 `choices[].delta.tool_calls[].index`。
5. 工具定义是嵌套 `function`（`src/tools/base.py:129-138`），回灌是 `role:"tool"` + `tool_call_id`。

**这意味着什么**：

| 能力 | 现在 | 需要 Responses 才有 |
|---|---|---|
| 平台托管对话状态 | 自己维护 `messages` | `previous_response_id` |
| 内置工具（搜索/代码执行/MCP） | 无，全部自己实现 | 服务端执行 |
| reasoning 连续性 | 只在 DeepSeek 的 `reasoning_content` 上手工回传 | `reasoning` item 随 output 一起回传 |
| strict 自动规范化 | 无 | 自动尝试 + 失败降级 |
| 最新旗舰模型 | 取决于兼容服务 | 文档说 `GPT-6 Astra / GPT-6.1 Sol` 要求 Responses |

顺带解释了为什么 schema 问题没被自动修掉：**Chat Completions 不会帮你规范化，DeepSeek 更不会。**

## 7.4 “内置工具在服务端执行”是什么意思？`tool_search` 是什么？

**当时的问题**：讲义说 web search、code interpreter、MCP 由平台跑，function tool 仍然是我执行；这和 Chat Completions 有什么不同？`tool_search` 又是做什么的？

**答案要点**：

判断标准只有一个：**这个工具由谁执行。**

| | function tool | built-in tool |
|---|---|---|
| 定义 | 你写的 JSON Schema | OpenAI 预置的 `type` |
| 例子 | `read_file`、`run_command` | `web_search`、`file_search`、`code_interpreter`、remote MCP |
| 模型输出 | `function_call`（有 `call_id` 等你回） | 内部 call item（`call_id: null`，已完成记录） |
| 谁执行 | 你的进程 | OpenAI 的服务器 |
| 需要几轮 HTTP | 至少 2 轮 | 通常 1 轮（服务端内部可能循环多次） |

Chat Completions 的 `tools[]` 里只认 `function`（和 `custom`），没有 `{"type":"web_search"}` 这种写法。官方迁移文档的原话是：*“With Chat Completions, you cannot use OpenAI-hosted tools natively and have to write your own tool integration.”*

唯一的“假例外”是 `web_search_options`：它不是工具，而是**专用搜索模型的开关**，模型总是会搜，不能自主决定是否搜，也不能只搜指定站点。

`tool_search` **不是搜互联网**，它搜的是**你自己声明的工具清单**，目的是把工具定义按需加载进模型上下文。解决两个问题：上下文膨胀（定义占输入 token，且每轮重发）和选择准确率下降（工具超过 30–50 个后明显变差）。

- 靠 `defer_loading: true` + `namespace` 实现。
- 新加载的工具追加到上下文**末尾**，以保护 prompt cache。
- 只在 Responses 可用，需要 `gpt-5.4+`。
- Chat Completions 只能客户端模拟：换 `tools` 列表 → prompt cache 失效、定义常驻、多一轮往返。工具少于 30 个时通常不值得。

**落到本项目**：7 个工具全是 function tool，全部在本地执行，所以 built-in tools 和 tool_search 现在都没有收益。`subagent_task` 其实是一个“自己实现的服务端工具”：用一个 `function_call` 换一次子 agent 的完整内部循环，只把摘要还回来——只是执行器是自己的代码，所以策略、预算、沙箱仍然生效。

## 7.5 MCP 对 harness 来说是不是就几个工具？模型怎么知道什么时候调用？

**当时的问题**：MCP 是不是在 `mcp` 文件夹里选工具？skill 有 description 写在上下文里，MCP 也是吗？

**答案要点**：

1. **MCP 是通道，不是工具本身**。一个 server 暴露几个工具，harness 就注册几个。它在本项目里的身份就是“普通 Tool”，所以对 policy / budget / trace 来说，确实只是“多出来的几个工具”。
2. **不存在“在 mcp 文件夹里选工具”这种运行时代码**。选择发生在两个完全不同的时刻：
   - **装配时**：YAML / 代码的 `enabled_tools` 白名单，决定哪些 schema 进 payload。
   - **调用时**：模型的 `tool_choice: "auto"`，决定这一轮调哪个、调不调。
   `mcp` 文件夹只是放 server 进程和配置；模型不知道也不关心 server 在哪、是本地 stdio 还是远端 HTTP。
3. **description 决定触发率，但写进 context ≠ 会被调用**。项目里有一条实测：原 system prompt 下 `retrieve_code` 在 280 次运行里被调用 0 次；只改 prompt 里那一行描述，才勉强到门槛（12 次中 6 次）。这个事实同时适用于 skill 和 MCP。
4. **成本结构不同**：skill 有渐进披露，索引很小；MCP 的 `tools/list` 是全量上报，协议没有“先给目录、按需拉详情”的原语。再加上 `request_size()` 里每多一个工具固定加 128 token 的协议开销（`src/runtime/window.py:43`），一个 MCP 工具的常驻成本大约是 1.5 个技能索引，而且不可懒加载。
5. 工程上三件事：白名单是必需品；工具多时做网关（`mcp_list_tools` + `mcp_call`）或按任务动态挂载；description 为“触发”而写，埋触发词和前提。

## 7.6 MCP server 调 `sampling/createMessage`，成本账本记在哪？

**当时的问题**：这句话我完全没懂，这和我的账本有什么关系？

**答案要点**：

1. `tools/call` 是**宿主 → server**；`sampling/createMessage` 是**server → 宿主**，方向反过来。server 自己没有 API Key，借用你的模型、花你的钱。
2. 这次模型调用**不经过 `AgentLoop`**，所以 `ModelBudgetLedger.reserve()` 看不见它。本项目 `reserve()` 全仓库只有一个调用点（`src/runtime/retry.py:155-165`），而 `RetryPolicy.execute()` 只被 `AgentLoop._call_llm()` 调用。
3. 要记三笔账，不是一笔：
   - **预留**：调用前，防超支。
   - **结算**：调用后，用 provider 真实 usage 换掉保守预留。
   - **归因**：这笔钱是哪个 server、哪个工具花的。
   只结算不预留，等于“事后看到账单，但拦不住刷卡”。
4. 最省事的正确实现：**把 `RetryPolicy` 复用成 sampling 执行器**。它的签名（`messages` / `tools` / `max_output_tokens`）和 sampling 参数几乎同构，直接复用就能白拿 reserve + settle + 重试 + deadline + trace。`cny_component` 改成 `mcp_sampling:<server>:<tool>` 即可归因。
5. 项目里已有先例：子 agent 强制要求 `share_parent_budget=true`，否则拒绝启用（`src/harness/factory.py:269-279`）。sampling 是同一类问题，只是入口在 MCP 侧，照这个先例做即可——不共享就 `raise`。

**这条对应问题台账里的 MCP 接入检查项，不是当前 bug（因为还没接 MCP）。**

## 7.7 为什么 `Sandbox` 管不住 MCP server / `run_command`？

**当时的问题**：是不是系统决定用 MCP，我就必须满足 server 的请求？为什么我的沙箱管不了它？

**答案要点**：

先区分三件事：

| 你想要的 | 能不能做到 | 靠什么 |
|---|---|---|
| 拒绝整个 server | ✅ | 配置里不挂它 |
| 拒绝某一次工具调用 | ✅ | 白名单 + adapter 层参数校验 |
| 限制 server 内部具体做了什么 | ❌（进程内沙箱） | 需要 OS / 容器隔离 |

原因和“是否同意”无关：**`Sandbox` 是一个函数调用，不是强制机制**。它只是路径解析函数（`src/policy/sandbox.py:33-58`），只有在工具**主动调用它**时才生效。全仓库 `sandbox.resolve` 的调用点只有 `files.py`、`patch.py`、`edit.py` 和 `session.py`。

关键事实：**`run_command` 不调用它**（`src/tools/command.py:198` 只设置 `cwd`），唯一的约束是 `CommandPolicy` 对命令行字符串做匹配。于是：

```powershell
python -c "print(open('C:/Users/Administrator/.ssh/id_rsa').read())"
```

命令字符串不含危险模式、`cwd` 在 workspace 里、`python` 在白名单里——三层检查全过，路径沙箱完全没被触发。

这不是 MCP 引入的问题，而是“进程内守卫”这个设计本身的边界。

**更关键的一个发现**：在 `docker_linux` 模式下，文件工具被替换成 `ContainerFileTool`（`src/harness/factory.py:211-213`），它**完全不读 `ctx.sandbox`**，路径校验换成容器内的另一份代码。也就是说：

- host 模式：`Sandbox` 生效，Docker 隔离不生效；
- Docker 模式：容器隔离生效，`Sandbox` 不生效。

**两套隔离是互斥的，不是叠加的。** 顺带一个配置陷阱：`policy.sandbox.deny_absolute_paths` 在 Docker 模式下静默失效——能写、能过校验、但不产生效果。

详细条目见问题台账的 I-10、I-11。

## 7.8 为什么 MCP 用 JSON-RPC 而不是 REST？

**当时的问题**：MCP 那套 JSON-RPC 协议我不懂；REST 不是更常见吗？

**答案要点**：

MCP 解决的是 **N 个客户端 × M 个能力 = N×M 个集成**的问题，把集成变成 N+M。选 JSON-RPC 2.0 的理由是几条硬需求：

1. **双向**。REST 只能客户端调服务端；MCP 里 server 可以反过来调 client（`sampling/createMessage` 借模型、`roots/list` 问工作目录、`elicitation/create` 问用户）。这是 REST 做不到的。
2. **单连接多路复用**。不需要 URL 路由，一个管道跑所有方法，`id` 用来配对请求和响应。
3. **有状态会话**。`initialize` 协商一次，之后共享能力声明。
4. **天然支持流式进度与取消**（`notifications/progress`、`notifications/cancelled`）。

和 FastAPI 的区别：FastAPI 是“把 Python 函数暴露成 HTTP 路由”，本质还是 REST 的“资源 + 动作”；JSON-RPC 不建模资源，只建模“方法 + 参数 + id”。至于 HTTP 连接上的“先后位置配对”，那说的是 HTTP/1.1 的请求-响应必须按顺序对应（没有 id 就无法乱序多路复用），这也是为什么 JSON-RPC 显式带 `id`。

## 7.9 这些问答暴露了哪些问题

把问答里“我原来理解错了”的地方，映射成项目里的具体条目：

| 问答 | 暴露的问题 | 台账 ID |
|---|---|---|
| 7.1 / 7.2 | 未开 strict；可选整型字段不接 `null`；一个 `null` 会让整批失败 | I-02、I-03 |
| 7.2 | `run_command` 的 `command` / `argv` 双可选，strict 与业务约束都靠自定义校验 | I-03 |
| 7.4 | `tool_choice` 硬编码 `auto`，无法强制/禁用工具 | I-09 |
| 7.5 | MCP 工具无懒加载；schema 常驻成本被低估 | I-12 |
| 7.6 | sampling 的模型调用会绕开账本（接入 MCP 前必须解决） | I-12 |
| 7.7 | `run_command` 不受 `Sandbox` 约束；Docker 模式下 `Sandbox` 与配置静默失效 | I-10、I-11 |

---

# 8. 自测：问题与参考答案

先自己写，再对照。每道题后面标了对应的章节。

## 8.1 为什么 OpenAI 的 `arguments` 是字符串，而 Anthropic 的 `input` 是对象？

**参考答案**：

这不是随意的格式差异，而是两家协议对“工具调用”的建模不同。

- OpenAI 把工具调用建模成**函数调用信封**：`function.arguments` 是“模型生成的 JSON 文本”，官方明确说它不保证合法、可能幻觉参数，要求应用自己解析和校验。字符串形态也方便流式：`arguments` 是按片段增量到达的，聚合就是字符串拼接（`src/llm/stream.py` 的 `ToolCallAccumulator` 正是这么做的）。
- Anthropic 把工具调用建模成**内容块**：`tool_use` 是 assistant content 数组里的一种 block，和 `text`、`thinking` 平级；`input` 是已经解析好的对象。SDK 在反序列化时完成解析，代价是流式聚合发生在块级别（`input_json_delta`）。

工程含义：

- OpenAI 侧必须把“JSON 解析失败”当成一等公民处理，不能默认 `arguments` 可用。
- Anthropic 侧仍然要校验 schema 和业务规则，因为“是对象”不等于“符合你的 schema”。
- 跨厂商抽象时，**不要**用“参数是 dict 还是 str”来区分；用适配器把两边都归一成内部结构，并在归一化时保留原始字符串，便于审计和重放。

对应章节：2.1、2.3。

## 8.2 模型一轮返回 3 个 tool call，其中第 2 个参数坏了。应该执行第 1、3 个吗？

**参考答案**：

没有唯一正确答案，但必须有明确规则，并且规则要能解释。

先问四个问题：

1. **这批里有没有写操作？** 有写操作时，优先“先全部校验、再执行”，避免半完成状态。本项目现在就是全有或全无，所以第 1、3 个也不会执行。
2. **第 1、3 个是否依赖第 2 个？** 模型没有声明依赖，无法从协议判断。默认应当假设“可能有依赖”，尤其在混合读写时。
3. **你希望模型看到什么？** 如果全部不执行，模型只看到 `batch_blocked`，信息量低，容易原样重试。如果只读调用照常执行，模型能拿到有效观察，但可能基于“第 2 个也会成功”的错误假设继续推理。
4. **副作用代价有多大？** 只读调用的错误执行成本低；写操作错误执行成本高。

一个可辩护的分层策略：

- **整批只读**：先校验全部；合法的照常执行，非法的返回自己的错误。这样模型能拿到最多有效信息，且没有副作用风险。
- **整批含写**：保持全有或全无（当前行为）。副作用前的完整性优先于信息量。
- **无论哪种**：每个 `call_id` 都必须有结果。OpenAI 是每条 `role:"tool"`；Anthropic 是同一条 user message 里的多个 `tool_result`，未执行的用 `is_error: true` 说明原因。

对应章节：3.3、3.4、4.4。

## 8.3 `finish_reason="length"` 且 tool_calls 非空，为什么不能执行？

**参考答案**：

因为“参数能解析”不等于“参数完整”。

`finish_reason=length` 表示模型在生成过程中撞到了 `max_tokens` 上限。这个截断可能发生在：

- JSON 中间 → `arguments` 不是合法 JSON，会被解析层拦住；
- JSON 已经闭合，但**字符串值被截短** → 参数是合法 JSON，schema 也可能通过，但语义缺了一截。

最危险的例子是 `write_file`：

```json
{"path": "a.py", "content": "def f():\n    return 1\n# 后面还有 200 行没写完"}
```

这是合法 JSON，schema 也通过，但写进去的是半个文件。如果这个文件覆盖了原文件，你就用一个“模型没写完”的结果破坏了工作区。

所以正确顺序是：**先判断响应是否完整，再决定要不要执行工具**。截断的响应应该：

- 不执行任何 tool call；
- 记录 `failure_reason=model_truncated` 或类似值；
- 可选地提高 `max_tokens` 重试一次，但前提是这次没有产生任何副作用；
- 在报告里单列“截断”，不要混进“模型失败”或“工具失败”。

Anthropic 的对应信号是 `stop_reason: max_tokens` 和 `model_context_window_exceeded`；Responses 有自己的 incomplete 状态。三者语义一致：**输出不完整，不能当成功。**

对应章节：5.1、5.4。

## 8.4 Anthropic 的 refusal 为什么不是 HTTP 错误？

**参考答案**：

因为 refusal 是**模型的安全分类器做的决定**，不是请求处理失败。

- 请求本身是合法的：认证通过、格式正确、模型可用。
- 模型评估后决定不生成内容，返回 HTTP 200，`stop_reason: "refusal"`，`stop_details` 里给出 category（如 `cyber`、`bio`、`frontier_llm`、`reasoning_extraction`、`general_harms`）和 explanation。
- `explanation` 的文本不稳定，官方明确说“展示而不是解析”。
- 某些 category 会在产生任何输出前就计费，某些不计费。

这带来三个工程后果：

1. **不能靠 HTTP 状态码判断拒绝**。必须在 200 响应里检查 `stop_reason`。
2. **不能盲目重试同一个模型同一个 prompt**。官方建议换 fallback 模型；`reasoning_extraction` 类例外，应该改 prompt。
3. **流式下可能部分输出后 refusal**，部分输出必须丢弃。

OpenAI 的对应概念是 assistant message 的 `refusal` 字段（string 或 null）。**注意**：有些资料说 refusal 也可能出现在 content 数组里（`{"type":"refusal"}`），这一点我在官方 Chat Completions 响应参考里没有找到确证，属于**未证实**；实现时以 `message.refusal` 为主，遇到数组 content 再单独处理。总之它不是 `finish_reason`，所以“只检查 finish_reason”在两家都会漏。

对应章节：2.1、5.1。

## 8.5 什么时候可以自动重放一个写操作？

**参考答案**：

只有当你能**证明“这次操作已经完成”或“这次操作一定没发生”**时，才可以自动重放；否则 `outcome_unknown` 是诚实的结果。

三种可接受的做法：

1. **幂等键**：写操作带唯一 id，服务端根据 id 去重。重放不会产生第二次副作用。适用于你自己控制的服务端。
2. **内容哈希对账**：执行前记录 before hash，执行后记录 after hash；恢复时如果文件 hash 等于 after，说明已完成，直接复用结果；如果等于 before，说明没发生，可以重试；两者都不是，说明被外部修改，停止。本项目的 `write_file` 走的是这条路（`src/runtime/session.py:302-323` 的 `replacement_proof` + `src/runtime/recovery.py:230-239` 的 `reconcile_file`）。
3. **可判定的前置条件**：操作本身设计成“只在状态 X 下执行”，恢复时先读状态。比如“追加到日志”不满足，“把字段从 A 改成 B”在能读到字段时满足。

不可接受的做法：

- 看到 intent 就重放。你不知道副作用有没有发生。
- 看到 result 缺失就当作失败并重试。可能已经写成功。
- 用“超时”推断“没执行”。超时只说明你没等到结果。

本项目的处理是正确的方向：`outcome_unknown` 不自动重放，只在有内容哈希证明时才确认完成。但它只对 `write_file` 有证明；`edit_file` / `search_replace` 没有，且被标成了幂等（见 8.8 与台账 I-04）。

对应章节：5.2、5.5。

## 8.6 strict 保证了什么，不保证什么？为什么可选参数要用 `null`？

**参考答案**：

保证：参数是合法 JSON、符合 schema 的类型/枚举/结构、没有多余字段。

不保证：工具选得对、参数语义正确（路径存在、搜索串唯一）、业务规则成立（`command` 与 `argv` 互斥）、不发生 refusal、不发生截断、模型没有编造一个“看起来合法”的值。

可选参数用 `null` 的原因：strict 要求所有 `properties` 都在 `required` 里，于是“省略 key”不能表达“可选”。可选性只能从**形状**挪到**值**：key 永远存在，值可以是 `null`。所以必须同时做两件事——把字段放进 `required`，并把 type 写成 `["integer","null"]`。

只做一半的后果：

- 只加 `required`：模型被迫编一个整数，语义从“可选”变成“强制”。
- 只加 `null`：schema 不合规，strict 请求被拒。

补充：这是 OpenAI 的实现约束，不是 JSON Schema 的普适规则。Anthropic 的 strict 允许字段不在 `required` 里，因为它编译自己的文法。

对应章节：2.7。

## 8.7 MCP 的 protocol error 和 tool execution error 为什么要分开？

**参考答案**：

因为**可恢复性不同**。

- **Protocol error**：JSON-RPC 层错误，例如未知工具、请求不满足 schema、服务器内部错误。模型通常无法通过“换个参数”修好，因为问题在请求结构或服务端，不在模型的知识里。把它回灌给模型，往往只会让它瞎猜或重复同样的错误调用。
- **Tool execution error**：`isError: true`，例如 API 失败、日期格式不对、值越界、业务规则拒绝。这些错误包含**可操作的反馈**，模型可以根据它调整参数、换工具或改变计划。

MCP 规范的原话大意是：tool execution errors 包含可操作反馈，模型可以用来自我修正；protocol errors 说明请求结构本身有问题，模型不太可能修好；客户端 SHOULD 把 execution errors 提供给模型。

这对应一个通用原则：**回灌“模型能改变的东西”，不要回灌“模型改变不了的东西”。** 传输层错误、协议层错误、权限错误，通常属于后者；参数错误、业务校验错误、文件不存在，属于前者。

对应章节：4.3。

## 8.8 为什么 `edit_file` 和 `search_replace` 标成 `IDEMPOTENT_WRITE` 是错的？

**参考答案**：

幂等的定义是：**同样输入执行多次，结果与执行一次相同**。

- `edit_file` 替换**第一个**匹配。第一次执行后，第一个匹配被替换；第二次执行时，第一个匹配可能变成了别的位置，或者 `old_string` 仍在文件里（如果 `new_string` 包含 `old_string`），于是再改一次。结果不同。
- `search_replace` 要求**唯一匹配**。第一次执行后，search 串可能消失（变成 replace），第二次直接失败；如果 replace 包含 search，第二次还会命中并再改一次。结果也不同。

所以它们既不是“重复执行无副作用”，也不是“结果可判定”。正确标注是 `NON_IDEMPOTENT`，或者实现 compare-and-swap：

1. 执行前记录文件 hash（before）；
2. 执行时校验 hash 未变；
3. 执行后记录 after hash；
4. 恢复时用 before/after 对账。

本项目只对 `write_file` 做了这套证明（`replacement_proof`），其他写工具没有。当前恢复逻辑会把未确认的操作标成 `outcome_unknown` 并且不自动重放——这是安全的方向；但 `side_effect` 标注会误导未来的重试/并行/熔断策略，所以仍然要修。

对应章节：3.4、5.5、台账 I-04。

---

# 9. 60 秒面试表述

> Tool calling 的协议层只负责“模型提出结构化调用、harness 回填 observation”，循环、并行、重试和副作用安全都在 harness。OpenAI Chat Completions 用嵌套 `function` schema、`assistant.tool_calls` 和 `role:"tool"`；Responses 改成扁平工具和 `function_call_output`，并且最新旗舰模型要求 Responses。Anthropic 用 `input_schema`、`tool_use`/`tool_result` 内容块，失败用 `is_error`，并行结果必须放在同一条 user message。我的项目是自建 Chat Completions 循环，强项是 schema 校验、沙箱、intent/result 持久化和 `outcome_unknown` 不重放；目前主要缺口是 `finish_reason`/refusal 没有进入失败路径、并行只停留在提示层、重试没有 `Retry-After` 和 jitter、部分写工具的幂等标注不准确。下一步先修正确性 gate，再考虑只读并行和 strict schema。

如果被追问“你怎么知道这些是缺口”，回答“我有一份问题台账，每条都带代码位置、影响、验证方式和当前状态”，然后打开 [AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md)。

---

# 10. 延伸阅读与版本边界

## 10.1 来源

- OpenAI：[Function calling](https://platform.openai.com/docs/guides/function-calling)、[Chat Completions API Reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)、[Error codes](https://platform.openai.com/docs/guides/error-codes)、[Migrate to the Responses API](https://developers.openai.com/api/docs/guides/migrate-to-responses)
- Anthropic：[Tool use overview](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/overview)、[Handle tool calls](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/handle-tool-calls)、[Parallel tool use](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/parallel-tool-use)、[Strict tool use](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/strict-tool-use)、[Define tools](https://docs.anthropic.com/en/docs/agents-and-tools/tool-use/define-tools)、[Stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons)、[Refusals](https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback)、[API errors](https://docs.anthropic.com/en/api/errors)
- MCP：[Tools specification 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- 项目：[HARNESS-START-HERE.zh-CN.md](HARNESS-START-HERE.zh-CN.md)、[问题台账](../AGENT-ISSUES.zh-CN.md)

## 10.2 版本边界

这份讲义会过期，至少有三个维度：

1. **模型要求**。`GPT-6 Astra / GPT-6.1 Sol` 要求 Responses 这件事，是 2026-11-22 抓取时的状态；模型迭代后可能变化。引用前重新核对。
2. **strict 支持的 JSON Schema 子集**。两家都会变。要开 `strict: true`，先查当前 “Supported schemas” 一节。
3. **本项目代码**。行号基于 commit `9cba0b2`。改代码后以函数名和问题台账为准；台账里每条都写了函数名，不依赖行号。

## 10.3 下一步

1. 先读 [AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md) 的 P0 部分，理解为什么这些是 P0。
2. 按台账的验证方式补测试；不要先改实现。
3. 再回读第 5 节和第 8 节，确认“截断/拒绝/未知结果”三者的处理顺序。
4. 如果之后要接 Responses 或 MCP，先读台账 I-12，把“成本、超时、错误、命名、分页”五件事在设计阶段定好。
