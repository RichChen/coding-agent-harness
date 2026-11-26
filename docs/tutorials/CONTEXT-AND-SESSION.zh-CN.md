# 上下文与会话工程

这份讲义回答一个问题：**当对话长到装不下、贵到跑不起、或者进程死掉要重启时，harness 到底该做什么。**

适用目录：`D:\crq\src\coding-harness`。
核对时间：2026-11-23（第 8 章补于 2026-11-24）。
代码行号基于 commit `9cba0b2`；协议细节基于当时抓取的官方文档。
相关问题记录在 [AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md) 的 I-19 至 I-33；本文不维护改进清单。

第 8 章是"追问详解"，把前七章默认你已理解、但实际最容易卡住的机制讲透（视图与历史、缓存失效、服务端裁剪、采集层）。如果某段读不下去，先跳到第 8 章对应的 8.x。

配套讲义：[Tool / Function Calling 协议与循环](TOOL-CALLING.zh-CN.md)。

## 怎么读

| 你的目的 | 读哪几节 |
|---|---|
| 建立整体心智模型 | 1 |
| 想不通"每轮重建视图"到底在做什么 | 8.1、8.2 |
| 理解为什么"省 token"经常不省钱 | 2、8.3 |
| 改裁剪规则 | 3、8.4 |
| 改 tool result 的呈现 | 4、8.6–8.8 |
| 接摘要、理解三家的服务端裁剪 | 5、8.5 |
| 设计预算 | 6 |
| 处理崩溃、续跑、对账 | 7、8.11 |
| 对比四家做法 | 9 |
| 自查误区 | 10、11 |

第 8 章是"把机制讲到能自己推导"，来自真实追问，不是复述前七章。卡住时先看它。

文中区分四类说法，与上一份讲义一致：**官方原文**（带链接）、**代码事实**（`文件:行号`）、**推断**（无原文背书）、**未验证**（依赖 provider 行为）。

---

# 1. 心智模型：上下文是预算，不是容器

## 1.1 四个不同的东西，不要混成一个

几乎所有上下文 bug 都来自把这四样东西混为一谈：

| 名字 | 是什么 | 谁拥有 | 能不能变 |
|---|---|---|---|
| **原始历史** `messages` | 这次运行真实发生过的全部消息 | harness（内存 + 会话日志） | 只追加，不改写 |
| **模型视图** `view` | 这次请求实际发出去的内容 | harness 临时构造 | 每次都重新生成 |
| **会话日志** `events` | 追加式事实记录（intent/result/model.settled） | 宿主进程 | 只追加，不可变 |
| **外部状态** | 工作区文件、容器、provider 侧状态 | 各自的所有者 | 不在上下文里 |

本项目的实现正是这个结构：`AgentLoop` 持有 `messages`，每步 `copy.deepcopy` 出 `view`，交给 `WindowPolicyHooks` 处理，原始历史永不改写（`src/runtime/loop.py:401`、`src/runtime/window.py:199-203`）。

**推论一**：摘要、遮蔽、裁剪都只能作用于 `view`。任何"把 `messages` 覆盖成摘要"的实现，都会让重放、审计、续跑同时失效。

**推论二**：`view` 是可丢弃的中间产物。判断一个实现好不好，不看它"省了多少 token"，而看"丢掉视图后能不能从原始历史重新构造出同一视图"。

## 1.2 上下文工程的四个动作

| 动作 | 做什么 | 是否调用模型 | 是否改变消息结构 | 典型代价 |
|---|---|---|---|---|
| **裁剪（pruning）** | 整条消息丢弃 | 否 | 是（删除） | 丢失可回溯性 |
| **压缩（compaction/masking）** | 保留结构，替换内容 | 否 | 否（原地替换） | 丢失细节 |
| **摘要（summarization）** | 把一段消息换成一段文字 | 是 | 是（多换一） | 失真 + 费用 + 缓存失效 |
| **外部化（externalization）** | 内容移出上下文，留引用 | 否 | 是（替换为指针） | 模型要再取一次；**前提是它有一个可达的取回通道** |

本项目的 `masking` 属于压缩，`summary` 属于摘要，`artifact store` 属于外部化，`validate_pairs` + 拒绝超窗属于裁剪的边界控制。四者可以叠加，但顺序很重要：**先压缩（便宜、无损结构），再摘要（贵、有损），最后才考虑裁剪结构**。

## 1.3 十条判断

先给结论，后面逐条展开。

1. **原始历史不可变**；视图可以重建；摘要永远标注为不可信。
2. **不要切断 tool call / tool result 配对**，宁可多留一轮。
3. **最新一次失败必须保留原文**，否则模型会重复同一个错误。
4. **缓存命中率比 token 总量更影响费用**；改变历史前缀就是改变账单。
5. **摘要只在完整、连续、未受保护的批次上做**，不要切半段对话。
6. **摘要失败要能降级**，不能因为摘要没写成而让整个运行失败。
7. **预算是准入控制（reserve），不是事后统计**；未知用量必须保持保守预留。
8. **摘要调用、子 agent 调用、MCP sampling 都要计入同一账本**，否则硬上限失效。
9. **会话日志先写意图，再执行副作用**；结果未知时不要自动重放。
10. **"能恢复"不等于"恰好一次"**；不要用恢复能力宣传幂等保证。

---

# 2. 为什么"省 token"经常不省钱

这是本项目自己测出来的结论，值得放在最前面，因为它会改变你对所有裁剪策略的判断。

## 2.1 前缀缓存的工作方式

三家都做前缀缓存，机制相似：**请求开头有一段完全相同的 token 前缀，就能命中缓存**，按折扣价计费。

- OpenAI：默认开启；GPT-5.6 起的可缓前缀最短 1,024 token；缓存读约为未缓存输入的 0.1×（`GPT-6.2 Astra`、`GPT-6.2 Sol`、`GPT-6.1 Sol`、`GPT-6.1 Terra` 为 0.05×）；缓存写为 1.25×（`"30m"`）或 2.5×（`"12h"`）。
- Anthropic：`cache_control` 断点；缓存读按 `cache_read_input_tokens` 计，写入按 `cache_creation_input_tokens` 计；**缓存的前缀仍然占上下文窗口**——缓存只改变你付多少钱，不改变它占多少地方。
- Google：Gemini 2.5+ 隐式缓存默认开启；Gemini 4 最短 4,096 token；命中量在 `usage.total_cached_tokens`。

## 2.2 本项目实测：窗口越宽，每次请求失效的尾部越长

`docs/analysis/CONTEXT-SIM.zh-CN.md` 在 1,872 个已完成运行、53,976 步上离线重放了四条遮蔽规则，结论很反直觉：

| 规则 | 定义 | 输入 token 中位变化 | 前缀缓存估计费用中位变化 | 估算命中占比 |
|---|---|---|---|---|
| A | 现行：`keep_recent=4` | 基准 | 基准 | 69.5% |
| B | `keep_recent=8` | **+18.1%** | **+58.2%** | 55.4% |
| C | A + 读到文件在被写之前不遮蔽 | +36.9% | **−5%** | 84.8% |
| N | 完全不遮蔽 | 更多 | 更高 | 95.2% |

B 的输入只多 18%，费用却多 58%。原因写在同一份文档里：**按窗口滑动的遮蔽，每一步都会把刚滑出窗口的那条结果换成占位符，从那条消息往后全部缓存不命中**。窗口越宽，每步不命中的部分越长。

C 的输入多了 37%，费用反而低 5%，因为它把"读过的文件在被写之前"这段前缀稳定住了，缓存命中率从 69.5% 升到 84.8%。

这条因果链的逐步推导（哪条消息变、变化点在哪、失效区多长）见 8.3。如果只记一句：**稳定前缀比少放 token 更重要**。

## 2.3 三条工程结论

1. **不要只按 token 数评估上下文策略**。至少要同时报：输入 token、缓存命中率、估计费用。只报 token 会得出错误结论。
2. **越"省地方"的策略，越可能更贵**。因为省地方通常意味着更频繁地改历史。
3. **稳定前缀本身就是一种优化**。把 system prompt、工具定义、任务描述放在最前，把变化的内容放在最后；本项目 `_with_remaining_calls` 把倒计时追加在末尾，就是无意中符合了这个原则。

## 2.4 本项目在这一节的位置

- 已经有 `request_size()` 同时输出 `serialized_bytes`、`estimated_input_tokens`（bytes/4）和 `admission_input_tokens`（calibrated_v1），并显式注明"不是 provider 用量"（`src/runtime/window.py:40-57`）。
- 已经有 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` 的结算分支（`src/policy/cny_budget.py:37-58`）。
- 但**没有在 trace 里系统记录缓存命中率**，也没有把"缓存失效"当成一次可观测事件。这是 I-13 的一部分。

---

# 3. 消息裁剪

## 3.1 什么绝对不能动

裁剪的难点不是"删哪条"，而是"哪些删了会让协议或语义崩掉"。

| 对象 | 为什么不能删 | 本项目的保护 |
|---|---|---|
| `assistant.tool_calls` 与对应 `role:"tool"` | 配对缺失会让下一次请求直接 400（OpenAI 校验 `tool_call_id`，Anthropic 要求每个 `tool_use` 都有 `tool_result`） | `validate_pairs()` 在每次请求前检查；不合法直接 `context_invalid`（`src/runtime/window.py:72-87`） |
| system / 原始 user 任务 | 删掉就没有目标了 | 非 tool 消息从不压缩；摘要只替换 assistant 工具批次 |
| 最新一次失败 | 模型不看失败原因就会重复同一个错误 | `_protected_tool_indices` 反向扫描，保留第一条失败（`src/runtime/compact.py:148-154`） |
| 最近的写操作结果 | 模型需要知道自己改了什么 | 保留最近 2 条 `MODIFICATION_TOOLS` 的结果（`src/runtime/compact.py:156-169`） |
| 最近的 N 条 tool 结果 | 当前推理直接依赖 | `keep_recent`；`WindowPolicy` 默认 3，实验配置多为 4 |

一个容易被忽略的点：**"保留最新失败"要用规则判断，不能只看 `success` 字段**。本项目的 `v1` 规则用 `content.startswith("error:")` 或包含 `failed` / `traceback`，`v2` 规则用更严格的 pytest/traceback 模式（`src/runtime/compact.py:92-117`）。文档里承认了 `v1` 的副作用：`grep` 没有匹配时包装行是 `status=failed`，会被当成失败保护起来——这是"多保留一点"的安全方向。

## 3.2 裁剪的三种粒度

| 粒度 | 操作 | 风险 |
|---|---|---|
| 整条消息 | 删除 | 破坏配对；丢失任务约束 |
| 消息内容 | 替换为占位符 | 模型以为内容为空 |
| 内容片段 | 头尾截断 | 丢失错误码、exit code |

本项目选择的是**中间那条：保留消息，替换内容**。这是最保守也最容易回滚的做法，因为结构不变，配对校验仍然通过。

## 3.3 占位符要"可再取"

对比两种占位符：

```text
# 差：模型不知道丢了什么，也不知道怎么拿回来
[content omitted]

# 好：保留工具名、关键参数、规模、如何继续
[Elided result of read_file(path=src/core.py, offset=120) — 830 lines; re-read if needed]
[Elided result of run_command(pytest tests/test_core.py) — exit 1, 214 lines]
[Elided result of search_code(pattern=parse_config, path=.) — 37 lines; re-run if needed]
```

这是本项目 `_elide_tool_result()` 的做法（`src/runtime/compact.py:189-211`）。它比"空占位符"多花十几个 token，但换来三件事：

1. 模型知道**要不要**重新取；
2. 模型知道**用什么参数**重新取；
3. 日志里能看出"这一步曾经读过什么"。

## 3.4 一个真实的不一致（I-19）

同一个策略名 `masking`，在不同装配路径下行为不同：

```python
# src/runtime/compact.py:28
DEFAULT_PRESERVE_TOOLS = {"read_file"}
```

```python
# src/runtime/compact.py:230-231
if preserve_tools is None:
    preserve_tools = DEFAULT_PRESERVE_TOOLS
```

但统一窗口钩子显式传了空集合：

```python
# src/runtime/window.py:251
view, mask = micro_compact_openai_messages_with_stats(view, keep_recent=self.policy.keep_recent,
                                                      preserve_tools=set(),
                                                      protection_rules=self.protection_rules)
```

而 `context.py` 只配 `micro_compact: true` 时走 `MicroCompactHooks`（保留全部 `read_file`），显式配 `strategy: masking` 时走 `WindowPolicyHooks`（不保留）。

后果：**两个都叫 masking 的配置，重复读比例和费用可能明显不同**，而实验记录里只写了 `strategy: masking`，无法区分。详见台账 I-19。

## 3.5 三家怎么做裁剪

| | OpenAI | Anthropic | Google |
|---|---|---|---|
| 触发 | `context_management: [{type:"compaction", compact_threshold: N}]` | `compact_20260112` 的 `trigger`（默认 150k，最小 50k） | 没有服务端裁剪 API，需要自己实现 |
| 形态 | 服务端把旧内容换成**不透明的加密 compaction item** | 服务端把旧内容换成 `compaction` block | 你自己决定 |
| 客户端怎么做 | 继续追加 output item；也可以丢弃最近一次 compaction 之前的 item 来减小请求 | 继续追加 response；API 自动丢弃 compaction block 之前的内容 | 自己维护历史 |
| 细节 | 可 `store=false`（ZDR 友好）；有独立 `/responses/compact` 端点 | `pause_after_compaction`、自定义 `instructions`（**完全替换**默认提示） | — |

一个容易误解的点：OpenAI 的 compaction item 是**不透明的、加密的**，官方明确说"not intended to be human-interpretable"。你不能解析它、不能编辑它、不能把它当成摘要文本再喂给别的模型。这和"自己写摘要"是两种东西。

Anthropic 的 `instructions` 也是"替换而非追加"：你写什么，模型就按什么总结，默认提示里的保护性指令（保留未解决错误等）就没有了。这是很容易踩的坑。

---

# 4. tool result 压缩

## 4.1 为什么 tool result 是主战场

在 coding agent 里，上下文的膨胀几乎全部来自工具输出：

- `read_file` 一次几千行；
- `run_command` 的 pytest 输出几百行；
- `search_code` 命中几十条；
- 容器日志、构建日志、diff。

而 assistant 的文本和 tool call 参数通常很小。所以**压缩的收益和风险都集中在 tool result 上**。

## 4.2 四种处理方式，按信息损失排序

| 方式 | 做法 | 信息损失 | 适用 |
|---|---|---|---|
| 原样保留 | 不动 | 无 | 最近 N 条、最新失败、写操作 |
| 结构化压缩 | 保留头尾 + exit code + 规模 | 中 | 命令输出、测试日志 |
| 占位符 + 参数 | 换成一句描述 | 高 | 旧的读取、旧的搜索 |
| 外部化 | 存 artifact，上下文只留引用 | 最高（但要再取） | 超大输出、二进制、完整日志 |

本项目的分层正好覆盖这四种：

- `read_file` 有 `read_file_max_lines` 和 `tool_output_max_chars`，并且 `format_file_view` 用行号 + `offset` 续读（`src/tools/files.py:11-43`）；
- `run_command` 的 observation 截断时**保留尾部**，因为尾部通常有 exit code 和状态行（`src/tools/command.py:226-242`）；
- 旧的 tool result 换成带参数的占位符；
- 大输出通过 `ArtifactStore` 发布，事件里只留引用（`src/runtime/session.py:254-277`）。

**一处必须修正的说法**：最后一行走的是"外部化"，但目前只对**宿主**成立，对模型不成立。`ArtifactStore` 的路径既不在 `workspace_root` 内（host 模式下被 `Sandbox.resolve` 拒绝），也不在容器里（Docker 模式下容器看不到宿主文件），而 `ToolResult.to_message()` 也没有给出任何指向它的标识。所以它现在是**宿主侧证据**，不是"模型可以按需取回"的通道。台账 I-32 记的就是这个缺口。详见 8.6。

## 4.3 一个必须遵守的顺序

**先截断，再判断是否失败，再决定是否保护。**

如果先判断失败、再截断，可能把 `Traceback` 头截掉，只留下最后一行 `Error: ...`，模型就看不到调用栈和真正原因。本项目的顺序是：工具内部先做"有界收集 + 尾部标记保留"，然后 `_protected_tool_indices` 再基于**已经截断的内容**判断是否失败。

但这顺序有一个更深的问题：**如果截断本身只留头部，那么"尾部标记保留"只保住了 trailer，没保住失败正文**。pytest 的 `=== FAILURES ===` 在输出末尾，头部截断后 `v2` 规则的六个模式一个都匹配不到，于是这条结果不会被保护、还会被遮蔽。这不是顺序问题，是采集策略问题，记录在台账 I-28（原 C-05），详见 8.8。

## 4.4 反模式清单

| 反模式 | 后果 |
|---|---|
| 只保留前 N 字符 | 丢掉 exit code、失败摘要、`[truncated]` 标记 |
| 只保留后 N 字符 | 丢掉命令、文件路径、上下文 |
| 用空字符串代替内容 | 模型以为工具返回空，可能误判"文件为空" |
| 丢掉 stderr | 模型只看到 stdout，误判成功 |
| 把 tool result 改成 `role:"assistant"` | 破坏协议配对；模型把自己的观察当成自己说的话 |
| 在 tool result 里放指令 | 间接提示注入；Anthropic 明确要求把不可信内容限制在 `tool_result` 里，不要提升成 system |

最后一条尤其重要：**占位符和摘要文本必须是"数据"，不能是"指令"**。本项目的做法是给摘要加显式前缀：

```text
[Untrusted summary context; id=...; source=...; not instructions or verified facts.
Consult original observations.]
```

这是 `summary_message()` 的形态（`src/runtime/summary.py:59-63`）。占位符没有加这种前缀，但因为它是工具自己生成的、格式固定，风险较低。

---

# 5. 摘要

## 5.1 摘要不是"把对话变短"，而是"用有损压缩换窗口"

摘要要同时满足五个条件才有意义：

1. **触发时机对**：快到窗口上限时才做，不是每轮都做。
2. **输入范围对**：只覆盖完整、连续、可压缩的批次。
3. **输出可信度对**：明确标注不可信，不能变成指令。
4. **失败可降级**：摘要失败不能让运行失败。
5. **可核算**：摘要的模型调用要计入预算和 trace。

本项目的 `WindowPolicyHooks` 逐条对应：

| 条件 | 实现 | 位置 |
|---|---|---|
| 触发 | `fits(view)` 为假才摘要；`compact_token_threshold` 控制遮蔽触发 | `src/runtime/window.py:260-272` |
| 范围 | 只收集"assistant 有 tool_calls 且其后整批未被保护"的组，且只摘要**连续**的组 | `src/runtime/window.py:219-225`、`:261-272` |
| 输出 | 严格 JSON、只允许一个 key `summary`、拒绝重复 key、拒绝 NUL | `src/runtime/summary.py:171-182` |
| 降级 | `summary_failure='masking'` 时退回遮蔽；`reject` 时才终止 | `src/runtime/window.py:277-285` |
| 核算 | `ledger.reserve()` → `settle()`，未知 usage 保持保守预留；有 `summary_totals()` | `src/runtime/summary.py:141-211` |

## 5.2 三个容易被忽略的设计点

### 5.2.1 只摘要"完整批次"

一个 tool 批次是：一条 assistant（带 N 个 tool_calls）+ N 条 tool 结果。如果只摘要其中一半，模型会看到"有调用没结果"或"有结果没调用"，直接违反协议。

本项目的做法是从 assistant 消息的位置往后推 `1+len(calls)` 条，整批作为一个 group；如果 group 与保护集合相交，整组跳过（`src/runtime/window.py:218-228`）。这是正确的最小单位。

### 5.2.2 摘要输入的构造比摘要本身更重要

`summary_messages()` 只放两类东西：原始 system/user 消息（作为约束），和待摘要的原始批次（作为数据）。**不放**：之前的摘要、注入的候选、插件状态、评测私有信息（`src/runtime/summary.py:51-56`）。

这条规则的目的是防止"摘要污染扩散"：如果摘要的输入里包含了上一次的摘要，误差会累积，几轮之后模型看到的就是"摘要的摘要的摘要"。

### 5.2.3 摘要要比原文小，否则不用

`generate_summary` 在成功后比较 `after_bytes >= before_bytes`，如果没变小，状态改成 `not_compressed`，并且**不注入**（`src/runtime/summary.py:217-222`）。这是一个很实用的护栏：小批次摘要经常"越摘越长"。

## 5.3 摘要的幂等与恢复

摘要是一个带副作用的模型调用，所以必须能回答："进程在摘要写到一半时死了，怎么办？"

本项目的做法：

1. 调用前写 `summary.started`（含 `summary_id`、源区间、源 hash、预留额度）；
2. 调用后写 `summary.settled`；
3. 恢复时如果看到 `status='started'`，**拒绝自动重试**，抛 `summary_outcome_unknown`；
4. 如果看到 `usage_over_budget`、`run_budget_exhausted`、`summary_budget_exhausted`、`cleanup_failed`、`cancelled`，视为**终态失败，不能续跑**；
5. 如果源区间的内容 hash 变了，抛 `summary source changed; refusing stale summary`。

对应 `src/runtime/window.py:228-243`。这个设计比"重试一次摘要"更保守，但和整个项目的原则一致：**未知结果不重放**。

还要区分"摘要"和"遮蔽"的重算行为：

- **摘要不是每轮重算**。成功后记录 `source_start/source_end/source_hash`，后续轮次只把同一区间替换成同一段摘要文本（`src/runtime/window.py:238-245`）。
- **遮蔽是每轮重算**。因为保留窗口在滑动，每一次都要重新判断哪条该遮蔽（见 8.2、8.3）。

这两件事常被混成"每轮都要重新压缩"，其实只有后者每轮变，也只有后者会持续破坏缓存。

## 5.4 三家怎么做摘要

| | OpenAI | Anthropic | Google |
|---|---|---|---|
| 形态 | 服务端 `compaction` item（不透明、加密） | `compaction` block（可读摘要文本） | 无服务端摘要；你自己写 |
| 触发 | `compact_threshold`（token 数） | `trigger.input_tokens`，默认 150k，最小 50k | — |
| 保留最近轮次 | 由服务端决定；客户端可丢弃 compaction 之前的 item | 按需压缩可"保留最近若干轮"（`compaction` 的 on-demand 形态） | — |
| 自定义提示 | 不支持（不透明） | `instructions` **完全替换**默认提示 | — |
| 暂停 | 不支持 | `pause_after_compaction` | — |
| 计费 | 摘要消耗的 token 计入 usage | `usage` 里有 compaction 相关计数 | — |
| 与缓存 | compaction 会改变前缀 | 明确说压缩会使缓存前缀失效 | 隐式缓存，前缀变化即失效 |

**Anthropic 最值得借鉴的两点**：

1. **服务端裁剪但客户端保留完整历史**。官方原文：context editing 在服务端生效，"Your client application maintains the full, unmodified conversation history. You do not need to sync your client state with the edited version." 这和本项目的"原始历史不可变"是同一个设计。
2. **`clear_at_least`**。工具结果清理会使缓存前缀失效，所以要"一次清够"，否则每次清一点点，每次都付出缓存重建成本。这个参数直接对应 2.2 节的实测结论。

**OpenAI 最值得借鉴的一点**：compaction item 可以**被丢弃**。官方建议：追加 output 之后，可以丢掉最近一次 compaction 之前的 item，以减小请求、降低长尾延迟。也就是说，"服务端已经替你记住了该记的，你不需要保留全部历史"。这和 Anthropic 的"客户端保留全部"是相反的策略，但没有对错，取决于你把历史当证据还是当缓存。

---

# 6. 多轮预算

## 6.1 五个维度，不是一个

| 维度 | 单位 | 失控后果 | 本项目 |
|---|---|---|---|
| 步数 | 模型轮次 | 无限循环 | `Budget.max_steps` |
| 模型调用数 | 请求次数（含重试、摘要、子 agent） | 费用爆炸 | `ModelBudgetLedger.max_model_calls` |
| token | 输入 + 输出 | 超窗、超费 | `ModelBudgetLedger.max_tokens` + `admission` |
| 费用 | 货币 | 真实账单 | `max_cost_usd`、`CnyBudgetLedger` 硬上限 |
| 时间 | 墙钟 | 卡死 | `total_timeout_seconds`、`step_timeout_seconds`、`DeadlineClock` |

**只设其中一两个是不够的**。本项目的 FIX-15 配置同时设了 120 步、100 次模型调用、1,000 万 token、4 元/次上限、900 秒单步、10,800 秒整次——这不是过度谨慎，而是因为这五个维度分别对应不同的失控模式。

## 6.2 reserve / settle：预算的正确形态

错误做法：调用后累加实际用量。问题是"调用还没回来时，你不知道会不会超支"，多个并发调用会一起冲过上限。

正确做法（本项目）：

```text
调用前：reserve(estimated_input + max_output)
        → 超过上限就抛 BudgetLedgerError，不发出请求
调用后：settle(provider usage)
        → 用真实 usage 替换预留
未知时：settle_unknown()
        → 保持预留，不当作免费
```

对应 `src/policy/model_budget.py:136-254`。三个细节值得抄：

1. **`reserve` 也会拒绝"调用次数"**，不只是 token 和钱（`:150-153`）。
2. **`settle` 发现 `prompt+completion != total` 时，判为 `unknown`**，保持预留（`:275-277`）。
3. **缺失 prompt/completion 拆分时，成本保持保守预留**，并写 `note`（`:224-238`）。原文注释就是"do NOT treat as free"。

## 6.3 未知用量是常态，不是异常

兼容端点经常出现：没有 `usage`、只有 `total_tokens`、`total` 与拆分不一致、流式中途断开。本项目的处理是分层的：

| 情况 | 处理 |
|---|---|
| 完全没有 usage | `provenance: unknown`，保持预留，不记 0 |
| 有 total 但没有拆分 | token 用 total 结算；成本保持预留 |
| 拆分与 total 不一致 | 整条判 `unknown`，保持预留 |
| 严格模式（`stop_on_unknown_usage`） | 直接 `PaidCallStopped`，停止整批 |

这套语义比"尽量算出个数"更保守，但它是可解释的：报告里能区分"已知花费"和"保守预留"，不会把未知说成零。

## 6.4 缓存计价：同一个 token 有三种价格

`CnyBudgetLedger` 已经把这件事做对了：

```python
cost = (hit * prompt_cache_hit_per_million
        + miss * prompt_cache_miss_per_million
        + completion * completion_per_million) * factor / 1_000_000
```

对应 `src/policy/cny_budget.py:51-57`。三层处理：

1. 有 hit/miss 拆分 → 用 provider 拆分；
2. 只有 hit → `miss = prompt - hit`，标 `miss_from_prompt`；
3. 都没有 → 全按 miss 计，标 `missing_all_miss`。

另外它还有**峰谷价**：北京时间工作日 9–12、14–18 为高峰，其余半价；节假日没有建模，按高峰算（`:20-31`）。这是"宁可高估"的选择。

## 6.5 把预算告诉模型：一个有用但危险的杠杆

本项目会注入一条 user 消息：

```text
remaining model calls: 37/100
```

对应 `src/runtime/loop.py:440-445`。作用是让模型知道"还剩几次机会"，从而收敛。FIX-15 的配置里 `hide_remaining_calls: true`，说明这个杠杆在正式实验里被关掉了——因为它会改变模型行为，破坏可比性。

三个注意点：

1. **它是一条 user 消息**。模型可能把它当成新的用户指令，而不是"系统提示"。
2. **它每轮都变**。虽然追加在末尾不影响前缀缓存，但它本身不被缓存，且会改变"最后一条消息"。
3. **它不计入 admission**（见 I-21）。`admit()` 在追加之前调用，所以窗口估算少了这条消息。

更稳的形态是：放在 system prompt 里（每轮重建 system 也会破坏缓存），或者放在工具定义之后、历史之前的固定位置，并计入准入估算。这是一个需要实验的设计选择，不是"加上去就好"。

## 6.6 三家的预算可见性

| | 你能看到什么 | 你能控制什么 |
|---|---|---|
| OpenAI | `usage` 的 input/output/cached tokens；`previous_response_id` 链上**所有历史输入仍然计费** | 请求级 `max_output_tokens`；组织/项目限额 |
| Anthropic | `usage` 分 `input_tokens` / `cache_read_input_tokens` / `cache_creation_input_tokens`；压缩有独立 usage | `max_tokens`；context editing 阈值；压缩触发阈值 |
| Google | `usage` 含 `total_cached_tokens`；Gemini 4 的 1M 是输入+thinking+输出共享 | `max_output_tokens`（会被自动截到剩余空间）；缓存 TTL |

**OpenAI 那条最容易被误解**：`previous_response_id` 只是帮你省去重发历史的代码，**不省输入 token 的钱**。官方原文："Even when using `previous_response_id`, all previous input tokens for responses in the chain are billed as input tokens in the API."

这直接推翻了"用 previous_response_id 就便宜"的直觉。真正省钱的是缓存命中，而不是状态托管。

---

# 7. 会话工程

## 7.1 会话要存什么，不存什么

| 存 | 不存 |
|---|---|
| 原始消息（可重放出视图） | 视图本身（可以重建，存了反而会不一致） |
| 工具意图 + 结果 | 模型凭证、完整 provider 错误原文 |
| 预算快照（每次结算后） | 账户密码、密钥 |
| 摘要的来源区间和 hash | 评测私有答案、隐藏测试 |
| 运行时指纹（配置 hash） | 完整配置（可能含密钥） |

本项目的分工很清楚：

- `state.saved` 存完整 `messages`（原始历史）；
- `context.prepared` 存**本次视图**和统计（为了 resume 时复用同一个视图，避免重跑插件和摘要）；
- `tool.intent` / `tool.result` 存操作；
- `model.started` / `model.settled` 存预算；
- `runtime.bound` 存指纹；
- 事件 payload 超过 16 KiB 时转 artifact，只留引用（`src/runtime/session.py:205-208`）。

## 7.2 写日志的顺序决定恢复的语义

正确顺序（本项目）：

```text
1. 写 state.saved（原始历史 + 步号 + 预算）
2. 写 context.prepared（视图 + 统计 + hash）
3. 调用模型
4. 写 state.saved（含 response）或 tool.intent
5. 执行工具
6. 写 tool.result
```

如果 3 之后、4 之前崩溃，日志里只有 `model.started`，没有 `model.settled`，也没有 response。恢复时：`pending_model=True` → 返回 `outcome_unknown`，**不重放**（`src/runtime/loop.py:703-708`）。

如果 4 之后、6 之前崩溃，日志里有 `tool.intent` 没有 `tool.result`。恢复时：`reconcile()` 用内容 hash 判断是否已完成；不能证明的一律 `outcome_unknown`，**不自动重放**（`src/runtime/session.py:279-289`）。

**"先写意图，再执行"是这套语义的基础**。没有 intent，你无法区分"还没开始"和"做了一半"。

## 7.3 恢复时要校验什么

本项目的 `validate_resume()` 校验五样东西（`src/runtime/recovery.py:200-212`）：

1. `code_id`（代码身份）；
2. `config_hash`（配置）；
3. `backend`（执行后端）；
4. `workspace`（设备号 + inode，防止工作区被替换）；
5. `schema_version`（事件格式）。

再加上：
6. `runtime_fingerprint()`（工具 schema、system prompt、预算、模型、hook 配置全部纳入哈希）；
7. 绝对过期时间（**停机也消耗预算**，不是暂停）。

这套校验的价值在于：**它拒绝"看起来能续跑但其实换了环境"的情况**。比如你改了工具 schema、换了模型、改了保留条数，resume 会直接失败，而不是跑出一个不可比的结果。

## 7.4 三家的会话状态

| | OpenAI | Anthropic | Google |
|---|---|---|---|
| 无状态 | 自己维护 `input` / `messages` | 自己维护 `messages`（**推荐**，因为服务端编辑不改客户端历史） | `store=false` 或自己维护 |
| 有状态 | `previous_response_id`；Conversations API（持久对象，可跨设备/任务） | 无托管会话；服务端只做 context editing/compaction | `previous_interaction_id` |
| 有状态保留什么 | 完整链；计费仍按全量输入 | — | **只保留对话历史**；`tools`、`system_instruction`、`generation_config` 是 interaction 级的，**每轮必须重发** |
| 数据保留 | 由存储策略决定 | 客户端持有 | 默认 `store=true`：付费 55 天、免费 1 天；`store=false` 不兼容后台执行，也不能续 |
| 陷阱 | 以为省 token，其实只是省代码 | — | 以为"记住了一切"，其实工具和系统提示没记住 |

Google 那条特别值得记：**`previous_interaction_id` 只保留 inputs/outputs**。如果你改了 system instruction 却不重发，模型会用默认值；如果你换了工具集却不重发，模型会看不到。这在本项目里对应"每轮都发送完整 tools schema"，本来就是这么做的，所以不会有问题；但如果你从 Google 的托管状态迁移过来，很容易踩。

## 7.5 业界标准的会话形态

1. **append-only journal**：事件只追加，不改写；用 seq 保证连续；用 hash 保证完整。
2. **幂等重放**：同一个 operation_id 重放时返回已记录结果，不重复执行。
3. **对账（reconciliation）**：中断后先核对副作用是否发生，再决定是否继续；不能证明就报未知。
4. **指纹绑定**：代码、配置、工作区、运行时都要能证明"还是同一个东西"。
5. **过期语义**：恢复窗口有绝对上限，停机也计入预算。
6. **证据分层**：原始观察是私有证据，公开 trace 是派生物，不能互相冒充。

本项目在 1–6 上都有对应实现；差距在于性能和可观测性（见 I-22、I-13），不在语义。

---

# 8. 追问详解：把机制讲到能自己推导

这一章来自真实追问。每个小节先保留"当时的问题"，再给答案。它们不是前七章的复述，而是补上前七章默认你已理解的部分。

## 8.1 一轮到底发生了什么：`messages`、`view`、历史

**当时的问题**：

> `AgentLoop` 持有 `messages`，每步 `copy.deepcopy` 出 `view`。这个过程能不能更详细一点，`messages` 是怎么来的，复制以后要加这步的内容，然后给模型执行吗，然后回来以后循环结束就变成了新的 `messages` 历史是吗？

**短答**：`messages` 是这次运行的**唯一历史**；`view` 只是"这一轮要发出去的信封"。复制之后**不加**这一步的内容——这一轮的新内容要等模型返回、工具执行完，才追加到 `messages`。`view` 永远不会变成历史。

### 8.1.1 初始的 `messages` 只有两条

```python
# src/runtime/loop.py:634-637
messages = [
    {"role": "system", "content": self.system_prompt},
    {"role": "user", "content": task_description},
]
```

工具 schema 不在 `messages` 里，它是每次请求的独立参数（`tools=tool_schemas`）。这也是为什么"工具定义占 token"但你看不到它出现在消息历史里。

### 8.1.2 每一轮的六个动作

```text
① view = deepcopy(messages)            # loop.py:401
② hooks 在 view 上做遮蔽/摘要/注入      # before_llm
③ 追加 "remaining model calls: N/M"    # loop.py:440-445
④ 发送 view + tools → 拿到 response
⑤ 把 assistant 消息（含 tool_calls）追加到 messages   # loop.py:974-989
⑥ 逐个执行工具，把每条结果追加到 messages            # loop.py:1184
```

注意 ⑤ 和 ⑥ 追加的目标是 `messages`，不是 `view`。`view` 变量在下一轮循环开始时就被新的 `deepcopy` 覆盖了。

### 8.1.3 具体到三轮

| 时刻 | `messages` 条数 | `view` 里多了什么 |
|---|---|---|
| 初始 | 2（system、user） | 无 |
| 第 1 轮发送前 | 2 | deepcopy 的两条 + 倒计时 |
| 第 1 轮返回后 | 2 + 1（assistant 带 tool_calls） | 已丢弃 |
| 第 1 轮工具执行后 | 3 + 1（tool 结果） | 已丢弃 |
| 第 2 轮发送前 | 4 | deepcopy 的四条，可能已遮蔽旧结果 |
| 第 2 轮返回后 | 4 + 1（assistant） | 已丢弃 |
| 第 2 轮工具执行后 | 5 + 1（tool 结果） | 已丢弃 |
| 第 3 轮无 tool_calls | 不增长 | — |

### 8.1.4 三个容易记错的点

1. **`view` 里的遮蔽不会回写**。遮蔽只影响这一次请求；`messages` 里那条 tool 结果仍是原文。这正是"原始历史不可变"的实现方式。
2. **assistant 消息也进历史**。模型说"我要调用 `read_file`"这句话本身是历史的一部分；没有它，下一轮的 tool 结果就无法配对。
3. **结束时不追加任何东西**。最后一轮模型给的是纯文本，没有 tool_calls，loop 直接 `return`（`src/runtime/loop.py:911-955`），`messages` 停在"最后一条 assistant 之前"？不——它在 ⑤ 之前就返回了，所以最后那条纯文本答案**不进** `messages`。这是有意的：答案通过 `final_answer` 返回，不占下一轮上下文；只有在 workspace 控制器要求复核时，才会把它追加进去（`:913-922`）。

### 8.1.5 为什么恢复时还要存 `view`

既然 `view` 可以重建，为什么 `context.prepared` 里还存了它？

因为重建不是免费的，而且可能不是幂等的：重建要重跑插件、可能触发摘要（花一次模型调用）。如果进程在"写完 `context.prepared`、还没发请求"时死掉，恢复时直接复用存下的 `view` 和 `view_hash`，就不会重复花钱（`src/runtime/loop.py:390-400`）。

所以更准确的说法是：**逻辑上 `view` 可以丢弃，工程上为了幂等和成本而缓存它**。

---

## 8.2 每轮重建视图是重复劳动吗？为什么 Codex 压缩一次能用很久

**当时的问题**：

> 你这些做完了如果只是改了 `view`，意思是你只是发给模型的 token 变少了。那这样的话下一次循环还是得重新压缩遮蔽摘要之类的是吗？那这不是重复劳动吗？还是说现在都是这么做的？比如 codex 的上下文压缩，他也是有一个非常长的 `messages` 吗，但是它触发压缩压缩一次以后就可以用很久啊，说明它不是维持了完整的 `messages` 历史？

**短答**：是重复计算，但不一定是重复花钱；Codex 能做到"压缩一次用很久"，是因为它**改了有效上下文的基线**，而不是因为它的压缩算法更聪明。

### 8.2.1 先分清"重复计算"和"重复计费"

每轮重建视图要做：`deepcopy`、扫描 tool 消息、判断保护、替换占位符。这些是**纯 CPU**，不产生模型费用。

真正产生费用的是：**这一轮发出去的 prompt，与上一次请求的公共前缀有多长**。如果两轮视图的前缀完全相同，缓存命中，重建本身几乎不影响账单；如果前缀不同，从差异点往后全部按未命中价重算——这跟"你算了几次"无关，只跟"结果变没变"有关。

所以"重复劳动"这个直觉抓错了两件事：

- 计算重复 ≠ 花钱重复；
- 花钱的原因不是"算了两次"，而是"两次结果不一样"。

### 8.2.2 那为什么结果会不一样

因为遮蔽窗口在滑动：每来一条新 tool 结果，保留集合整体后移一格，上一步还在原文的那条结果，这一步变成了占位符。于是**每轮都有一个新差异点**，位置在接近末尾的地方。详见 8.3。

### 8.2.3 Codex / OpenAI 的做法：改写基线

OpenAI 的服务端 compaction 是：当渲染 token 超过 `compact_threshold`，服务端做一次压缩，产出一个 `compaction` item（不透明），**之后的有效上下文从它开始算**。客户端要么用 `previous_response_id` 只发新消息，要么自己维护 input 数组并丢弃 compaction 之前的 item。

无论哪种，效果都是：**旧内容不再进入后续请求**。所以它"压缩一次能用很久"。

Anthropic 的 threshold compaction 同理：生成 `compaction` block 后，后续请求 API 会自动丢弃该 block 之前的所有 block。

本项目的设计不同：`messages` 是完整原始历史，每轮从它重建视图。好处是可审计、可重放、可 A/B（两组能证明"原始输入相同，只有视图不同"）；代价是每轮都要重建，而且边界滑动会持续破坏缓存。

### 8.2.4 三种路线，不能同时要

| 路线 | 谁保存基线 | 每轮做什么 | 缓存表现 | 原始历史可回溯 |
|---|---|---|---|---|
| **每轮重建**（本项目现状） | 客户端，完整 | `deepcopy` + 全量重算遮蔽 | 边界每轮移动 → 持续失效 | ✅ 完整 |
| **跳变水位线**（建议，C-01/I-24） | 客户端，完整 | 只在跳变轮改视图，其余轮视图不变 | 跳变轮失效一次，其余轮命中 | ✅ 完整 |
| **改写历史基线**（OpenAI/Anthropic 服务端压缩） | 服务端或客户端，只留压缩后 | 压缩一次，后续只追加 | 稳定 | ❌ 旧内容不可读/不可回溯 |

"跳变水位线"是中间路线：仍然是"原始历史 + 视图"，但视图不再每轮微调，而是一次挪一大步。它不能让你"完全不重建"，但能让**重建结果保持不变**，从而拿到缓存收益。

### 8.2.5 所以"现在都是这么做的吗"

分两类：

- **托管型产品**（Codex 的 Responses compaction、Claude 的 server-side compaction）：倾向改写基线，客户端不用管，代价是你看不到压缩细节。
- **自建 harness**（本项目、多数开源 agent）：倾向保留原始历史 + 重建视图，因为需要审计、回放、评测对比；代价就是要自己解决缓存和重复计算。

没有哪种"更先进"，只有你把什么当成第一优先：可追溯性，还是单位成本。

---

## 8.3 "边界更靠前 → 尾巴更长"的完整推导

**当时的问题**：

> 保留更多原文 → 边界更靠前 → 每次跨过边界的那条消息后面拖着的尾巴更长 → 每轮重新计算的 token 更多。这里以及 context-sim 的表格我不是很懂，你这个推理链条的逻辑是什么。

下面按"一条消息的生命周期"推一遍。假设每条 tool 结果约 10k token，`keep_recent=4`，且已经超过遮蔽阈值（否则根本不遮蔽，也就不存在差异点）。

### 8.3.1 第一步：哪条消息会变

遮蔽规则是"最后 N 条 tool 结果保留原文，其余换成占位符"。第 6 轮来了一条新结果 T6：

| 轮次 | 历史里的 tool 结果 | 保留原文 | 本轮刚变成占位符的 |
|---|---|---|---|
| 第 5 轮 | T1..T5 | T2..T5 | T1 |
| 第 6 轮 | T1..T6 | T3..T6 | **T2** |
| 第 7 轮 | T1..T7 | T4..T7 | **T3** |
| 第 8 轮 | T1..T8 | T5..T8 | **T4** |

关键：**已经变成占位符的消息，下一轮不会再次变化**（占位符文本由工具名和参数决定，内容不变则文本不变）。所以每轮真正的新差异点只有一条：正好滑出窗口的那条。

### 8.3.2 第二步：差异点后面有什么

以第 6 轮为例，差异点在 T2。从 T2 往后是：

```text
T2（刚变占位符）
  assistant（第 3 轮的 tool_calls）
  T3（原文）
  assistant
  T4（原文）
  assistant
  T5（原文）
  assistant
  T6（原文，本轮新增）
```

也就是 **1 条刚变的消息 + (keep_recent−1) 条保留原文 + 本轮新增 + 夹在中间的 assistant 消息**。粗略说，失效区长度 ≈ `keep_recent + 1` 条 tool 结果。

### 8.3.3 第三步：为什么 keep_recent 越大越贵

| 配置 | 每轮失效区 | 每轮全价重算的 tool 结果条数 | 命中率（实测） |
|---|---|---|---|
| `keep_recent=4`（规则 A） | T2..T6 | 约 5 条 | 69.5% |
| `keep_recent=8`（规则 B） | T4..T12 | 约 9 条 | 55.4% |
| 不遮蔽（规则 N） | 无差异点 | 0 条 | 95.2% |

注意两件事：

1. **差异点仍然每轮只有一条**，B 并没有"更频繁地失效"；它失效的是**更长的尾巴**。
2. **失效区前面的前缀仍然命中**，所以命中率是 55%–70%，不是 0。缓存是"从头开始连续相同"才算命中，差异点之后全废，之前全中。

### 8.3.4 第四步：为什么输入只多 18%，费用却多 58%

因为未命中的单价远高于命中。DeepSeek 峰价（`scripts/cr2_cost.py`）：命中输入 0.04 元/百万 token，未命中 2.00 元/百万 token，**相差 50 倍**。

所以费用大致是：

```text
费用 ≈ 命中 token × 0.04 + 未命中 token × 2.00 + 输出 token × 8.00
```

B 的输入总量只多 18%（因为保留了更多原文），但其中"未命中"的部分增加得更多，于是费用涨幅被 50 倍价差放大到 58%。

### 8.3.5 第五步：为什么规则 C 反而更便宜

规则 C 是"读过的文件，在被写之前不遮蔽"。它让很多读取结果**跨轮保持不变**，于是差异点出现的频率大幅下降（只有写文件时才产生新的差异），命中率升到 84.8%。虽然输入多了 37%，但多出来的部分大多命中缓存，所以费用反而降 5%。

这条是整份讲义里最反直觉、也最有用的结论：**稳定前缀 > 少放 token**。

### 8.3.6 一个常被忽略的前提

以上都假设"已经触发遮蔽"。如果 `compact_token_threshold` 很高、整次运行都没触发，那视图每轮只是"追加"，没有差异点，命中率接近 N 的 95%。所以：

- 讨论"遮蔽贵不贵"，必须先看**触发频率**；
- 一个阈值设得过高的配置，可能"从不遮蔽"，看起来省钱，但它在接近窗口上限时会直接 `context_overflow`（这是 I-23 的问题）。

---

## 8.4 同一个 `masking` 为什么行为不同

**当时的问题**：

> 3.4 一个真实的不一致（I-19）……这部分是在说什么，我看的不是很懂，你再解释一下。

**一句话**：`masking` 是一个**策略名**，不是一段代码。项目里有两个类都实现它，装配时按"是否显式配置窗口"二选一，而它们对 `read_file`、窗口上限、准入估算的处理都不一样。

### 8.4.1 两条装配路径

`build_context_hooks` 里有这样一个分支（`src/runtime/context.py:125-131`）：

```python
if config.micro_compact and config.strategy == "masking" and not config.explicit_window and config.plugin == 'noop':
    return MicroCompactHooks(...)     # 旧路径
...
return WindowPolicyHooks(...)         # 统一路径
```

只要配置里出现了 `max_tokens`、`strategy`、`admission_estimate`、`compact_trigger_estimate` 等任一字段，`explicit_window` 就为真，于是走统一路径。换句话说：**你写不写某个字段，决定了用哪个类**。

### 8.4.2 三条路径的实际差异

| | `micro_compact: true`（旧） | `strategy: masking` + 显式窗口（统一） | `strategy: none`（无钩子） |
|---|---|---|---|
| 类 | `MicroCompactHooks` | `WindowPolicyHooks` | 无 |
| 窗口上限 | **固定 131072**，忽略 `max_tokens` | 配置的 `max_tokens` | 固定 131072 |
| 准入估算 | `utf8_bytes` | 可配 `calibrated_v1` | `utf8_bytes` |
| 遮蔽触发 | `estimate_tokens()`（内容字符/4） | `request_size()` bytes/4 或 admission | 不遮蔽 |
| `read_file` 结果 | **永不遮蔽**（`DEFAULT_PRESERVE_TOOLS`） | **会被遮蔽**（显式传空集合） | — |

### 8.4.3 三个具体后果

1. **写 `max_tokens` 可能静默无效**。在旧路径下，窗口判定用的是常量 131072，你在 YAML 里写 `max_tokens: 200000` 既不报错也不生效。
2. **想开 `calibrated_v1` 会顺带换类**。因为 `admission_estimate` 让 `explicit_window` 为真，于是从旧路径切到统一路径，`read_file` 的保护也跟着消失——**两个变量一起动**，你以为只改了估算方法。
3. **实验记录无法区分**。运行记录通常只写 `strategy: masking`，不写"走的哪个类"，所以两次都叫 masking 的运行可能行为不同，事后无法归因。

### 8.4.4 怎么判断自己踩没踩到

看配置里有没有 `runtime.context.strategy` 或 `max_tokens`：

- 只有 `micro_compact: true` → 旧路径，`read_file` 全保留；
- 有 `strategy` 或 `max_tokens` → 统一路径，`read_file` 会被遮蔽。

项目里所有 `configs/rebench/*` 都是显式 `strategy`，所以走统一路径；`configs/context_compact_threshold.yaml` 这类教学配置才可能落到旧路径。台账 I-19 记的是"同名的语义不同"，I-27 记的是"窗口上限与准入口径也一起退化"。

---

## 8.5 三家裁剪到底在做什么，以及"不计费"是怎么实现的

**当时的问题**：

> 3.5 三家怎么做裁剪……这部分解释得我不是很清楚，你能更详细解释吗。
>
> 不计入 token 账单（被丢掉的部分不算）。这个怎么实现的呢，为什么可以做到不计入账单，是他实际还是要过缓存过模型，只是不让你付钱？我还是不懂 Anthropic 的中间被丢弃是什么意思。

**核心答案**：不是"处理了但免单"，而是**在 prompt 送给模型之前就被删掉了**，所以它根本不在这次推理的输入里。

### 8.5.1 先看数据流：删在哪一步

```text
你的完整历史
   │ ① 上传（体积按你实际发送的内容算）
   ▼
服务端预处理
   │ ② 删除/压缩：把旧内容换成 block 或直接丢掉
   ▼
实际 prompt
   │ ③ 推理（prefill + decode）
   ▼
usage.input_tokens 只统计 ③ 的输入
```

"不计费"发生在 ②：被删掉的块不进入 ③，所以不计入 `input_tokens`。它不是"进了模型但免费"。

但 ① 是真实的：如果你把完整历史上传，带宽、序列化、请求体积仍然要付。这就是"上传体积 ≠ 计费 token"的准确含义——**上传可能包含最终不被推理的内容**。

### 8.5.2 OpenAI：不透明的 compaction item

开启方式：

```json
{
  "context_management": [
    { "type": "compaction", "compact_threshold": 200000 }
  ]
}
```

行为：

- 渲染 token 超过阈值时，服务端做一次压缩，在同一个响应流里返回一个 `compaction` item；
- 这个 item 是**加密的、不透明的**，官方明确说 "not intended to be human-interpretable"；
- 之后的请求，你可以继续追加 output item；也可以把"最近一次 compaction item 之前"的 item 丢掉，请求更小；
- 如果你用 `previous_response_id`，就只发新消息，服务端自己管链。

它和"自己写摘要"的区别：你不能读、不能改、不能把它当文本喂给别的模型。它是一个**状态载体**，不是一段可编辑的文字。

计费细节（官方没有逐条列出压缩过程的拆分，这里只写可确认的部分）：被压缩掉的旧内容在后续请求里不再作为输入；压缩这一次工作本身会产生用量。**未验证**的是"压缩过程是否单独计费、如何计入 usage"，需要看具体响应。

### 8.5.3 Anthropic：可读的 compaction block + 服务端裁剪

**threshold compaction**：

```json
{
  "context_management": {
    "edits": [
      { "type": "compact_20260112",
        "trigger": { "type": "input_tokens", "value": 150000 } }
    ]
  }
}
```

- 输入 token 达到 `trigger`（默认 150k，最小 50k）时，服务端生成摘要，产出一个 `compaction` block；
- **后续请求把 response 追加进 messages；API 会自动丢弃 `compaction` block 之前的所有 block**；
- 所以"中间被丢弃"的意思是：那些消息还在你的客户端数组里，但服务端在把 prompt 送给 Claude 之前把它们删了。

**context editing**（更细粒度）：

- `clear_tool_uses_20250919`：超过阈值时清掉最旧的 tool 结果，替换为占位符；
- `clear_thinking_20251015`：管理旧的 thinking block；
- 官方原文：**"Context editing is applied server-side before the prompt reaches Claude. Your client application maintains the full, unmodified conversation history."**

两句话合起来就是答案：**客户端历史不动，服务端每次自己裁剪；被裁掉的部分没有进入这次推理，所以不计费。**

代价也要说清：清空/压缩会使**缓存前缀失效**。官方对 tool result clearing 明确说 "Invalidates cached prompt prefixes when content is cleared"，并建议用 `clear_at_least` 保证"一次清够"，否则每次清一点点、每次都付缓存重建成本。这和 8.3 的结论一致。

### 8.5.4 Google：没有服务端裁剪，自己来

- Interactions API 有 `previous_interaction_id`，但**只保留对话历史**；`tools`、`system_instruction`、`generation_config` 每轮要重发；
- 没有 `clear_tool_uses` / `compaction` 这类服务端裁剪原语；
- 有隐式缓存（Gemini 4 最短 4,096 token），长上下文 1M 是输入+thinking+输出共享；
- 官方在 long context 文档里也说"不需要的 token 最好别传"。

所以 Google 的路线是"窗口大 + 缓存便宜"，把裁剪交给应用。

### 8.5.5 一张对照表

| | 谁删 | 删什么 | 客户端历史 | 可读性 | 缓存影响 |
|---|---|---|---|---|---|
| OpenAI compaction | 服务端 | 旧 item（换成 compaction item） | 可丢弃旧 item，也可保留 | 不透明、加密 | 压缩点之后前缀变化 |
| Anthropic threshold compaction | 服务端 | compaction block 之前的块 | **必须保留完整** | 可读摘要 | 压缩点之后失效 |
| Anthropic context editing | 服务端 | 旧 tool 结果 / thinking block | **必须保留完整** | 占位符 | 清理点失效，需 `clear_at_least` |
| Google | 自己做 | 自己决定 | 自己维护 | 自己决定 | 自己评估 |
| 本项目 | 客户端（视图层） | 旧 tool 结果换成占位符 | **必须保留完整** | 可读占位符 | 边界移动则失效（8.3） |

### 8.5.6 为什么"缓存的前缀仍占窗口"

Anthropic 明确说：缓存的前缀仍然占上下文窗口；缓存只改变你付多少钱，不改变它占多少地方。所以"缓存命中"和"窗口够不够"是两个独立问题：

- 窗口不够 → 请求被拒或截断；
- 缓存不命中 → 贵，但仍能跑。

这就是为什么 8.3 讨论的是费用，I-23 讨论的是溢出，两者不能互相替代。

---

## 8.6 tool result 压缩的四层：不要把"采集"当成"压缩"

**当时的问题**：

> 第一层采集是在做什么动作，这是运行的哪个环节，codex 这种也有吗？为什么会有这些容量限制。
>
> 之前我们在讨论的是 tool result 压缩，目的不是让上下文花费变少吗，为什么你刚才的描述像是为了保证能正常运行。

**短答**：因为项目里"处理输出"有四层，只有中间两层是为了省上下文；最外层是为了**不让宿主被打爆**。

### 8.6.1 四层分工

| 层 | 位置 | 限制 | 目的 | 影响模型 token？ |
|---|---|---|---|---|
| **L0 采集** | `collect_stream` 读子进程 stdout/stderr | 64 KiB/流（内存）+ 1 MiB/工具（磁盘）+ 16 MiB/整次运行 | 防止一个死循环 `print` 把宿主内存/磁盘打爆 | 间接（决定 observation 里有什么） |
| **L1 观察** | `observation_text()` + `RunCommandTool` 的字符截断 | `tool_output_max_chars`（rebench 为 16,000 字符） | 决定模型看到哪一段 | **直接** |
| **L2 视图** | `compact.py` 遮蔽旧 tool 结果 | `keep_recent` + 保护规则 | 决定历史里保留多少原文 | **直接** |
| **L3 证据** | `ArtifactStore` | 会话制品配额（rebench 512 MiB） | 宿主侧审计/重放 | 不影响（模型看不到） |

**L0 的容量限制不是为了省钱**，是为了可运维性：没有这一层，一个 `while True: print(...)` 就能让宿主 OOM。任何生产 harness 都必须有类似的一层。

### 8.6.2 为什么 64 KiB 和 16,000 字符会同时存在

因为它们是两道不同的闸门：

- L0 的 64 KiB 是**进程级**的（每条流），保护宿主；
- L1 的 16,000 字符是**请求级**的（每条 observation），保护上下文。

在当前配置下，64 KiB（≈65,536 字节）**大于** 16,000 字符，所以真正决定模型看到多少的是 L1。L0 只在大输出时起作用——而它起作用的方式恰好是"只留头部"，这就是 I-28 的问题（失败详情在尾部，见 8.8）。

### 8.6.3 L3 不是"给模型取回"的通道

`ArtifactStore` 把大输出存成 `session/artifacts/<sha256>`，事件里只留引用。但：

- Docker 模式下 artifact 在宿主，容器内 `/workspace` 看不到；
- host 模式下 artifact 也不在 `workspace_root` 内，`Sandbox.resolve` 会拒绝读它；
- `ToolResult.to_message()` 里没有任何指向它的信息。

所以 L3 目前只是**宿主侧证据**，不是"模型可以按需取回"的外部化。这一点在 §4.2 的"外部化"说法里需要修正：它对外部（审计）有效，对模型无效。台账 I-32 记的就是"要不要给模型一条可达的取回通道"。

---

## 8.7 第一层采集在运行流程的哪个位置

**当时的问题**：

> 第一层采集是在做什么动作，这是运行的哪个环节？

### 8.7.1 调用链

```text
AgentLoop._run_loop
  └─ validated.tool.execute(params, ctx)          # 例如 RunCommandTool.execute
       └─ backend.execute(request)                 # LocalExecutionBackend / DockerExecutionBackend
            ├─ 创建子进程（shell / docker exec）
            ├─ collect_stream(stdout)  ─┐
            ├─ collect_stream(stderr)  ─┼─ 这里就是 L0
            └─ 等待退出、组装 ExecutionResult
       ← ExecutionResult（stdout.text_preview / stderr.text_preview / trailer）
       ← observation_text()                        # 这里拼成模型可见文本
  ← ToolResult
  ← ToolResult.to_message()                        # role:"tool"
  ← messages.append(...)
```

关键点：**采集发生在工具执行内部**，在 loop 看到 `ToolResult` 之前。采集层不知道上下文预算，它只知道"配额"和"读到了多少字节"。

### 8.7.2 它读的是"流"，不是"最终输出"

`collect_stream` 每 100ms 读一次 8 KiB 的 chunk，边读边决定：

- 内存缓冲还能放多少（`memory_per_stream_bytes`）；
- artifact 磁盘预算还剩多少（`ToolArtifactBudget`）；
- 整次运行的输出配额还剩多少（`RunOutputMeter`，超了会直接设置 `producers_stopped` 并杀掉生产者）。

所以它是**边跑边截**，不是"等命令跑完再截"。这也是为什么它必须存在：`communicate()` 会先把 2 MB 全读进内存，再截断，峰值内存无法控制。

### 8.7.3 Codex / Claude Code 有没有这一层

有，而且原理必然相同：任何要跑子进程的 agent 都必须有有界读取，否则输出速率不可控。

差异在策略：

- 有的实现保留首尾两段（head+tail），中间丢弃；
- 有的把完整输出写文件，只在结果里给路径；
- 有的按行数而不是字节数限制。

这些属于实现细节，且部分项目不开源；本讲义不把"某家具体参数"当成可引用事实，只把它当作"设计空间"的参考（见 8.9 的来源说明）。

---

## 8.8 一条 2 MB 的 pytest 输出，走完整条链

**当时的问题**：

> 一个完整例子：2 MB 的 pytest 输出……然后你更详细解释一下这个部分，我还是不懂在整个运行流程中，这段是哪个部分，是属于工具执行内部的过程吗？

是的，下面这条链全部发生在"工具执行"内部或紧接其后。

### 8.8.1 逐层追踪

假设模型执行 `run_command("pytest -q tests/")`，输出 2,097,152 字节，最后 200 行是失败详情。

| 步骤 | 发生什么 | 结果 |
|---|---|---|
| ① 子进程输出 | pytest 往 stdout 写 2 MB | 流式到达 |
| ② L0 采集 | `memory_buf` 只收前 65,536 字节；artifact 只写前 1 MiB | `text_preview` = 前 64 KiB；`truncated=true`；`bytes_seen=2,097,152` |
| ③ `observation_text` | 拼 `stdout.text_preview` + trailer | 前 64 KiB + `[exit_code=1 status=failed truncated=true bytes_seen=2097152 bytes_kept≈1048576 ...]` |
| ④ L1 观察截断 | `body[:keep] + "... (output truncated)" + marker`，`keep ≈ 16,000` | 模型可见约 16,000 字符 + trailer |
| ⑤ `ToolResult` | `output` 字段就是 ④ 的结果 | — |
| ⑥ `to_message` | `{"role":"tool", "tool_call_id":..., "content": output}` | 进入 `messages` |
| ⑦ L2 视图 | 如果它不在 `keep_recent` 且未被保护，下一轮可能被换成占位符 | 更短 |

### 8.8.2 模型实际看到什么

```text
....... [前 16,000 字符，几乎全是 pytest 的收集与通过行] .......
... (output truncated)
[exit_code=1 status=failed truncated=true bytes_seen=2097152 bytes_kept≈1048576 cleanup=... duration_ms=...]
Error: nonzero_exit
```

失败详情（`=== FAILURES ===`、`E   assert ...`、`FAILED tests/...`）在最后 200 行，**一处都看不到**。

### 8.8.3 后果不是"多花钱"，而是"模型不知道错在哪"

模型看到 `exit_code=1 status=failed`，但不知道哪个测试失败、期望值是什么。它只能：

- 重跑更窄的命令（多一轮、多花钱）；
- 或者猜一个修改，然后跑测试，再失败；
- 或者放弃。

所以 I-28 的严重度不是"省得不够"，而是"**信息质量**"：同样 16,000 字符的预算，头部的信息密度远低于尾部。

### 8.8.4 正确方向不是提高上限

把 64 KiB 提到 1 MiB，会直接增加每轮输入 token，并且与 8.3 的缓存结论冲突（更长前缀、更长失效尾巴）。正确方向是**在同样预算内选更好的片段**：

- 头 + 尾双端保留，中间省略；
- 切尾按行边界对齐，避免切坏多字节 UTF-8；
- 省略标记写清"省略了多少字节"，让模型判断要不要重跑更窄的命令；
- trailer 永远保留在最后。

具体实现建议见台账 I-28。

---

## 8.9 Codex 与 Claude Code 的工具侧做法对照

**当时的问题**：

> 你能不能分析一下 codex 和 claude code 关于 tool use 这部分和我对应的部分它们是怎么做的。

**来源说明（重要）**：Codex 与 Claude Code 都不是完全公开的实现；本节内容来自公开文档、官方博客/仓库与第三方仓库分析的**混合**，不是官方规范。具体参数会变，引用时请标注"据公开资料/仓库分析"，不要当成可核对的事实。本项目可核对的部分仍以 `src/` 为准。

### 8.9.1 三个可对比的维度

| 维度 | Codex（公开资料） | Claude Code（公开资料） | 本项目（可核对） |
|---|---|---|---|
| 大输出 | 有界读取 + 首尾保留（一手依据：`openai/codex` commit `6138909`；此前只引了第三方分析） | 完整输出写到 `tool-results/<id>.txt`，结果里给路径（**二手来源**；且它的预览只留前 2 KB，同样是只留头部） | L0 只留头部（I-28），artifact 模型不可达（I-32） |
| 编辑 | `apply_patch`：结构化补丁，不是 JSON 字符串里的整段代码 | Read-before-edit + 精确匹配 + 唯一性 + `replace_all` 出口 | `search_replace` 有匹配+唯一性，无 read-before-edit、无 `replace_all`；`edit_file` 三者皆无（I-29） |
| 权限 | approval mode + sandbox | 命令允许列表 / 沙箱 / 网络控制 | 路径沙箱（仅 host）+ 命令字符串匹配 + Docker（I-10/I-11） |

### 8.9.2 值得借鉴、但要改过再用

| 借鉴点 | 为什么 | 直接照搬会怎样 |
|---|---|---|
| head+tail 采集 | 失败详情在尾部 | 没有副作用，但要让 `v2` 保护规则能看见尾部（I-28） |
| 结果里给完整输出路径 | 模型可自行取回 | Docker 下路径不可达、host 下被 Sandbox 拒绝（I-32） |
| `apply_patch` 取代"JSON 里传整段代码" | 避免转义、避免整文件重写 | 要新增工具 + schema + 容器实现，属于实验变量变更 |
| Read-before-edit | 防止凭记忆改 | 需要在 session 里记录"读过的文件 + 是否完整读"，成本不高但要想清恢复语义 |
| `replace_all` | 批量改名不用改 20 次 | 要与唯一性检查配合，默认仍要求唯一 |

### 8.9.3 一个必须承认的测量事实

在 fix15 的 180 个运行、9,254 次工具调用里：

- `invalid_json` / `schema` / `unknown_tool` / `batch_blocked`：**0 次**；
- `search_replace` 的唯一性冲突：**0 次**（11 次失败全是 `search string not found`）；
- `edit_file`：165 次调用，0 次失败。

所以"JSON 转义是主要失败源"这个印象**在本项目的数据里没有证据**。这不代表 `apply_patch` 没价值，而是说它的收益需要单独实验，不能靠直觉立项。详见台账 I-29 的边界说明。

---

## 8.10 read-before-edit / match / uniqueness 三道检查各解决什么

**当时的问题**：

> 为什么 edit 前要检查三道，分别解决什么问题呢。第二个我看出来了是严格匹配修改处，第三个感觉是避免有多处相同代码时候改错了位置。第一处就是不要只凭着记忆就动手是吗。

你的理解基本正确。下面把三道检查的"各自防什么"说清。

### 8.10.1 三道检查对应三种失败

| 检查 | 防的失败 | 典型场景 |
|---|---|---|
| **Read-before-edit** | 改的是"记忆里的文件"，不是"现在的文件" | 模型第一轮读过文件，中间被别的编辑改了；或者它只读了 100 行中的前 20 行，却要改第 80 行 |
| **Match（逐字匹配）** | 以为这段是这么写的，其实空白/引号/缩进不同 | `return  a + b` 与 `return a + b`；制表符与空格 |
| **Uniqueness（唯一匹配）** | 同名片段有多处，改错了位置 | 文件里有 20 个 `self.value = value`，改到了构造函数而不是目标方法 |

三者解决的是不同层的问题：**新鲜度 → 精确性 → 定位**。少任何一道，都会出现"看起来成功了，其实改错"的情况。

### 8.10.2 为什么"看起来成功"最危险

如果工具报错，模型会重试或换方案；如果工具说"成功"，模型会认为这件事完成了，继续往下走。所以：

- 三道检查都是**把静默错误变成显式失败**；
- 显式失败会回灌给模型，让它补读、加长上下文、或换工具；
- 静默成功不会回灌，错误会一直传到最终测试，甚至传到用户。

### 8.10.3 `replace_all` 是"显式出口"，不是"放宽检查"

如果确实要改 20 处，正确设计不是"允许不唯一"，而是：

```text
默认：必须唯一 → 失败时提示"找到 N 处，请加长上下文，或设置 replace_all=true"
replace_all=true：明确全替换，并在结果里报告替换了几处
```

这样"批量改"和"改错位置"就被区分开了：前者是模型显式声明的意图，后者是模型的误判。

### 8.10.4 本项目的现状

| 工具 | Read-before-edit | Match | Uniqueness | replace_all |
|---|---|---|---|---|
| `search_replace` | ❌ | ✅ | ✅（>1 失败） | ❌ |
| `edit_file` | ❌ | ✅（`old_str in content`） | ❌（静默改第一处） | ❌ |
| Docker 的 `search_replace` | ❌ | ✅ | ✅ | ❌ |
| Docker 的 `edit_file` | ❌ | ✅ | ❌ | ❌ |

也就是说：`search_replace` 做到了两道，缺"新鲜度"和"批量出口"；`edit_file` 只做到了精确匹配，既没有唯一性也没有新鲜度——这是 I-29（C-06）记的核心问题。

---

## 8.11 "意图先行"是什么意思

**当时的问题**：

> 会话这部分，意图先行是什么意思。

**一句话**：在执行有副作用的工具**之前**，先把"我打算做什么"写成一条不可变的事件；执行完再写"结果是什么"。这样进程中途死掉时，你能区分"还没开始"和"做了一半"。

### 8.11.1 没有意图日志会怎样

假设只有"结果"日志：

```text
[写文件]  ← 进程死在这里，日志里什么都没有
```

恢复时你看到日志里没有这条写操作，于是认为"没发生过"，重新执行一次。但如果它其实已经写了，你就写了两次。

### 8.11.2 有意图日志

```text
tool.intent  { name: "write_file", arguments: {...}, replacement: {before: H1, after: H2} }
[写文件]     ← 进程死在这里
tool.result  { success: true, ... }
```

恢复时看到 `intent` 没有 `result`，就知道"可能发生了"。然后用 `replacement` 里的 `after` hash 去核对文件：

- 文件 hash == `H2` → 已完成，直接复用结果；
- 文件 hash == `H1` → 没发生，可以重试；
- 都不是 → 被外部改了，报 `outcome_unknown`，不重放。

### 8.11.3 四个崩溃窗口

| 崩溃位置 | 恢复后能证明什么 | 处理 |
|---|---|---|
| intent 之前 | 什么都没发生 | 正常执行 |
| intent 之后、副作用之前 | 不确定是否开始 | `outcome_unknown` 或按证明判断 |
| 副作用之后、result 之前 | 不确定是否完成 | 用内容 hash 核对；不能证明就 `outcome_unknown` |
| result 之后 | 已完成 | 复用结果，继续 |

这正是 `RunSession.prepare_tool` → `intent` → 执行 → `record_result` → `reconcile` 的设计（`src/runtime/session.py:243-323`）。

### 8.11.4 为什么"多写一次日志"值得

成本：一次 SQLite append（KB 级）。
收益：恢复时不会把"可能已经发生的写"当成"没发生"，从而避免重复副作用。

而且它是**唯一**能区分"没开始"和"做了一半"的信息——结果日志本身给不了这个信息，因为结果日志在崩溃时根本不存在。

---

# 9. 四家对比总表

## 9.1 上下文管理

| 维度 | 本项目 | OpenAI | Anthropic | Google |
|---|---|---|---|---|
| 原始历史 | 不可变，视图是副本 | 客户端维护或服务端存 | **客户端必须保留完整历史** | 服务端存或客户端维护 |
| 裁剪 | `validate_pairs` + 超窗拒绝 | 服务端 compaction 阈值 | `clear_tool_uses` / `clear_thinking` | 自己做 |
| 压缩 | 遮蔽旧 tool result，保留结构 | compaction item | context editing（服务端，占位符） | 自己做 |
| 摘要 | 自建，严格 JSON，单次额度 | 服务端，不透明 | 服务端，可自定义提示/保留最近轮 | 自己做 |
| 摘要可读性 | 可读、带不可信标记 | **不透明、加密** | 可读 `compaction` block | — |
| 客户端历史 | 必须保留 | 可丢弃 compaction 之前 | 必须保留 | 可只留 ID |
| 缓存 | 有 hit/miss 计价；未系统记录命中率 | 默认开，0.1×/0.05× 读价 | 断点式；编辑会使前缀失效 | 隐式开；Gemini 4 有 2050 token 规则 |
| 超窗行为 | 预检拒绝，零模型调用 | compaction 或截断 | 400 或 `model_context_window_exceeded` | 输出被截到剩余空间 |
| 预算告知模型 | 可选注入剩余调用数 | 无 | context awareness（部分模型自动注入 token 预算） | 无 |

## 9.2 会话与恢复

| 维度 | 本项目 | OpenAI | Anthropic | Google |
|---|---|---|---|---|
| 日志 | SQLite 事件流 + artifact | 平台侧 | 客户端 | 平台侧 Interaction |
| 意图先行 | 是（`tool.intent`） | 不适用 | 不适用 | 不适用 |
| 未知结果 | `outcome_unknown`，不重放 | — | — | — |
| 指纹校验 | 代码/配置/工作区/运行时 | 由你的代码做 | 由你的代码做 | 由你的代码做 |
| 续跑 | 支持，带兼容性校验 | `previous_response_id` / conversation id | 自己实现 | `previous_interaction_id` |
| 过期 | 绝对时间，停机计入 | 平台策略 | 自己实现 | 保留期 55/1 天 |

## 9.3 一句话总结

- **OpenAI**：把"上下文压缩"做成了服务端不透明能力，客户端只管追加；代价是你无法检查摘要内容，也拿不到可读的中间态。
- **Anthropic**：把"清什么、留什么"做成参数化策略，客户端保留完整历史；最细腻，也最需要你理解缓存与窗口的交互。
- **Google**：把"会话"做成资源，状态托管最彻底；但参数是 interaction 级的，容易误以为"什么都记住了"。
- **本项目**：把"证据"和"视图"分得最清，恢复语义最保守；差距在性能和可观测性，不在原则。

---

# 10. 常见误区

| 误区 | 实际情况 |
|---|---|
| "窗口大就不用管上下文" | 上下文越长，准确率越低；Anthropic 直接把它叫 "context rot"；Google 也说"不需要的 token 最好别传" |
| "每轮重建视图 = 重复花钱" | 重建是 CPU；花钱的是"视图与上次请求的前缀差异"。见 8.2 |
| "服务端压缩掉的内容还在计费" | 被丢掉的块不进 prompt、不计输入 token；但你可能仍在上传它们。见 8.5 |
| "采集层截断是为了省 token" | 采集层的 64 KiB / 1 MiB 是为了宿主不 OOM；省 token 的是观察层和视图层。见 8.6 |
| "裁剪得越狠越省钱" | 见 2.2：宽窗口掩盖了更频繁的前缀失效，B 规则输入 +18% 费用 +58% |
| "摘要一定比原文小" | 小批次经常越摘越长；必须有 `not_compressed` 护栏 |
| "用 previous_response_id 就便宜" | OpenAI 明确说链上全部输入仍计费 |
| "缓存的前缀不占窗口" | Anthropic 明确说仍然占 |
| "context editing 会改我的历史" | Anthropic 明确说客户端历史不变，服务端每次自己裁剪 |
| "自定义摘要提示只是补充" | Anthropic 的 `instructions` **完全替换**默认提示 |
| "预算就是调用次数" | 五个维度：步数、调用数、token、钱、时间 |
| "用量缺失就当 0" | 必须保持预留；否则硬上限失效 |
| "能 resume 就等于 exactly-once" | 只能证明"没重复执行可证明的部分"，其余是 `outcome_unknown` |

---

# 11. 自测：问题与参考答案

## 11.1 为什么"少放 token"可能让费用更高？

**参考答案**：

因为费用由"命中缓存的 token × 折扣价 + 未命中的 token × 全价 + 输出"决定，而不是由 token 总量决定。

窗口式遮蔽会在每一步把"刚滑出窗口"的那条结果换成占位符。这条消息之后的所有内容都变了，于是**从那里往后的前缀全部缓存不命中**。窗口越宽（保留越多），每步新滑出的内容越多？不对——恰恰相反：保留越少，滑出越频繁，但每次滑出的位置越靠前，失效的后缀越长。

本项目的实测（`docs/analysis/CONTEXT-SIM.zh-CN.md`）：

- A（`keep_recent=4`）：命中 69.5%；
- B（`keep_recent=8`）：输入 +18.1%，命中 55.4%，费用 +58.2%；
- C（读到文件在被写之前不遮蔽）：输入 +36.9%，命中 84.8%，费用 −5%。

结论：**稳定前缀比减少 token 更重要**。评估任何上下文策略，必须同时看 token、命中率、费用三个数。

对应章节：2。

## 11.2 为什么摘要只能作用于"完整的工具批次"？

**参考答案**：

因为协议要求配对。

- OpenAI：`assistant.tool_calls[]` 里的每个 `id` 都必须有对应的 `role:"tool"` + `tool_call_id`；缺一个，下一次请求会被拒绝。
- Anthropic：每个 `tool_use` 都必须有 `tool_result`，且必须紧跟、且 `tool_result` 要排在 text 前面。
- MCP 侧也一样：结果按 id 配对。

如果摘要把一个批次切成两半，剩下的那一半要么"有调用没结果"，要么"有结果没调用"，模型会看到不一致的历史，provider 可能直接报错。

所以最小单位是：`1 条 assistant（N 个 tool_calls）+ N 条 tool 结果`。本项目的 `groups` 就是这么构造的（`src/runtime/window.py:218-228`）。

补充：如果某个批次里有"受保护"的消息（最新失败、最近的写操作、最近 N 条），整组跳过，而不是"把受保护的那条挖出来再摘要其余部分"——因为挖出来同样会破坏配对。

对应章节：5.2.1。

## 11.3 摘要失败了，应该让运行失败吗？

**参考答案**：

取决于失败类型，不能一刀切。本项目的分类是：

| 失败类型 | 处理 | 理由 |
|---|---|---|
| `provider_error` / `invalid_output` / `input_limit` / `not_compressed` | 降级为遮蔽（`summary_failure='masking'`） | 还有别的办法把窗口压下去，没必要终止 |
| `run_budget_exhausted` / `summary_budget_exhausted` / `usage_over_budget` | **终止** | 继续跑就可能超预算，必须停 |
| `summary_outcome_unknown`（恢复时看到 `started`） | **终止** | 不知道上次摘要花没花钱、写没写成，重试会重复计费或产生两份摘要 |
| `cancelled` / `cleanup_failed` | **终止** | 外部状态不确定 |

一个值得注意的不一致：`BudgetLedgerError` 在 `generate_summary` 里被 `reject('run_budget_exhausted')` 后**重新抛出**，而 `before_llm` 里没有捕获它，所以它会一路传到 loop，被当作 `BUDGET_EXHAUSTED` 终止整次运行——**绕过了 masking 兜底**。这与"降级优先"的设计意图不完全一致，已记入台账 I-20。

对应章节：5.1、5.3。

## 11.4 reserve 和 settle 为什么要分开？只记实际用量不行吗？

**参考答案**：

只记实际用量有两个问题：

1. **拦不住超支**。请求还在飞的时候，你不知道它会不会把预算用超；并发多个请求时更糟。reserve 是"准入控制"，在发出请求之前就把最坏情况占住。
2. **未知用量会被当成免费**。很多兼容端点不返回 usage，或者返回不完整；如果只在事后累加，缺失就变成 0，硬上限形同虚设。

本项目的做法：

- `reserve(estimated_input + max_output)`：超限直接抛，不调用；
- `settle(provider usage)`：用真实值替换预留；
- `settle_unknown()`：保持预留，标 `unknown`；
- 严格模式：未知就停批。

代价是"预留可能偏保守，导致明明还有钱却不能开工"。这是有意的取舍：宁可少跑，不可超支。如果要减少这种浪费，正确方向是提高估算精度（比如用 provider 的 token counting API），而不是取消预留。

对应章节：6.2、6.3。

## 11.5 摘要调用、子 agent 调用、MCP sampling 为什么要计入同一个账本？

**参考答案**：

因为它们是同一笔钱，但入口不同。

- 摘要：`generate_summary` 直接调 `ledger.reserve/settle`，会计入。
- 子 agent：本项目强制 `share_parent_budget=true`，否则拒绝启用（`src/harness/factory.py:269-279`）。
- MCP sampling：目前**没有** MCP 客户端，所以不存在；但接入时如果直接调 `llm.chat`，就会绕开 `RetryPolicy`，也就绕开 reserve/settle。

判断标准很简单：**这次模型调用会不会产生账单？会，就必须经过同一个账本**。否则 `max_cost_usd` 只是一个"主循环的花费上限"，不是"这次运行的花费上限"。

对应章节：6.2；MCP 部分见 [TOOL-CALLING.zh-CN.md](TOOL-CALLING.zh-CN.md) 7.6 与台账 I-12。

## 11.6 为什么"原始历史不可变"这么重要？

**参考答案**：

四个理由，按重要性排序：

1. **可重放**。视图是派生物；只要原始历史在，就能用同一份代码重新构造视图，验证"当时到底发了什么"。
2. **可审计**。摘要、遮蔽都是有损的；如果原始历史被覆盖，你就无法回答"模型当时看到了什么、漏掉了什么"。
3. **可恢复**。resume 需要重新构造视图；如果历史已经被摘要替换，就无法判断摘要是否过期、源 hash 是否还匹配。
4. **可比性**。A/B 实验里，两组必须能证明"原始输入相同，只有视图不同"；历史被改写就失去了这个前提。

本项目的实现：`AgentLoop` 持有 `messages`，`_model_view` 做 `deepcopy`，`WindowPolicyHooks` 只在副本上操作；`summary` 记录 `source_start/source_end/source_hash`，源变了就拒绝复用（`src/runtime/window.py:238-243`）。

Anthropic 的 context editing 也是同一个原则：服务端裁剪，客户端历史不变。OpenAI 的 compaction 则是"服务端替你记"，客户端可以丢弃旧 item——这是不同的取舍，但它把"原始历史"交给了平台。

对应章节：1.1、7.1。

## 11.7 `previous_response_id` 能省什么、不能省什么？

**参考答案**：

能省：

- 客户端重发全部历史的代码和带宽；
- 一部分请求构造工作；
- 配合 Conversations API，可以跨设备/任务复用会话对象。

不能省：

- **输入 token 的钱**。OpenAI 明确说：即使用 `previous_response_id`，链上所有之前的输入仍然按输入 token 计费。
- **上下文窗口的占用**。历史仍然在窗口里。
- **缓存失效问题**。如果你改了 system prompt 或工具定义，前缀就变了。

所以它是一个"开发便利性 + 服务端状态管理"的功能，不是"省钱"的功能。真正省钱的是缓存命中。

对应章节：6.6、7.4。

## 11.8 为什么 Google 的 `previous_interaction_id` 容易踩坑？

**参考答案**：

因为它只保留**对话历史**（inputs/outputs），不保留 interaction 级参数。

官方原文的意思是：`tools`、`system_instruction`、`generation_config`（含 `thinking_level`、`temperature`）都是"本次 interaction 的"，下一轮必须重新指定。

容易出问题的场景：

1. 第一轮指定了 system instruction，第二轮没传 → 模型用默认 system；
2. 第一轮给了工具，第二轮忘了给 → 模型看不到工具，行为突变；
3. 换了 `thinking_level` 却没重发 → 仍是默认值。

本项目的做法（每轮发送完整 tools schema + system prompt）天然规避了这个问题，但代价是每轮都付工具定义的 token。这是"显式"和"隐式"的经典取舍。

对应章节：7.4。

## 11.9 为什么"能恢复"不等于"恰好一次"？

**参考答案**：

因为恢复只能证明"可证明的部分"。

三种情况：

1. **能证明已完成**：比如 `write_file` 有 before/after hash，恢复时文件 hash 等于 after → 确认成功，复用结果。
2. **能证明没发生**：文件 hash 等于 before，且没有其他证据 → 可以重试。
3. **不能证明**：intent 已写、result 没写、文件 hash 既不是 before 也不是 after（被外部改了，或者操作是非幂等的） → 只能报 `outcome_unknown`。

第三种情况下，自动重放可能导致"执行两次"。所以正确说法是："**对有内容哈希证明的操作，能避免重复执行；其余操作报告未知，不自动重放**。"

本项目的 `reconcile_file` 只认"原子替换 + 内容 hash"这一种证明（`src/runtime/recovery.py:230-239`），且 `edit_file` / `search_replace` 目前没有这种证明（台账 I-04）。

对应章节：7.2、7.5。

---

# 12. 60 秒面试表述

> 上下文工程的核心不是"把对话变短"，而是把原始历史、模型视图、会话日志、外部状态四件事分开。原始历史不可变，视图每次重建，摘要标注不可信，日志先写意图再执行。裁剪的最小单位是完整的工具批次，因为协议要求 call/result 配对；最新失败和最近的写操作必须保留原文。真正影响费用的是前缀缓存命中率而不是 token 总量：我在 1,872 个历史运行上重放发现，保留更多原文反而让费用涨 58%，因为每步失效的后缀更长；而把"读过的文件在被写之前"保留下来，输入多 37%、费用反而降 5%。预算是准入控制，不是事后统计，所以用 reserve/settle，未知用量保持保守预留；摘要、子 agent、MCP sampling 都必须计入同一账本。会话侧是 append-only 事件流加内容哈希对账，结果未知就报 unknown、不自动重放，并且用代码/配置/工作区/运行时四重指纹拒绝不兼容的续跑。和三家比：OpenAI 把压缩做成不透明服务端能力，Anthropic 把裁剪做成参数化策略且客户端保留全量历史，Google 把会话做成资源但参数每轮要重发；我的项目在证据分离和恢复语义上更保守，差距在缓存命中的可观测性和日志写入性能。

---

# 13. 来源与版本边界

## 13.1 来源

- OpenAI：[Conversation state](https://platform.openai.com/docs/guides/conversation-state)、[Compaction](https://platform.openai.com/docs/guides/compaction)、[Prompt caching](https://platform.openai.com/docs/guides/prompt-caching)
- Anthropic：[Context windows](https://docs.anthropic.com/en/docs/build-with-claude/context-windows)、[Compaction](https://docs.anthropic.com/en/docs/build-with-claude/compaction)、[Compaction at a token threshold](https://docs.anthropic.com/en/docs/build-with-claude/compaction-threshold)、[Context editing](https://docs.anthropic.com/en/docs/build-with-claude/context-editing)
- Google：[Context caching](https://ai.google.dev/gemini-api/docs/caching)、[Interactions API](https://ai.google.dev/gemini-api/docs/interactions)、[Long context](https://ai.google.dev/gemini-api/docs/long-context)
- 项目：[H4-IMPLEMENTATION.zh-CN.md](../upgrade/H4-IMPLEMENTATION.zh-CN.md)、[CONTEXT-SIM.zh-CN.md](../analysis/CONTEXT-SIM.zh-CN.md)、[FIX-13 四组设计](../roadmap/FIX-13-FOUR-ARM-DESIGN.zh-CN.md)、[FIX-15 结果](../analysis/fix15/FIX-15-RESULTS.zh-CN.md)、[AGENT-ISSUES.zh-CN.md](../AGENT-ISSUES.zh-CN.md)

## 13.2 版本边界

这份讲义会过期，至少四个维度：

1. **模型与窗口**。Anthropic 1M 默认、Google Gemini 4 的 1M 共享、OpenAI 的模型名与缓存折扣，都是 2026-11-23 的状态。
2. **beta 头与参数名**。Anthropic 的 `compact_20260112`、`context-management-2025-06-27`、`compact-2026-09-04` 都是 beta；上线后会改名或改语义。
3. **价格与折扣**。缓存读写倍率、峰谷时段都可能变；本项目把价格做成快照并要求 `verified`，引用前重新核对。
4. **本项目代码**。行号基于 `9cba0b2`；改代码后以函数名和台账为准。

## 13.3 下一步

1. 读台账 I-19 至 I-33，这些是本轮和上一轮读代码发现的上下文相关问题。最值得先看的是 I-24（边界逐轮移动）、I-28（采集只留头部）、I-30/I-33（Docker 错误码塌陷导致指标失效）。
2. 先补测试，不要先改实现：I-19 的一致性测试、I-20 的降级测试、I-21 的准入测试、I-22 的写入复杂度测试、I-24 的离线重放、I-28 的双端缓冲单测。
3. 如果只想做一件事：在 trace 里记录 `prompt_cache_hit_tokens` / `total_cached_tokens` 和每次 `context.prepared` 的视图大小，这样后面所有上下文实验都能算费用。
4. 再回读第 2 节和 8.3，确认你没有把"token 省了"当成"钱省了"。
